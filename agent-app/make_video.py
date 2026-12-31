#!/usr/bin/env python3
"""输入素材自动出片：最小骨架。

流程：
1. 读取输入 JSON（topic / lines 四句 / voice / out 路径）；
2. 拼装 dsh headless 任务说明，调用 dsh.cmd --profile headless --patch <headless 覆盖层>，
   把凭据存储里的 ZHUANGJIAJIA_API_KEY 仅作为子进程环境变量注入；
3. 跑完用 ffprobe 校验成片时长、分辨率、帧率、音轨，输出 JSON 报告。

用法：
    python agent-app/make_video.py <input.json>

说明：
- 凭据只读入内存注入子进程环境，不落盘、不进命令行、不打印；
- 权限模式可用 --permission-mode 指定（read-only / workspace-write / danger-full-access），默认 danger-full-access；
- 脚本自身不直接调用 TTS，TTS 由 dsh 按 micro-lesson-video skill 的流程执行。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
from fractions import Fraction
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DSH_CMD = Path(
    r"C:\Users\59892\AppData\Local\Programs\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd"
)
DSH_PATCH = ".tools/dsh/headless.patch.yml"
PERMISSION_MODES = ("read-only", "workspace-write", "danger-full-access")
# 默认 danger-full-access：workspace-write 在当前会话会因 windows-acl 授权失败（Win32 5）
DSH_PERMISSION_MODE = "danger-full-access"
CREDENTIALS_PATH = Path(r"C:\Users\59892\.dsh\.credentials.yaml")
CRED_KEY = "ZHUANGJIAJIA_API_KEY"

FFPROBE_CANDIDATES = (PROJECT_ROOT / ".tools" / "ffmpeg" / "bin" / "ffprobe.exe",)
TARGET_FPS = 30.0
TARGET_WIDTH = 1280
TARGET_HEIGHT = 720
TARGET_DURATION_RANGE = (15.0, 25.0)
DSH_TIMEOUT_S = 1800


# ---------- 输入与路径 ----------

def load_input(input_path: str | Path) -> dict:
    """读取并校验输入 JSON：topic / lines（恰好 4 句）/ voice / out。"""
    data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    topic = str(data.get("topic", "")).strip()
    voice = str(data.get("voice", "")).strip()
    out = str(data.get("out", "")).strip()
    lines = [str(item).strip() for item in data.get("lines", []) if str(item).strip()]

    missing = [name for name, value in (("topic", topic), ("voice", voice), ("out", out)) if not value]
    if missing:
        raise ValueError("输入 JSON 缺少字段：" + ", ".join(missing))
    if len(lines) != 4:
        raise ValueError(f"lines 需要恰好 4 句，当前 {len(lines)} 句")
    return {"topic": topic, "lines": lines, "voice": voice, "out": out}


def resolve_out_path(out: str) -> Path:
    """out 为相对路径时，相对项目根目录解析。"""
    path = Path(out)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.resolve()


def resolve_project_dir(out_path: Path) -> Path:
    """skill 约定的工程目录：成片在 <project>/renders/<name>.mp4。"""
    if out_path.parent.name == "renders":
        return out_path.parent.parent
    return out_path.parent


def rel_to_project(path: Path) -> str:
    """尽量返回相对项目根的正斜杠路径，便于写进任务说明。"""
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


# ---------- 凭据 ----------

def load_api_key(path: Path = CREDENTIALS_PATH) -> str:
    """从 dsh 凭据存储的 refs.<KEY> 读取值，仅返回内存字符串。"""
    text = path.read_text(encoding="utf-8")
    value = None
    try:
        import yaml  # 有 PyYAML 时优先按 YAML 解析
        data = yaml.safe_load(text) or {}
        value = (data.get("refs") or {}).get(CRED_KEY)
    except Exception:
        value = None
    if not value:
        # 兜底：最小正则解析 refs 中的目标键，避免强依赖第三方库
        match = re.search(rf"^\s*{re.escape(CRED_KEY)}\s*:\s*(\S+)\s*$", text, re.M)
        value = match.group(1).strip("'\"") if match else None
    if not value:
        raise RuntimeError(f"凭据文件 {path} 中未找到 refs.{CRED_KEY}")
    return str(value)


# ---------- 任务说明 ----------

def build_task_prompt(spec: dict, out_path: Path, project_dir: Path, lesson_path: Path) -> str:
    """拼装给 dsh headless 的任务说明（多行 UTF-8 文本，走 stdin 传入，不进命令行）。"""
    lines_text = "\n".join(
        f"{i}. {line}" for i, line in enumerate(spec["lines"], 1)
    )
    rel_out = rel_to_project(out_path)
    rel_project = rel_to_project(project_dir)
    rel_lesson = rel_to_project(lesson_path)
    rendered = f"{rel_project}/renders/{out_path.name}"

    return "\n".join([
        f"任务：按仓库内的 micro-lesson-video skill 制作一条微课视频，最终成片写到 {rel_out}",
        f"主题：{spec['topic']}",
        "旁白共 4 句（逐字使用）：",
        lines_text,
        f"音色：{spec['voice']}",
        "执行步骤：",
        "1) 先读 .trae/skills/micro-lesson-video/SKILL.md，按其中的流程与验收标准执行；",
        f"2) 写 {rel_lesson}（title 用上面的主题，voice 用上面的音色，output 用成片文件名 {out_path.name}，lines 用上面四句原文，不要改写文字）；",
        f"3) 在仓库根目录运行 python .trae/skills/micro-lesson-video/scripts/run_pipeline.py --lesson {rel_lesson} --project {rel_project}；",
        f"4) 若成片不在目标路径，把 {rendered} 复制到 {rel_out}；",
        "5) 不要打印或写入任何密钥，不要修改 .env，不要改动与本次任务无关的文件；",
        "6) 完成后用一句话汇报成片路径与时长。",
        "",
    ])


def extra_writable_dirs(*paths: Path) -> list[Path]:
    """项目外的输出/工程目录需要用 --add-dir 授权，workspace-write 才可写。"""
    result: list[Path] = []
    for path in paths:
        resolved = path.resolve()
        try:
            resolved.relative_to(PROJECT_ROOT)
        except ValueError:
            if resolved not in result:
                result.append(resolved)
    return result


# ---------- 调用 dsh headless ----------

def build_dsh_args(extra_dirs: list[Path], permission_mode: str = DSH_PERMISSION_MODE) -> list[str]:
    """命令行只放 ASCII 选项与任务占位 `-`（任务正文走 stdin），不出现中文参数。"""
    args = [
        str(DSH_CMD),
        "--profile", "headless",
        "--patch", DSH_PATCH,
        "--permission-mode", permission_mode,
        "--approval-policy", "never",
    ]
    for directory in extra_dirs:
        args += ["--add-dir", str(directory)]
    args.append("-")
    return args


def write_task_tempfile(prompt: str) -> Path:
    """把任务正文写成 UTF-8 临时文件，作为 dsh 的 stdin。"""
    fd, name = tempfile.mkstemp(prefix="dsh-task-", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(prompt)
    return Path(name)


def decode_utf8(data: bytes | None) -> str:
    """子进程输出统一按 UTF-8 解码，非法字节替换，不会因编码抛错。"""
    if not data:
        return ""
    return data.decode("utf-8", errors="replace").lstrip("\ufeff").replace("\r\n", "\n").strip()


def write_dsh_log(log_path: Path, returncode: int | None, stdout: str, stderr: str) -> Path:
    """把可读的 dsh 输出落盘，便于排查乱码/失败原因。"""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    body = (
        f"returncode: {returncode}\n"
        f"--- stdout ---\n{stdout}\n"
        f"--- stderr ---\n{stderr}\n"
    )
    log_path.write_text(body, encoding="utf-8", errors="replace")
    return log_path


def run_dsh(prompt: str, extra_dirs: list[Path], log_path: Path, timeout: int = DSH_TIMEOUT_S, permission_mode: str = DSH_PERMISSION_MODE) -> types.SimpleNamespace:
    """把 Key 注入子进程环境，经参数列表启动 dsh.cmd，任务正文由 UTF-8 临时文件走 stdin。"""
    env = os.environ.copy()
    env[CRED_KEY] = load_api_key()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")

    command = ["cmd.exe", "/d", "/c", *build_dsh_args(extra_dirs, permission_mode)]
    task_file = write_task_tempfile(prompt)
    try:
        with task_file.open("rb") as stdin_handle:
            completed = subprocess.run(
                command,
                cwd=PROJECT_ROOT,
                env=env,
                stdin=stdin_handle,
                capture_output=True,
                timeout=timeout,
            )
    finally:
        task_file.unlink(missing_ok=True)

    stdout = decode_utf8(completed.stdout)
    stderr = decode_utf8(completed.stderr)
    write_dsh_log(log_path, completed.returncode, stdout, stderr)
    return types.SimpleNamespace(returncode=completed.returncode, stdout=stdout, stderr=stderr)


# ---------- ffprobe 校验 ----------

def find_ffprobe() -> Path:
    for candidate in FFPROBE_CANDIDATES:
        if candidate.exists():
            return candidate
    found = shutil.which("ffprobe")
    if found:
        return Path(found)
    raise FileNotFoundError("未找到 ffprobe（.tools/ffmpeg/bin 与 PATH 均不可用）")


def _to_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _parse_rate(text) -> float | None:
    try:
        return float(Fraction(str(text)))
    except (ValueError, ZeroDivisionError):
        return None


def probe_video(ffprobe: Path, video: Path) -> dict:
    """调用 ffprobe 提取成片时长、分辨率、帧率、音轨等规格。"""
    proc = subprocess.run(
        [str(ffprobe), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError("ffprobe 失败：" + proc.stderr.strip())
    data = json.loads(proc.stdout)
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)

    report = {
        "path": str(video),
        "size_bytes": video.stat().st_size,
        "format": fmt.get("format_name"),
        "duration_s": _to_float(fmt.get("duration")),
        "bit_rate": _to_int(fmt.get("bit_rate")),
        "video": None,
        "audio": None,
    }
    if v:
        report["video"] = {
            "codec": v.get("codec_name"),
            "width": v.get("width"),
            "height": v.get("height"),
            "pix_fmt": v.get("pix_fmt"),
            "fps": _parse_rate(v.get("r_frame_rate")),
            "avg_fps": _parse_rate(v.get("avg_frame_rate")),
            "nb_frames": _to_int(v.get("nb_frames")),
            "duration_s": _to_float(v.get("duration")),
        }
    if a:
        report["audio"] = {
            "codec": a.get("codec_name"),
            "sample_rate": _to_int(a.get("sample_rate")),
            "channels": a.get("channels"),
            "bit_rate": _to_int(a.get("bit_rate")),
            "duration_s": _to_float(a.get("duration")),
        }
    return report


def build_checks(report: dict) -> dict[str, bool]:
    """按 skill 验收标准给出规格类断言。"""
    v = report.get("video") or {}
    a = report.get("audio") or {}
    duration = report.get("duration_s")
    fps = v.get("fps")
    lo, hi = TARGET_DURATION_RANGE

    checks = {
        "has_video": bool(v),
        "has_audio": bool(a),
        "video_codec_h264": v.get("codec") == "h264",
        "audio_codec_aac": a.get("codec") == "aac",
        "resolution_1280x720": (v.get("width"), v.get("height")) == (TARGET_WIDTH, TARGET_HEIGHT),
        "fps_30": fps is not None and abs(fps - TARGET_FPS) < 0.5,
        "duration_present": duration is not None and duration > 0,
        "duration_in_15_25s": duration is not None and lo <= duration <= hi,
    }
    if duration is not None and a.get("duration_s") is not None:
        checks["audio_video_same_length"] = abs(duration - a["duration_s"]) <= 0.1
    else:
        checks["audio_video_same_length"] = False
    return checks


# ---------- 主流程 ----------

def make_report(spec: dict, out_path: Path, proc: subprocess.CompletedProcess | None, error: str | None = None) -> dict:
    report: dict = {
        "input": {**spec, "out_resolved": str(out_path)},
        "dsh": None,
        "ffprobe": None,
        "checks": {},
        "passed": False,
    }
    if proc is not None:
        report["dsh"] = {
            "returncode": proc.returncode,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }
    if error:
        report["error"] = error
    return report


def finalize_report(report: dict, out_path: Path) -> dict:
    """成片存在时用 ffprobe 补齐规格并计算是否通过。"""
    if not out_path.exists():
        report["error"] = (report.get("error") or "") + f"成片不存在：{out_path}"
        return report
    try:
        probed = probe_video(find_ffprobe(), out_path)
    except Exception as exc:  # ffprobe 不可用或解析失败
        report["error"] = f"ffprobe 校验失败：{exc}"
        return report
    report["ffprobe"] = probed
    report["checks"] = build_checks(probed)
    report["passed"] = bool(report["checks"]) and all(report["checks"].values())
    return report


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    parser = argparse.ArgumentParser(description="读取素材 JSON，调用 dsh headless 出片并用 ffprobe 校验")
    parser.add_argument("input", help="输入 JSON 路径（topic / lines 四句 / voice / out）")
    parser.add_argument("--timeout", type=int, default=DSH_TIMEOUT_S, help="dsh 子进程超时秒数")
    parser.add_argument(
        "--permission-mode",
        choices=PERMISSION_MODES,
        default=DSH_PERMISSION_MODE,
        help="dsh 权限预设（默认 danger-full-access）",
    )
    args = parser.parse_args(argv)

    try:
        spec = load_input(args.input)
    except Exception as exc:
        print(json.dumps({"error": f"输入无效：{exc}"}, ensure_ascii=False, indent=2))
        return 2

    out_path = resolve_out_path(spec["out"])
    project_dir = resolve_project_dir(out_path)
    lesson_path = project_dir / "lesson.json"
    log_path = out_path.parent / "dsh.log"
    prompt = build_task_prompt(spec, out_path, project_dir, lesson_path)
    extra_dirs = extra_writable_dirs(out_path.parent, project_dir)

    try:
        proc = run_dsh(prompt, extra_dirs, log_path, timeout=args.timeout, permission_mode=args.permission_mode)
    except subprocess.TimeoutExpired:
        print(json.dumps(make_report(spec, out_path, None, f"dsh 超时（{args.timeout}s）"), ensure_ascii=False, indent=2))
        return 4
    except Exception as exc:
        print(json.dumps(make_report(spec, out_path, None, f"调用 dsh 失败：{exc}"), ensure_ascii=False, indent=2))
        return 5

    report = make_report(spec, out_path, proc)
    report["dsh"]["log"] = str(log_path)
    if proc.returncode != 0:
        report["error"] = f"dsh 退出码 {proc.returncode}"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1

    report = finalize_report(report, out_path)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report.get("ffprobe") is None:
        return 3
    return 0 if report["passed"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
