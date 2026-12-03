"""Argparse entry points for footage and match preparation."""
import json
from pathlib import Path

from .alignment import align
from .faceit import find
from .inspection import inspect
from cs2studio.storage import write_json


def inspect_command(args):
    out = args.out or Path("workspace_data") / "inspection" / args.video.stem
    data = inspect(args.video, out, args.intro_seconds, args.offline, args.model)
    print(json.dumps(data, ensure_ascii=False, indent=2))


def faceit_command(args):
    data = find(args.nickname, args.map, args.since, args.until, args.match_id)
    if args.out:
        write_json(args.out, data)
    print(json.dumps(data, ensure_ascii=False, indent=2))


def align_command(args):
    path = args.out or args.bundle / "alignment.json"
    data = align(args.bundle, args.video, path, args.anchors, args.cuts, args.scene_threshold,
                 args.hud_clock)
    print(f"{path} | {len(data['segments'])} segments | "
          f"review cuts {data['low_confidence_cuts']} | replays {data['replay_cuts']}")


def register(subparsers):
    group = subparsers.add_parser("prep", help="识别比赛、定位 FACEIT、对齐跳剪 POV")
    commands = group.add_subparsers(dest="prep_command", required=True)
    card = commands.add_parser("inspect-video", help="抽取片头关键帧并识别比赛信息卡")
    card.add_argument("video", type=Path)
    card.add_argument("--out", type=Path, help="保存帧和 inspection.json 的目录")
    card.add_argument("--intro-seconds", type=float, default=20)
    card.add_argument("--offline", action="store_true", help="仅抽帧及输出结构化提示词")
    card.add_argument("--model", help="覆盖 GEMINI_MODEL")
    card.set_defaults(run=inspect_command)

    faceit = commands.add_parser("find-faceit", help="使用官方 Data API v4 或公开比赛房间")
    source = faceit.add_mutually_exclusive_group(required=True)
    source.add_argument("--nickname", help="按选手昵称查询，需要 FACEIT_API_KEY")
    source.add_argument("--match-id", "--room-url", help="公开 match_id 或官方房间链接")
    faceit.add_argument("--map", help="例如 de_mirage")
    faceit.add_argument("--from", dest="since", help="UTC 日期、带时区的 ISO 时间或 Unix 秒")
    faceit.add_argument("--to", dest="until", help="UTC 日期包含当天")
    faceit.add_argument("--out", type=Path, help="可选结果 JSON 路径")
    faceit.set_defaults(run=faceit_command)

    sync = commands.add_parser("align", help="逐镜头匹配干声、应用人工锚点并标出回放")
    sync.add_argument("--bundle", type=Path, required=True)
    sync.add_argument("--video", type=Path, required=True)
    sync.add_argument("--out", type=Path, help="默认写入比赛包 alignment.json")
    sync.add_argument("--anchors", type=Path, help='JSON 数组 [{"video_sec":2,"match_sec":50}]')
    sync.add_argument("--cuts", type=Path, help="补充视频切点的 JSON 秒数数组")
    sync.add_argument("--hud-clock", type=Path, help="复用本片的10Hz比分时钟读数 [视频秒,CT分,T分,倒计时秒]，默认自动识别")
    sync.add_argument("--scene-threshold", type=float, default=.32)
    sync.set_defaults(run=align_command)
