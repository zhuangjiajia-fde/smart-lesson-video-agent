#!/usr/bin/env python3
"""根据 lesson.json + tts_report.json 生成 HyperFrames 工程（镜头拆分为子合成）与时间轴。

用法：
    python build_project.py --lesson lesson.json --report <project>/assets/tts_report.json \
        --project <project> [--gap 0.3] [--tail 0.3] [--width 1280] [--height 720] [--fps 30]

产物：
    <project>/index.html                 —— 根合成：只挂载镜头宿主（data-composition-src）与逐句音频
    <project>/compositions/shot-0N-<type>.html —— 每镜一个子合成（<template> 包裹 + 本地 paused 时间轴）
    <project>/hyperframes.json、meta.json、package.json、timeline.json、assets/gsap.min.js

时间轴规则：
    第 1 镜 start=0；相邻镜头之间留 gap 秒停顿；片尾留 tail 秒；
    每镜时长 = 该句音频实测时长（镜头与字幕严格等于音频时长）。
镜头类型按顺序循环使用：wave（声波升起）→ script（稿纸朗读）→ duplex（听/回应交替）→ compare（对比卡片滑入）。
"""

import argparse
import html
import json
import shutil
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
ROOT_TEMPLATE = SKILL_DIR / "templates" / "index.template.html"
SCENE_DIR = SKILL_DIR / "templates" / "scenes"
VENDOR_GSAP = SKILL_DIR / "vendor" / "gsap.min.js"
SCENE_TYPES = ["wave", "script", "duplex", "compare"]
KICKERS = {"wave": "语音合成", "script": "照着稿子读", "duplex": "双工模型", "compare": "两种角色"}


def fmt(x):
    s = f"{float(x):.3f}".rstrip("0").rstrip(".")
    return s or "0"


def local_tweens(sid, typ, duration):
    """生成子合成内部的本地时间轴（相对镜头起点，单位秒）。"""
    sel = f"#{sid}"
    out = []
    if typ == "wave":
        out.append(
            f'    tl.fromTo("{sel} .eq span", {{ scaleY: 0.08 }}, '
            f'{{ scaleY: 1, duration: 0.55, ease: "power3.out", stagger: 0.06 }}, 0.28);'
        )
    elif typ == "script":
        out.append(
            f'    tl.fromTo("{sel} .row i", {{ scaleX: 0 }}, '
            f'{{ scaleX: 1, duration: 0.5, ease: "power1.inOut", stagger: 0.4 }}, 0.35);'
        )
    elif typ == "duplex":
        palettes = {"listen": "94,234,212,0.30", "speak": "251,191,36,0.32"}
        seen = set()
        for k, off in enumerate([0.35, 1.35, 2.35, 3.35]):
            if off + 0.7 > duration:
                break
            name = "listen" if k % 2 == 0 else "speak"
            rgb, alpha = palettes[name].rsplit(",", 1)
            ir = "" if name not in seen else ", immediateRender: false"
            seen.add(name)
            out.append(
                f'    tl.fromTo("{sel} .{name}", {{ boxShadow: "0 0 0 0 rgba({rgb},0)" }}, '
                f'{{ boxShadow: "0 0 0 12px rgba({rgb},{alpha})", duration: 0.32, yoyo: true, repeat: 1, '
                f'ease: "sine.inOut"{ir} }}, {fmt(off)});'
            )
    else:  # compare
        t = 0.18
        out.append(
            f'    tl.fromTo("{sel} .card-a", {{ x: -70, opacity: 0 }}, '
            f'{{ x: 0, opacity: 1, duration: 0.5, ease: "power2.out" }}, {fmt(t)});'
        )
        out.append(
            f'    tl.fromTo("{sel} .card-b", {{ x: 70, opacity: 0 }}, '
            f'{{ x: 0, opacity: 1, duration: 0.5, ease: "power2.out" }}, {fmt(t)});'
        )
        out.append(
            f'    tl.fromTo("{sel} .vs", {{ opacity: 0 }}, '
            f'{{ opacity: 1, duration: 0.35, ease: "power1.out" }}, {fmt(t)});'
        )
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description="生成 HyperFrames 微课工程（子合成结构）与时间轴")
    parser.add_argument("--lesson", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--gap", type=float, default=0.3)
    parser.add_argument("--tail", type=float, default=0.3)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--fps", type=int, default=30)
    args = parser.parse_args()

    with open(args.lesson, "r", encoding="utf-8") as f:
        lesson = json.load(f)
    with open(args.report, "r", encoding="utf-8") as f:
        report = json.load(f)
    items = report.get("items", [])
    lines = [s.strip() for s in lesson.get("lines", []) if s.strip()]
    if len(items) != len(lines) or not items:
        raise SystemExit(f"tts_report.json 的句数（{len(items)}）与 lesson.json 的 lines（{len(lines)}）不一致")

    project = Path(args.project)
    assets = project / "assets"
    comp_dir = project / "compositions"
    assets.mkdir(parents=True, exist_ok=True)
    comp_dir.mkdir(parents=True, exist_ok=True)
    for stale in comp_dir.glob("shot-*.html"):
        stale.unlink()

    # 按实测时长定轴
    shots = []
    cur = 0.0
    for i, it in enumerate(items):
        dur = round(float(it["duration"]), 3)
        shots.append(
            {
                "index": i + 1,
                "text": it["text"],
                "audio": it["file"],
                "duration": dur,
                "start": round(cur, 3),
                "type": SCENE_TYPES[i % len(SCENE_TYPES)],
            }
        )
        cur += dur + args.gap
    total = round(shots[-1]["start"] + shots[-1]["duration"] + args.tail, 3)

    hosts = []
    for s in shots:
        sid = f"shot-{s['index']:02d}"
        comp_name = f"{sid}-{s['type']}.html"
        s["composition"] = f"compositions/{comp_name}"

        # 子合成文件（<template> 包裹，内部 id / data-composition-id / timeline key 三者一致）
        tpl = (SCENE_DIR / f"{s['type']}.html").read_text(encoding="utf-8")
        scene = (
            tpl.replace("{{ID}}", sid)
            .replace("{{KICKER}}", f"{s['index']:02d} · {KICKERS[s['type']]}")
            .replace("{{TEXT}}", html.escape(s["text"], quote=False))
            .replace("{{WIDTH}}", str(args.width))
            .replace("{{HEIGHT}}", str(args.height))
            .replace("{{TIMELINE}}", local_tweens(sid, s["type"], s["duration"]))
        )
        (comp_dir / comp_name).write_text(scene, encoding="utf-8")

        hosts.append(
            f'      <div id="{sid}" data-composition-id="{sid}" '
            f'data-composition-src="compositions/{comp_name}" '
            f'data-start="{fmt(s["start"])}" data-duration="{fmt(s["duration"])}" '
            f'data-track-index="0" data-width="{args.width}" data-height="{args.height}"></div>'
        )

    audios = "\n".join(
        f'    <audio id="vo-{s["index"]}" class="clip" src="assets/{s["audio"]}" '
        f'data-start="{fmt(s["start"])}" data-duration="{fmt(s["duration"])}" '
        f'data-track-index="1" data-volume="1"></audio>'
        for s in shots
    )

    root_tpl = ROOT_TEMPLATE.read_text(encoding="utf-8")
    index_html = (
        root_tpl.replace("{{WIDTH}}", str(args.width))
        .replace("{{HEIGHT}}", str(args.height))
        .replace("{{DURATION}}", fmt(total))
        .replace("{{HOSTS}}", "\n".join(hosts))
        .replace("{{AUDIOS}}", audios)
    )
    (project / "index.html").write_text(index_html, encoding="utf-8")

    if VENDOR_GSAP.exists() and not (assets / "gsap.min.js").exists():
        shutil.copy2(VENDOR_GSAP, assets / "gsap.min.js")

    if not (project / "hyperframes.json").exists():
        (project / "hyperframes.json").write_text(
            json.dumps(
                {
                    "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
                    "registry": "https://raw.githubusercontent.com/heygen-com/hyperframes/main/registry",
                    "paths": {
                        "blocks": "compositions",
                        "components": "compositions/components",
                        "assets": "assets",
                    },
                    "media": {"autoProxy": True},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    name = project.name
    (project / "meta.json").write_text(
        json.dumps({"id": name, "name": name}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (project / "package.json").write_text(
        json.dumps(
            {
                "name": name,
                "private": True,
                "type": "module",
                "scripts": {
                    "dev": "npx --yes hyperframes@0.10.68 preview",
                    "check": "npx --yes hyperframes@0.10.68 check",
                    "render": "npx --yes hyperframes@0.10.68 render",
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    output = lesson.get("output") or "lesson.mp4"
    timeline = {
        "title": lesson.get("title", ""),
        "voice": report.get("voice"),
        "output": output,
        "width": args.width,
        "height": args.height,
        "fps": args.fps,
        "gap": args.gap,
        "tail": args.tail,
        "total_duration": total,
        "shots": shots,
    }
    (project / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"工程：{project / 'index.html'}（{len(shots)} 个子合成，{args.width}x{args.height} @ {args.fps}fps）")
    for s in shots:
        print(
            f"  镜头 {s['index']} [{s['type']}] start={fmt(s['start'])}s dur={fmt(s['duration'])}s "
            f"-> {s['composition']}  {s['text']}"
        )
    print(f"总时长：{fmt(total)}s（含句间 gap={args.gap}s、片尾 tail={args.tail}s）；成片文件名：{output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
