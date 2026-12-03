"""Publish a complete v1 bundle from a CS2 recording."""
import json
from pathlib import Path
import shutil
import struct
from tempfile import TemporaryDirectory

from demoparser2 import DemoParser
import zstandard

from cs2studio.storage import write_json
from .positions import new_player, write_positions
from .timeline import RATE, collect, game_events, rounds_from_events, steamid
from .voices import voice_tracks


def recording_end(path, last_round_end):
    # Source 2's header points to the CDemoFileInfo command. Its command tick
    # includes the scoreboard tail after the final competitive round.
    with path.open("rb") as stream:
        stream.seek(8)
        offset = stream.read(4)
        if len(offset) == 4:
            stream.seek(struct.unpack("<I", offset)[0])
            if stream.read(1) == b"\x02":
                tick = 0
                for shift in range(0, 35, 7):
                    byte = stream.read(1)
                    if not byte:
                        break
                    tick |= (byte[0] & 127) << shift
                    if not byte[0] & 128:
                        return max(tick, last_round_end) / RATE
    return last_round_end / RATE


def extract(demo: Path, out: Path, match_id=None):
    demo = Path(demo).resolve(strict=True)
    out = Path(out).resolve()
    compressed = demo.name.lower().endswith(".dem.zst")
    if not compressed and demo.suffix.lower() != ".dem":
        raise ValueError("输入文件须为 .dem 或 .dem.zst。")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError(f"提取需要空目录，以保护已有素材和手改字幕：{out}")
    out.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=out.parent, prefix=".extract-") as temp:
        work = Path(temp)
        source = demo
        if compressed:
            source = work / "source.dem"
            with demo.open("rb") as src, source.open("wb") as dst:
                with zstandard.ZstdDecompressor().stream_reader(src) as reader:
                    shutil.copyfileobj(reader, dst, length=1024 * 1024)
        with source.open("rb") as stream:
            if stream.read(8) != b"PBDEMS2\x00":
                raise ValueError("文件头无效，输入需为 Source 2 CS2 Demo。")
        bundle = work / "bundle"
        bundle.mkdir()
        parser = DemoParser(str(source))
        header = parser.parse_header()
        players = {}
        for row in parser.parse_player_info().itertuples(index=False):
            sid = steamid(row.steamid)
            if sid:
                players[sid] = new_player(sid, row.name)
        boundary_events = collect(parser, ["round_start", "round_freeze_end", "round_end",
                                           "round_officially_ended", "cs_win_panel_match"],
                                  other=["total_rounds_played", "is_warmup_period"])
        rounds = rounds_from_events(boundary_events)
        events = game_events(parser, rounds, players)
        states = write_positions(parser, bundle / "positions.jsonl", rounds, events, players)
        manifest = voice_tracks(parser, bundle / "voice", players, rounds, states)
        write_json(bundle / "voice_manifest.json", manifest)
        write_json(bundle / "rounds.json", rounds.data)
        match = {"schema_version": "1.0", "match_id": match_id or (demo.name[:-8] if compressed else demo.stem),
                 "source_demo": demo.name, "map_name": header["map_name"], "tickrate": float(RATE),
                 "duration_sec": recording_end(source, rounds.data[-1]["official_end_tick"]),
                 "players": list(players.values())}
        write_json(bundle / "match.json", match)
        with (bundle / "events.jsonl").open("w", encoding="utf-8") as stream:
            for event in events:
                stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
        del parser  # release Windows mapping before temporary decompression file cleanup
        if out.exists():
            out.rmdir()  # succeeds only for an empty destination
        bundle.rename(out)
    return out
