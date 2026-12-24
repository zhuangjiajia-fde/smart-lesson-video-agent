#!/usr/bin/env python3
"""成片验收：规格 / 音轨 / 逐镜对齐 / 字幕 / 解码 / 抽帧。

用法：
    python verify_video.py --video <project>/renders/out.mp4 --timeline <project>/timeline.json \
        --project <project> --ffmpeg <ffmpeg.exe> --ffprobe <ffprobe.exe>

输出逐项 ✓/✗ 清单；任一项失败则退出码 1。
"""

import argparse
import html
import json
import re
import subprocess
from pathlib import Path


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def parse_fps(rate):
    if not rate or rate == "0/0":
        return 0.0
    a, _, b = rate.partition("/")
    try:
        return float(a) / float(b or "1")
    except ValueError:
        return 0.0


def main():
    parser = argparse.ArgumentParser(description="HyperFrames 成片自动验收")
    parser.add_argument("--video", required=True)
    parser.add_argument("--timeline", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--ffmpeg", required=True)
    parser.add_argument("--ffprobe", required=True)
    args = parser.parse_args()

    video = Path(args.video)
    project = Path(args.project)
    timeline = json.loads(Path(args.timeline).read_text(encoding="utf-8"))
    shots = timeline["shots"]
    total = float(timeline["total_duration"])
    width, height = int(timeline["width"]), int(timeline["height"])
    fps = int(timeline["fps"])
    checks = []

    def add(name, ok, detail=""):
        checks.append((name, bool(ok), detail))
        print(f"{'✓' if ok else '✗'} {name}{('：' + detail) if detail else ''}")

    if not video.exists():
        add("成片存在", False, str(video))
        return 1
    add("成片存在", True, f"{video}（{video.stat().st_size} 字节）")

    probe = run(
        [args.ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video)]
    )
    if probe.returncode != 0:
        add("ffprobe 解析", False, probe.stderr.strip()[:200])
        return 1
    data = json.loads(probe.stdout)
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})
    dur = float(fmt.get("duration", 0))

    add("视频流存在", v is not None, (v or {}).get("codec_name", ""))
    if v:
        add("编码 H.264", v.get("codec_name") == "h264", str(v.get("codec_name")))
        add(
            f"分辨率 {width}x{height}",
            int(v.get("width", 0)) == width and int(v.get("height", 0)) == height,
            f"{v.get('width')}x{v.get('height')}",
        )
        vfps = parse_fps(v.get("r_frame_rate"))
        add(f"帧率 {fps}fps", abs(vfps - fps) < 0.01, f"{vfps:.2f}")
        expect_frames = round(total * fps)
        got_frames = int(v.get("nb_frames", 0) or 0)
        add("总帧数", abs(got_frames - expect_frames) <= 1, f"{got_frames}（期望 {expect_frames}）")
    add("总时长", abs(dur - total) <= 0.08, f"{dur:.3f}s（时间轴 {total:.3f}s）")

    add("音轨存在", a is not None, (a or {}).get("codec_name", ""))
    if a:
        adur = float(a.get("duration", 0) or 0)
        add("音轨与画面等长", abs(adur - total) <= 0.08, f"{adur:.3f}s")
        add("音轨采样率/声道", int(a.get("sample_rate", 0)) >= 44100 and int(a.get("channels", 0)) >= 1,
            f"{a.get('sample_rate')}Hz / {a.get('channels')}ch / {a.get('codec_name')}")

    vol = run([args.ffmpeg, "-hide_banner", "-i", str(video), "-af", "volumedetect", "-vn", "-f", "null", "-"])
    text = vol.stderr
    m_mean = re.search(r"mean_volume:\s*(-?[\d.]+) dB", text)
    m_max = re.search(r"max_volume:\s*(-?[\d.]+) dB", text)
    mean_db = float(m_mean.group(1)) if m_mean else None
    max_db = float(m_max.group(1)) if m_max else None
    add("音轨非静音", max_db is not None and max_db > -40.0, f"mean={mean_db} dB, max={max_db} dB")

    dec = run([args.ffmpeg, "-v", "error", "-i", str(video), "-f", "null", "-"])
    add("全片解码无错误", dec.returncode == 0 and not dec.stderr.strip(), (dec.stderr.strip()[:120] or "exit 0"))

    index_html = project / "index.html"
    page = index_html.read_text(encoding="utf-8") if index_html.exists() else ""
    comp_dir = project / "compositions"
    scene_pages = (
        "\n".join(p.read_text(encoding="utf-8") for p in sorted(comp_dir.glob("shot-*.html")))
        if comp_dir.exists()
        else ""
    )
    haystack = page + "\n" + scene_pages
    missing = [s["text"] for s in shots if html.escape(s["text"], quote=False) not in haystack]
    add("字幕文案已内嵌画面 HTML", len(missing) == 0, f"{len(shots) - len(missing)}/{len(shots)} 句命中")
    audio_tags = page.count("<audio")
    add("逐句音频挂载", audio_tags == len(shots), f"{audio_tags}/{len(shots)} 个 <audio>")
    srcs = re.findall(r'data-composition-src="([^"]+)"', page)
    comps_ok = len(srcs) == len(shots) and all((project / rel).exists() for rel in srcs)
    add("镜头子合成挂载", comps_ok, f"{len(srcs)}/{len(shots)} 个 data-composition-src，文件齐全={comps_ok}")

    qa_dir = project / "renders" / "qa"
    qa_dir.mkdir(parents=True, exist_ok=True)
    frames_ok = 0
    frame_paths = []
    for s in shots:
        mid = float(s["start"]) + float(s["duration"]) / 2
        out_png = qa_dir / f"frame-{s['index']:02d}.png"
        r = run([args.ffmpeg, "-y", "-v", "error", "-ss", f"{mid:.3f}", "-i", str(video), "-frames:v", "1", str(out_png)])
        if r.returncode == 0 and out_png.exists() and out_png.stat().st_size > 1000:
            frames_ok += 1
            frame_paths.append(str(out_png))
    add("逐镜抽帧（镜头中点）", frames_ok == len(shots), f"{frames_ok}/{len(shots)} 张 → {qa_dir}")
    for p in frame_paths:
        print(f"    - {p}")

    failed = [c for c in checks if not c[1]]
    print(f"\n验收结果：{len(checks) - len(failed)}/{len(checks)} 项通过" + ("" if not failed else "；未通过：" + ", ".join(c[0] for c in failed)))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
