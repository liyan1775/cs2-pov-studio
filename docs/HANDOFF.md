# 当前交接 · 2026-12-04

## 可投稿终版

| 比赛 | 成片 | 实测响度 | 投稿包与画面核验 |
| --- | --- | --- | --- |
| ZywOo · Nuke 13–7 | [19:58.117 · 1280×720 · 60 fps](../workspace_data/real_matches/zywoo_nuke/full_final_release.mp4) | −17.1 LUFS | [投稿文案和封面目录](../workspace_data/real_matches/zywoo_nuke/bilibili_upload/BILIBILI_UPLOAD_KIT.md) · [12 帧复盘](../workspace_data/real_matches/zywoo_nuke/verification/final_hook_2d_strip.jpg) |
| w0nderful 与 jL · Mirage 13–8 | [21:17.783 · 1920×1080 · 60 fps](../workspace_data/real_matches/wonderful_jl_mirage/full_final_release.mp4) | −16.9 LUFS | [投稿文案和封面目录](../workspace_data/real_matches/wonderful_jl_mirage/bilibili_upload/BILIBILI_UPLOAD_KIT.md) · [12 帧复盘](../workspace_data/real_matches/wonderful_jl_mirage/verification/final_hook_2d_strip.jpg) |

- 两场已通过全长音视频解码。与 MP4 同名的 SRT、ASS 使用终版时间轴。Mirage 正片包含 428 条台词，[跨剪辑点截图](../workspace_data/real_matches/wonderful_jl_mirage/verification/final_cross_cut_cues.jpg)可核对 c721、c1088。
- 每份投稿文案旁有三张可选 JPG 封面，含 POV 实战、2D 复盘及双画面对照。单独查看开场可播放比赛目录中的 `showcase/hook_showcase_clean.mp4`。

## 两场比赛的制作入口

- 比赛、原片、定稿和导出文件都在本机项目目录 `workspace_data/real_matches/` 下。Mirage 使用 `wonderful_jl_mirage/`，Nuke 使用 `zywoo_nuke/`。
- 两场先看一段保留原声的 3D 实战，再看同一时段的 1.5× 有声战术复盘，最后接全场正片。2D 气泡跟随原速分轨干声，按实际绘制帧记录起止。
- Mirage R18 的逐帧复核覆盖双杀、jL- 阵亡观战和 B 二楼报点。Nuke R12 的 c331 已按大厅与队友烟雾纠正，c337 对应本回合 T 方第 2 个击杀。两场都已从人工定稿离线同步共享比赛包。
- 返工只改比赛的 `bundle/script.json`。用 `pov patch` 改字会刷新 `comms_enriched.json`。幅面、字体和镜头共用影院源码，先在 `theater/` 下运行 `npm run build` 与 `npm test`。
- 从项目根运行 `python scripts/render_nuke_full.py --mode final` 或 `python workspace_data/real_matches/wonderful_jl_mirage/render_match_full.py --mode final`。使用项目虚拟环境的 Python。Mirage 制作脚本随本机素材保存。
- 工程验收入口为 `python scripts/garden_check.py`。浏览器影院可双击 `theater/Start_Theater.bat` 启动，再导入单场的 `bundle/` 文件夹。

## 项目与发布

- [制作说明](../cs2studio/skill/SKILL.md)、[比赛包契约](MATCH_BUNDLE_SPEC.md)、[中文首页](../README.zh-CN.md)和[英文首页](../README.md)分别提供制作、数据和使用入口。
- 比赛原件、干轨、全片和投稿素材仅在本机保存。可发布源码按 Git 已跟踪文件及未被忽略的新文件整理，保留 [LICENSE](../LICENSE) 与 [NOTICE](../NOTICE)。
- B 站成片已上线并回填至首页与[旧仓迁移公告](MIGRATION_NOTICE_OLD_REPO.md)：ZywOo · Nuke（`BV1b5kWzuEE5`）、w0nderful × jL · Mirage（`BV1mekpziEC5`）。历史提交中的私人路径与公开历史策略由维护者决定。
