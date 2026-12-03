import type { MatchEvent, Round } from './types'

function remaining(seconds: number) {
  const whole = Math.ceil(Math.max(0, seconds) - 1e-8)
  return [Math.floor(whole / 60), whole % 60].map(n => String(n).padStart(2, '0')).join(':')
}

export function roundClock(round: Round | undefined, events: MatchEvent[], sec: number) {
  if (!round) return { text: '--:--', warning: false }
  const freeze = round.freeze_end_sec
  if (freeze != null && sec < freeze) return { text: 'BUY ' + remaining(freeze - sec), warning: false }
  let planted: number | undefined
  for (const e of events) {
    if (e.sec > sec) break
    if (e.round_num !== round.round_num) continue
    if (e.type === 'bomb_planted') planted = e.sec
    if (e.type === 'bomb_defused') return { text: 'DEFUSED', warning: false }
    if (e.type === 'bomb_exploded') return { text: 'DETONATED', warning: false }
  }
  if (sec >= round.end_sec) {
    if (round.reason === 'bomb_defused') return { text: 'DEFUSED', warning: false }
    if (round.reason === 'bomb_exploded') return { text: 'DETONATED', warning: false }
  }
  const now = Math.min(sec, round.end_sec)
  if (planted !== undefined) {
    const left = planted + 40 - now
    return { text: 'C4 ' + remaining(left), warning: left < 10 }
  }
  if (freeze == null) return { text: remaining(Math.floor(now - round.start_sec)), warning: false }
  return { text: remaining(115 - Math.max(0, now - freeze)), warning: false }
}
