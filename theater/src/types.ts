export type Team = 'T' | 'CT'
export type Vec3 = [number, number, number]

export interface Player {
  steamid: string
  raw_name: string
  display_name: string
  team_initial: Team
  kills: number
  deaths: number
  assists: number
  voice_seconds: number
}

export interface Match {
  schema_version: string
  match_id: string
  source_demo: string
  map_name: string
  tickrate: number
  duration_sec: number
  players: Player[]
}

export interface Round {
  round_num: number
  start_tick: number
  freeze_end_tick: number
  end_tick: number
  official_end_tick: number
  start_sec: number
  freeze_end_sec?: number | null
  end_sec: number
  score_ct_before: number
  score_t_before: number
  winner: string
  reason: string
  ct_team_players: string[]
  t_team_players: string[]
}

export interface Position {
  steamid: string
  team: Team
  alive: boolean
  hp: number
  armor: number
  weapon: string
  money: number
  x: number
  y: number
  z: number
  yaw: number
  place: string
  flashed: number
}

export interface Frame {
  tick: number
  sec: number
  round_num: number
  bomb?: { state: string; pos: Vec3 | null; site: string | null } | null
  players: Position[]
}

export interface MatchEvent {
  tick: number
  sec: number
  round_num: number
  type: string
  actor_steamid?: string
  actor_name?: string
  actor_team?: Team
  actor_pos?: Vec3
  actor_place?: string
  victim_steamid?: string
  victim_name?: string
  victim_team?: Team
  victim_pos?: Vec3
  victim_place?: string
  weapon?: string
  headshot?: boolean
  damage?: number
  pos?: Vec3
  site?: string
}

export interface Utterance {
  utt_id: string
  round_num: number
  steamid: string
  team: Team
  match_start_sec: number
  match_end_sec: number
  wav_start_sec: number
  wav_end_sec: number
  rms_db: number
  speaker_place: string
  speaker_hp: number
}

export interface Track {
  steamid: string
  display_name: string
  wav_path: string
  total_speech_sec: number
  utterances: Utterance[]
}

export interface FactCheck {
  claim: string
  truth: string
  verdict: string
}

export interface Cue {
  cue_id: string
  utt_id: string
  round_num: number
  steamid: string
  speaker: string
  team: Team
  match_start_sec: number
  match_end_sec: number
  raw_text: string
  zh_text: string
  confidence: string
  keep: boolean
  human_keep?: boolean
  offset_sec?: number
  active_dur?: number
  replay_start_sec?: number
  replay_end_sec?: number
  evidence_steamids?: string[]
  en_text?: string
  importance: string
  tactical_note: string
  fact_check?: FactCheck | null
}

export interface Hook {
  hook_id: string
  round_num: number
  title: string
  match_start_sec: number
  match_end_sec: number
  score: number
  reason: string
}

export interface Bundle {
  selectedHookId?: string
  focusSteamid?: string
  match: Match
  rounds: Round[]
  events: MatchEvent[]
  frames: Frame[]
  tracks: Track[]
  cues: Cue[]
  hooks: Hook[]
  audio: Map<string, Blob>
}
