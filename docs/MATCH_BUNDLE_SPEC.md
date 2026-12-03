# Match Bundle v1 共享数据契约

> Track A（`cs2studio`）与 Track B（`theater`）之间**唯一**的接口契约。目录结构扁平、人类可读、零数据库。

```text
<bundle_dir>/
  match.json            # 比赛元信息、地图、tickrate、玩家与别名
  rounds.json           # 清洗后的正式回合列表与精确起止时间
  events.jsonl          # 带坐标与上下文的战局事件流（按 tick 排序）
  positions.jsonl       # 轻量位置采样帧（默认 4Hz，用于 2D 雷达与上下文查询）
  voice_manifest.json   # 按 SteamID 分轨的无枪声干声索引与发言区间
  voice/
    <steamid>.wav       # 24kHz 单声道分轨音频（紧凑轨或比赛轴偏移映射）
  comms_enriched.json   # （可选，由 Track A 听译后回写，供 Track B 直接展示双语气泡/战术注释/打假）
```

## 1. `match.json`
```json
{
  "schema_version": "1.0",
  "match_id": "faceit_demo_or_slug",
  "source_demo": "match.dem.zst",
  "map_name": "de_mirage",
  "tickrate": 64.0,
  "duration_sec": 2412.5,
  "players": [
    {
      "steamid": "76561198000000001",
      "raw_name": "Ebule",
      "display_name": "donk",
      "team_initial": "T",
      "kills": 34,
      "deaths": 18,
      "assists": 6,
      "voice_seconds": 142.3
    }
  ]
}
```
*约束：`steamid` 必须全程为字符串，严禁浮点化丢失 17 位精度。*

## 2. `rounds.json`
```json
[
  {
    "round_num": 1,
    "start_tick": 1200,
    "freeze_end_tick": 2160,
    "end_tick": 8200,
    "official_end_tick": 8520,
    "start_sec": 18.75,
    "freeze_end_sec": 33.75,
    "end_sec": 128.125,
    "score_ct_before": 0,
    "score_t_before": 0,
    "winner": "T",
    "reason": "bomb_exploded",
    "ct_team_players": ["76561198..."],
    "t_team_players": ["76561198..."]
  }
]
```

## 3. `events.jsonl`（每行一个 JSON 对象）
支持 `type`：`kill` | `hurt` | `bomb_planted` | `bomb_defused` | `bomb_begindefuse` | `smoke` | `flash` | `he` | `molotov` | `weapon_fire_burst`（可选）。
```json
{"tick": 4520, "sec": 70.625, "round_num": 1, "type": "kill", "actor_steamid": "7656...", "actor_name": "donk", "actor_team": "T", "actor_pos": [120.5, -430.2, -120.0], "actor_place": "Apartments", "victim_steamid": "7656...", "victim_name": "enemy1", "victim_team": "CT", "victim_pos": [-880.1, 410.0, -160.0], "victim_place": "Van", "weapon": "ak47", "headshot": true, "damage": 108}
```

## 4. `positions.jsonl`（每行一帧，默认 4Hz，约 0.25s 一帧）
```json
{"tick": 4512, "sec": 70.5, "round_num": 1, "bomb": {"state": "carried", "pos": [110.0, -420.0, -120.0], "site": null}, "players": [{"steamid": "7656...", "team": "T", "alive": true, "hp": 100, "armor": 100, "weapon": "ak47", "money": 4200, "x": 120.5, "y": -430.2, "z": -120.0, "yaw": 135.2, "place": "Apartments", "flashed": 0.0}]}
```

## 5. `voice_manifest.json`
```json
{
  "sample_rate": 24000,
  "channels": 1,
  "tracks": [
    {
      "steamid": "76561198000000001",
      "display_name": "donk",
      "wav_path": "voice/76561198000000001.wav",
      "total_speech_sec": 142.3,
      "utterances": [
        {
          "utt_id": "r01_u001",
          "round_num": 1,
          "steamid": "76561198000000001",
          "team": "T",
          "match_start_sec": 68.20,
          "match_end_sec": 70.45,
          "wav_start_sec": 0.00,
          "wav_end_sec": 2.25,
          "rms_db": -18.4,
          "speaker_place": "Apartments",
          "speaker_hp": 100
        }
      ]
    }
  ]
}
```

## 6. `comms_enriched.json`（Track A 产出，Track B 可选直读）
```json
{
  "schema_version": "1.0",
  "cues": [
    {
      "cue_id": "c001",
      "utt_id": "r01_u001",
      "round_num": 1,
      "steamid": "76561198000000001",
      "speaker": "donk",
      "team": "T",
      "match_start_sec": 68.20,
      "match_end_sec": 70.45,
      "raw_text": "van! van! low!",
      "zh_text": "货车！大残（-92）！",
      "confidence": "high",
      "keep": true,
      "importance": "key",
      "tactical_note": "donk 在 B 小穿烟打残货车 CT 后立刻报点叫队友补枪",
      "fact_check": {
        "claim": "货车大残",
        "truth": "CT 位于 Van，实测剩余 8 HP（-92）",
        "verdict": "accurate"
      }
    }
  ],
  "hooks": [
    {
      "hook_id": "h01",
      "round_num": 14,
      "title": "极度冷静的残局停拆指挥",
      "match_start_sec": 1120.5,
      "match_end_sec": 1142.0,
      "score": 9.4,
      "reason": "donk 低声叫停拆 → 队友秒停手架枪 → 1.2秒后敌人露头被秒"
    }
  ]
}
```
