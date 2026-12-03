import {existsSync, readFileSync} from 'node:fs'
import {resolve} from 'node:path'
import type {Bundle, Cue, Hook} from '../src/types'

const root=resolve('..','workspace_data','real_matches')
export const hasActual=(folder:string)=>existsSync(resolve(root,folder,'bundle/script.json'))
export function actualBundle(folder:string,round:number):Bundle {
  const dir=resolve(root,folder,'bundle')
  const json=(name:string)=>JSON.parse(readFileSync(resolve(dir,name+'.json'),'utf8'))
  const rows=(name:string)=>readFileSync(resolve(dir,name+'.jsonl'),'utf8').trim().split('\n')
    .map(line=>JSON.parse(line)).filter(row=>row.round_num===round)
  const script=json('script')
  return {match:json('match'),rounds:json('rounds').filter((r:{round_num:number})=>r.round_num===round),
    frames:rows('positions'),events:rows('events'),cues:script.cues.filter((c:Cue)=>c.round_num===round),
    hooks:script.hooks.filter((h:Hook)=>h.round_num===round),tracks:[],audio:new Map()}
}
