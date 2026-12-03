import test from 'node:test'
import assert from 'node:assert/strict'
import {Director} from '../src/director'
import {callTargets} from '../src/call-targets'
import {maps, project, sample} from '../src/radar-map'
import type {Bundle, Cue, Frame, MatchEvent, Position} from '../src/types'
import {actualBundle,hasActual} from './actual-bundle'

function actual(folder:string, round:number) {
  const bundle=actualBundle(folder,round),{match,frames,events,cues,hooks}=bundle
  const director=new Director(frames,cues,events,hooks,bundle,maps[match.map_name])
  const id=(name:string)=>match.players.find(p=>p.display_name===name)!.steamid
  const cue=(key:string)=>cues.find(c=>c.cue_id===key)!
  const players=(s:number)=>sample(frames,s).players
  const focus=id(round===18?'w0nderful':'ZywOo')
  const visible=(s:number,id:string,w=1280,h=720,margin=0)=>{
    const spec=maps[match.map_name], [l,t,r,b]=spec.bounds
    const fit=Math.min((w-32)/(r-l),(h-22)/(b-t))
    const shot=director.camera(s,focus,w,h,fit,.45), p=players(s).find(p=>p.steamid===id)!
    const [x,y]=project(spec,p.x,p.y)
    const sx=w/2+(x-shot.x)*fit*shot.zoom, sy=h*.45+(y-shot.y)*fit*shot.zoom
    assert.ok(sx>=margin&&sx<=w-margin&&sy>=margin&&sy<=h-margin,
      'off screen at '+s+' ('+id+') '+[sx,sy])
  }
  return {director,events,id,cue,players,focus,visible}
}

const local=(name:string)=>({skip:!hasActual(name)})
test('Mirage R18 replay contains both endpoints of six kills, including the 0.125 s double kill',local('wonderful_jl_mirage'),()=>{
  const m=actual('wonderful_jl_mirage',18)
  const kills=m.events.filter(e=>e.type==='kill'&&e.sec>=1800)
  assert.equal(kills.length,6)
  for(const e of kills){
    for(const s of [e.sec-.1,e.sec+.1]){
      const scene=m.director.scene(s,m.players(s),m.focus)
      for(const id of [e.actor_steamid!,e.victim_steamid!]){
        assert.ok(scene.roles.has(id))
        m.visible(s,id,1920,1080,14)
      }
    }
    const s=e.sec+.1, scene=m.director.scene(s,m.players(s),m.focus)
    for(const id of [e.actor_steamid!,e.victim_steamid!])assert.ok(scene.roles.has(id))
  }
  for(let sec=1822;sec<=1824.5;sec+=.125){
    for(const who of ['kiy0o','Libido-'])m.visible(sec,m.id(who))
  }
  for(const [label,targets] of [['c968',[m.id('kiy0o')]],['c952',[]]] as const){
    const cue=m.cue(label),s=cue.match_start_sec+.02
    const scene=m.director.scene(s,m.players(s),m.focus,cue)
    assert.deepEqual(scene.links.filter(l=>l.kind==='call').map(l=>l.to),targets)
  }
})

test('stale public IDs cannot resurrect a wrong-place, utility or negative call',local('wonderful_jl_mirage'),()=>{
  const b=actualBundle('wonderful_jl_mirage',18)
  const cue=b.cues.find(c=>c.cue_id==='c968')!,names=new Map(b.match.players.map(p=>[p.steamid,[p.display_name]]))
  const id=(name:string)=>b.match.players.find(p=>p.display_name===name)!.steamid
  const supplied={...cue,evidence_steamids:[id('Libido-'),id('kiy0o')]}
  const lookup=(c:Cue)=>callTargets(c,b.frames,names,b.match.map_name)
  assert.deepEqual(lookup(supplied),[id('kiy0o')])
  assert.deepEqual(lookup({...supplied,raw_text:'I smoke apps.'}),[])
  assert.deepEqual(lookup({...supplied,zh_text:'二楼没人。'}),[])
  assert.deepEqual(lookup({...supplied,evidence_steamids:[]}),[])
})

test('Nuke R12 speakers, including ToBy and CHRISM, and Heaven defender are on screen',local('zywoo_nuke'),()=>{
  const m=actual('zywoo_nuke',12)
  for(const label of ['c328','c332','c335','c338']){
    const cue=m.cue(label),sec=cue.match_start_sec+.1,p=m.players(sec)
    assert.ok(m.director.scene(sec,p,m.focus).roles.has(cue.steamid),label)
    m.visible(sec,cue.steamid)
    if(label==='c338')m.visible(sec,m.id('LogicseR'))
  }
})

test('Nuke negative and inaccurate old-format callouts produce no blue line',local('zywoo_nuke'),()=>{
  for(const [round,key] of [[3,'c064'],[4,'c123']] as const){
    const m=actual('zywoo_nuke',round), c=m.cue(key), s=c.match_start_sec
    assert.deepEqual(m.director.scene(s,m.players(s),m.focus,c).links.filter(l=>l.kind==='call'),[])
  }
})

test('an untranslated voice track cannot steal the Nuke c335 decision card',local('zywoo_nuke'),()=>{
  const b=actualBundle('zywoo_nuke',12),sec=1091.10
  const c=b.cues.find(c=>c.cue_id==='c335')!
  const id=(name:string)=>b.match.players.find(p=>p.display_name===name)!.steamid
  const empty={...c,cue_id:'untranslated enemy',steamid:id('LogicseR'),team:'CT',match_start_sec:sec-.01,
    raw_text:'',zh_text:'',en_text:'',fact_check:null} as Cue
  const d=new Director(b.frames,[...b.cues,empty],b.events,b.hooks,b,maps.de_nuke)
  const scene=d.scene(sec,sample(b.frames,sec).players,id('ZywOo'),empty)
  assert.equal(scene.decision?.cue_id,'c335')
  assert.equal(scene.subject,c.steamid)
  assert.ok(scene.roles.has(c.steamid))
  assert.notEqual(scene.roles.get(empty.steamid),'caller')
})

test('a long story leaves the living speakers and every concurrent fight in the shot',()=>{
  const pos=(steamid:string,team:string,alive=true)=>({steamid,team,alive,x:10,y:20,place:'Shop'}) as Position
  const players=[pos('hero','T'),pos('caller','T'),pos('other','T'),pos('victim','CT'),pos('enemy','CT'),pos('dead','T',false)]
  const makeCue=(steamid:string,t:number)=>({cue_id:steamid,team:'T',steamid,keep:true,
    raw_text:'One market',zh_text:'',tactical_note:'other',match_start_sec:t,match_end_sec:t+1.5}) as Cue
  const call={...makeCue('caller',1),evidence_steamids:['victim']}
  const praise={...makeCue('dead',10),raw_text:'Nice job!'}
  const events=[{type:'kill',sec:5,actor_steamid:'hero',victim_steamid:'victim'},
    {type:'hurt',sec:5,actor_steamid:'enemy',victim_steamid:'other'}] as MatchEvent[]
  const hook={hook_id:'h1',match_start_sec:0,match_end_sec:15,score:1,evidence:{action:'kill',action_sec:5,decision:'caller'}}
  const bundle={match:{map_name:'de_mirage',players:[]}} as unknown as Bundle
  const frames=[0,1,5,10].map(sec=>({sec,players,round_num:1,tick:sec*64}))
  const d=new Director(frames, [call,praise], events, [hook as never], bundle,maps.de_mirage)
  assert.ok(d.scene(4.9,players,'hero').links.some(l=>l.kind==='engage'))
  const combat=d.scene(5.1,players,'hero',makeCue('other',5),['caller'])
  for(const id of ['caller','victim','other','enemy','hero'])assert.ok(combat.roles.has(id))
  const quiet=d.scene(10.1,players,'hero',praise)
  assert.equal(quiet.subject,'hero')
  assert.equal(quiet.roles.has('dead'),false)
  assert.equal(quiet.roles.has('victim'),false)
  assert.deepEqual(quiet.links,[])
})

test('a dead caller and historical frag coordinates have no camera weight after impact',()=>{
  const camera=(graveX:number)=>{
    const frames=Array.from({length:41},(_,i)=>{
      const sec=i/4
      return {sec,round_num:1,players:[
        {steamid:'hero',alive:true,team:'T',x:0,y:0},
        {steamid:'enemy',alive:true,team:'CT',x:100,y:0},
        {steamid:'mate',alive:sec<5,team:'T',x:graveX,y:3000},
      ]}
    }) as Frame[]
    const cue={cue_id:'spectating',steamid:'mate',team:'T',keep:true,raw_text:'Nice!',
      match_start_sec:5.3,match_end_sec:10} as Cue
    const frag={type:'kill',sec:5,actor_steamid:'enemy',victim_steamid:'mate',
      actor_pos:[100,0,0],victim_pos:[graveX,3000,0]} as MatchEvent
    const bundle={match:{map_name:'de_mirage',players:[]}} as unknown as Bundle
    return new Director(frames,[cue],[frag],[],bundle,maps.de_mirage).camera(7,'hero',1280,720,1)
  }
  assert.deepEqual(camera(-3000),camera(3000))
})
