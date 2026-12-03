"""Content, clock and protected inputs through the compositor's public entry point."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import wave

import numpy as np
import pytest

from cs2studio.pov.compose import compose_hook, register_compose


def ffmpeg(*args):
    return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", *map(str, args)])


@pytest.fixture(scope="module")
def films(tmp_path_factory):
    directory = tmp_path_factory.mktemp("compose")
    base, card = (directory / n for n in ("pov.mp4", "卡片.mp4"))
    ffmpeg("-f", "lavfi", "-i", "color=red:s=320x180:r=60:d=2", "-f", "lavfi",
           "-i", "sine=frequency=440:sample_rate=44100:duration=2", "-c:v", "libx264",
           "-c:a", "aac", base)
    ffmpeg("-f", "lavfi", "-i", "color=blue:s=640x360:r=30:d=1", "-f", "lavfi",
           "-i", "sine=frequency=880:duration=1", "-c:v", "libx264", "-c:a", "aac", card)
    return base, card


def packets(movie):
    data = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_packets", "-show_data_hash", "sha256", "-show_entries",
        "packet=pts_time,dts_time,duration_time,data_hash", "-of", "json", str(movie)])
    return json.loads(data)["packets"]


def rgb(movie, frame):
    data = ffmpeg("-i", movie, "-vf", f"select='eq(n,{frame})'", "-frames:v", "1",
                  "-f", "rawvideo", "-pix_fmt", "rgb24", "-")
    return np.frombuffer(data, np.uint8).reshape(720, 1280, 3)


@pytest.mark.parametrize("mode", ["pip", "cutaway"])
def test_compose_real_timestamps_and_audio(films, mode):
    base, card = films
    out = base.parent / f"{mode}.mp4"
    cli = argparse.ArgumentParser()
    register_compose(cli.add_subparsers())
    args = cli.parse_args(["compose-hook", "--video", str(base), "--overlay-video", str(card),
                           "--mode", mode, "--start", "0.5", "--end", "1.5", "--out", str(out)])
    args.run(args)
    assert packets(base) == packets(out)
    info = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,nb_frames", "-of", "json", str(out)])
    assert json.loads(info)["streams"][0] == {
        "width": 1280, "height": 720, "r_frame_rate": "60/1", "nb_frames": "120"}
    middle = rgb(out, 60)
    assert middle[280, 1100, 2] > 230
    assert rgb(out, 29)[280, 1100, 0] > 230
    assert rgb(out, 90)[280, 1100, 0] > 230
    if mode == "pip":
        assert rgb(out, 30)[280, 1100, 2] > 230
        assert rgb(out, 89)[280, 1100, 2] > 230
        for y,x in ((360, 640), (100, 100), (120, 1170), (470, 1000), (600, 620), (216, 972)):
            assert middle[y,x,0] > 220
        assert min(middle[216, 1100]) > 90
    else:
        assert middle[360, 640, 2] > 230
        midway = rgb(out, 34)[360, 640]
        assert 40 < midway[0] < 210 and 40 < midway[2] < 210


def test_rejects_short_material_and_protects_existing_files(films):
    base, card = films
    out = base.parent / "untouched.mp4"
    out.write_bytes(b"existing")
    with pytest.raises(ValueError):
        compose_hook(base, card, "cutaway", 0, 1.3, out)
    assert out.read_bytes() == b"existing"
    for target in (base, card):
        with pytest.raises(ValueError):
            compose_hook(base, card, "pip", .5, 1.5, target)
    for start,end in ((.5,.5), (-1,1), (1,4), (0,float("nan"))):
        with pytest.raises(ValueError):
            compose_hook(base, card, "pip", start, end, out)


def test_delayed_first_video_frame_uses_playback_clock(films, tmp_path):
    base, card = films
    delayed, out = tmp_path / "delayed.mp4", tmp_path / "out.mp4"
    ffmpeg("-itsoffset", "0.25", "-i", base, "-i", base, "-map", "0:v",
           "-map", "1:a", "-c", "copy", delayed)
    compose_hook(delayed, card, "pip", .5, 1.5, out)
    assert packets(out) == packets(delayed)
    assert rgb(out, 14)[280,1100,0] > 230
    assert rgb(out, 15)[280,1100,2] > 230
    assert rgb(out, 74)[280,1100,2] > 230
    assert rgb(out, 75)[280,1100,0] > 230


def test_cutaway_reads_same_named_ass_on_film_clock(films, tmp_path):
    from cs2studio.pov.render import caption_files
    original, card = films
    base, out = tmp_path / "pov.mp4", tmp_path / "cut.mp4"
    shutil.copyfile(original, base)
    cue = dict(speaker="Z", raw_text="UP", zh_text="黄房顶", confidence="high", steamid="1")
    ass, _ = caption_files([(.8, 1.15, cue)], [], False, 16/9, [{"steamid":"1"}], "1")
    base.with_suffix(".ass").write_text(ass, encoding="utf-8")
    compose_hook(base, card, "cutaway", .5, 1.5, out)
    for frame, visible in ((42, False), (60, True), (74, False)):
        band = rgb(out, frame)[440:530, 510:770]
        light_pixels = np.count_nonzero(np.min(band, axis=2) > 170)
        assert (light_pixels > 60) == visible


@pytest.mark.parametrize("with_replay_audio", [False, True])
def test_post_replay_keeps_both_whole_films_and_silent_transition(films, tmp_path, with_replay_audio):
    base, replay = films
    if not with_replay_audio:
        silent = tmp_path / "silent.mp4"
        ffmpeg("-i", replay, "-map", "0:v", "-c", "copy", silent)
        replay = silent
    output = tmp_path / "post.mp4"
    cli = argparse.ArgumentParser()
    register_compose(cli.add_subparsers())
    cli_args = ["compose-hook", "--video", str(base), "--overlay-video", str(replay),
                "--mode", "post-replay", "--out", str(output)]
    args = cli.parse_args(cli_args)
    args.run(args)
    meta = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                               "-of", "json", str(output)]))["streams"]
    video, sound = meta
    assert (video["width"], video["height"], video["r_frame_rate"], video["nb_frames"]) == (1280,720,"60/1","201")
    assert (sound["sample_rate"], sound["channels"], sound["codec_name"]) == ("48000",2,"aac")
    assert float(sound["duration"]) == pytest.approx(3.35, abs=.001)
    colors = np.frombuffer(ffmpeg("-i", output, "-vf", "scale=1:1", "-an",
                                  "-pix_fmt", "rgb24", "-f", "rawvideo", "-"), np.uint8).reshape(-1,3)
    assert np.min(colors[:120, 0]) > 235 and np.max(colors[:141, 2]) < 15
    assert colors[120, 0] > 235 and 85 < colors[130,0] < 170 and colors[140,0] < 10
    assert np.min(colors[141:, 2]) > 235
    pcm = np.frombuffer(ffmpeg("-i", output, "-map", "0:a", "-ac", "1", "-f", "f32le", "-"), "<f4")
    def tone(start, end):
        clip = pcm[round(start*48000):round(end*48000)]
        return np.argmax(abs(np.fft.rfft(clip))) * 48000 / len(clip)
    assert tone(.2,1.9) == pytest.approx(440, abs=1)
    assert np.abs(pcm[round(2.025*48000):round(2.325*48000)]).max() < .001
    if with_replay_audio:
        assert tone(2.45,3.25) == pytest.approx(880, abs=2)
    else:
        assert abs(pcm[round(2.35*48000):]).max() < .001
    with pytest.raises(ValueError, match="post-replay"):
        args = cli.parse_args(cli_args + ["--start", "1"])
        args.run(args)


def test_post_replay_respects_replay_audio_offset_and_tail(films, tmp_path):
    base, card = films
    delayed, out = tmp_path / "delayed-replay.mp4", tmp_path / "combined.mp4"
    # PCM avoids AAC priming ambiguity when constructing an exact 250 ms delay.
    ffmpeg("-i", card, "-itsoffset", "0.25", "-f", "lavfi", "-i",
           "sine=frequency=900:duration=1:sample_rate=48000", "-map", "0:v:0", "-map",
           "1:a:0", "-c:v", "copy", "-c:a", "alac", delayed)
    compose_hook(base, delayed, "post-replay", None, None, out)
    probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                                "-of", "json", str(out)]))["streams"]
    assert int(probe[0]["nb_frames"]) == 216
    assert float(probe[1]["duration"]) == pytest.approx(3.60, abs=.001)
    pcm = np.frombuffer(ffmpeg("-i", out, "-map", "0:a", "-ac", "1", "-f", "f32le", "-"), "<f4")
    assert abs(pcm[round(2.36*48000):round(2.58*48000)]).max() < .001
    assert abs(pcm[round(3.40*48000):round(3.55*48000)]).max() > .05


def test_native_1080p_post_replay_preserves_movie_dimensions_and_timebase(tmp_path):
    # Two actual frames on each side of the 21-frame transition.
    clip, out = tmp_path/"source.mp4", tmp_path/"post.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=navy:s=1920x1080:r=60", "-frames:v","2", clip)
    compose_hook(clip, clip, "post-replay", None, None, out)
    probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,nb_frames,time_base", "-of", "json", out]))
    assert probe["streams"] == [dict(width=1920, height=1080, nb_frames="25", time_base="1/60000")]


def test_replay_voice_overlaps_keep_pitch_and_exclude_other_team(tmp_path):
    from cs2studio.pov.replay_voice import replay_clock, write_replay_voice
    from cs2studio.storage import write_json
    rate = 24000
    tracks, cues = [], []
    speakers = ("1", "2", "3", "4")
    for player, tone in zip(speakers, (500, 1000, 1500, 2000)):
        # An enemy's compact track can use the same local utterance ID and start first.
        uid = "u1" if player == "4" else "u" + player
        filename = f"{player}.wav"
        with wave.open(str(tmp_path/filename), "wb") as wav:
            wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            # Include compact-track offset and a PTT delay.
            tone_pcm = 32000*np.sin(np.arange(rate//2)*2*np.pi*tone/rate)
            wav.writeframes(np.r_[np.zeros(rate//4+rate//10), tone_pcm].astype("<i2").tobytes())
        team = "CT" if player == "4" else "T"
        u = dict(utt_id=uid, steamid=player, team=team, round_num=1, match_start_sec=10.75,
                 match_end_sec=11.35, wav_start_sec=.25, wav_end_sec=.85)
        if player == "4":
            u["match_start_sec"] -= .02
        tracks.append(dict(steamid=player, display_name=player, wav_path=filename, utterances=[u]))
        cues.append(dict(**u, keep=player != "3", offset_sec=.15))
    write_json(tmp_path/"match.json", dict(match_id="x", players=[dict(steamid=s,display_name=s) for s in speakers]))
    write_json(tmp_path/"rounds.json", [dict(round_num=1, t_team_players=list(speakers[:3]), ct_team_players=["4"])])
    write_json(tmp_path/"script.json", dict(cues=cues,focus_steamid="1"))
    write_json(tmp_path/"voice_manifest.json", dict(tracks=tracks))
    output = tmp_path / "stem.wav"
    clock = replay_clock(tmp_path, start=10., speed=1.5)
    timings = write_replay_voice(clock, 90, output)
    assert set(timings) == {"u1", "u2"}
    assert timings["u1"]["replay_start_sec"] == pytest.approx(11.)
    assert timings["u1"]["replay_end_sec"] == pytest.approx(11.75)
    with wave.open(str(output), "rb") as wav:
        samples = np.frombuffer(wav.readframes(wav.getnframes()), "<i2") / 32768.
    assert np.max(abs(samples[:round((2/3)*rate)])) == 0
    assert .78 < np.max(abs(samples)) < .851
    # Frequencies and duration stay natural even though trigger times are /1.5.
    middle = samples[round(.69*rate):round(1.09*rate)]
    power = abs(np.fft.rfft(middle))
    assert power[200] > 1000 and power[400] > 1000
    assert power[600] < .25*power[200] and power[800] < .25*power[400]
    assert np.max(abs(samples[round((7/6)*rate):])) == 0
    # At 1.5x a cue triggered 200 match-ms before frame 0 retains 367 real-ms.
    assert write_replay_voice(replay_clock(tmp_path, start=11.2, speed=1.5), 60, output)
    with wave.open(str(output), "rb") as wav:
        tail = np.frombuffer(wav.readframes(wav.getnframes()), "<i2")
    assert max(abs(tail[round(.28*rate):round(.29*rate)])) > 10000
    assert max(abs(tail[round((11/30)*rate):])) == 0
    for bad in (0, float("nan"), -1):
        with pytest.raises(ValueError):
            replay_clock(tmp_path, start=10., speed=bad)
    write_json(tmp_path/"bad.json", {"match_id":"other", "match_start_sec":10})
    with pytest.raises(ValueError, match="当前比赛"):
        replay_clock(tmp_path, meta=tmp_path/"bad.json")


@pytest.mark.parametrize("delayed_picture", [False, True])
def test_real_nuke_line_starts_on_replay_caption_frame(films, tmp_path, delayed_picture):
    from cs2studio.storage import read_json, write_json
    from cs2studio.pov.speech_timing import measure
    real = Path(__file__).resolve().parents[1] / "workspace_data/real_matches/zywoo_nuke/bundle"
    if not (real/"voice_manifest.json").is_file():
        pytest.skip("本机真实 Nuke 样本未安装")
    track, utt = next((t,u) for t in read_json(real/"voice_manifest.json")["tracks"]
                      for u in t["utterances"] if u["utt_id"] == "r12_s76561198113666193_u050")
    with wave.open(str(real/track["wav_path"]), "rb") as wav:
        wav.setpos(round(utt["wav_start_sec"]*24000))
        pcm = np.frombuffer(wav.readframes(round((utt["wav_end_sec"]-utt["wav_start_sec"])*24000)), "<i2")
    # A private one-line master keeps future editorial changes in the real
    # bundle independent of this fixed regression.
    bundle = tmp_path/"bundle"
    (bundle/"voice").mkdir(parents=True)
    with wave.open(str(bundle/track["wav_path"]), "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        wav.writeframes(pcm.tobytes())
    excerpt = dict(utt, wav_start_sec=0., wav_end_sec=len(pcm)/24000)
    cue = dict(excerpt, cue_id="c338", keep=True, raw_text="I molly Heaven.", zh_text="我烧三楼。")
    write_json(bundle/"voice_manifest.json", dict(tracks=[dict(track, utterances=[excerpt])]))
    write_json(bundle/"script.json", dict(focus_steamid=utt["steamid"], cues=[cue]))
    for name in ("match.json", "rounds.json"):
        shutil.copyfile(real/name, bundle/name)
    speech = measure(pcm, 24000, 0)
    edge = round(speech.active[0][0]*24000)
    reference = pcm[edge+240:edge+240+10000].astype(float)
    # White bubble marker at replay frame 20, .5 demo seconds at 1.5x.
    replay, output = tmp_path/"replay.mp4", tmp_path/"voiced.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=black:s=320x180:r=60:d=1.5",
           "-vf", "drawbox=x=0:y=0:w=iw:h=ih:c=white:t=fill:enable='gte(n,20)'", replay)
    if delayed_picture:
        # A quiet soundtrack precedes the first real replay picture by 250 ms
        # and continues past the final one.
        delayed = tmp_path/"with-bed.mp4"
        ffmpeg("-itsoffset", "0.25", "-i", replay, "-f", "lavfi", "-i",
               "sine=f=400:r=48000:d=2.1,volume=0.1", "-map", "0:v", "-map", "1:a",
               "-c:v", "copy", "-c:a", "alac", delayed)
        replay = delayed
    timing = tmp_path/"export_meta.json"
    write_json(timing, dict(match_start_sec=cue["match_start_sec"]+edge/24000-.5, playback_speed=1.5,
                             match_id=read_json(bundle/"match.json")["match_id"]))
    cli = argparse.ArgumentParser()
    register_compose(cli.add_subparsers())
    args = cli.parse_args(["compose-hook", "--video", str(films[0]), "--overlay-video", str(replay),
                           "--mode", "post-replay", "--bundle", str(bundle), "--replay-meta",
                           str(timing), "--out", str(output)])
    args.run(args)
    start_frame = 120+21+20+(15 if delayed_picture else 0)
    assert rgb(output,start_frame-1)[360,640,0] < 15 and rgb(output,start_frame)[360,640,0] > 240
    encoded = np.frombuffer(ffmpeg("-i", output, "-vn", "-af", "pan=mono|c0=c0", "-ar", "24000",
                                   "-f", "f32le", "-"), "<f4")
    at = start_frame*400+240
    matches = np.correlate(encoded[at-120:at+len(reference)+120], reference, mode="valid")
    delay = int(matches.argmax())-120
    corr = np.corrcoef(encoded[at+delay:at+delay+len(reference)], reference)[0,1]
    peak = np.max(np.abs(encoded[141*400:]))
    assert abs(delay) < 24 and corr > .97 and .05 < peak < .97
    background = max(abs(encoded[142*400:160*400]))
    if delayed_picture:
        assert .005 < background < .02
        assert .005 < max(abs(encoded[255*400:260*400])) < .02
    else:
        assert background < .001
    print(f"c338 replay frame {start_frame}, lag {delay/24:.3f} ms, corr {corr:.5f}, peak {20*np.log10(peak):.2f} dBFS")
