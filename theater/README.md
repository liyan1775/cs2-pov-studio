# POV Studio · 战术影院

双击 **Start_Theater.bat**，浏览器会打开本机影院。首次使用新仓，请先按[中文快速开始](../README.zh-CN.md)生成带合成语音的演练包，再点右上角「导入比赛」选择整包。制作机已有内置示例干声时，可直接播放 Mirage 或 Anubis。首次安装锁定依赖需要 Node.js 22.12+ 和网络；依赖就绪后可离线使用。开发入口为 `npm run dev`。

## 先看两处配合

- **Mirage，第 18 回合。** 听 donk 在二楼要闪，然后看 B 小队友在另一侧同时拉出。点击「报点审计」中的「定格核对」，雷达跳到 6.75 秒并框出货车守卫，可对照人数和血量。
- **Anubis，第 23 回合。** 在横幅右侧切换地图，留意 10 秒第一次碰包和 16.50 秒第二次起拆。点击「通讯记录 → 残局」可依次回放这一段的发言和击杀。

两个示例均为原创编排，分轨采用合成英语配音。示例使用职业选手名演示战术，没有使用选手声纹。示例数据包位于 `public/samples/mirage` 和 `public/samples/anubis`。

## 播放自己的比赛

1. 点右上角「导入比赛」，选择含有 `match.json` 的完整 `match_bundle` v1 文件夹。读取、播放、检索与导出均在本机浏览器进行。页面会显示「已导入战局」。
2. 在雷达下方选回合、拖动进度，或点击时间轴菱形、语音记录定位。橙色高光点开始回放，审计点定格看证据。回放包含判定胜负后到下一回合前的语音。
3. 默认「战术特写」会平滑推近报点或交火区。「全图视角」展开整张雷达。滚轮缩放，拖拽平移，点击「复位」恢复当前镜头。点击选手姓名可单独跟随。Nuke、Vertigo、Train 支持切换上下层，选手标牌显示当前所在的点位与高度。
4. 选「全部语音」「只听 T 队」「只听 CT 队」或单人独奏。原始干声按发言的 WAV 起止位置映射到比赛轴。附有 `comms_enriched.json` 时显示该包提供的双语与分析，缺少听译时保留真实发言时间和声音。
5. 「导出短片」可选整回合、已有高光或自定义起止秒数。录制以原速进行，使用当前雷达视图和监听声道。保持页面在前台，结束后在浏览器下载记录中打开 WebM。点击「取消录制」可中止。

## 在完整 POV 之后看战术复盘

在 ZywOo 的 Nuke 第 12 回合，先看完整 18 秒 POV，再看 10.13 秒的战术复盘。从 Doch 的尾迹可以回看他何时离开黄房顶，再对照队友当时说的话。[实际展示画面](../docs/assets/hero_3d_to_2d.jpg)。网页影院导入带有已选开篇钩子的定稿后，点「看片头钩子」可定位该回合。

在 `theater/` 下运行下列命令可重制复盘。输入使用整场比赛秒。第 0 帧取起点，此后每帧推进 `speed / 60` 比赛秒，终点不包含在内。省略 `--speed` 时按原速播放。

```powershell
npm run build
node tools/render-cutaway.mjs --bundle "../workspace_data/real_matches/zywoo_nuke/bundle" --round 12 --start 1081.0 --end 1096.2 --focus-steamid 76561198113666193 --mode replay --speed 1.5 --out "exports/zywoo_nuke_hook/replay_2d_post_pov.mp4"
```

`replay` 与 `fullscreen` 输出 1280 × 720，`pip` 输出 420 × 270。三种模式均生成 60fps H.264 单视频轨。需要本机 Chrome 或 Edge、FFmpeg 和 FFprobe；运行 `node tools/render-cutaway.mjs --help` 可查看程序路径设置。上述 Nuke 导出需要制作机已有对应比赛素材；复盘的接入位置与时钟记录在本地导出目录。

## 构建和复验

```text
npm ci
npm run build
npm run verify
node tools/verify-engine.mjs
```

`npm run verify` 从本机构建结果启动临时服务，使用已安装的 Chrome 或 Edge 验收，截图、短片和结果保存到 `verification/`。可通过 `CHROME_PATH` 指定 Chromium，或用 `npm run verify -- "<比赛文件夹>"` 追加真实包回归。工作目录内的 `.work/` 用于依赖缓存和验证临时文件。

## 素材来源

- 8 张地图和 3 张下层图来自游戏雷达资源。本地调色及矢量轮廓的来源记录见 [radars/SOURCES.md](public/radars/SOURCES.md)。
- 横幅来自 Mirage、Anubis 的 B 区游戏截图。[neustcs/cs2mapsthumbnails](https://github.com/neustcs/cs2mapsthumbnails)
- Barlow Condensed 随附 SIL Open Font License。[Google Fonts](https://github.com/google/fonts/tree/main/ofl/barlowcondensed)
- 英语教学配音由 Piper 的 LibriTTS-R 多音色模型在本地合成。LibriTTS-R 语料采用 CC BY 4.0。[配音模型](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/libritts_r/medium) · [语料来源及授权](https://www.openslr.org/141/)

