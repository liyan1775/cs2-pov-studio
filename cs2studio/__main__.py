"""The lightweight command-line entry point for Track A."""
import argparse
from pathlib import Path
import subprocess
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cs2studio", description="CS2 POV Studio · Demo to bilingual video")
    groups = parser.add_subparsers(dest="group", required=True)
    core = groups.add_parser("core").add_subparsers(dest="command", required=True)
    from cs2studio.core.score import register_score
    register_score(core)
    extract = core.add_parser("extract", help="Extract a real CS2 demo into a new match bundle")
    extract.add_argument("demo", type=Path)
    extract.add_argument("--out", type=Path, required=True)
    extract.add_argument("--match-id", help="Public match ID when the recording has a generic filename")
    sample = core.add_parser("make-sample", help="Build an explicitly synthetic Mirage fixture")
    sample.add_argument("--out", type=Path, required=True)
    sample.add_argument("--video", action="store_true", help="Include narrated, edited sample_pov.mp4 and known anchors")

    from cs2studio.prep.cli import register
    register(groups)
    pov = groups.add_parser("pov").add_subparsers(dest="command", required=True)
    from cs2studio.pov.compose import register_compose
    register_compose(pov)
    from cs2studio.pov.agent_audio import register_audio
    register_audio(pov)
    for name in ("translate", "hooks", "render"):
        cmd = pov.add_parser(name)
        cmd.add_argument("--bundle", type=Path, required=True)
        if name == "translate":
            cmd.add_argument("--allow-lite", action="store_true", help="显式允许低阶听译模型")
            cmd.add_argument("--mock", action="store_true", help="Offline rehearsal")
            cmd.add_argument("--rounds", help="Translate selected match rounds, e.g. 1-2 or 1,3-4")
            cmd.add_argument("--team-of", help="Only this player's teammates and the player, following side switches")
            cmd.add_argument("--batch-size", type=int, choices=range(1,9), default=4, help="同回合每批发言数，专用 ASR 始终逐句")
            cmd.add_argument("--workers", type=int, choices=range(1,7), default=3, help="并发回合数")
            cmd.add_argument("--region-hint", choices=("auto","cis","eu","sa","sea","mn"), default="auto")
        if name == "render":
            cmd.add_argument("--video", type=Path, required=True)
            cmd.add_argument("--alignment", type=Path, help="Default: <bundle>/alignment.json")
            cmd.add_argument("--mode", required=True, choices=("review","final"))
            cmd.add_argument("--out", type=Path, help="Output directory (default: bundle)")
            cmd.add_argument("--mix-voice", action="store_true", help="Add aligned demo comms to game-only audio. Silent footage uses demo comms automatically.")
    highlights = pov.add_parser("highlights", help="Edit selected rounds and check each cue against the source audio")
    highlights.add_argument("--bundle", type=Path, required=True)
    highlights.add_argument("--video", type=Path, required=True)
    highlights.add_argument("--selection", type=Path, required=True)
    patch = pov.add_parser("patch")
    patch.add_argument("--script", type=Path, required=True)
    patch.add_argument("--cue", "--cue-id", help="c001 or '#c001'")
    patch.add_argument("--zh", "--zh-text", help="Replacement Chinese subtitle")
    patch.add_argument("--raw", help="Correct the English transcript and displayed English subtitle")
    patch.add_argument("--keep", choices=("on","off"))
    patch.add_argument("--offset", type=float, help="Absolute adjustment in seconds relative to match timing")
    patch.add_argument("--hook", help="Selected hook ID, or none")
    args = parser.parse_args(argv)
    try:
        if hasattr(args, "run"):
            args.run(args)
            return 0
        if args.command == "extract":
            from cs2studio.core.extract import extract
            extract(args.demo,args.out,args.match_id)
            result = args.out
        elif args.command == "make-sample":
            from cs2studio.core.sample import sample
            result = sample(args.out,args.video)
        elif args.command == "translate":
            from cs2studio.pov.translate import translate
            from cs2studio.pov.providers import ModelCapacityError
            try:
                translate(args.bundle, mock=args.mock, rounds=args.rounds, region_hint=args.region_hint,
                          team_of=args.team_of, batch_size=args.batch_size, workers=args.workers, allow_lite=args.allow_lite)
            except ModelCapacityError as error:
                from tempfile import mkdtemp
                from cs2studio.pov.agent_audio import pack_audio
                out = Path(mkdtemp(prefix="agent-audio-", dir=args.bundle))
                brief = pack_audio(args.bundle, out, args.rounds, args.team_of, args.region_hint)
                raise RuntimeError(f"{error} 已打包剩余干声：{brief}。请用旗舰原生音频精听后运行 "
                                   "pov import-transcripts。") from error
            result = args.bundle / "script.json"
        elif args.command == "hooks":
            from cs2studio.pov.hooks import hooks
            hooks(args.bundle)
            result = args.bundle / "script.json"
        elif args.command == "highlights":
            from cs2studio.pov.highlights import prepare_highlights
            result = prepare_highlights(args.bundle, args.video, args.selection)
        elif args.command == "patch":
            from cs2studio.pov.edit import patch
            result = patch(args.script,args.cue,args.zh,None if args.keep is None else args.keep=="on",
                           args.offset,args.hook,raw=args.raw)
        else:
            from cs2studio.pov.render import render
            result = render(args.bundle,args.video,args.mode,args.alignment,args.out,args.mix_voice)
        print(result)
        return 0
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"cs2studio: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
