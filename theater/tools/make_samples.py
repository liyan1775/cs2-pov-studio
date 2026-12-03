"""Rebuild the two staged, local match_bundle fixtures.

Requires numpy, Piper 1.3, and a local en_US-libritts_r-medium ONNX + JSON.
Usage: python -B tools/make_samples.py --model path/to/voice.onnx

Voice model: https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/libritts_r/medium
Training corpus: LibriTTS-R (CC BY 4.0), https://www.openslr.org/141/
The speakers are synthetic narrators of newly written dialogue.
"""
import argparse
import itertools
import json
import math
import wave
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from piper import PiperVoice
from piper.config import SynthesisConfig

from sample_scenes import ANUBIS, MIRAGE


ROOT = Path(__file__).resolve().parents[1] / "public" / "samples"
RATE = 24000
VOICES = [0, 9, 11, 16, 19, 27, 29, 22, 16, 12]


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def write_jsonl(path, values):
    with path.open("w", encoding="utf-8") as file:
        for value in values:
            file.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")


def ids(scene):
    base = 76561199010010000 if scene["name"] == "mirage" else 76561199020010000
    return [str(base + i) for i in range(10)]


def world(scene, u, v, z=0):
    x, y, scale = scene["origin"]
    return [round(x + u * scale, 1), round(y - v * scale, 1), z]


def snapshot(scene, who, t):
    events = scene["events"]
    killed = [at for at, kind, _, victim, _ in events if kind == "kill" and victim == who and at <= t]
    initially_dead = who in scene.get("initially_dead", ())
    moment = killed[0] if killed else t
    path = scene["paths"][who]
    a = b = path[-1]
    for first, second in itertools.pairwise(path):
        if moment <= second[0]:
            a, b = first, second
            break
    ratio = min(1, max(0, (moment - a[0]) / (b[0] - a[0]))) if a != b else 0
    yaw = a[4] + ((b[4] - a[4] + 180) % 360 - 180) * ratio
    place = a[3] if ratio < .5 else b[3]
    level = -80 if scene["name"] == "mirage" and place in ("Apartments", "Balcony") else -160 if scene["name"] == "mirage" else 32
    x, y, z = world(scene, a[1] + (b[1] - a[1]) * ratio, a[2] + (b[2] - a[2]) * ratio, level)
    hp = 0 if initially_dead or killed else 100 - sum(dmg for at, k, _, vid, dmg in events if at <= t and vid == who and k == "hurt")
    flashed = round(max(0, 6.2-t),2) if scene["name"] == "mirage" and who == 5 and t >= 4.5 else 0
    weapon = scene["weapons"][who]
    plant, carrier = scene["plant"]
    if carrier == who and plant - 3.2 <= t < plant:
        weapon = "c4"
    if who == 5 and any(start <= t < end for start, end in scene.get("defuses", ())):
        weapon = "defuser"
    if scene["name"] == "mirage" and who == 1 and 2 <= t < 4.5:
        weapon = "flashbang"
    return dict(steamid=ids(scene)[who], team="T" if who < 5 else "CT", alive=bool(hp),
                hp=hp, armor=100 if hp else 0, weapon=weapon, money=2400 + 150 * who,
                x=x, y=y, z=z, yaw=round(yaw%360, 1), place=place, flashed=flashed)


def xyz(player):
    return [player[k] for k in ("x", "y", "z")]


def frame(scene, t):
    plant, carrier = scene["plant"]
    planted = t >= plant
    players = [snapshot(scene, i, t) for i in range(10)]
    pos = xyz(snapshot(scene, carrier, min(plant,t)))
    state = "defusing" if any(s <= t < end for s, end in scene.get("defuses", ())) else "planted" if planted else "carried"
    bomb = dict(state=state, pos=pos, site="B" if planted else None)
    if not planted:
        bomb["carrier_steamid"] = ids(scene)[carrier]
    return dict(tick=round(t*64), sec=t, round_num=scene["number"], bomb=bomb, players=players)


def event_row(scene, data):
    t, kind, who, target, damage = data
    actor = snapshot(scene, who, t)
    row = dict(tick=round(t*64),sec=t,round_num=scene["number"],type=kind,
               actor_steamid=actor["steamid"], actor_name=scene["names"][who],
               actor_team=actor["team"], actor_pos=xyz(actor), actor_place=actor["place"],
               weapon=actor["weapon"])
    if isinstance(target, int):
        victim = snapshot(scene,target,t)
        row.update(victim_steamid=victim["steamid"], victim_name=scene["names"][target],
                   victim_team=victim["team"],victim_pos=xyz(victim),victim_place=victim["place"],
                   damage=damage,headshot=kind=="kill" and who in (0,2))
    elif target is not None:
        row["pos"] = world(scene, *target, z=actor["z"])
        row["weapon"] = kind
    elif kind.startswith("bomb_"):
        row["site"] = "B"
        row["pos"] = frame(scene,t)["bomb"]["pos"]
    return row


def speech(voice, text, speaker):
    config = SynthesisConfig(speaker_id=VOICES[speaker], length_scale=.87, noise_scale=.5,
                             noise_w_scale=.6)
    parts = [c.audio_float_array for c in voice.synthesize(text, config)]
    original = np.concatenate(parts)
    voiced = np.flatnonzero(np.abs(original) > .012)
    source_rate = voice.config.sample_rate
    original = original[max(0, voiced[0]-int(.025*source_rate)):voiced[-1]+int(.06*source_rate)]
    samples = np.interp(np.arange(0,len(original)-1,source_rate/RATE),np.arange(len(original)),original)
    samples *= .84/max(np.max(np.abs(samples)), .01)
    return (samples * 32767).astype("<i2")


def audio_and_cues(scene, voice, dest):
    track_samples, utterances = defaultdict(list), defaultdict(list)
    cues = []
    for index, line in enumerate(scene["lines"], 1):
        t, who = line["t"], line["who"]
        clip = speech(voice, line["en"], who)
        offset = sum(len(part) for part in track_samples[who])/RATE
        length = len(clip)/RATE
        rms = 20*math.log10(np.sqrt(np.mean((clip.astype(float)/32768)**2)))
        track_samples[who].append(clip)
        utt_id = f"r{scene['number']:02d}_u{index:03d}"
        player = snapshot(scene,who,t)
        shared = dict(utt_id=utt_id,round_num=scene["number"],steamid=player["steamid"],
                      team=player["team"],match_start_sec=t,match_end_sec=round(t+length,6))
        assert t+length <= scene["duration"], (line["en"],t+length)
        utterances[who].append(dict(**shared,wav_start_sec=round(offset,6),wav_end_sec=round(offset+length,6),
                                    rms_db=round(rms,1),speaker_place=player["place"],speaker_hp=player["hp"]))
        cue = dict(**shared,cue_id=f"c{index:03d}",speaker=scene["names"][who],raw_text=line["en"],
                   zh_text=line["zh"],confidence="high",keep=True,importance="key",tactical_note=line["note"],
                   partner_steamids=[ids(scene)[i] for i in line["partners"]],
                   evidence_steamids=[ids(scene)[i] for i in line["targets"]])
        if line["fact"]:
            cue["fact_check"] = dict(zip(("claim","truth","verdict"),line["fact"]))
        cues.append(cue)
    tracks = []
    for who, parts in track_samples.items():
        path = f"voice/{ids(scene)[who]}.wav"
        pcm = np.concatenate(parts)
        with wave.open(str(dest/path),"wb") as out:
            out.setparams((1,2,RATE,0,"NONE","not compressed"))
            out.writeframes(pcm.tobytes())
        tracks.append(dict(steamid=ids(scene)[who],display_name=scene["names"][who],
                           wav_path=path,total_speech_sec=round(len(pcm)/RATE,6),utterances=utterances[who]))
    return tracks, cues


def build(scene, voice):
    dest = ROOT / scene["name"]
    (dest/"voice").mkdir(exist_ok=True,parents=True)
    tracks,cues = audio_and_cues(scene,voice,dest)
    write_json(dest/"voice_manifest.json",dict(sample_rate=RATE,channels=1,tracks=tracks))
    hooks = [dict(hook_id=f"h{i:02d}",round_num=scene["number"],title=title,
                  match_start_sec=s,match_end_sec=e,score=score,reason=note)
             for i,(s,e,title,note,score) in enumerate(scene["hooks"],1)]
    write_json(dest/"comms_enriched.json",dict(schema_version="1.0",cues=cues,hooks=hooks))
    duration = scene["duration"]
    write_jsonl(dest/"positions.jsonl",(frame(scene, step/4) for step in range(duration*4+1)))
    write_jsonl(dest/"events.jsonl",(event_row(scene, event) for event in scene["events"]))
    kills = Counter(e[2] for e in scene["events"] if e[1]=="kill")
    deaths = Counter(e[3] for e in scene["events"] if e[1]=="kill")
    players = [dict(steamid=sid,raw_name=name,display_name=name,team_initial="T" if i<5 else "CT",
                    kills=kills[i],deaths=deaths[i]+int(i in scene.get("initially_dead", ())),assists=0,
                    voice_seconds=next((tr["total_speech_sec"] for tr in tracks if tr["steamid"]==sid),0))
               for i,(sid,name) in enumerate(zip(ids(scene),scene["names"]))]
    write_json(dest/"match.json",dict(schema_version="1.0",match_id=f"studio-reenactment-{scene['name']}",
               source_demo="编排教学战局 · 合成英语配音",map_name="de_"+scene["name"],tickrate=64,
               duration_sec=duration,players=players))
    write_json(dest/"rounds.json",[dict(round_num=scene["number"],start_tick=0,freeze_end_tick=0,
               end_tick=duration*64,official_end_tick=duration*64,start_sec=0,freeze_end_sec=0,end_sec=duration,
               score_ct_before=scene["before"][0],score_t_before=scene["before"][1],winner="T",
               reason=scene["end_reason"],ct_team_players=ids(scene)[5:],t_team_players=ids(scene)[:5])])
    print(f"{scene['name']}: {len(cues)} cues, {len(tracks)} independent tracks",flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",required=True)
    parser.add_argument("--espeak-data",type=Path)
    args = parser.parse_args()
    options = {"espeak_data_dir":args.espeak_data} if args.espeak_data else {}
    voice = PiperVoice.load(args.model, **options)
    for scene in (MIRAGE,ANUBIS):
        build(scene,voice)
