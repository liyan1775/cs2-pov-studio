"""Illustrated camera + real synthesized speech for repeatable media acceptance."""
from functools import lru_cache
import math
from pathlib import Path
import subprocess
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from cs2studio.storage import write_json
from .sample import ACTIONS, NAMES, players_at

W, H, FPS = 1280, 720, 24
# Video in/out and corresponding demo time. The opening scorecard is unsynced.
SHOTS = [(0,3,None),(3,33,33),(33,41,46),(41,62,86)]


@lru_cache
def font(size, bold=False):
    for candidate in (("segoeuib.ttf" if bold else "segoeui.ttf"), "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(candidate,size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def label(d, at, words, size, color="white", bold=False, anchor=None):
    d.text(at, words, font=font(size,bold),fill=color,anchor=anchor,
           stroke_width=1,stroke_fill="#252c30")


def scenery():
    im=Image.new("RGB",(1360,760))
    d=ImageDraw.Draw(im)
    for y in range(450):
        t=y/450
        d.line((0,y,1360,y),fill=tuple(int(a+(b-a)*t) for a,b in zip((81,143,164),(220,208,174))))
    d.rectangle((0,425,1360,760),fill="#b39773")
    for end in range(-1200,2800,210):
        # Perspective seams are on the floor, behind the buildings and props.
        x = 660 + (end - 660) * (425 - 395) / (760 - 395)
        d.line((x,425,end,760),fill="#a48867",width=2)
    for y in (462,489,526,575,642,730):
        d.line((0,y,1360,y+10),fill="#ac9070",width=2)
    # Distant roofline, satellite dishes, aerial wires.
    for l,t,r,shade in [(0,245,250,"#b09378"),(210,205,490,"#c1a083"),(444,236,730,"#d1b294"),
                        (704,179,1050,"#cbb094"),(1030,215,1370,"#b19980")]:
        d.rectangle((l,t,r,455),fill=shade)
        d.rectangle((l,t-8,r,t+4),fill="#d9c09f")
        for x in range(l+27,r-20,63):
            d.rectangle((x,t+27,x+23,t+62),fill="#716e66")
            d.line((x+11,t+27,x+11,t+62),fill="#baaa90",width=2)
        d.line((r-30,t,r-30,t-48),fill="#776e62",width=2)
        d.ellipse((r-48,t-47,r-20,t-36),fill="#9c927d")
    d.polygon([(0,94),(303,190),(333,475),(0,635)],fill="#c59e75")
    d.polygon([(0,90),(303,184),(303,197),(0,107)],fill="#876f59")
    d.polygon([(0,376),(175,334),(183,486),(0,565)],fill="#8c7664")
    d.polygon([(0,392),(156,350),(158,474),(0,526)],fill="#484b49")
    for x in range(0,155,15):
        d.line((x,390-x//4,x,525-x//3),fill="#63625b",width=3)
    # Long covered B-site arches.
    d.rectangle((330,300,865,463),fill="#d8b488")
    d.rectangle((307,291,877,308),fill="#a68668")
    for x in (361,487,613,739):
        d.pieslice((x,328,x+94,427),180,360,fill="#82725c")
        d.rectangle((x,378,x+94,463),fill="#82725c")
        d.pieslice((x+9,337,x+86,418),180,360,fill="#48483e")
        d.rectangle((x+9,378,x+86,463),fill="#48483e")
    d.polygon([(830,186),(1360,104),(1360,630),(819,463)],fill="#c7a782")
    d.polygon([(822,185),(1360,99),(1360,114),(824,202)],fill="#8d735b")
    d.polygon([(942,257),(1223,232),(1223,343),(940,341)],fill="#7c7264")
    for x in (966,1042,1118):
        d.rectangle((x,268,x+49,332),fill="#393f3c")
        for xx in range(x,x+50,10):
            d.line((xx,264,xx,335),fill="#969080",width=2)
    for x,y,w,h in [(750,392,80,74),(793,418,83,76),(747,344,69,49),(288,417,75,83)]:
        d.rectangle((x,y,x+w,y+h),fill="#9c805b",outline="#5b5144",width=3)
        d.line((x,y,x+w,y+h),fill="#6f604b",width=5)
        d.line((x+w,y,x,y+h),fill="#78654f",width=5)
        for yy in range(y+9,y+h,13):
            d.line((x+4,yy,x+w-4,yy),fill="#8a7051")
    d.polygon([(400,438),(411,402),(441,385),(535,385),(552,402),(554,447),(400,447)],fill="#d4d1bb",outline="#5d6159")
    d.polygon([(414,407),(442,392),(458,392),(457,411),(410,413)],fill="#667a79")
    d.rectangle((465,393,526,411),fill="#69807c")
    for x in (422,526):
        d.ellipse((x-9,431,x+10,452),fill="#353a38")
    label(d,(872,356),"B",52,"#a05341",True)
    for x in (0,130):
        d.arc((x-80,-18,970+x,224),12,169,fill="#5e6258",width=2)
    arr=np.array(im).astype("int16")
    arr+=np.random.default_rng(73).normal(0,2,(760,1360,1)).astype("int16")
    return Image.fromarray(np.uint8(np.clip(arr,0,255)))


def card(players):
    im=Image.new("RGB",(W,H),"#111d24")
    d=ImageDraw.Draw(im)
    d.rectangle((0,0,15,H),fill="#d2ad6e")
    label(d,(76,49),"POV STUDIO    /    SYNTHETIC FIXTURE",20,"#a7c4c4",True)
    label(d,(76,90),"Mirage",72,"#f2eee4",True)
    label(d,(79,194),"MATCH SCORECARD     /     TWO-ROUND RETAKE STUDY",20,"#d4ba90",True)
    for side,head in enumerate(("COUNTER-TERRORISTS     1","TERRORISTS     1")):
        x=80+side*605
        label(d,(x,278),head,23,"#94cdd1" if side==0 else "#efbc88",True)
        label(d,(x+402,320),"K  /  D",19,"#b5c0c4")
        for j,p in enumerate(players[side*5:side*5+5]):
            y=360+j*54
            d.line((x,y-6,x+475,y-6),fill="#35444a")
            label(d,(x,y),p["raw_name"],25)
            label(d,(x+400,y),f"{p['kills']}  /  {p['deaths']}",24)
    return im


def frame(bg,sec,replay):
    dx=int(35+22*math.sin(sec*.46))
    dy=int(16+5*math.sin(sec*1.8))
    im=bg.crop((dx,dy,dx+W,dy+H))
    if sec>=64:
        im=ImageOps.mirror(im)
    d=ImageDraw.Draw(im,"RGBA")
    roster=players_at(sec)
    if 46<sec<51 or 89<sec<101:
        x=int(585+65*math.sin(sec*1.8))
        d.ellipse((x-5,366,x+5,377),fill="#5b5143")
        d.polygon([(x-7,378),(x+4,377),(x+9,399),(x+2,421),(x-2,421),(x-2,401),(x-10,420),(x-13,418)],fill="#514d40")
    bob=int(4*math.sin(sec*2))
    d.polygon([(817,720),(789,623+bob),(716,522+bob),(728,509+bob),(848,580+bob),(1015,626+bob),(1134,720)],fill="#3e4a49",outline="#293335")
    d.polygon([(717,519+bob),(730,503+bob),(816,550+bob),(838,546+bob),(926,595+bob),(903,623+bob),(811,577+bob)],fill="#253437")
    for j in range(6):
        d.line((800+j*8,551+j*4+bob,794+j*8,562+j*4+bob),fill="#71807a",width=3)
    d.ellipse((908,619+bob,1034,719+bob),fill="#535a4d",outline="#343e34",width=4)
    for x,y,xx,yy in [(630,360,636,360),(644,360,650,360),(640,350,640,356),(640,364,640,370)]:
        d.line((x,y,xx,yy),fill="#a4ff9e",width=2)
    d.rounded_rectangle((24,22,180,174),8,fill=(18,30,33,219))
    for j in range(4):
        d.line((38+j*32,38,38+j*32,155),fill="#3c4d4c")
        d.line((38,40+j*32,164,40+j*32),fill="#3c4d4c")
    for p in roster:
        if p["alive"]:
            x=35+(p["x"]+2300)*.087
            y=151-(p["y"]+350)*.10
            d.ellipse((x-3,y-3,x+3,y+3),fill="#7ad8e6" if p["team"]=="CT" else "#ffc780")
    label(d,(25,188),"B SHORT   /   MIRAGE",16,"#ffffff",True)
    d.rounded_rectangle((518,19,762,65),5,fill=(19,29,32,228))
    label(d,(640,42),f"CT   {1 if sec>=64 else 0}    |    {max(0,int((120 if sec>=64 else 59)-sec)):02d}    |    0   T",22,anchor="mm",bold=True)
    label(d,(1254,28),"SYNTHETIC POV",17,"#f5e3c5",True,anchor="ra")
    for t,k,a,v,_ in ACTIONS:
        if k=="kill" and t<=sec<t+2.8:
            label(d,(1255,63),f"{NAMES[a]}    >    {NAMES[v]}",17,anchor="ra")
    if replay:
        d.rounded_rectangle((29,232,156,272),4,fill="#b77342")
        label(d,(44,239),"REPLAY",19,"#ffffff",True)
    d.rounded_rectangle((23,653,217,699),4,fill=(15,29,31,221))
    label(d,(40,660),f"+  {roster[0]['hp']}       CT",23,"#a5dadd",True)
    label(d,(1252,674),"M4A1-S     /     20",22,anchor="ra",bold=True)
    return im


def make_video(work,manifest,players):
    rate=24000
    rng=np.random.default_rng(600)
    mix=rng.normal(0,33,125*rate)
    for tr in manifest["tracks"]:
        with wave.open(str(work/tr["wav_path"])) as wav:
            pcm=np.frombuffer(wav.readframes(wav.getnframes()),"<i2")
        for u in tr["utterances"]:
            a,b=(round(u[k]*rate) for k in ("wav_start_sec","wav_end_sec"))
            t=round(u["match_start_sec"]*rate)
            mix[t:t+b-a]+=pcm[a:b]
    for sec,k,*_ in ACTIONS:
        if k in ("kill","flash","hurt"):
            noise=rng.normal(0,3500,rate//5)*np.exp(-np.arange(rate//5)/(rate*.028))
            mix[sec*rate:sec*rate+len(noise)]+=noise
    audio=np.concatenate([np.zeros((b-a)*rate) if t is None else mix[t*rate:(t+b-a)*rate] for a,b,t in SHOTS])
    track=work/"soundtrack.wav"
    with wave.open(str(track),"wb") as wav:
        wav.setparams((1,2,rate,0,"NONE","not compressed"))
        wav.writeframes(np.clip(audio,-32768,32767).astype("<i2").tobytes())
    bg, title=scenery(),card(players).tobytes()
    cmd=["ffmpeg","-y","-nostdin","-v","error","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}",
         "-r",str(FPS),"-i","pipe:0","-i",str(track),"-c:v","libx264","-preset","veryfast",
         "-crf","21","-pix_fmt","yuv420p","-c:a","aac","-movflags","+faststart",str(work/"sample_pov.mp4")]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
        try:
            for a,b,t in SHOTS:
                for j in range((b-a)*FPS):
                    proc.stdin.write(title if t is None else frame(bg,t+j/FPS,a==33).tobytes())
        finally:
            proc.stdin.close()
        if proc.wait():
            raise RuntimeError("FFmpeg failed to encode the synthetic video.")
    track.unlink()
    write_json(work/"sample_anchors.json",[dict(video_sec=a,match_sec=t,cut=True) for a,b,t in SHOTS if t is not None])
