# CS2 POV Studio · 项目总地图

> 任何会话开工前，必须先读 [docs/charter.md](docs/charter.md)（北极星与花园红线）与 [docs/HANDOFF.md](docs/HANDOFF.md)（当前交接）。

## 项目结构与所有权边界

- `docs/charter.md`：一页北极星宪章、Non-Goals 与单向门决策（硬上限 ≤ 60 行）。
- `docs/HANDOFF.md`：永远只保留最新一页交接快照（硬上限 ≤ 60 行，禁止按版本堆叠旧报告）。
- `docs/MATCH_BUNDLE_SPEC.md`：双线唯一共享契约（`match_bundle` v1 数据格式）。
- `scripts/garden_check.py`：花园自动巡检（文档防膨胀、单文件防臃肿、跨界依赖检查、回归冒烟）。
- `cs2studio/`（**Track A 主力线**）：
  - `core/`：极简 Demo 解析与 SteamID 分轨干声提取，产出 `match_bundle`。
  - `prep/`：POV 视频片头比赛信息识别、FACEIT 比赛定位与合法素材接入、分段视频对齐。
  - `pov/`：旗舰原生音频战局听译、高能钩子筛选、单一定稿 `script.json`、双模 `FFmpeg+ASS` 视频合成。
  - `skill/SKILL.md`：面向 Agent 的端到端创作工作流说明书。
- `theater/`（**Track B 探索线 · 独立目录**）：
  - 高审美 2D「会说话的战术影院」本地 Web 应用，只消费 `match_bundle`，不反向耦合 `cs2studio/` 内部实现。
- `tests/`：核心逻辑、契约与回归测试（聚焦真实坏例与用户可见结果，禁止为无用仓储刷测试）。

## 真实入口

- 花园巡检：`python scripts/garden_check.py`
- Track A CLI：`python -m cs2studio --help`
- Track B 影院：`cd theater && npm run dev`（或双击生成的本地启动脚本）

## 长期维护铁律（花园管理）

1. **先除草再种花**：每次改动结束必须运行 `python scripts/garden_check.py`；严禁出现两套新旧并存管线。
2. **单一真源**：字幕与译文定稿只认 `script.json`，返工改字严禁重跑听译或覆盖手改。
3. **文件与文档防膨胀**：核心源码单文件建议 ≤ 450 行（硬上限 600 行），超限先拆清晰职责或删死代码。
4. **只读借鉴旧仓库**：可只读参考 `cs2povtranslator（单独取得的只读旧仓）` 的踩坑经验，严禁复制其 `job_repository`/写锁/分片体系。
