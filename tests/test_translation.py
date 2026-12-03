import base64
import io
import json
import wave
from urllib.error import HTTPError

import pytest

from cs2studio.pov import providers
from cs2studio.pov.context import glossary
from cs2studio.pov.hooks import hooks
from cs2studio.pov.translate import translate
from cs2studio.storage import read_json, write_json


@pytest.fixture
def bundle(tmp_path):
    speakers = ["76561198000000001", "76561198000000002"]
    names = ["donk", "Kite"]
    write_json(tmp_path / "match.json", {"synthetic": True, "match_id": "test", "map_name": "de_mirage",
               "tickrate": 64, "duration_sec": 45,
               "players": [{"steamid": s, "display_name": n} for s, n in zip(speakers, names)]})
    write_json(tmp_path / "rounds.json", [{"round_num": 1, "start_sec": 0, "end_sec": 45}])
    (tmp_path / "positions.jsonl").write_text("", encoding="utf8")
    events = [{"round_num": 1, "sec": s, "type": t, "actor_team": "CT", "actor_steamid": speakers[1]}
              for s, t in [(9, "hurt"), (13, "flash"), (15, "kill"), (41, "molotov")]]
    (tmp_path / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events), encoding="utf8")
    (tmp_path / "voice").mkdir()
    tracks = []
    for j, (sid, name) in enumerate(zip(speakers, names)):
        path = "voice/" + sid + ".wav"
        with wave.open(str(tmp_path / path), "wb") as w:
            w.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            w.writeframes(bytes(48000) + bytes([1, 2]) * 24000)
        utter = {"utt_id": f"u{j}", "steamid": sid, "team": "CT", "round_num": 1,
                 "wav_start_sec": 1, "wav_end_sec": 2,
                 "match_start_sec": 10 + 6 * j, "match_end_sec": 11 + 6 * j,
                 "fixture_raw_text": ["One bench. Wait.", "Got him!"][j],
                 "fixture_zh_text": ["沙发一个，先等。", "打掉了！"][j],
                 "fixture_confidence": ["low", "high"][j]}
        tracks.append({"steamid": sid, "display_name": name, "wav_path": path, "utterances": [utter]})
    write_json(tmp_path / "voice_manifest.json", {"tracks": tracks})
    return tmp_path


def test_mock_and_hooks_protect_edits(bundle, monkeypatch):
    script = translate(bundle, mock=True)
    assert [c["cue_id"] for c in script["cues"]] == ["c001", "c002"]
    assert script["cues"][0]["confidence"] == "low"
    found = hooks(bundle)
    assert len(found) == 1
    candidate = found[0]
    assert 15 <= candidate["match_end_sec"] - candidate["match_start_sec"] <= 30
    assert candidate["match_start_sec"] < 10 and candidate["match_end_sec"] > 17
    assert candidate["evidence"]["action"] == "flash" and candidate["evidence"]["reaction"] == "c002"
    script = read_json(bundle / "script.json")
    script["selected_hook"] = candidate["hook_id"]
    script["cues"][0]["zh_text"] = "我改过了"
    write_json(bundle / "script.json", script)
    before = (bundle / "script.json").read_bytes()
    monkeypatch.setenv("CS2STUDIO_PROVIDER", "never-call")
    translate(bundle)
    hooks(bundle)
    assert (bundle / "script.json").read_bytes() == before
    assert read_json(bundle / "comms_enriched.json")["cues"][0]["zh_text"] == "我改过了"


def test_loud_focus_cached_abstention_and_old_review(bundle):
    from cs2studio.pov.render import caption_files
    from cs2studio.pov.edit import patch
    from cs2studio.pov.review_guard import render_script
    from cs2studio.pov.speech_timing import load_activity
    from cs2studio.pov.timeline import subtitles
    from cs2studio.pov.translate import _validate

    manifest = read_json(bundle / "voice_manifest.json")
    track = manifest["tracks"][0]
    focus = track["steamid"]
    track["utterances"][0].update(speaker_hp=100, rms_db=-19.16, fixture_raw_text="", fixture_zh_text="")
    write_json(bundle / "voice_manifest.json", manifest)
    rounds = read_json(bundle / "rounds.json")
    rounds[0].update(ct_team_players=[t["steamid"] for t in manifest["tracks"]], t_team_players=[])
    write_json(bundle / "rounds.json", rounds)
    script = translate(bundle, mock=True, team_of="donk")
    cue = script["cues"][0]
    assert script["focus_steamid"] == focus and cue["keep"] and cue["review_required"]
    assert cue["confidence"] == "low" and cue["zh_text"] == ""
    cache_paths = {p: p.stat().st_mtime_ns for p in (bundle / ".translation-cache").glob("*.json")}
    (bundle / "script.json").unlink()
    assert translate(bundle, mock=True, team_of="donk") == script
    assert all(path.stat().st_mtime_ns == mtime for path, mtime in cache_paths.items())
    old = next(p for p in cache_paths if not read_json(p)["keep"])
    ambiguous = {**read_json(old), "keep": True}
    with pytest.raises(ValueError, match="保留的字幕"):
        _validate(ambiguous)
    write_json(old, ambiguous)
    (bundle / "script.json").unlink()
    assert translate(bundle, mock=True, team_of="donk") == script
    assert not render_script(bundle, script, [], False)["cues"][0]["keep"]

    cue.pop("review_required")
    cue["keep"] = False  # Reproduce an old blind-listening omission.
    script["highlight_edit"] = {"body": [(0, 20)], "source_cues": {}}
    shot = {"video_start_sec": 0., "video_end_sec": 20., "match_start_sec": 0., "confidence": "high"}
    projected = render_script(bundle, script, [shot], True)
    rows = subtitles(projected, [shot], [(0, 20)])
    assert [(a,b,c["cue_id"]) for a,b,c in rows] == [(10.,11.,"c001")]
    ass, _ = caption_files(rows, [], True, 16/9, [], focus)
    assert "[#c001?]" in ass and "52C6FF" in ass and "主角发言待听校" in ass
    assert cue["keep"] is False and cue["zh_text"] == ""
    for invalid in ({"confidence": "low"}, {"is_replay": True}):
        segment = {**shot, **invalid}
        projected = render_script(bundle, script, [segment], True)
        assert not subtitles(projected, [segment], [(0, 20)])
    cue["human_keep"] = False
    assert not render_script(bundle, script, [shot], True)["cues"][0]["keep"]
    del cue["human_keep"]
    master = bundle / "script.json"
    write_json(master, script)
    patch(master, "#c001", zh="我烧三楼。", raw="I molly Heaven.")
    for review in (False, True):
        recovered = render_script(bundle, read_json(master), [shot], review)
        rows = subtitles(recovered, [shot], [(0, 20)], load_activity(bundle, recovered["cues"]))
        output, _ = caption_files(rows, [], review, 16/9, [], focus)
        assert "我烧三楼。" in output and "I molly Heaven." in output and "[#c001?]" not in output


@pytest.mark.parametrize("changes", [{"speaker_hp": 0}, {"speaker_hp": None}, {"rms_db": -28},
                                     {"rms_db": None}, {"steamid": "teammate"}])
def test_guard_requires_loud_living_focus(changes):
    from cs2studio.pov.review_guard import protect

    utterance = {"steamid": "focus", "speaker_hp": 100, "rms_db": -19.16, **changes}
    cue = {"confidence": "low", "keep": False, "zh_text": "", "raw_text": ""}
    assert protect(cue, utterance, "focus") == cue


@pytest.mark.parametrize("invalid", ["enemy", "no_exchange", "no_decision", "no_action", "unrelated_exchange", "unrelated_reaction"])
def test_reject_kill_reel_or_unrelated_team(bundle, invalid):
    script = translate(bundle, mock=True)
    if invalid == "enemy":
        script["cues"][1]["team"] = "T"
    elif invalid == "no_exchange":
        script["cues"][1]["keep"] = False
    elif invalid == "no_decision":
        script["cues"][0]["speech_act"] = "other"
    elif invalid == "no_action":
        (bundle / "events.jsonl").write_text("", encoding="utf8")
    elif invalid == "unrelated_reaction":
        script["cues"][1].update(steamid="76561198000000003", speech_act="reaction",
                                 raw_text="Nice one A ramp!", zh_text="A 坡好枪！")
    else:
        script["cues"][1].update(steamid="76561198000000003", speech_act="response",
                                 raw_text="I'm planting.", zh_text="我下包。")
    write_json(bundle / "script.json", script)
    assert hooks(bundle) == []


def test_cloud_segment_resume_and_exact_audio(bundle, monkeypatch):
    result = {"raw_text": "Wait.", "zh_text": "等。", "confidence": "high", "keep": True,
              "importance": "key", "tactical_note": "先等", "speech_act": "decision", "emotion": "calm",
              "fact_check": {"claim": "", "truth": "", "verdict": "not_applicable"}}
    prompts = []

    def cloud(parts, model, key):
        assert key == "test" and model
        assert parts[1]["inlineData"]["mimeType"] == "audio/wav"
        with wave.open(io.BytesIO(base64.b64decode(parts[1]["inlineData"]["data"]))) as clip:
            assert clip.getnframes() == 24000
            assert clip.readframes(1) == bytes([1, 2])
        prompts.append(parts[0]["text"])
        if len(prompts) == 2:
            raise RuntimeError("interrupted")
        return result

    monkeypatch.setenv("CS2STUDIO_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(providers, "gemini_json", cloud)
    with pytest.raises(RuntimeError, match="interrupted"):
        translate(bundle, batch_size=1)
    assert not (bundle / "script.json").exists()
    assert len(list((bundle / ".translation-cache").glob("*.json"))) == 1
    translate(bundle, batch_size=1)
    assert len(prompts) == 3
    assert '"sec":9' in prompts[0] and '"sec":13' in prompts[0] and '"sec":41' not in prompts[0]
    assert prompts[0] != prompts[-1] and prompts[1] == prompts[-1]


def test_gemini_429_backoff(monkeypatch):
    tries = []
    waits = []

    def open_request(request, timeout):
        tries.append(request)
        if len(tries) == 1:
            raise HTTPError(request.full_url, 429, "limit", {"Retry-After": "3"}, io.BytesIO(b"{}"))
        return io.BytesIO(b'{"candidates":[{"content":{"parts":[{"text":"{\\"ok\\":true}"}]}}]}')

    monkeypatch.setattr(providers, "urlopen", open_request)
    monkeypatch.setattr(providers.time, "sleep", waits.append)
    assert providers.gemini_json([{"text": "test"}], "flash", "test") == {"ok": True}
    assert waits == [3] and len(tries) == 2


def test_map_terms():
    mirage = glossary("de_mirage")
    assert all(term in mirage for term in ("bench", "沙发", "ladder", "黑屋", "banana", "save", "default", "cave"))
    assert "上洞" in glossary("de_dust2") and "下洞" in glossary("de_dust2")
    assert all(word in glossary("de_anubis") for word in ("Cave/黑屋", "匪口", "水道"))


def test_round_scope_can_extend_without_overwriting_edits(bundle):
    manifest = read_json(bundle / "voice_manifest.json")
    manifest["tracks"][1]["utterances"][0]["round_num"] = 2
    write_json(bundle / "voice_manifest.json", manifest)
    first = translate(bundle, mock=True, rounds="2", region_hint="mn")
    assert [(c["cue_id"], c["region_hint"]) for c in first["cues"]] == [("c002", "mn")]
    first["cues"][0]["zh_text"] = "已校对"
    write_json(bundle / "script.json", first)
    extended = translate(bundle, mock=True, rounds="1-2")
    assert extended["translated_rounds"] == [1, 2]
    assert [c["cue_id"] for c in extended["cues"]] == ["c001", "c002"]
    assert extended["cues"][1] == first["cues"][0]
    before = (bundle / "script.json").read_bytes()
    translate(bundle, mock=True, rounds="1,2")
    assert before == (bundle / "script.json").read_bytes()


def test_team_scope_uses_round_roster_and_keeps_global_ids(bundle):
    players = read_json(bundle / "match.json")["players"]
    a, b = (p["steamid"] for p in players)
    manifest = read_json(bundle / "voice_manifest.json")
    for track in manifest["tracks"]:
        original = track["utterances"][0]
        track["utterances"].append({**original, "utt_id": original["utt_id"] + "b",
            "round_num": 2, "match_start_sec": original["match_start_sec"] + 20,
            "match_end_sec": original["match_end_sec"] + 20})
    write_json(bundle / "voice_manifest.json", manifest)
    rnd = read_json(bundle / "rounds.json")[0]
    write_json(bundle / "rounds.json", [
        {**rnd, "ct_team_players": [a], "t_team_players": [b]},
        {**rnd, "round_num": 2, "ct_team_players": [b], "t_team_players": [a]},
    ])
    with pytest.raises(ValueError, match="SteamID64"):
        translate(bundle, mock=True, rounds="1-2", team_of="unknown")
    script = translate(bundle, mock=True, rounds="1-2", team_of="DONK", batch_size=8)
    assert [(c["cue_id"], c["steamid"]) for c in script["cues"]] == [("c001", a), ("c003", a)]


@pytest.mark.parametrize("invalid", ["extra_id", "missing_id", "wrong_type", "swapped_id", "bad_json", "duplicate_key"])
def test_batch_has_isolated_audio_boundaries_and_checks_ids(bundle, monkeypatch, invalid):
    answers = {"raw_text": "Hi", "zh_text": "喂", "en_text": "Hi", "tactical_note": "",
               "confidence": "high", "keep": True, "importance": "normal",
               "speech_act": "other", "emotion": "calm",
               "fact_check": {"claim": "", "truth": "", "verdict": "not_applicable"}}
    attempts = []
    def fake(parts, model, key, schema=None):
        attempts.append(bool(schema))
        if schema is None:
            return answers
        prompt = parts[0]["text"]
        assert prompt.count("你是 CS2 双语赛事字幕编辑") == 1
        assert "c001 音频 0.0000–1.0000s" in prompt and "c002 音频 1.5000–2.5000s" in prompt
        assert schema["required"] == ["c001", "c002"]
        with wave.open(io.BytesIO(base64.b64decode(parts[1]["inlineData"]["data"]))) as clip:
            assert clip.readframes(24000) == bytes([1, 2]) * 24000
            assert clip.readframes(12000) == bytes(24000)
            assert clip.readframes(24000) == bytes([1, 2]) * 24000
        if invalid == "bad_json":
            return providers._object("[broken")
        if invalid == "duplicate_key":
            return providers._object('{"c001": {}, "c001": {}, "c002": {}}')
        reply = {"c001": answers, "c002": answers}
        if invalid == "extra_id":
            reply["c999"] = answers
        elif invalid == "missing_id":
            del reply["c002"]
        elif invalid == "swapped_id":
            reply["c002"] = {**answers, "cue_id": "c001"}
        else:
            reply["c002"] = {**answers, "fact_check": {**answers["fact_check"], "verdict": []}}
        return reply
    monkeypatch.setenv("CS2STUDIO_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "example")
    monkeypatch.setattr(providers, "gemini_json", fake)
    script = translate(bundle)
    assert [c["cue_id"] for c in script["cues"]] == ["c001", "c002"]
    assert all(c["en_text"] == "Hi" for c in script["cues"])
    assert len(list((bundle / ".translation-cache").glob("*.json"))) == 2
    (bundle / "script.json").unlink()
    assert translate(bundle) == script
    assert attempts == [True, False, False]


def test_round_workers_preserve_history_order_models_and_cached_retry(bundle, monkeypatch):
    from threading import Barrier
    from cs2studio.pov.context import EVIDENCE_SEPARATOR
    from cs2studio.pov import translate as module

    # With 5 utterances in each of two rounds, the defaults produce 4 + 1 twice.
    tracks = read_json(bundle / "voice_manifest.json")["tracks"]
    track = tracks[0]
    sample = track["utterances"][0]
    track["utterances"] = [
        {**sample, "utt_id": f"{r}-{i}", "round_num": r, "match_start_sec": t, "match_end_sec": t+1}
        for r in (1, 2) for i, t in enumerate(range(r * 30, r * 30 + 10, 2))
    ]
    write_json(bundle / "voice_manifest.json", {"tracks": [track]})
    gate, calls = Barrier(2), []

    class Cloud:
        supports_batch = True
        identity = "offline/flagship"

        def __init__(self, **options):
            self.last_model = None

        def transcribe(self, prompt, wav, schema=None):
            if schema:
                lines = [line for line in prompt.splitlines() if " 音频 " in line]
                evidence = [json.loads(line.partition("s：")[2]) for line in lines]
                rnd = evidence[0]["round"]
                assert [row["round"] for row in evidence] == [rnd] * 4
                assert prompt.count("你是 CS2 双语赛事字幕编辑") == 1
                assert all("没有刚结束" in row["listening_clues"]["previous_dialogue"] for row in evidence)
                calls.append(tuple(schema["required"]))
                self.last_model = f"offline-flagship-r{rnd}"
                gate.wait(timeout=10)
            else:
                row = json.loads(prompt.partition(EVIDENCE_SEPARATOR)[2])
                rnd = row["round"]
                history = row["listening_clues"]["previous_dialogue"]
                assert self.last_model == f"offline-flagship-r{rnd}"
                assert f"heard-R{rnd}-3" in history and f"heard-R{rnd}-2" in history
                assert f"heard-R{3-rnd}" not in history and f"heard-R{rnd}-1" not in history
                calls.append((f"single-R{rnd}",))
            def answer(i):
                words = f"heard-R{rnd}-{i}"
                return {"raw_text": words, "zh_text": "听到了", "en_text": words, "tactical_note": "",
                        "confidence": "high", "keep": True, "importance": "normal", "speech_act": "other",
                        "emotion": "calm", "fact_check": {"claim": "", "truth": "", "verdict": "uncertain"}}
            return {label: answer(i) for i, label in enumerate(schema["required"])} if schema else answer(4)

    monkeypatch.setattr(module, "AudioProvider", Cloud)
    first = translate(bundle)
    assert set(calls) == {("c001","c002","c003","c004"), ("c006","c007","c008","c009"),
                          ("single-R1",), ("single-R2",)}
    assert [c["cue_id"] for c in first["cues"]] == [f"c{i:03d}" for i in range(1, 11)]
    assert all(c["model"] == f"offline-flagship-r{c['round_num']}" for c in first["cues"])
    assert read_json(bundle / "comms_enriched.json")["cues"] == first["cues"]
    assert len(list((bundle / ".translation-cache").iterdir())) == 10
    (bundle / "script.json").unlink()
    assert translate(bundle, workers=1) == first
    assert len(calls) == 4


def test_asr_forces_single_even_with_explicit_batch(bundle, monkeypatch):
    from cs2studio.__main__ import main
    seen = []
    def single(self, prompt, wav, schema=None):
        assert self.supports_batch is False and schema is None
        seen.append(prompt)
        self.last_model = self.model
        return {"raw_text": "", "zh_text": "", "tactical_note": "", "confidence": "low",
                "keep": False, "importance": "filler", "speech_act": "other", "emotion": "unknown",
                "fact_check": {"claim": "", "truth": "", "verdict": "uncertain"}}

    monkeypatch.setenv("CS2STUDIO_PROVIDER", "openai")
    monkeypatch.setenv("CS2STUDIO_AUDIO_MODEL", "gpt-4o-transcribe")
    monkeypatch.setattr(providers.AudioProvider, "transcribe", single)
    args = ["pov", "translate", "--bundle", str(bundle), "--workers", "6", "--batch-size", "8"]
    assert main(args) == 0 and len(seen) == 2
    with pytest.raises(SystemExit):
        main(args + ["--workers", "7"])


def test_interrupted_single_fallback_keeps_completed_json(bundle, monkeypatch):
    calls = []
    def cloud(parts, model, key, schema=None):
        calls.append(bool(schema))
        if schema:
            return {}
        if len(calls) == 3:
            raise RuntimeError("interrupted")
        return {"raw_text": "heard", "zh_text": "听到了", "en_text": "heard", "tactical_note": "",
                "confidence": "high", "keep": True, "importance": "normal", "speech_act": "other",
                "emotion": "calm", "fact_check": {"claim": "", "truth": "", "verdict": "uncertain"}}

    monkeypatch.setenv("CS2STUDIO_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "offline")
    monkeypatch.setattr(providers, "gemini_json", cloud)
    with pytest.raises(RuntimeError, match="interrupted"):
        translate(bundle)
    assert not (bundle / "script.json").exists()
    assert len(list((bundle / ".translation-cache").iterdir())) == 1
    assert len(translate(bundle)["cues"]) == 2
    assert calls == [True, False, False, False]


def test_agent_pack_import_preserves_master_and_validates_entire_batch(bundle):
    from cs2studio.__main__ import main
    from cs2studio.pov.edit import patch

    tracks = read_json(bundle / "voice_manifest.json")["tracks"]
    focus, mate = [t["steamid"] for t in tracks]
    tracks[0]["utterances"][0].update(speaker_hp=80, rms_db=-19.16)
    write_json(bundle / "voice_manifest.json", {"tracks": tracks})
    write_json(bundle / "rounds.json", [{"round_num": 1, "ct_team_players": [focus, mate],
                                         "t_team_players": []}])
    out = bundle / "listening"
    assert main(["pov", "pack-audio", "--bundle", str(bundle), "--rounds", "1",
                 "--team-of", "donk", "--out", str(out)]) == 0
    brief = read_json(out / "listening_brief.json")
    assert [c["cue_id"] for c in brief["clips"]] == ["c001", "c002"]
    assert "沙发" in brief["glossary"] and "speaker_action" in brief["clips"][0]["clues"]
    with wave.open(str(out / brief["clips"][1]["wav"]), "rb") as clip:
        assert clip.getframerate() == 24000 and clip.readframes(24001) == bytes([1, 2])*24000
    answer = {**brief["answer_format"], "model": "external-listener"}
    rows = [{"cue_id": c["cue_id"], "utt_id": c["utt_id"], "raw_text": "", "zh_text": "",
             "en_text": "", "tactical_note": "", "confidence": "low", "keep": False, "importance": "normal",
             "speech_act": "other", "emotion": "unknown",
             "fact_check": {"claim": "", "truth": "", "verdict": "uncertain"}} for c in brief["clips"]]
    ans = out / "answers.json"
    args = ["pov", "import-transcripts", "--bundle", str(bundle), "--in", str(ans)]
    write_json(ans, {**answer, "cues": [rows[0], {**rows[1], "confidence": "bad"}]})
    assert main(args) == 1 and not (bundle / "script.json").exists()
    for invalid in ({**answer, "cues": [{**rows[0], "en_text": 123}]},
                    {**answer, "model": "  <listener>", "cues": rows},
                    {**answer, "model": "gemini-3.5-flash-lite", "cues": rows}):
        write_json(ans, invalid)
        assert main(args) == 1 and not (bundle / "script.json").exists()
    write_json(ans, {**answer, "cues": rows[:1]})
    assert main(args) == 0
    master = bundle / "script.json"
    assert read_json(master)["cues"][0]["review_required"]
    patch(master, "c001", zh="手改", raw="human confirmed")
    edited = read_json(master)["cues"][0]
    write_json(ans, {**answer, "cues": rows})
    assert main(args) == 0
    assert read_json(bundle / "comms_enriched.json")["cues"][0] == edited
    before = master.read_bytes()
    assert main(args) == 0 and master.read_bytes() == before
    write_json(ans, {**answer, "match_id": "different", "cues": rows})
    assert main(args) == 1 and master.read_bytes() == before


def test_capacity_cli_packs_only_untranslated_audio(bundle, monkeypatch, capsys):
    from cs2studio.__main__ import main
    from cs2studio.pov.providers import ModelCapacityError
    attempts = []
    def cloud(*args, **kwargs):
        attempts.append(1)
        if len(attempts) == 2:
            raise ModelCapacityError("HTTP 429")
        return {"raw_text": "Hold.", "zh_text": "先架住。", "confidence": "high", "keep": True,
                "importance": "key", "tactical_note": "", "speech_act": "decision", "emotion": "calm",
                "fact_check": {"claim": "", "truth": "", "verdict": "not_applicable"}}
    monkeypatch.setattr(providers, "gemini_json", cloud)
    monkeypatch.setenv("CS2STUDIO_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    assert main(["pov", "translate", "--bundle", str(bundle), "--batch-size", "1"]) == 1
    assert "import-transcripts" in capsys.readouterr().err
    assert len(attempts) == 2
    brief = read_json(next(bundle.glob("agent-audio-*/listening_brief.json")))
    assert [c["cue_id"] for c in brief["clips"]] == ["c002"]
    assert read_json(bundle / "script.json")["cues"][0]["raw_text"] == "Hold."


def test_nuke_glossary_locks_main_as_zhengmen():
    from cs2studio.pov.context import glossary
    terms = glossary("de_nuke")
    assert "main / mini 为正门" in terms and "勿译作主路" in terms
