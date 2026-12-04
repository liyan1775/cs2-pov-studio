# CS2 POV Studio

[English](README.md) | [简体中文](README.zh-CN.md)

**Watch the round through the player's eyes. Then hear the same call on the tactical map.** CS2 POV Studio turns an authorized POV recording and its matching voice-enabled demo into a bilingual subtitled film. In this ZywOo round on Nuke, “I molly Heaven” lands as “我烧三楼。” The replay shows the smoke-to-Molotov switch and the fire that follows.

![Two frames from the ZywOo Nuke showcase, first-person action on the left and the subsequent tactical replay on the right](docs/assets/hero_3d_to_2d.jpg)

## Watch it in order

![Silent loop from the actual ZywOo showcase, moving from the player's view to the tactical replay](docs/assets/preview_hook.webp)

The image loop is silent. In the film, the opening plays the full 3D encounter with the original mix. Only then does the camera reveal both teams on a **1.5× overhead replay**. Team voices play at natural speed as their bilingual bubbles appear.

Full showcases on Bilibili: [ZywOo (21-12) · Nuke (19:58)](https://www.bilibili.com/video/BV1b5kWzuEE5/) · [w0nderful (26-14) w/jL · Mirage (21:18)](https://www.bilibili.com/video/BV1mekpziEC5/)

## From the microphone to the edit

- **Pick a match worth translating.** The free, local `core score` command measures live-player talk, teammate responses, overlap and mic quality. It flags recordings with too little in-game communication to teach from, including stacks that may have used an external voice channel.
- **Listen to one player at a time.** The demo provides a gunfire-free voice track per SteamID. A flagship audio model hears each clip with the previous team calls, tick-timed game events and 4 Hz position samples. A change of floor or a grenade ignition can resolve an audible syllable. Unclear words stay marked for review. The pipeline runs as local CLI commands, replacing the legacy local Whisper and background job workflow.
- **Review in the film.** Amber cue IDs mark uncertain lines. Patch the wording or timing in the single editorial master, `script.json`, then rerender with existing audio and alignment. The full-match renderer reuses unchanged 30-second picture sections. [Agent editing workflow](cs2studio/skill/SKILL.md)

## Measured on ZywOo · Nuke

All **318 team voice segments across 20 rounds** have a listening result. The full review is 19:58, with 269 calls visible in the main POV. The video alignment contains 36 edited segments. On 25 dry-voice samples held out of fitting, the maximum timing error was **0.0557 s** (under 0.056 s). In the opening replay, the largest difference between speech onset and the bubble's first frame across eight calls was **14.58 ms** (rounded).

| Offline replay of the same 318 audio inputs | Requests | Input text characters |
|---|---:|---:|
| Original prompt, one call per request | 318 | 4,532,143 |
| Compact match context, one call per request | 318 | 550,031 |
| Compact context, up to four calls from one round per request | **86** | **328,794** |

With an empty cache and valid first replies, batching reduced input text by **92.75%** and requests by **72.96%**. These figures measure characters and request counts. Audio usage, elapsed time, provider pricing and cache discounts are separate. By default three rounds run concurrently, with ordered dialogue inside each round.

## Quick start

**Track A · Make a film locally.** From a fresh checkout, use Windows PowerShell, Python 3.12 and a full FFmpeg build on PATH (`ffmpeg`, `ffprobe`, libass and flite). Install dependencies once. This generated Mirage scene uses synthetic voices and scripted translations and runs without an API key. Choose a new, empty bundle directory.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
$studio = '.\.venv\Scripts\cs2studio.exe'
$b = 'workspace_data/quickstart'
& $studio core make-sample --out $b --video
& $studio core score $b --player donk
& $studio prep align --bundle $b --video "$b/sample_pov.mp4" --anchors "$b/sample_anchors.json" --out "$b/alignment.json"
& $studio pov translate --bundle $b --mock
& $studio pov render --bundle $b --video "$b/sample_pov.mp4" --mode review
```

Open `workspace_data/quickstart/review_preview.mp4`. For a real match, start a separate bundle with `core extract`, align the licensed video, then run `pov translate` with the desired rounds and player. Copy [.env.example](.env.example) to `.env` for live API listening (`CS2STUDIO_PROVIDER` for Bailian, Gemini or OpenAI; `CS2STUDIO_AUDIO_MODEL` for Bailian/OpenAI or `GEMINI_MODEL` for Gemini). Prefer zero-API-cost agent listening? Export per-round packs with `pov pack-audio`, sweep clear calls in parallel using a fast native-audio agent, escalate only the ~10% low-confidence or clipped utterances to a flagship audio agent, and merge back with `pov import-transcripts`. The [workflow](cs2studio/skill/SKILL.md) includes exact commands for extraction, listening, patching and final export.

**Track B · Open the tactical theater.** With Node.js 22.12+ installed, double-click [Start_Theater.bat](theater/Start_Theater.bat) on Windows. Alternatively run `npm ci` and `npm run dev` from `theater/` and open the printed local address. On a fresh checkout, start the scene by selecting **导入比赛** (Import match) and choosing the entire `workspace_data/quickstart` folder generated above. The optional built-in Mirage and Anubis reenactments require their local voice fixtures. Regenerate them with Piper and the voice model listed in [the fixture generator](theater/tools/make_samples.py). [Match bundle format](docs/MATCH_BUNDLE_SPEC.md)

## License and footage

Project code uses [Apache-2.0](LICENSE). The radar images originate from CS2 game assets, and the bundled Barlow Condensed font uses SIL OFL 1.1. The Nuke showcase is distributed as small preview images. Supply your own authorized POV and a demo obtained through official or platform-permitted channels. Respect FACEIT and Bilibili access controls, login requirements and CAPTCHAs. [Third-party credits](NOTICE) · [Radar provenance](theater/public/radars/SOURCES.md)
