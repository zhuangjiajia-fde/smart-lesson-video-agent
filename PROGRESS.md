# 项目进度（PROGRESS）

> 最后更新：2026-12-25

## 已完成

### 1. Git 练习仓库
- 初始化本地仓库（`main` 分支），基础提交：项目说明 `README.md`、忽略规则 `.gitignore`、示例脚本 `hello.py`。
- 完成 `.gitignore` 规则：忽略 `.env`、`.tools/`、`.hyperframes/`、`node_modules/`、临时音频与压缩包/大视频（保留并显式放行本次交付成片）。
- 完成安全回退演示（改文件 → 撤销 → 工作区恢复干净），未改写已有提交历史。
- 本地 Git 用户配置已完成（用户名、邮箱）。

### 2. 百炼 TTS 工具
- 基于百炼 `qwen-audio-3.1-tts-plus` 写好可复用单句合成脚本 `tts.py`：
  - 支持两个官方音色：`longanlingxin_v3.1`（龙安灵心）、`xunanchuan_v3.1`（许南川）；
  - 自动修正流式 WAV 头、统计时长、失败最多重试一次；凭据仅从 `.env` 读入内存，不打印、不落盘。
- 逐句合成《TTS 和双工语音的区别》4 句旁白（统一音色 `longanlingxin_v3.1`），实测时长 3.12 / 3.12 / 5.92 / 2.64 秒，合计 14.80 秒。

### 3. 四镜微课成片
- 使用 HyperFrames 0.10.68 按实测时长定轴制作 4 镜微课，成片：
  `hyperframes-lesson/renders/tts-vs-duplex.mp4`
  - 规格：1280×720、30fps、16.0 秒（480 帧）、H.264 + AAC 48kHz 立体声；
  - 画面内嵌中文字幕，每镜时长 = 对应配音实测时长，句间 `gap=0.3s`、片尾 `tail=0.3s`；
  - 4 个镜头已拆为子合成 `compositions/shot-01~04-*.html`，`hyperframes check --no-cache` 为 0 errors / 0 warnings；
  - 抽帧验收 16/16 项通过。

### 4. micro-lesson-video 项目 skill
- 位置：`.trae/skills/micro-lesson-video/`
- 包含 `SKILL.md`（用途、输入要求、操作步骤、验收标准、已知限制）、可复用脚本（`run_pipeline.py`、`tts_batch.py`、`build_project.py`、`verify_video.py`）、模板（根壳 + 4 个镜头子合成）与提示词模板。
- 用单句短文案完成最小重跑：`hyperframes-minimal/renders/minimal.mp4`（2.8 秒、84 帧），check 0 errors / 0 warnings，验收 16/16 项通过。

## 待办

- [ ] 盘点本机已安装的代码执行 harness / 运行时（pi runtime、codex、opencode、claude code 等是否可用及版本），输出对比结果；暂不安装新东西。
- [ ] 方案一：智能体应用。
- [ ] GitHub 公开仓库（创建并推送，需先确认再执行）。

## 迁移复验

- 项目迁移到新电脑后，`.tools` 便携环境（便携 Node、便携 ffmpeg/ffprobe、chrome-headless-shell）可用，`node_modules/hyperframes` 0.10.68 就绪。
- 以 `--skip-tts` 模式完成 micro-lesson-video skill 最小重跑：`hyperframes-minimal/renders/minimal.mp4` 重建并渲染成功，check 通过，验收 16/16 项通过；未调用 TTS API。
- 用便携 ffprobe 核验 `hyperframes-lesson/renders/tts-vs-duplex.mp4`：16.000s、1280×720、30fps、480 帧、H.264 + AAC 48kHz 立体声，规格与迁移前一致。

## 2026-12-31 新机器（D盘）
- Git 2.56.1 已装，历史完整，提交 9f2f870
- DSH 重装 0.4.0-rc.2，自定义提供商 zhuangjiajia（deepseek-v4.1-flash，百炼工作空间端点）已配置
- headless 冒烟通过：exit 0，provider zhuangjiajia / model deepseek-v4.1-flash，无缺 Key
- 注意：dsh headless 需写 ~/.dsh，只读沙箱会 EPERM，需普通进程运行

## 2027-01-01 交付完成
- 三项交付全部完成：
  1. 成片 `hyperframes-lesson/renders/tts-vs-duplex.mp4`：16.17s、1280×720、30fps、H.264 + AAC，四镜 + 字幕；
  2. 智能体应用 `agent-app/make_video.py` 端到端跑通（输入 `agent-app/inputs/test-01.json`，ffprobe 校验 `passed: true`）；
  3. GitHub 公开仓库已推送成功：https://github.com/zhuangjiajia-fde/smart-lesson-video-agent （main 分支，114 个对象，3.03 MiB）。
- 账号名 `zhuangjiajia-fde` 已可交老师。
- 后续可选待办：清理 `hyperframes-demo`、`hello.py`；PAT 30 天后需重新生成。
