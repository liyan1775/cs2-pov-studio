# 当前交接 · 2026-12-03

## 新仓审阅入口

- 从[英文首页](../README.md)或[简体中文首页](../README.zh-CN.md)进入。两版均含真实开篇画面、同回合四句的离线开销对比、无云端调用的 Track A 演练和 Track B 导入步骤。
- [Apache-2.0 正文](../LICENSE)与[第三方归属](../NOTICE)随源码分发；地图底图、字体和实拍预览各有权利归属。服务配置从[空模板](../.env.example)复制。
- [旧仓置顶公告](MIGRATION_NOTICE_OLD_REPO.md)留有新仓和展示视频地址占位符。发布前由维护者填入正式链接。
- 可发布清单取自 Git 已跟踪文件加未被忽略的新文件，排除本地配置、缓存、比赛包和原视频。可审阅源码快照位于本地 `workspace_data/release/cs2-pov-studio-source.zip`。
- 当前源文件已脱敏。旧提交的项目说明留有私人绝对路径，最早见 `5c7664d` 的 AGENTS.md；全部六个旧快照均继承此路径，提交作者元数据也含本机账户标识。维护者在首次公开前决定是否从干净快照创建首提交。
- 本地验收入口为 `python scripts/garden_check.py`；影院在 `theater/` 下执行 `npm ci`、`npm run build`。新克隆的内置编排场景依赖本地生成的合成 WAV；首次体验请导入首页演练生成的比赛包。

## ZywOo · Nuke 全场审校（本地素材）

- 本地验收目录为 `workspace_data/real_matches/zywoo_nuke/`。打开其中的 `full_review_preview.mp4`（19:58），按同目录 `REVIEW_CHECKLIST.md` 跳到两条琥珀字幕或 R19 后补九句。
- 全 20 回合 318/318 条同队发言已定稿：百炼 296 条、原生精听 22 条。#c329、#c338 保留创始人改字。#c314、#c350、#c530 已听核无实词并关闭。
- 18 秒第一视角之后播放 1.5× 战术复盘并混入原速干声。正片从 00:28.983 开始。上屏 269 条，49 条未入画的逐句原因见本地 `verification/full_review_timing.json`。
- 待听校的 #c049（01:53.361）、#c109（03:39.847）保留琥珀样式。返工用 `pov patch` 改正式 `bundle/script.json`，随后从项目根运行 `.\.venv\Scripts\python.exe scripts/render_nuke_full.py --mode final`。只验 318 条覆盖可加 `--check-only`。
- 本地 `verification/prompt_benchmark.json` 记录同回合 batch=4、workers=3 的估算；前缀复用和按回合模拟调度的独立复核见 `verification/independent_318_dispatch.json`。

## 接手入口

- [制作技能](../cs2studio/skill/SKILL.md)从素材准备、听译、看片走到人工改稿；[比赛包契约](MATCH_BUNDLE_SPEC.md)是 CLI 与影院的共同入口。
- 三场历史精选、实测片段和逐场误差保存在本地 `workspace_data/real_matches/ACCENT_BENCHMARK.md`。公开首页展示的是 ZywOo Nuke 的实测数字。
