#!/usr/bin/env python3
"""微课视频一键流程：逐句 TTS → 按实测时长定轴 → 生成 HyperFrames 工程 → check → render → 验收。

用法（在含 .env 与 .tools 的项目根目录执行）：
    python .trae/skills/micro-lesson-video/scripts/run_pipeline.py \
        --lesson path/to/lesson.json --project path/to/out-project \
        [--gap 0.3] [--tail 0.3] [--skip-tts]

可选项：
    --tools-root  本机工具链目录（默认向上查找 .tools，内含 node/ffmpeg/chrome-headless-shell）
    --hf-cli      hyperframes CLI 入口（默认向上查找 node_modules/hyperframes/bin/hyperframes.mjs）
    --env-file    百炼凭据 .env（默认向上查找，仅在需要重新合成配音时使用）
    --skip-tts    复用 <project>/assets/tts_report.json，不重新调用 TTS（省额度）
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_DIR / "scripts"


def find_upwards(name, start=None):
    cur = Path(start or os.getcwd()).resolve()
    while True:
        cand = cur / name
        if cand.exists():
            return cand
        if cur.parent == cur:
            raise RuntimeError(f"未找到 {name}（已从 {start or os.getcwd()} 向上查找）")
        cur = cur.parent


def run_stream(cmd, cwd=None, env=None):
    return subprocess.run(cmd, cwd=cwd, env=env).returncode


def prepare_toolchain(args):
    tools = args.tools_root or find_upwards(".tools")
    tools = Path(tools).resolve()
    hf_cli = args.hf_cli or find_upwards("node_modules/hyperframes/bin/hyperframes.mjs")
    hf_cli = Path(hf_cli).resolve()

    node_name = "node.exe" if os.name == "nt" else "node"
    node = tools / "node" / node_name
    if not node.exists():
        found = shutil.which("node")
        if not found:
            raise SystemExit("未找到 Node（可用 --tools-root 指定含 node 的工具目录）")
        node = found

    ffmpeg = tools / "ffmpeg" / "bin" / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    ffprobe = tools / "ffmpeg" / "bin" / ("ffprobe.exe" if os.name == "nt" else "ffprobe")
    if not ffmpeg.exists():
        ffmpeg = os.environ.get("HYPERFRAMES_FFMPEG_PATH") or shutil.which("ffmpeg")
        ffprobe = os.environ.get("HYPERFRAMES_FFPROBE_PATH") or shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            raise SystemExit("未找到 ffmpeg/ffprobe（可用 --tools-root 指定工具目录）")

    env = os.environ.copy()
    env["PATH"] = str(Path(node).parent) + os.pathsep + env.get("PATH", "")
    tmp_dir = tools / "tmp"
    home_dir = tools / "home"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    home_dir.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = str(tmp_dir)
    env["USERPROFILE"] = env["HOME"] = str(home_dir)
    env["HYPERFRAMES_FFMPEG_PATH"] = str(ffmpeg)
    env["HYPERFRAMES_FFPROBE_PATH"] = str(ffprobe)

    browser = None
    chrome_root = tools / "chrome-headless-shell"
    if chrome_root.exists():
        for exe in chrome_root.rglob("chrome-headless-shell*"):
            if exe.is_file() and exe.suffix.lower() in (".exe", "") and "chrome-headless-shell" in exe.name:
                browser = exe
                break
    if not browser:
        browser = os.environ.get("HYPERFRAMES_BROWSER_PATH")
    if browser:
        env["HYPERFRAMES_BROWSER_PATH"] = str(browser)
    if os.name == "nt":
        env["HYPERFRAMES_CHROME_SANDBOX"] = "0"
    return {"node": str(node), "hf_cli": str(hf_cli), "ffmpeg": str(ffmpeg), "ffprobe": str(ffprobe), "env": env}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    parser = argparse.ArgumentParser(description="微课视频一键流程（TTS → 定轴 → HyperFrames → 验收）")
    parser.add_argument("--lesson", required=True, help="lesson.json")
    parser.add_argument("--project", required=True, help="输出 HyperFrames 工程目录")
    parser.add_argument("--gap", type=float, default=0.3)
    parser.add_argument("--tail", type=float, default=0.3)
    parser.add_argument("--tools-root")
    parser.add_argument("--hf-cli")
    parser.add_argument("--env-file")
    parser.add_argument("--skip-tts", action="store_true")
    args = parser.parse_args()

    lesson = Path(args.lesson).resolve()
    project = Path(args.project).resolve()
    project.mkdir(parents=True, exist_ok=True)
    assets = project / "assets"
    tc = prepare_toolchain(args)

    report = assets / "tts_report.json"
    if args.skip_tts:
        if not report.exists():
            raise SystemExit(f"--skip-tts 需要已有 {report}")
        print(f"[1/5] 跳过 TTS 合成，复用 {report}")
    else:
        print("[1/5] 逐句合成配音（百炼 qwen-audio-3.1-tts-plus，密钥不落盘不打印）")
        env_path = str(Path(args.env_file).resolve()) if args.env_file else str(find_upwards(".env"))
        rc = run_stream(
            [
                sys.executable,
                str(SCRIPTS / "tts_batch.py"),
                "--lesson",
                str(lesson),
                "--assets-dir",
                str(assets),
                "--env",
                env_path,
            ]
        )
        if rc != 0:
            raise SystemExit(f"TTS 步骤失败（exit {rc}）")

    print("[2/5] 按实测时长定轴并生成 HyperFrames 工程")
    rc = run_stream(
        [
            sys.executable,
            str(SCRIPTS / "build_project.py"),
            "--lesson",
            str(lesson),
            "--report",
            str(report),
            "--project",
            str(project),
            "--gap",
            str(args.gap),
            "--tail",
            str(args.tail),
        ]
    )
    if rc != 0:
        raise SystemExit(f"工程生成失败（exit {rc}）")

    timeline = json.loads((project / "timeline.json").read_text(encoding="utf-8"))
    output_name = timeline["output"]

    print("[3/5] hyperframes check（lint / runtime / layout / motion / contrast / audio）")
    r = subprocess.run(
        [tc["node"], tc["hf_cli"], "check", ".", "--no-cache"],
        cwd=str(project),
        env=tc["env"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if r.returncode != 0:
        print("\n".join((r.stdout + "\n" + r.stderr).strip().splitlines()[-40:]))
        raise SystemExit(f"hyperframes check 失败（exit {r.returncode}）")
    for line in (r.stdout + "\n" + r.stderr).splitlines():
        s = line.strip()
        if any(k in s for k in ("error(s)", "Check passed", "Runtime", "Layout", "Motion", "Contrast", "Craft", "Audio")) and (
            "◇" in s or "error(s)" in s
        ):
            print("  " + s)

    print(f"[4/5] hyperframes render → renders/{output_name}")
    r = subprocess.run(
        [tc["node"], tc["hf_cli"], "render", ".", "--output", f"renders/{output_name}"],
        cwd=str(project),
        env=tc["env"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if r.returncode != 0:
        print("\n".join((r.stdout + "\n" + r.stderr).strip().splitlines()[-40:]))
        raise SystemExit(f"hyperframes render 失败（exit {r.returncode}）")
    for line in r.stdout.splitlines():
        if any(k in line for k in ("Render complete", "renders", "video ·")):
            print("  " + line.strip())

    video = project / "renders" / output_name
    print("[5/5] 成片验收（规格 / 音轨 / 字幕 / 解码 / 逐镜抽帧）")
    rc = run_stream(
        [
            sys.executable,
            str(SCRIPTS / "verify_video.py"),
            "--video",
            str(video),
            "--timeline",
            str(project / "timeline.json"),
            "--project",
            str(project),
            "--ffmpeg",
            tc["ffmpeg"],
            "--ffprobe",
            tc["ffprobe"],
        ]
    )
    if rc != 0:
        raise SystemExit(f"成片验收未通过（exit {rc}）")
    print(f"\n完成：{video}（总时长 {timeline['total_duration']}s，{len(timeline['shots'])} 镜）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
