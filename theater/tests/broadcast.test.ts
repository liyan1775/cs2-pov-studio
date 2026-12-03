import test from 'node:test'
import assert from 'node:assert/strict'
import { roundClock } from '../src/round-clock'
import { buildCaptionSchedule, captionSlotsAt } from '../src/cue-timing'
import { checkCleanCaption } from '../src/clean-captions'
import { roundAudio } from '../src/audio'
import { weaponName } from '../src/weapon-name'
import type { Bundle, Cue, MatchEvent, Round } from '../src/types'

const round = {round_num: 18, start_sec: 1800, freeze_end_sec: 1815, end_sec: 1860} as Round
const event = (type: string, sec: number, round_num = 18) => ({type, sec, round_num}) as MatchEvent

test('HUD uses only round and bomb clocks and freezes after the win', () => {
  const events = [event('bomb_defused', 1788, 17), event('bomb_planted', 1820), event('bomb_defused', 1858)]
  assert.equal(roundClock(round, events, 1802).text, 'BUY 00:13')
  assert.equal(roundClock(round, events, 1815).text, '01:55')
  assert.equal(roundClock(round, events, 1819).text, '01:51')
  assert.deepEqual(roundClock(round, events, 1820), {text: 'C4 00:40', warning: false})
  assert.deepEqual(roundClock(round, events, 1851), {text: 'C4 00:09', warning: true})
  assert.equal(roundClock(round, events, 1858).text, 'DEFUSED')
  assert.equal(roundClock(round, [], 1870).text, '01:10')
  assert.equal(roundClock({...round,reason:'bomb_exploded'}, events.slice(0,2), 1860).text, 'DETONATED')
  assert.equal(roundClock({...round,freeze_end_sec:undefined}, [], 1820).text, '00:20')
})

function cue(id: string, speaker: string, start: number, end: number, fields = {}) {
  return {cue_id:id, utt_id:id, steamid:speaker, round_num:1, match_start_sec:start, match_end_sec:end,
    keep:true, zh_text:'报点', ...fields} as Cue
}

test('captions keep a fixed lane through overlap, edit, replacement and seek', () => {
  const lines = [cue('a','1',0,1), cue('b','2',.5,2), cue('c','1',1.1,1.2,{offset_sec:.1}),
    cue('discarded','3',1.2,2,{human_keep:false}), cue('muted','4',1.2,2,{keep:false})]
  const schedule = buildCaptionSchedule(lines, 1.5)
  const ids = (t:number) => captionSlotsAt(schedule,t).map(c=>c?.cue_id)
  assert.deepEqual(ids(1.15), ['a','b'])
  assert.deepEqual(ids(1.21), ['c','b'])
  assert.deepEqual(ids(2.74), ['c', 'b'])
  assert.deepEqual(ids(3.1), [undefined,undefined])
  assert.deepEqual(ids(.6), ['a','b'])
  assert.deepEqual(captionSlotsAt(buildCaptionSchedule([cue('a','1',0,.1),cue('b','2',.5,4)],1.5),2).map(c=>c?.cue_id), [undefined,'b'])
})

test('original-speed speech and explicitly planned replay spans drive caption occupancy', () => {
  const a = cue('a','1',10,13,{active_dur:2,offset_sec:.4})
  const b = cue('b','2',12,15,{replay_start_sec:13.8,replay_end_sec:14.28,offset_sec:1})
  const sched = buildCaptionSchedule([a,b],1.5)
  assert.equal(captionSlotsAt(sched,13.39)[0],a)
  assert.equal(captionSlotsAt(sched,13.4)[0],undefined)
  assert.equal(captionSlotsAt(sched,13.8)[0],b)
  assert.equal(captionSlotsAt(sched,14.28)[0],undefined)
})

test('Web audio edit keys include SteamID, and shifting speech preserves source samples', () => {
  const utterance = {utt_id:'u',round_num:1,match_start_sec:12,match_end_sec:13,wav_start_sec:2,wav_end_sec:3}
  const tracks = ['1','2','3'].map(steamid=>({steamid,utterances:[{...utterance,steamid}]}))
  const cues = [cue('u','1',12,13,{keep:false}), cue('u','2',12,13,{offset_sec:.5}), cue('u','3',12,13,{human_keep:false})]
  const groups = roundAudio({tracks,cues} as Bundle,1)
  assert.deepEqual(groups.flatMap(g=>g.utterances), [{...utterance,steamid:'2',match_start_sec:12.5,match_end_sec:13.5}])
})

test('clean captions reject partial text in each language while retaining sound cues', () => {
  for (const field of ['raw_text','en_text','zh_text']) {
    for (const text of ['go […]','[...]','[unclear]','［待听校］']) {
      assert.throws(()=>checkCleanCaption(cue('c77','1',1,2,{[field]:text})), /c77/)
    }
  }
  checkCleanCaption(cue('ok','1',1,2,{raw_text:'[laughter]',zh_text:'[笑] [笑声]'}))
  assert.deepEqual(['m4a1_silencer','weapon_usp_silencer','ak47','galilar','hkp2000'].map(weaponName),
    ['M4A1-S','USP-S','AK-47','GALIL AR','P2000'])
})
