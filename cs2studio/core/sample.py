"""Deterministic, explicitly synthetic Mirage retakes on the match clock."""
import json
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import wave

import numpy as np

from cs2studio.storage import write_json


NAMES = ["Ebule", "Kite", "Lumen", "Sable", "Moss", "Rook", "North", "Finch", "Pale", "Vale"]
IDS = [str(76561198000000001 + i) for i in range(10)]
# Map-space routes into Mirage B. The two retaking CTs survive round one.
HOME = [(-840, 410), (-1400, 210), (-1120, -230), (-850, -80), (-1080, -320),
        (-2240, 710), (-1900, 760), (-2100, 470), (-2220, 520), (-1900, 530)]
DEST = [(-1940, 635), (-2000, 455), (-1350, 270), (-1480, 315), (-1520, 420),
        (-2220, 700), (-2010, 690), (-2120, 460), (-2100, 520), (-1950, 540)]
ROUNDS = [(0, 8, 59, 64, "CT", "bomb_defused"), (64, 72, 120, 125, "T", "bomb_exploded")]
# sec, type, actor, victim, damage
ACTIONS = [(14,"smoke",7,None,0), (18,"kill",7,2,100), (19,"kill",8,3,100),
           (21,"kill",0,8,100), (24,"he",6,None,0), (25,"kill",6,4,100),
           (26,"bomb_planted",5,None,0), (32,"kill",1,7,100), (34,"kill",0,9,100),
           (40,"hurt",0,5,67), (43,"flash",1,None,0), (44,"kill",1,6,100),
           (48,"bomb_begindefuse",0,None,0), (51,"kill",1,5,33),
           (54,"bomb_begindefuse",0,None,0), (59,"bomb_defused",0,None,0),
           (74,"molotov",9,None,0), (78,"flash",6,None,0), (80,"bomb_planted",5,None,0),
           (95,"hurt",6,1,74), (99,"kill",6,1,26), (102,"kill",0,6,100),
           (111,"smoke",8,None,0)]
SPEECH = [
    (16,7,"Two crossing short.","两个过 B 小。"), (24,5,"Planting for van.","下货车能看的包。"),
    (37,0,"Wait. One van. Hold the swing.","等，一个在货车，先架住。"),
    (41,1,"Flashing bench. Turn.","闪沙发，背闪！"),
    (46,0,"I'll tap. Hold van for me.","我点一下包，你帮我架货车。"),
    (49,1,"Swinging now.","他拉出来了。"), (52,1,"Got him. Stick it.","收了，你拆到底。"),
    (56,0,"Nice flash.","好闪。"), (88,6,"Don't peek. Play the bomb.","别拉，守包。"),
    (96,1,"Bench. I'm low.","沙发，我残了。"), (103,0,"Save the rifle.","保长枪。")
]


def players_at(t):
    num = 1 if t < 64 else 2
    origin = ROUNDS[num - 1][0]
    past = [e for e in ACTIONS if origin <= e[0] <= t]
    players = []
    for i, ((x0,y0), (x1,y1)) in enumerate(zip(HOME, DEST)):
        incoming = [e for e in past if e[3] == i]
        death = next((e[0] for e in incoming if e[1] == "kill"), t)
        hp = max(0, 100 - sum(e[4] for e in incoming))
        progress = min(1., max(0., (death - origin - 8) / (44 if i < 5 else 16)))
        x, y = x0 + (x1-x0)*progress, y0 + (y1-y0)*progress
        place = (["BShort","Market","Connector","Window","Catwalk","Van","Bench","BombsiteB","Backsite","Apartments"][i]
                 if progress < .9 else ["BombsiteB","Bench","BShort","BShort","Market","Van","Bench","BombsiteB","Backsite","Apartments"][i])
        players.append(dict(steamid=IDS[i], team="CT" if i < 5 else "T", alive=hp>0,
                        hp=hp, armor=100 if hp else 0, weapon=("m4a1_silencer" if i<5 else "ak47") if num==1 else ("mp9" if i<5 else "galilar"),
                        money=(650 if i<5 else 2800) + 300*sum(e[1]=="kill" and e[2]==i for e in past),
                        x=round(x,2), y=round(y,2), z=-160., yaw=round(math.degrees(math.atan2(660-y,-2150-x)),1),
                        place=place, flashed=round(max(0, 2.5-(t-43)),1) if i==6 and 43<=t<45.5 else 0.))
    return players


def events():
    result = []
    for sec, kind, actor, victim, damage in ACTIONS:
        roster = players_at(sec)
        p = roster[actor]
        row = dict(tick=sec*64, sec=sec, round_num=1 if sec<64 else 2, type=kind,
                   actor_steamid=IDS[actor], actor_name="donk" if actor==0 else NAMES[actor],
                   actor_team=p["team"], actor_pos=[p[k] for k in "xyz"], actor_place=p["place"])
        if victim is not None:
            v = roster[victim]
            row.update(victim_steamid=IDS[victim], victim_name=NAMES[victim], victim_team=v["team"],
                       victim_pos=[v[k] for k in "xyz"], victim_place=v["place"], weapon=p["weapon"],
                       headshot=kind=="kill" and actor==1, damage=damage)
        if kind.startswith("bomb_"):
            row["site"] = "B"
        result.append(row)
    return result


def voices(work):
    voice = work / "voice"
    voice.mkdir()
    tracks = []
    for i in sorted({speaker for _,speaker,_,_ in SPEECH}):
        pieces, utterances = [], []
        count = 0
        for j, (sec, who, raw, zh) in enumerate(SPEECH, 1):
            if who != i:
                continue
            (work/"speech.txt").write_text(raw,encoding="ascii")
            name = ["kal","slt","awb","rms"][i % 4]
            data = subprocess.check_output(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
                        f"flite=textfile=speech.txt:voice={name}","-ar","24000","-ac","1","-f","s16le","-"], cwd=work)
            frames = len(data)//2
            p = players_at(sec)[i]
            utterances.append(dict(utt_id=f"r{1 if sec<64 else 2:02}_u{j:03}",round_num=1 if sec<64 else 2,
                  steamid=IDS[i],team=p["team"],match_start_sec=sec,match_end_sec=sec+frames/24000,
                  wav_start_sec=count/24000,wav_end_sec=(count+frames)/24000,
                  rms_db=round(float(20*np.log10(np.sqrt(np.mean((np.frombuffer(data,"<i2")/32768)**2)))),2),
                  speaker_place=p["place"],speaker_hp=p["hp"],fixture_raw_text=raw,fixture_zh_text=zh,
                  fixture_confidence="low" if sec in (37,96) else "high",fixture_importance="key"))
            pieces.append(data)
            count += frames
        target = voice/f"{IDS[i]}.wav"
        with wave.open(str(target),"wb") as wav:
            wav.setparams((1,2,24000,0,"NONE","not compressed"))
            wav.writeframes(b"".join(pieces))
        tracks.append(dict(steamid=IDS[i], display_name="donk" if i==0 else NAMES[i],
                 wav_path=f"voice/{target.name}", total_speech_sec=count/24000,utterances=utterances))
    (work/"speech.txt").unlink()
    return dict(sample_rate=24000,channels=1,tracks=tracks)


def sample(out, video=False):
    out = Path(out).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Use an empty output directory to protect existing bundles and edits.")
    out.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".sample-") as tmp:
        work = Path(tmp)/"bundle"
        work.mkdir()
        manifest = voices(work)
        stream = events()
        players = []
        for i,sid in enumerate(IDS):
            players.append(dict(steamid=sid, raw_name=NAMES[i],display_name="donk" if i==0 else NAMES[i],
                    team_initial="CT" if i<5 else "T", kills=sum(e["type"]=="kill" and e["actor_steamid"]==sid for e in stream),
                    deaths=sum(e["type"]=="kill" and e["victim_steamid"]==sid for e in stream),assists=0,
                    voice_seconds=next((tr["total_speech_sec"] for tr in manifest["tracks"] if tr["steamid"]==sid),0.)))
        rounds = [dict(round_num=i+1,start_tick=s*64,freeze_end_tick=f*64,end_tick=e*64,official_end_tick=o*64,
                       start_sec=s,freeze_end_sec=f,end_sec=e,score_ct_before=i,score_t_before=0,winner=w,
                       reason=r,ct_team_players=IDS[:5],t_team_players=IDS[5:])
                  for i,(s,f,e,o,w,r) in enumerate(ROUNDS)]
        write_json(work/"match.json",dict(schema_version="1.0",match_id="synthetic-mirage-retake",
                 synthetic=True,source_demo=None,map_name="de_mirage",tickrate=64.,duration_sec=125.,players=players))
        write_json(work/"rounds.json",rounds)
        write_json(work/"voice_manifest.json",manifest)
        with (work/"events.jsonl").open("w",encoding="utf-8") as f:
            for e in stream:
                print(json.dumps(e),file=f)
        with (work/"positions.jsonl").open("w",encoding="utf-8") as f:
            for tick in range(0,125*64,16):
                sec = tick/64
                roster = players_at(sec)
                state = ("defused" if 59<=sec<64 else "exploded" if sec>=120 else "planted"
                         if 26<=sec<59 or 80<=sec<120 else "carried")
                pos = [roster[5][k] for k in "xyz"] if state=="carried" else [-1940,635,-160]
                frame=dict(tick=tick,sec=sec,round_num=1 if sec<64 else 2,
                           bomb=dict(state=state,pos=pos,site=None if state=="carried" else "B"),players=roster)
                print(json.dumps(frame,separators=(",",":")),file=f)
        if video:
            from .sample_video import make_video
            make_video(work, manifest, players)
        if out.exists():
            out.rmdir()  # Only remove the explicitly requested, still-empty directory.
        work.rename(out)
    return out

