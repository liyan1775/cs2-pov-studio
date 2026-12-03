---
name: cs2-pov-studio
description: 用带队内语音的 CS2 Demo 和授权 POV 素材制作双语视频，按镜头对齐、挑开篇、出看片版，按用户指出的台词或时间返工并发布。
---
在项目根目录执行以下 PowerShell 命令。先用已有的项目 Python。首次安装用 Python 3.12 创建 .venv，执行 `python -m pip install -e ".[test]"`。FFmpeg 需要 ffprobe、libass；生成演练配音还需要 flite。
```powershell
$studio = '.\.venv\Scripts\cs2studio.exe'
$bundle = 'workspace_data/match'
$video = 'workspace_data/pov.mp4'
```
### 找到同一场比赛
用 `& $studio prep inspect-video $video` 抽片头。配置 GEMINI_API_KEY 可识图；离线时打开 inspection.json 中的帧，核对地图、两队共十个原始昵称、K-D 和比分，无法辨认的字段保留空值。结合发布时间与候选比赛的 UTC 日期，不以单个重名选手定案。
```powershell
& $studio prep find-faceit --nickname Ebule --map de_mirage --from 2025-01-01 --to 2025-01-31
& $studio core extract workspace_data/match.dem.zst --out $bundle
```
日期只是示例。昵称搜索使用 FACEIT_API_KEY；已有公开房间可改用 `--match-id <房间链接或比赛ID>`。核对返回的 API 验证状态，沿官方链接领取有权使用的 Demo。提取到新目录，查看 match.json 的玩家、地图与 voice_manifest.json 的发言区间。空轨比赛可用于战局回放，制作语音字幕需换用确实录有队内交流的素材。

### 对齐、听译、挑开篇

解析后先跑 `& $studio core score $bundle --player <选手昵称或SteamID>`。传比赛父目录可批量排名，默认报告在输入目录的 `comms_score.json`，用 `--out` 指定其他位置。按全场比较主角存活发言率、队友在六秒内回应或行动的回合数、死后占比，再看干声估计信噪比、削波和叠话。红牌表示队内录音过少；五排是否使用外部语音需要其他来源确认。主角身份未知时，指定要做的 POV 再决定是否送听。
```powershell
& $studio prep align --bundle $bundle --video $video --out "$bundle/alignment.json"
& $studio pov translate --bundle $bundle
& $studio pov hooks --bundle $bundle
```
核对 alignment.json 的 low_confidence_cuts、replay_cuts。未知段自动留白；在待核处比较视频与比赛的比分、开火、拆包或报点。可传 `--anchors anchors.json`，例如 `[{"video_sec":18.5,"match_sec":91.25,"cut":true}]` 表示视频 18.5 秒开始新镜头，对应比赛 91.25 秒。也可给 round_num、phase、elapsed_sec，或用 `--cuts cuts.json` 补切点。更换视频须重新对齐。

正式听译选有额度的旗舰。项目根 .env 中用 CS2STUDIO_PROVIDER 选 gemini、openai、bailian，各读对应服务凭据。Gemini 用 GEMINI_MODEL；OpenAI / 百炼用 CS2STUDIO_AUDIO_MODEL。可选原生音频聊天模型（如 gpt-audio、qwen3.5-omni-plus）或专用 ASR（gpt-4o-transcribe、qwen3-asr-flash）。专用 ASR 每句先转录，再通过同服务的 CS2STUDIO_TEXT_MODEL 译注，会多一次文本请求。
指定 `--rounds 1-2 --team-of <选手> --region-hint eu`，先试听少量同队原声。地区可选 auto、cis、eu、sa、sea、mn。高阶模型持续返回 429/503 时 CLI 保存已完成的发言、自动打包剩余干声并打印 listening_brief.json 路径；正式制作禁止自动降到 Lite。合成演练使用独立 bundle 和 --mock。
手工打包用 `pov pack-audio --bundle <目录> --rounds 1-2 --team-of <选手> --out <空目录>`。推荐「两级零 API 费原生精听」：第一级按回合派快速高能原生音频子代理（如 Flash / Hydrogen-high 档）并发扫场，先听真实音节再用同队前文、敌人换层与道具动作消歧；第二级仅抽取第一级标 `low` 或干声仍有有效声窗却判 `keep=false` 的约 10% 疑难句，交旗舰档（如 Pro / Neon-high）复听救回。严禁派发不会读取 WAV 音频或凭战局臆造台词的 Lite 子代理；会话无音频输入时保留包转交具备该能力的会话。
按 brief 的 answer_format 填实际模型；cues 中每项复制对应 cue_id、utt_id，再填写 answer_fields 列出的全部字段。听不清保留缺口，纯杂音留空并标 low。保存 UTF-8 answers.json，执行 `pov import-transcripts --bundle <目录> --in <answers.json>`。导入可分批续做，已定稿发言及手改优先。导包和回填都在本地运行，订阅模型的可用性与额度取决于当前会话。

阅读 script.json 的 hooks.reason 和 evidence，核实一句判断、队友动作、可听见的回应或可见结果。用 alignment.json 确认所选 15～30 秒都出现在原视频里。有合适候选时用 `& $studio pov patch --script "$bundle/script.json" --hook h01` 把片段移到开头；`--hook none` 恢复原顺序。

### 看片、改稿、发布

```powershell
& $studio pov render --bundle $bundle --video $video --mode review
& $studio pov patch --script "$bundle/script.json" --cue '#c003' --zh '货车有一个，先架住。'
& $studio pov render --bundle $bundle --video $video --mode final
```

先把 review_preview.mp4 交给用户，指出琥珀色编号与“切口待核”。用户说“把那句再晚半秒”，从台词、说话人或预览时码在导出的 ASS 与 script.json 对上编号；命令 `--offset 0.5` 表示相对原始比赛时刻的总偏移，重复执行相同数值可安全重试。用 `--keep off|on` 关闭或恢复整句。相同台词有多个可能编号时，给用户两段可辨认的上下文。patch 只改 script.json；共享 comms_enriched.json 可在需要时从已有定稿运行 translate 刷新。

已有队内交流的 POV 保留原声。只有游戏音效时，两次 render 都加 `--mix-voice`，把选手干声按对齐镜头混入；没有音轨的源视频自动使用对齐干声。未配准处和重复回放不补干声。

渲染按每名选手干声的 20 毫秒能量窗定首尾，字头字尾各留最多 60 毫秒。跨切口丢失有效音节的发言会隐藏，完整的短报点可以保留。遇到“字幕早亮／粘在下个镜头”时，对照同名 SRT、干声与镜头两端核查，优先用 render 重出当前定稿。

### 实战之后接战术复盘

先播放完整 3D 第一视角，再接 0.35 秒转场和完整 2D 复盘。使用成片播放时间。给新局复盘配队内语音时传 bundle 与复盘时钟。画面加速时，人声在对应画面点以原速播放。

```powershell
$r = 'workspace_data/match/hook_compare'
& $studio pov compose-hook --video "$r/clean_3d_hook.mp4" --overlay-video "$r/replay_2d_post_pov.mp4" --mode post-replay --bundle $bundle --replay-meta "$r/export_meta.json" --out "$r/post_replay.mp4"
```

元数据使用 match_start_sec（比赛秒）与 playback_speed（例如 1.5），可附 match_id。也可直接传 --replay-start 与 --replay-speed。
主角存活时的响亮疑句在看片版带琥珀编号。复听后可用 `pov patch --script <script.json> --cue c338 --raw "I molly Heaven." --zh "我烧三楼。"` 一次更新原文与译文。人工校词会解除待核，明确关闭的字幕可用 `--keep on` 恢复。
