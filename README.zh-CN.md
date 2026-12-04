# CS2 POV Studio

[English](README.md) | [简体中文](README.zh-CN.md)

**先站在选手的位置看完这一波，再到全图上听懂刚才那句话。** CS2 POV Studio 把授权 POV 视频和同场带语音 Demo 做成双语字幕片。ZywOo 在 Nuke 说的 “I molly Heaven”，定稿只有四个字「我烧三楼」。复盘里能看到他从烟雾弹切到燃烧弹，随后燃烧弹起火。

![ZywOo 的 Nuke 实拍双格，左边是带双语字幕的第一视角实战，右边是随后出现的战术复盘](docs/assets/hero_3d_to_2d.jpg)

## 看完交火，再看双方站位

![ZywOo 真实片段的静音循环预览，从第一视角实战进入全图复盘](docs/assets/preview_hook.webp)

动图是静音预览。成片开篇保留完整 3D 第一视角和现场混音，让观众跟着主角判断。打完后紧接 **1.5× 俯视雷达复盘**，双语气泡随站位展开，队内原声仍按正常语速播放。

完整成片演示（B 站）：[ZywOo (21-12) · Nuke 核子危机（19:58）](https://www.bilibili.com/video/BV1b5kWzuEE5/) · [w0nderful (26-14) × jL · Mirage 荒漠迷城（21:18）](https://www.bilibili.com/video/BV1mekpziEC5/)

## 从队内麦克风到成片

- **先挑一场值得听的比赛。** 免费的本地命令 `core score` 核算选手存活时的沟通频率、队友回应、叠麦和录音清晰度。五排可能走外部语音，如果局内只剩几声死后报点，送翻译前就能发现。
- **一次听一个选手。** Demo 能按 SteamID 拆出没有枪声的单人干声。旗舰原生音频模型结合刚说完的同队前文、带 Tick 的战局事件和 4 Hz 位置采样，分辨发音相近的报点。换层或起火能帮助听清模糊音节，听不清的字留给真人。整套流程使用轻量本地命令，取代旧方案中的本地 Whisper 和重型任务后台。
- **直接在片里校词。** 看见琥珀色编号就能定位疑句。用 `pov patch` 改唯一真源 `script.json`，重出终版时复用听译与对齐；全场拼装脚本还会复用字幕未变的 30 秒画面段。 [Agent 创作工作流](cs2studio/skill/SKILL.md)

## ZywOo · Nuke 实测

全场 20 回合，**318 条同队语音全部听完**。完整审校片长 19:58，正片实际入画 269 句。跳剪 POV 共对齐 36 段，在未参与拟合的 25 个干声点上，最大偏差 **0.0557 秒**（小于 0.056 秒）。开篇 2D 复盘的 8 句原声，有效发声起点与气泡首帧的最大差为 **14.58 毫秒**（保留两位小数）。

| 同一场 318 条原声的离线复算 | 请求数 | 输入文本字符数 |
|---|---:|---:|
| 原提示词，每次一句 | 318 | 4,532,143 |
| 精简战局摘要，每次一句 | 318 | 550,031 |
| 精简摘要，同回合每批最多四句 | **86** | **328,794** |

按空缓存、首次回复均有效计算，文本输入减少 **92.75%**，请求数减少 **72.96%**。统计对象是字符与请求次数，实际账单还取决于音频用量、服务定价和缓存折扣。默认同时处理三个回合，每回合保留同队对话的先后顺序。

## 快速上手

**Track A · 本机做出第一条看片版。** 在新克隆的项目根目录打开 Windows PowerShell。需要 Python 3.12 和完整版 FFmpeg，确保命令行可用 `ffmpeg`、`ffprobe`，并带 libass 和 flite。首次安装依赖后，下面的 Mirage 演练可离线跑完，采用合成配音和预写译文，免填 API 凭据。输出请选新的空目录。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
$studio = '.\.venv\Scripts\cs2studio.exe'
$b = 'workspace_data/quickstart'
& $studio core make-sample --out $b --video
& $studio core score $b --player donk
& $studio prep align --bundle $b --video "$b/sample_pov.mp4" --anchors "$b/sample_anchors.json" --out "$b/alignment.json"
& $studio pov translate --bundle $b --mock
& $studio pov render --bundle $b --video "$b/sample_pov.mp4" --mode review
```

打开 `workspace_data/quickstart/review_preview.mp4` 即可看片。做真实比赛时用 `core extract` 提取到独立目录，对齐授权 POV，再用 `pov translate` 指定回合与主角。在线 API 听译请将 [.env.example](.env.example) 复制为 `.env`（用 `CS2STUDIO_PROVIDER` 选择百炼、Gemini 或 OpenAI；百炼/OpenAI 填 `CS2STUDIO_AUDIO_MODEL`，Gemini 填 `GEMINI_MODEL`）。若使用支持原生音频的 AI Agent，也可用 `pov pack-audio` 按回合打包走**两级零 API 费精听**（先由高速原生音频子代理并发扫场，仅把约 10% 低置信或疑难短句交旗舰模型复听救回，再用 `pov import-transcripts` 回填）。[从真局提取到看片返工的完整命令](cs2studio/skill/SKILL.md)

**Track B · 打开本地战术影院。** 安装 Node.js 22.12+ 后，Windows 双击 [Start_Theater.bat](theater/Start_Theater.bat)。也可在 `theater/` 下依次执行 `npm ci`、`npm run dev`，打开终端显示的本机地址。新克隆首次打开时，点右上角「导入比赛」，选择上面生成的整个 `workspace_data/quickstart` 文件夹。内置 Mirage、Anubis 编排场景的合成语音需在本机重建；Piper 与语音模型要求见[示例生成器](theater/tools/make_samples.py)。[比赛包格式](docs/MATCH_BUNDLE_SPEC.md)

## 协议与素材

项目代码使用 [Apache-2.0](LICENSE)；雷达底图取自 CS2 游戏资产，随附 Barlow Condensed 字体使用 SIL OFL 1.1。这场 Nuke 比赛只随仓提供上方轻量展示图，完整选手视频、干声和 Demo 由使用者自行准备。请使用已获授权的 POV 及官方或平台允许获取的 Demo，遵守 FACEIT 与 B 站的访问控制、登录和验证码要求。[第三方归属](NOTICE) · [地图来源](theater/public/radars/SOURCES.md)
