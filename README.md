# 智能体开发-Trae：素材自动出片

## 一句话简介

输入素材（主题 + 四句文案 + 音色）自动生成微课 MP4 的智能体应用：`agent-app/make_video.py` 读取 JSON，把任务交给 DeepSeek Harness（dsh）headless 智能体，由其按 `micro-lesson-video` skill 完成逐句 TTS 配音、按实测时长定轴、HyperFrames 渲染与抽帧验收，最后用 ffprobe 校验成片规格并输出报告。

## 交付物与验收证据

| 交付物 | 说明 | 验收证据 |
|---|---|---|
| `hyperframes-lesson/renders/tts-vs-duplex.mp4` | 仓库内四镜微课交付成片 | 16.17s、1280×720、30fps、H.264 + AAC，`hyperframes check --no-cache` 0 errors / 0 warnings，抽帧验收通过 |
| `agent-app/out/test-01/tts-vs-duplex.mp4` | 应用端到端出片（`make_video.py` + `inputs/test-01.json` 产出） | ffprobe 校验 `passed: true`（时长、分辨率、帧率、音轨全部达标） |
| `.trae/skills/micro-lesson-video/` | 可复用微课视频 skill（SKILL.md、4 个脚本、根壳 + 4 镜模板、提示词模板） | 四句成片与单句最小工程均 16/16 项验收通过 |

## 目录结构

```
智能体开发-Trae/
├─ README.md                    # 本文件
├─ PROGRESS.md                  # 项目进度与迁移复验记录
├─ tts.py                       # 百炼单句 TTS 试听脚本
├─ agent-app/
│  ├─ make_video.py             # 应用入口：输入 JSON → dsh headless → ffprobe 校验报告
│  ├─ inputs/test-01.json       # 示例输入（topic / lines 四句 / voice / out）
│  └─ out/test-01/              # 端到端出片目录（成片、dsh.log、lesson.json、timeline.json 等）
├─ .trae/skills/
│  └─ micro-lesson-video/       # 微课视频 skill
│     ├─ SKILL.md               # 流程、镜头模板与验收标准
│     ├─ scripts/               # run_pipeline.py / tts_batch.py / build_project.py / verify_video.py
│     ├─ templates/             # 根 index 模板、lesson 示例与 4 个镜头子合成模板
│     ├─ prompts/               # 素材 → 分镜、抽帧验收提示词
│     └─ vendor/gsap.min.js     # 本地 GSAP，渲染不依赖外网
├─ hyperframes-lesson/          # 四镜微课工程与交付成片 renders/tts-vs-duplex.mp4
├─ hyperframes-minimal/         # skill 单句最小重跑工程（renders/minimal.mp4）
├─ hyperframes-demo/            # 早期示例工程
├─ .tools/                      # 便携运行环境（Node、ffmpeg/ffprobe、chrome-headless-shell、dsh 覆盖层）
├─ .env                         # 百炼凭据（不入库）
├─ package.json                 # 依赖声明（hyperframes 0.10.68）
└─ hello.py                     # 早期练习脚本，可忽略
```

## 环境要求

- Windows 10/11（PowerShell 或 Git Bash）
- 便携 Node：`.tools\node`（v22.24.0，要求 ≥ 22.19）
- 便携 FFmpeg / FFprobe：`.tools\ffmpeg\bin`
- Chrome Headless Shell：`.tools\chrome-headless-shell`
- HyperFrames CLI：`0.10.68`（`node_modules/hyperframes`）
- DeepSeek Harness（dsh）：`0.4.0-rc.2`，安装在 `C:\Users\<用户>\AppData\Local\Programs\DeepSeek Harness`
- Python 3.13（脚本仅用标准库；装有 PyYAML 时优先用之解析凭据，否则自动正则兜底）

## 怎么跑

1. 配置 `.env`（仓库根目录，两行，值用真实凭据替换）：

```dotenv
DASHSCOPE_API_KEY=<你的百炼 API Key>
DASHSCOPE_WORKSPACE_ID=<你的百炼工作空间 ID>
```

2. 合成配音（可用 `tts.py` 试听单句，验证 TTS 凭据与音色可用）：

```bash
python tts.py
```

3. 输入素材自动出片（在仓库根目录执行）：

```bash
python agent-app\make_video.py agent-app\inputs\test-01.json
```

可选参数：`--permission-mode`（`read-only` / `workspace-write` / `danger-full-access`，默认 `danger-full-access`）、`--timeout`（dsh 子进程超时秒数，默认 1800）。

输入 JSON 格式：

```json
{
  "topic": "TTS 和双工语音的区别",
  "lines": ["第一句", "第二句", "第三句", "第四句"],
  "voice": "longanlingxin_v3.1",
  "out": "agent-app/out/test-01/tts-vs-duplex.mp4"
}
```

`lines` 必须恰好 4 句；`voice` 可选 `longanlingxin_v3.1`（女）或 `xunanchuan_v3.1`（男）；`out` 为成片路径（相对路径按仓库根解析）。运行后脚本输出 JSON 报告（含 `ffprobe` 规格与 `checks` 明细），dsh 的可读输出保存在成片同目录的 `dsh.log`。

## 安全说明

- `.env`、`.dsh/` 凭据与 `.tools/` 均不入库（见 `.gitignore`），不会提交任何密钥。
- 百炼凭据只从 `.env` 读入内存；dsh 的自定义提供商凭据（`ZHUANGJIAJIA_API_KEY`）只从 `C:\Users\<用户>\.dsh\.credentials.yaml` 读入并注入子进程环境变量，不进命令行、不写文件、不打印。
- `make_video.py` 的任务正文经 UTF-8 临时文件走 stdin 传给 dsh，避免中文命令行参数与代码页问题；`dsh.log`、JSON 报告及本 README 均不含密钥值。

## 已知限制

- `workspace-write` 权限预设在当前会话会触发 `windows-acl workspace grant failed (Win32 5)`，ACL 授权失败，因此默认使用 `danger-full-access`（仍保持 `--approval-policy never`）；如环境允许可显式 `--permission-mode workspace-write`。
- dsh headless 需要写 `~/.dsh`，在只读沙箱中运行会 `EPERM`，需在普通进程（或关闭沙箱）下执行。
- TTS 需要百炼可用额度并已开通 `qwen-audio-3.1-tts-plus`；每次完整重跑会重新消耗 4 句 TTS 与模型 token 额度。
- 仅在 Windows 实测；字幕单行适用 ≤27 字，超出需改短文案或拆分镜头。
