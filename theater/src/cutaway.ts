import { loadFolder } from './bundle'
import { Radar } from './radar'
import { checkCleanCaption } from './clean-captions'
import { cueEnd } from './cue-timing'
import type { RadarOptions } from './radar'

interface Shot {
  round: number
  start: number
  end: number
  focus: string
  mode: 'fullscreen' | 'pip' | 'replay'
  speed: number
}

const canvas = document.querySelector('canvas')!
const radar = new Radar(canvas)
let shot: Shot | undefined
let options: RadarOptions
let intervals: Record<string, [number,number][]> = Object.create(null)

async function prepare(request: Omit<Shot, 'speed'> & { speed?: number }) {
  const speed = request.speed ?? 1
  if (!Number.isFinite(speed) || speed <= 0) throw new Error('播放速度需要大于零的有限数值')
  const files = document.querySelector('input')?.files
  if (!files?.length) throw new Error('请通过 render-cutaway.mjs 提供比赛文件夹')
  const bundle = await loadFolder(files, { round: request.round, includeAudio: false })
  const roundIndex = bundle.rounds.findIndex(r => r.round_num === request.round)
  if (roundIndex < 0) throw new Error('找不到第 ' + request.round + ' 回合')
  if (!bundle.match.players.some(p => p.steamid === request.focus)) throw new Error('找不到指定选手 SteamID')

  const round = bundle.rounds[roundIndex]
  let roundEnd = Math.max(round.end_sec, (round.official_end_tick || 0) / bundle.match.tickrate)
  for (const frame of bundle.frames) roundEnd = Math.max(roundEnd, frame.sec)
  for (const event of bundle.events) roundEnd = Math.max(roundEnd, event.sec)
  for (const cue of bundle.cues) {
    if (cue.round_num === round.round_num) roundEnd = Math.max(roundEnd, cue.replay_end_sec ?? cueEnd(cue))
  }
  for (const hook of bundle.hooks) {
    if (hook.round_num === round.round_num) roundEnd = Math.max(roundEnd, hook.match_end_sec)
  }
  roundEnd = Math.min(roundEnd, bundle.rounds[roundIndex + 1]?.start_sec ?? Infinity)
  if (request.start < round.start_sec || request.end > roundEnd + 1e-6) {
    throw new Error('时段超出 R' + request.round + '（比赛秒 ' + round.start_sec + '–' + roundEnd + '）')
  }

  radar.setBundle(bundle)
  radar.setRound(request.round)
  options = { mode: request.mode, camera: 'director', focus: request.focus, speed }
  await Promise.all([
    radar.ready(),
    document.fonts.load('600 18px "Barlow Condensed"'),
    document.fonts.load('italic 700 24px "Barlow Condensed"')
  ])
  shot = { ...request, speed }
  intervals = Object.create(null)
}

function frame(index: number) {
  if (!shot || !Number.isSafeInteger(index) || index < 0) throw new Error('无效的输出帧')
  const sec = shot.start + index * shot.speed / 60
  if (sec > shot.end + 1e-6) throw new Error('帧超出选中片段')
  radar.draw(sec, options)
  for (const cue of radar.visibleCaptions) {
    checkCleanCaption(cue)
    const spans = intervals[cue.cue_id] ??= []
    const last = spans.at(-1)
    if (last && last[1] === index) last[1]++
    else spans.push([index,index+1])
  }
  // A lossless canvas snapshot completes before the next demo time is requested.
  return canvas.toDataURL('image/png').slice('data:image/png;base64,'.length)
}

Object.assign(window, { cutaway: { prepare, frame, captionIntervals: () => intervals } })
