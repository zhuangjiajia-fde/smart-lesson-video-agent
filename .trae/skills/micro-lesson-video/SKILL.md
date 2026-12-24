---
name: "micro-lesson-video"
description: "Build captioned Chinese micro-lesson MP4 from a script: Bailian per-line TTS, duration-locked HyperFrames shots, QA. Invoke for TTS+HyperFrames micro-lesson video requests."
---

# 微课视频流水线（素材 → 分镜 → 逐句 TTS → 按实测时长定轴 → HyperFrames 渲染 → 字幕合成 → 抽帧验收）

## 用途

把一段教学素材变成一条**带配音、带画面内中文字幕、镜头与音频严格对齐**的 16:9 微课视频。流程完全脚本化、可重复：

1. 素材 → `lesson.json`（4 句旁白 + 标题 + 音色，提示词见 `prompts/lesson-script.md`）
2. 逐句调用百炼 `qwen-audio-3.1-tts-plus` 合成 WAV（同一音色、无示例音频）
3. 用 WAV 实测时长定轴：每镜时长 = 对应音频时长，句间统一 `gap=0.3s`、片尾 `tail=0.3s`
4. 生成 HyperFrames 工程：根 `index.html` 只挂载宿主 div 与逐句音频，**每镜拆为一个子合成** `compositions/shot-0N-<type>.html`（4 种固定镜头模板、每镜 1 个主动作、各自 paused GSAP 本地时间轴）
5. `hyperframes check` → `render` 输出 MP4（默认 1280×720 / 30fps / H.264 + AAC）
6. 自动验收 + 逐镜中点抽帧，人工/视觉模型复核

## 何时使用

- 用户给出文案/知识点，要求做“TTS 配音 + HyperFrames 微课/讲解短视频/带字幕成片”；
- 需要把已有的 `audio/line-*.wav` 或旁白脚本批量变成视频；
- 需要重跑/改稿/换音色后快速重渲染。

## 输入要求

一个 `lesson.json`（UTF-8）：

```json
{
  "title": "TTS 和双工语音的区别",
  "voice": "longanlingxin_v3.1",
  "output": "tts-vs-duplex.mp4",
  "lines": [
    "一句话要念出来，交给语音合成。",
    "它照着稿子读，不会接着你的话往下聊。",
    "另一种叫双工模型：它会边听边回应，你插话时还会停下来。",
    "一个像播音员，一个像面试官。"
  ]
}
```

| 字段 | 要求 |
|------|------|
| `title` | 微课标题，≤16 字（只用于记录，不上屏） |
| `voice` | `longanlingxin_v3.1`（龙安灵心，女）或 `xunanchuan_v3.1`（许南川，男），全片统一 |
| `output` | 成片文件名（`.mp4`），写到 `<project>/renders/` |
| `lines` | **1–4 句**，每句一句完整中文口语、≤27 字（含标点）、无换行；第 i 句 → 第 i 镜 |

- 4 句时镜头类型按序自动分配：`wave` → `script` → `duplex` → `compare`；少于 4 句则从 `wave` 起顺次取用。
- 目标成片 15–25 秒：4 句 × 12–27 字通常落在 14–18 秒（含句间 0.3s 停顿），偏短可加大 `--gap`/`--tail`，偏长可删字或减 `--gap`。

## 前置环境

在本仓库已就绪（版本为实测通过值）：

| 组件 | 版本 | 位置 |
|------|------|------|
| HyperFrames CLI | 0.10.68 | `node_modules/hyperframes`（`bin/hyperframes.mjs`） |
| Node（便携） | v22.24.0（需 ≥22.19） | `.tools/node` |
| FFmpeg / FFprobe | 6.1.1-essentials | `.tools/ffmpeg/bin` |
| Chrome Headless Shell | 158.0.8127.107 | `.tools/chrome-headless-shell/chrome-headless-shell-win64` |
| GSAP | 3.15.0 | `vendor/gsap.min.js`（构建时复制到工程 `assets/`） |
| 百炼凭据 | — | 仓库根 `.env` 的 `DASHSCOPE_API_KEY`、`DASHSCOPE_WORKSPACE_ID`（**只读入内存，绝不打印/落盘/提交**） |

`run_pipeline.py` 会自动设置这些环境变量，无需手动 export：
`HYPERFRAMES_FFMPEG_PATH`、`HYPERFRAMES_FFPROBE_PATH`、`HYPERFRAMES_BROWSER_PATH`、`HYPERFRAMES_CHROME_SANDBOX=0`（Windows 下 Chrome 沙箱会自崩）、`TEMP/TMP` 与 `USERPROFILE/HOME` 指向 `.tools/tmp`、`.tools/home`（当前账户对 `C:\Users\Administrator\AppData` 无写权限）。

## 目录结构

```
.trae/skills/micro-lesson-video/
├── SKILL.md                       # 本文件：用途/输入/步骤/验收标准
├── scripts/
│   ├── run_pipeline.py            # 一键流程：TTS → 定轴构建 → check → render → 验收
│   ├── tts_batch.py               # 逐句 TTS（重试一次、WAV 头修正、电平校验、tts_report.json）
│   ├── build_project.py           # 计算时间轴 + 生成根 index.html、compositions/shot-0N-*.html 子合成、工程元数据、timeline.json
│   └── verify_video.py            # 成片规格/音轨/字幕/子合成挂载/解码校验 + 逐镜抽帧
├── templates/
│   ├── index.template.html        # 根合成模板（仅宿主挂载位 + 音频位，空 paused 根时间轴）
│   ├── scenes/
│   │   ├── wave.html              # 子合成模板：声波条升起
│   │   ├── script.html            # 子合成模板：稿纸逐行高亮
│   │   ├── duplex.html            # 子合成模板：听/回应交替脉冲
│   │   └── compare.html           # 子合成模板：左右卡片滑入
│   └── lesson.example.json        # 最小单句示例（可直接用于最小重跑）
├── prompts/
│   ├── lesson-script.md           # 提示词：素材 → 分镜脚本 lesson.json
│   └── qa-review.md               # 提示词：抽帧视觉验收
└── vendor/
    └── gsap.min.js                # 本地 GSAP，渲染不依赖外网
```

## 操作步骤

在仓库根目录（含 `.env`、`.tools`、`node_modules`）执行：

```powershell
# 1) 写 lesson.json（可用 prompts/lesson-script.md 生成，或用 templates/lesson.example.json 起步）

# 2) 一键跑完全流程（推荐）
python .trae\skills\micro-lesson-video\scripts\run_pipeline.py `
  --lesson path\to\lesson.json `
  --project hyperframes-lesson

# 最小重跑示例（单句，验证 skill 可独立走通）
python .trae\skills\micro-lesson-video\scripts\run_pipeline.py `
  --lesson .trae\skills\micro-lesson-video\templates\lesson.example.json `
  --project hyperframes-minimal
```

可选参数：`--gap 0.3`、`--tail 0.3`、`--skip-tts`（复用已有 `assets/tts_report.json`，不重复花额度）、`--tools-root <dir>`、`--hf-cli <mjs>`、`--env-file <.env>`。

分步执行（排查问题时用）：

```powershell
python .trae\skills\micro-lesson-video\scripts\tts_batch.py    --lesson lesson.json --assets-dir out\assets
python .trae\skills\micro-lesson-video\scripts\build_project.py --lesson lesson.json --report out\assets\tts_report.json --project out
# 之后在生成的工程目录里运行 hyperframes check . --no-cache → hyperframes render . --output renders\xxx.mp4
python .trae\skills\micro-lesson-video\scripts\verify_video.py --video out\renders\xxx.mp4 --timeline out\timeline.json --project out --ffmpeg <ffmpeg> --ffprobe <ffprobe>
```

## 时间轴规则（按实测时长定轴）

- `durations[i]` = `tts_report.json` 里每句 WAV 的实测时长（秒，三位小数）；
- 第 1 镜 `start=0`；第 i+1 镜 `start = start_i + duration_i + gap`；
- 总时长 `total = start_last + duration_last + tail`；
- 根 `index.html`：每镜一个空宿主 div（`id`、`data-composition-id`、`data-composition-src="compositions/shot-0N-<type>.html"`、`data-start`、`data-duration`、`data-track-index="0"`、`data-width`、`data-height`），对应 `<audio>` 使用相同的 `data-start` / `data-duration`；
- 子合成 `compositions/shot-0N-<type>.html`：全部内容包在 `<template>` 内；场景根 div 的 `id` = 宿主 `id` = `data-composition-id` = `window.__timelines[...]` 的 key（三者必须一致，否则每个场景会空等 45s 变静态）；场景根 `position:absolute; inset:0`；样式以 `#shot-0N` 作用域，元素 id 全页唯一；
- 每个子合成内部用自己的 `paused` GSAP 时间轴，**本地时间**（相对镜头起点，秒），只用 `fromTo`，同一目标第二个及以后的 tween 加 `immediateRender: false`；**不要把子场景 timeline `add` 到根 timeline**，根 `window.__timelines["main"]` 保持空的 paused timeline；
- 字幕整句在镜头内常驻 → 镜头、字幕严格跟随每句音频；禁止对 `.clip` 本体做 tween。

## 镜头模板（每镜只做一个主动作）

| 类型 | 画面元素 | 唯一主动作 | 配色 |
|------|----------|-----------|------|
| `wave` | 「一句话 → 语音合成」胶囊 + 8 根声波条 | 声波条依次升起（scaleY + stagger） | 青 `#5EEAD4` |
| `script` | 「稿子」卡片 + 3 行文字条 | 高亮逐行扫满稿件（scaleX + stagger） | 青 |
| `duplex` | 「听 / 回应」双圆环 + ⇄ + 「插话时立即停下来」徽标 | 两圆环交替点亮（boxShadow 脉冲，按镜头时长自动裁剪次数） | 青 + 琥珀 `#FBBF24` |
| `compare` | 左「TTS 播音员」右「双工面试官」卡片 + VS | 两卡从左右滑入 + VS 淡入 | 青 + 琥珀 |

公共元素：左上 `01 · 语音合成` 风格 kicker；底部字幕条（34px 白字 + 深色半透明底，单行常驻）；背景 `#10233F`。

## 验收标准（全部满足才算通过）

1. **check 通过**：`hyperframes check --no-cache` 0 errors、0 warnings；Lint / Runtime / Layout / Motion / Contrast / Craft / Audio 全部 0 warning（子合成结构下不再出现 `timeline_track_too_dense`、`nested_structure_needs_subcomposition`）。
2. **规格正确**：MP4 为 H.264 + AAC，分辨率 1280×720（或 `timeline.json` 中声明值），30fps，总帧数 = `total × fps`（±1），时长误差 ≤0.08s。
3. **音轨合格**：AAC 与画面等长；`volumedetect` 的 `max_volume > -40 dB`（非静音）；`ffmpeg -f null -` 全片解码无错误。
4. **逐镜对齐**：每镜 `data-start/data-duration` 严格等于该句实测时长；`timeline.json` 中 `start` 与 `duration` 可逐项核对。
5. **字幕与挂载**：每句文案均内嵌在 `compositions/shot-0N-*.html` 字幕层（非外挂字幕）；`<audio>` 数量 = 句数；`index.html` 中 `data-composition-src` 数量 = 句数且对应子合成文件齐全；抽帧确认中文正常、无缺字溢出。
6. **抽帧抽检**：`renders/qa/frame-0N.png`（每镜中点）齐全，按 `prompts/qa-review.md` 检查：字幕逐字一致、版面安全、对比度 OK、单主动作、图文一致、四镜风格统一。
7. **安全合规**：全过程不输出 `.env` 密钥；不修改 `.env`；不提交任何密钥/大文件；TTS 失败最多重试一次并明确报错。

`verify_video.py` 自动覆盖第 2–5 项及第 6 项的抽帧动作（共 16 项校验：4 句工程 16/16、单句最小工程 16/16），并输出 `✓/✗` 清单与通过计数；第 1 项在 `run_pipeline.py` 的 check 步骤判定；第 6 项视觉复核与第 7 项需人工/读图确认。

## 提示词模板

- `prompts/lesson-script.md`：素材 → 4 句分镜旁白 + `lesson.json`（含字数、结构、自检要求与镜头类型对照）。
- `prompts/qa-review.md`：对 `renders/qa/*.png` 的关键帧做 6 维度 PASS/FAIL 表格审查。

## 已知限制

- 仅在 Windows（PowerShell）实测；Linux/macOS 需自备 Node ≥22.19、FFmpeg/FFprobe、chrome-headless-shell 并去掉 `HYPERFRAMES_CHROME_SANDBOX=0` / `TEMP` 覆盖逻辑。
- 画面为代码生成的纯 CSS 模板，不含图片/视频素材与背景音乐；如需旁白+配乐混音，可在 `build_project.py` 追加音乐 `<audio>` 轨道。
- 字幕单行居中，适用 ≤27 字；超过会顶到安全区边缘（check 的 Layout 会报问题），需改短文案或拆分镜头。
- TTS 需要可用额度与已开通的 `qwen-audio-3.1-tts-plus`；403/401 时脚本会直接报错退出，不重试循环。
