import type { Cue } from './types'

export const kept = (c: Cue) => c.keep !== false && c.human_keep !== false
export const cueStart = (c: Cue) => c.match_start_sec + (c.offset_sec ?? 0)
export const cueEnd = (c: Cue) => c.match_end_sec + (c.offset_sec ?? 0)

interface Occupancy { cue: Cue; start: number; end: number }
type Schedule = [Occupancy[], Occupancy[]]

/** Assign each line once. A replacement permanently ends its predecessor, also after a seek. */
export function buildCaptionSchedule(cues: Cue[], speed: number): Schedule {
  const lanes: Schedule = [[], []]
  const lines = cues.filter(c => kept(c) && (c.zh_text || c.raw_text || c.en_text)).map(cue => {
    const start = cue.replay_start_sec ?? cueStart(cue)
    const duration = cue.active_dur ?? (cue.match_end_sec - cue.match_start_sec)
    const end = cue.replay_end_sec ?? start + Math.max(1.25, duration) * speed
    return {cue, start, end}
  }).filter(row => row.end > row.start).sort((a, b) => a.start - b.start)
  for (const row of lines) {
    const current = lanes.map(lane => lane.at(-1))
    let slot = current.findIndex(previous => previous && previous.end > row.start && previous.cue.steamid === row.cue.steamid)
    if (slot < 0) slot = current.findIndex(previous => !previous || previous.end <= row.start)
    if (slot < 0) slot = current[0]!.start <= current[1]!.start ? 0 : 1
    const prior = current[slot]
    if (prior) prior.end = Math.min(prior.end, row.start)
    lanes[slot].push(row)
  }
  return lanes
}

export function captionSlotsAt(lanes: Schedule, sec: number) {
  return lanes.map(lane => {
    let lo = 0, hi = lane.length
    while (lo < hi) {
      const mid = (lo + hi) >>> 1
      if (lane[mid].start <= sec) lo = mid + 1
      else hi = mid
    }
    const row = lane[lo - 1]
    return row && sec < row.end ? row.cue : undefined
  })
}
