"""Translate individual dry utterances and initialize the editorial master once."""
import hashlib
import io
import json
import os
import re
import tempfile
import wave
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Event
from pathlib import Path
from itertools import batched

from cs2studio.storage import read_json, write_json
from .batch_audio import transcribe_clips
from .call_evidence import project_evidence
from .context import MatchContext
from .providers import AudioProvider, ModelCapacityError, ReplyFormatError
from .review_guard import flag_placeholders, focus_player, is_loud_live, protect


def publish_comms(bundle, script):
    """The public bundle projection always comes from the editorial master."""
    report = {field: script[field] for field in ("schema_version", "hooks", "provider", "selected_hook", "focus_steamid",
              "translated_rounds") if field in script}
    report["cues"] = project_evidence(bundle, script["cues"])
    if (script.get("highlight_edit") or {}).get("focus_steamid"):
        report["highlight_edit"] = {"focus_steamid": script["highlight_edit"]["focus_steamid"]}
    report["models_used"] = dict(Counter(c["model"] for c in script["cues"] if c.get("model")))
    write_json(bundle / "comms_enriched.json", report)


def _new_script(path, content):
    # A hard link publishes a complete file only if no script (including a human edit) exists.
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        stage = Path(directory) / "script.json"
        write_json(stage, content)
        try:
            os.link(stage, path)
        except FileExistsError:
            return read_json(path)
    return content


def _cut_wav(path, start, end):
    with wave.open(str(path), "rb") as source:
        rate = source.getframerate()
        width = source.getsampwidth()
        if (rate, source.getnchannels()) != (24000, 1):
            raise ValueError(f"{path.name} 需要 24 kHz 单声道 PCM")
        a, b = round(start * rate), round(end * rate)
        # Manifests store rounded seconds. Allow up to one millisecond at the end.
        if not 0 <= a < b <= source.getnframes() + rate // 1000:
            raise ValueError(f"{path.name} 的发言超出音轨边界：{start} 至 {end}")
        b = min(b, source.getnframes())
        source.setpos(a)
        samples = source.readframes(b - a)
    if not samples:
        raise ValueError(f"{path.name} 的发言片段为空")
    output = io.BytesIO()
    with wave.open(output, "wb") as clip:
        clip.setparams((1, width, rate, 0, "NONE", "not compressed"))
        clip.writeframes(samples)
    return output.getvalue()


def _utterances(bundle):
    entries = []
    for track in read_json(bundle / "voice_manifest.json")["tracks"]:
        path = (bundle / track["wav_path"]).resolve()
        if not path.is_relative_to(bundle.resolve()):
            raise ValueError("发言音轨必须位于当前 bundle 内")
        for utt in track["utterances"]:
            if not isinstance(track["steamid"], str) or utt["steamid"] != track["steamid"]:
                raise ValueError("发言人 SteamID 必须与分轨的字符串 ID 一致")
            if utt["match_end_sec"] <= utt["match_start_sec"] or utt["wav_end_sec"] <= utt["wav_start_sec"]:
                raise ValueError(f"无效的发言区间 {utt['utt_id']}")
            entries.append((utt, track["display_name"], path))
    return sorted(entries, key=lambda row: (row[0]["match_start_sec"], row[0]["steamid"], row[0]["utt_id"]))


def speech_act(cue):
    """Use a conservative text fallback for sample/previous-version cues."""
    if cue.get("speech_act"):
        return cue["speech_act"]
    words = f"{cue.get('raw_text', '')} {cue.get('zh_text', '')}".lower()
    if re.search(r"\b(nice|got him|good job|we won|dead)\b|漂亮|好枪|打掉|稳了", words):
        return "reaction"
    if re.search(r"\b(on it|copy|okay|got it|flashing|planting)\b|收到|给闪|我来|我下", words):
        return "response"
    if re.search(r"\b(hold|wait|one|two|save|fake|tap|stop|flash|go|rotate|low|bench|ladder|van|push|plant)\b"
                 r"|别|先|架|补|转|残|包|拆|一个|两个|有人|给颗|封烟", words):
        return "decision"
    return "other"


def _mock(utt, synthetic):
    raw = utt.get("fixture_raw_text", "") if synthetic else ""
    zh = utt.get("fixture_zh_text", "") if synthetic else ""
    cue = {"raw_text": raw, "zh_text": zh}
    return {
        **cue, "confidence": utt.get("fixture_confidence", "low") if raw else "low",
        "importance": utt.get("fixture_importance", "normal") if raw else "filler",
        "keep": bool(raw and zh), "speech_act": speech_act(cue),
        "emotion": "excited" if "!" in raw or "！" in zh else "unknown",
        "tactical_note": "合成样片预写台词" if raw else "离线演练，本段语音待听译",
        "fact_check": {"claim": "", "truth": "离线模式未核查", "verdict": "uncertain"},
    }


def _validate(data, allow_abstention=False):
    required_strings = ("raw_text", "zh_text", "tactical_note")
    if not isinstance(data, dict) or any(not isinstance(data.get(k), str) for k in required_strings):
        raise ValueError("听译回复缺少双语文本或战术注释")
    enums = {"confidence": ("high", "medium", "low"), "importance": ("key", "normal", "filler"),
             "speech_act": ("decision", "response", "reaction", "other"),
             "emotion": ("calm", "urgent", "excited", "unknown")}
    if any(data.get(k) not in choices for k, choices in enums.items()) or type(data.get("keep")) is not bool:
        raise ValueError("听译回复含无效的置信度、保留标志或标签")
    check = data.get("fact_check")
    if not isinstance(check, dict) or not all(isinstance(check.get(k), str) for k in ("claim", "truth")):
        raise ValueError("听译回复缺少事实核查")
    if check.get("verdict") not in ("accurate", "inaccurate", "uncertain", "not_applicable"):
        raise ValueError("事实核查结论无效")
    if data["keep"] and not all(data[k].strip() for k in ("raw_text", "zh_text")):
        if not allow_abstention:
            raise ValueError("保留的字幕需要原文和译文")
        data = {**data, "keep": False, "confidence": "low"}
    # Trust only editorial fields from the model. Bundle metadata owns IDs and time.
    result = {k: data[k] for k in (*required_strings, *enums, "keep", "fact_check")}
    if "en_text" in data and not isinstance(data["en_text"], str):
        raise ValueError("听译回复的英文字幕必须是文本")
    if "en_text" in data:
        result["en_text"] = data["en_text"]
    return flag_placeholders(result)


def round_selection(value):
    if not re.fullmatch(r"[1-9]\d*(?:-[1-9]\d*)?(?:,[1-9]\d*(?:-[1-9]\d*)?)*", value):
        raise ValueError("请用正式回合号，例如 --rounds 1-2 或 1,3-4。")
    ranges = []
    for item in value.split(","):
        ends = item.split("-")
        a, b = int(ends[0]), int(ends[-1])
        if a > b:
            raise ValueError("回合号范围须从小到大。")
        ranges.append((a,b))
    return ranges


def team_rosters(bundle, player):
    players = read_json(bundle / "match.json")["players"]
    hits = [p["steamid"] for p in players if player.casefold() in
            {p["steamid"], p.get("raw_name", "").casefold(), p["display_name"].casefold()}]
    if len(hits) != 1:
        raise ValueError("无法唯一识别主角，请提供比赛内的 SteamID64。")
    rosters = {}
    for rnd in read_json(bundle / "rounds.json"):
        teams = [set(rnd[field]) for field in ("ct_team_players", "t_team_players") if hits[0] in rnd[field]]
        if len(teams) == 1:
            rosters[rnd["round_num"]] = teams[0]
    return hits[0], rosters


def selected_utterances(bundle, script, rounds, team_of):
    segments = _utterances(bundle)
    indexed = list(enumerate(segments, 1))
    if rounds is not None:
        ranges = round_selection(rounds)
        indexed = [(i,row) for i,row in indexed if any(a <= row[0]["round_num"] <= b for a,b in ranges)]
    focus = focus_player(bundle, script or {})
    if team_of is not None:
        focus, rosters = team_rosters(bundle, team_of)
        indexed = [(i,row) for i,row in indexed if row[0]["steamid"] in rosters.get(row[0]["round_num"], ())]
    if not indexed and rounds is not None:
        raise ValueError("所选回合没有发言。")
    return indexed, focus


def validated_cue(label, utt, speaker, answer, model, region_hint, focus):
    data = _validate(answer, is_loud_live(utt, focus))
    cue = {k: utt[k] for k in ("utt_id", "steamid", "team", "round_num", "match_start_sec", "match_end_sec")}
    cue.update(cue_id=label, speaker=speaker, model=model, region_hint=region_hint, **data)
    return protect(cue, utt, focus)


def commit_cues(bundle, match_id, identity, focus, cues):
    master = bundle / "script.json"
    script = read_json(master) if master.exists() else None
    if script is None:
        script = _new_script(master, {"schema_version": "1.0", "match_id": match_id,
                            "provider": identity, "selected_hook": None, "cues": cues, "hooks": [],
                            **({"focus_steamid": focus} if focus else {}),
                            "translated_rounds": sorted({c["round_num"] for c in cues})})
        committed = {c["utt_id"] for c in script["cues"]}
        if any(c["utt_id"] not in committed for c in cues):
            raise RuntimeError("另一个进程已建立定稿，本批已缓存。请用 --rounds 重试本批回合。")
    else:
        if script["match_id"] != match_id:
            raise ValueError("听译稿与比赛不匹配")
        known = {c["utt_id"] for c in script["cues"]}
        if all(c["utt_id"] in known for c in cues):
            publish_comms(bundle, script)
            return script
        if focus:
            script.setdefault("focus_steamid", focus)
        ids = {c["cue_id"] for c in script["cues"]}
        for cue in cues:
            if cue["utt_id"] in known:
                continue
            if cue["cue_id"] in ids:
                raise ValueError("字幕编号冲突，已保存逐段缓存，定稿保持原样。")
            script["cues"].append(cue)
            ids.add(cue["cue_id"])
        script["cues"].sort(key=lambda c: c["match_start_sec"])
        script["translated_rounds"] = sorted({c["round_num"] for c in script["cues"]})
        write_json(master, script)
    publish_comms(bundle, script)
    return script


def _listen_group(provider, clips, accept, save, stop):
    """Only malformed batch replies are split. Access, capacity and transport errors propagate."""
    try:
        answers = transcribe_clips(provider, clips)
        checked = {}
        for label, _, _ in clips:
            try:
                checked[label] = accept(label, answers[label], len(clips) > 1)
            except ValueError as exc:
                raise ReplyFormatError(str(exc)) from exc
    except ReplyFormatError:
        if len(clips) == 1:
            raise
        for clip in clips:
            if stop.is_set():
                return
            _listen_group(provider, [clip], accept, save, stop)
        return
    for label, answer in checked.items():
        save(label, answer, provider.last_model)


def _translate_round(bundle, context, rows, existing, history, focus, region_hint, provider, batch_size, stop, output):
    identity = provider.identity if provider else "mock"
    for group in batched(rows, batch_size):
        if stop.is_set():
            return
        records, ready, missing = {}, {}, []
        # Include editorial lines already heard in this group. Context excludes
        # overlapping and future speech. Fresh replies enter history after the batch.
        group_history = history + [existing[row[0]["utt_id"]] for _, row in group if row[0]["utt_id"] in existing]
        for i, (utt, speaker, path) in group:
            label = f"c{i:03d}"
            if utt["utt_id"] in existing:
                ready[label] = existing[utt["utt_id"]]
                continue
            wav = _cut_wav(path, utt["wav_start_sec"], utt["wav_end_sec"])
            prompt = context.prompt(utt, speaker, region_hint=region_hint, history=group_history)
            answer = None if provider else _mock(utt, context.match.get("synthetic") is True)
            key = json.dumps([identity, prompt, answer], ensure_ascii=False, separators=(",", ":")).encode()
            digest = hashlib.sha256(key + bytes(1) + wav).hexdigest()
            cache = bundle / ".translation-cache" / (digest + ".json")
            records[label] = utt, speaker, cache
            if not cache.exists() and not provider:
                write_json(cache, {**_validate(answer), "model": None})
            if cache.exists():
                data = read_json(cache)
                ready[label] = validated_cue(label, utt, speaker, data, data.get("model"), region_hint, focus)
                output.append(ready[label])
            else:
                missing.append((label, prompt, wav))

        def accept(label, data, batched_reply):
            utt = records[label][0]
            if batched_reply and (not isinstance(data, dict) or not isinstance(data.get("en_text"), str)):
                raise ValueError("批量回复缺少英文字段")
            if isinstance(data, dict) and (
                    data.get("cue_id", label) != label or data.get("utt_id", utt["utt_id"]) != utt["utt_id"]):
                raise ValueError("回复内的发言编号与送听编号不符")
            return _validate(data, is_loud_live(utt, focus))

        def save(label, data, model):
            utt, speaker, cache = records[label]
            write_json(cache, {**data, "model": model})
            ready[label] = validated_cue(label, utt, speaker, data, model, region_hint, focus)
            output.append(ready[label])

        if missing and not stop.is_set():
            _listen_group(provider, missing, accept, save, stop)
        history.extend(ready[label] for label in sorted(ready))
        if records:
            print(f"R{group[0][1][0]['round_num']} · {next(reversed(records))} · {identity}", flush=True)


def translate(bundle: Path, mock=False, rounds=None, region_hint="auto", team_of=None, batch_size=4,
              allow_lite=False, workers=3):
    bundle = Path(bundle)
    if not 1 <= batch_size <= 8 or not 1 <= workers <= 6:
        raise ValueError("--batch-size 可选 1 到 8，--workers 可选 1 到 6")
    master = bundle / "script.json"
    script = read_json(master) if master.exists() else None
    if script is not None and rounds is None:
        publish_comms(bundle, script)
        print(f"已有定稿，使用现有 {master}（来源 {script.get('provider', '未记录')}）")
        if script.get("translated_rounds"):
            print(f"已覆盖回合 {script['translated_rounds']}。需要补译时用 --rounds 指定范围。")
        return script
    indexed, focus = selected_utterances(bundle, script, rounds, team_of)
    if script and (script.get("provider") == "mock") != mock:
        raise ValueError("已有听译稿与本次模式不同。请使用独立比赛包演练。")
    known = {c["utt_id"]: c for c in script["cues"]} if script else {}
    by_round = defaultdict(list)
    selected_ids = set()
    for index, row in indexed:
        utt = row[0]
        if utt["utt_id"] in selected_ids:
            raise ValueError(f"重复的发言编号 {utt['utt_id']}")
        selected_ids.add(utt["utt_id"])
        by_round[utt["round_num"]].append((index, row))
    pending = [r for r, rows in by_round.items() if any(row[0]["utt_id"] not in known for _, row in rows)]
    if not pending and script is not None:
        publish_comms(bundle, script)
        print("所选发言已有定稿，本次请求 0 段。")
        return script

    context = MatchContext(bundle)
    provider = None if mock else AudioProvider(allow_lite=allow_lite)
    identity = provider.identity if provider else "mock"
    if not pending:
        return commit_cues(bundle, context.match["match_id"], identity, focus, [])
    providers = {pending[0]: provider}
    for r in pending[1:]:
        providers[r] = None if mock else AudioProvider(allow_lite=allow_lite)
    stop = Event()
    completed = {r: [] for r in pending}
    prior = [c for uid, c in known.items() if uid not in selected_ids]

    def process(number):
        provider = providers[number]
        size = 1 if provider and not provider.supports_batch else batch_size
        history = [c for c in prior if c["round_num"] == number]
        try:
            _translate_round(bundle, context, by_round[number], known, history, focus, region_hint,
                             provider, size, stop, completed[number])
        except Exception:
            stop.set()
            raise

    def collected():
        return sorted((c for rows in completed.values() for c in rows),
                      key=lambda c: (c["match_start_sec"], c["cue_id"]))

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(process, r) for r in pending]
            try:
                for future in as_completed(futures):
                    future.result()
            except BaseException:
                stop.set()
                for future in futures:
                    future.cancel()
                raise
    except ModelCapacityError:
        if partial := collected():
            commit_cues(bundle, context.match["match_id"], identity, focus, partial)
        raise
    cues = collected()
    script = commit_cues(bundle, context.match["match_id"], identity, focus, cues)
    print(f"{master} · {len(cues)} 句 · {identity}")
    return script
