import type { Bundle, Cue, Frame, Hook, Match, MatchEvent, Round, Track } from './types'

type ReadFile = (path: string, optional?: boolean) => Promise<Blob | undefined>
interface ReadOptions {
  round?: number
  includeAudio?: boolean
  readScript?: boolean
}
interface Editorial {
  cues: Cue[]
  hooks?: Hook[]
  selected_hook?: string
  focus_steamid?: string
  highlight_edit?: { focus_steamid?: string }
}

function relativePath(path: string): string {
  const value = path.replace(/\\/g, '/').replace(/^\.\//, '')
  if (!value || value.startsWith('/') || /[:?#]/.test(value) || value.split('/').some(part => part === '..' || part === '')) {
    throw new Error('数据包内的文件路径无效：' + path)
  }
  return value
}

function missing(path: string): never {
  throw new Error('数据包缺少 ' + path)
}

function requireValue(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message)
}

function interval(start: number, end: number): boolean {
  return Number.isFinite(start) && Number.isFinite(end) && end >= start
}

async function readJson<T>(read: ReadFile, name: string, optional = false): Promise<T | undefined> {
  const file = await read(name, optional)
  if (!file) return undefined
  try {
    return JSON.parse((await file.text()).replace(/^\uFEFF/, '')) as T
  } catch {
    throw new Error(name + ' 不是有效的 JSON 文件')
  }
}

async function readLines<T extends {round_num: number}>(read: ReadFile, name: string, check: (row: T) => boolean, round?: number): Promise<T[]> {
  const file = await read(name)
  if (!file) return missing(name)
  const reader = file.stream().getReader()
  const decoder = new TextDecoder()
  const rows: T[] = []
  let pending = ''
  let line = 0
  const consume = (text: string) => {
    line++
    if (!text.trim()) return
    try {
      const row = JSON.parse(text) as T
      if (!check(row)) throw new Error()
      if (round === undefined || row.round_num === round) rows.push(row)
    } catch {
      throw new Error(name + ' 第 ' + line + ' 行的数据有误，请检查坐标、时间和 SteamID 字符串')
    }
  }
  try {
    for (;;) {
      const { value, done } = await reader.read()
      pending += decoder.decode(value, { stream: !done })
      const lines = pending.split('\n')
      pending = lines.pop() ?? ''
      for (const text of lines) consume(text)
      if (done) break
    }
    consume(pending)
  } finally {
    reader.releaseLock()
  }
  return rows
}

function validRow(row: { sec: number; round_num: number }) {
  return row && Number.isFinite(row.sec) && Number.isInteger(row.round_num)
}

function validFrame(frame: Frame) {
  return validRow(frame) && Array.isArray(frame.players) && frame.players.every(p =>
    typeof p.steamid === 'string' && [p.x, p.y, p.z, p.yaw].every(Number.isFinite))
}

function validEvent(event: MatchEvent) {
  return validRow(event) && typeof event.type === 'string' &&
    (event.actor_steamid == null || typeof event.actor_steamid === 'string') &&
    (event.victim_steamid == null || typeof event.victim_steamid === 'string')
}

async function parseBundle(read: ReadFile, options: ReadOptions = {}): Promise<Bundle> {
  const editorial = async () => {
    const shared = await readJson<Editorial>(read, 'comms_enriched.json', true)
    if (options.readScript) {
      const master = await readJson<Editorial>(read, 'script.json', true)
      if (master && !shared) return master
      if (master && shared) {
        // Before automatic publication a human patch could leave the projection stale.
        // Keep that edit and accept derived evidence only for the same spoken claim.
        const published = new Map(shared.cues.map(c => [c.cue_id, c]))
        const cues = master.cues.map(c => {
          const p = published.get(c.cue_id)
          if (!p || !sameCall(c,p)) return c
          return {...p, ...c, evidence_steamids: p.evidence_steamids ?? c.evidence_steamids}
        })
        return {...shared, ...master, cues}
      }
    }
    return shared
  }
  const [match, rounds, events, frames, manifest, enriched] = await Promise.all([
    readJson<Match>(read, 'match.json'),
    readJson<Round[]>(read, 'rounds.json'),
    readLines(read, 'events.jsonl', validEvent, options.round),
    readLines(read, 'positions.jsonl', validFrame, options.round),
    readJson<{ tracks: Track[] }>(read, 'voice_manifest.json'),
    editorial()
  ])
  requireValue(match && /^1(?:\.|$)/.test(String(match.schema_version)), '请选择 match_bundle v1 文件夹')
  requireValue(typeof match.map_name === 'string' && Number.isFinite(match.tickrate) && match.tickrate > 0,
    'match.json 缺少地图名或有效 tickrate')
  requireValue(Array.isArray(match.players) && match.players.every(p => p && typeof p.steamid === 'string'), '选手 SteamID 必须是字符串')
  requireValue(Array.isArray(rounds) && rounds.length && rounds.every(r => r && Number.isInteger(r.round_num) && interval(r.start_sec, r.end_sec)),
    'rounds.json 中没有可播放的回合，或时间区间无效')
  requireValue(frames.length, 'positions.jsonl 中没有选手位置帧')
  requireValue(manifest && Array.isArray(manifest.tracks), 'voice_manifest.json 缺少 tracks 列表')
  const tracks = manifest.tracks
  const audio = new Map<string, Blob>()
  await Promise.all(tracks.map(async track => {
    requireValue(track && typeof track.steamid === 'string' && Array.isArray(track.utterances), '语音轨索引有误')
    requireValue(track.utterances.every(u => u && typeof u.steamid === 'string' &&
      interval(u.match_start_sec, u.match_end_sec) && interval(u.wav_start_sec, u.wav_end_sec) &&
      u.wav_start_sec >= 0), '语音轨缺少有效的比赛时间或 WAV 时间：' + track.display_name)
    if (!track.utterances.length || options.includeAudio === false) return
    requireValue(typeof track.wav_path === 'string', '语音轨缺少 wav_path')
    const path = relativePath(track.wav_path)
    const file = await read(path)
    audio.set(track.steamid, file ?? missing(path))
  }))
  const cues = enriched?.cues ?? []
  const hooks = enriched?.hooks ?? []
  requireValue(Array.isArray(cues) && cues.every(c => c && typeof c.steamid === 'string' && interval(c.match_start_sec, c.match_end_sec)), '听译文件中的发言时间或 SteamID 有误')
  requireValue(Array.isArray(hooks) && hooks.every(h => h && interval(h.match_start_sec, h.match_end_sec)), '听译文件中的高光区间有误')
  const enrichedKeys = new Set(cues.map(c => c.steamid + '/' + c.utt_id))
  for (const track of tracks) {
    for (const u of track.utterances) {
      if (enrichedKeys.has(u.steamid + '/' + u.utt_id)) continue
      cues.push({
        cue_id: u.steamid + '/' + u.utt_id, utt_id: u.utt_id, steamid: u.steamid, team: u.team,
        speaker: track.display_name, round_num: u.round_num, match_start_sec: u.match_start_sec,
        match_end_sec: u.match_end_sec, keep: true, confidence: '', importance: '',
        tactical_note: '', raw_text: '', zh_text: ''
      })
    }
  }
  frames.sort((a, b) => a.sec - b.sec)
  events.sort((a, b) => a.sec - b.sec)
  rounds.sort((a, b) => a.start_sec - b.start_sec)
  cues.sort((a, b) => a.match_start_sec - b.match_start_sec)
  hooks.sort((a, b) => a.match_start_sec - b.match_start_sec)
  return { match, rounds, events, frames, tracks, cues, hooks, audio,
    selectedHookId: typeof enriched?.selected_hook === 'string' ? enriched.selected_hook : undefined,
    focusSteamid: enriched?.highlight_edit?.focus_steamid ?? enriched?.focus_steamid }
}

function sameCall(a: Cue, b: Cue) {
  const fields = ['round_num','match_start_sec','offset_sec','steamid','team','raw_text','en_text','zh_text'] as const
  return fields.every(key => a[key] === b[key]) && a.fact_check?.verdict === b.fact_check?.verdict &&
    a.fact_check?.truth === b.fact_check?.truth && a.fact_check?.claim === b.fact_check?.claim
}

export async function loadFolder(files: FileList | readonly File[], options: Pick<ReadOptions, 'round' | 'includeAudio'> = {}): Promise<Bundle> {
  const byPath = new Map<string, File>()
  for (const file of Array.from(files)) {
    byPath.set((file.webkitRelativePath || file.name).replace(/\\/g, '/'), file)
  }
  const manifests = [...byPath.keys()].filter(path => path.split('/').pop() === 'match.json')
  if (manifests.length === 0) return missing('match.json')
  requireValue(manifests.length === 1, '请选择单场比赛所在的文件夹，其中只应包含一份 match.json')
  const base = manifests[0].slice(0, -'match.json'.length)
  return parseBundle(async (name, optional) => {
    const file = byPath.get(base + name)
    if (!file && !optional) return missing(name)
    return file
  }, {...options, readScript: true})
}

export async function loadSample(map: 'mirage' | 'anubis'): Promise<Bundle> {
  const base = new URL('./samples/' + map + '/', document.baseURI)
  return parseBundle(async (name, optional) => {
    const path = relativePath(name).split('/').map(encodeURIComponent).join('/')
    const response = await fetch(new URL(path, base), { mode: 'same-origin' })
    if (!response.ok || response.headers.get('content-type')?.includes('text/html')) {
      if (optional) return undefined
      return missing(name)
    }
    return response.blob()
  })
}
