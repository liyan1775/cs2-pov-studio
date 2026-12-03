import './style.css'
import { loadFolder,loadSample } from './bundle'
import { roundAudio, VoiceMixer } from './audio'
import { cueStart, cueEnd, kept } from './cue-timing'
import { checkCleanCaption } from './clean-captions'
import { Radar, type RadarOptions } from './radar'
import { startRecording,saveRecording,type Recording } from './export'
import { Intel,hasAudit } from './intel'
import { el,select,input,icon,clock,preciseClock,esc,announce } from './ui'
import type { Bundle,Cue,Position,Round } from './types'

const canvas=el<HTMLCanvasElement>('radar'),radar=new Radar(canvas),mixer=new VoiceMixer()
const intel=new Intel((sec,play,audit)=>{if(!recording&&!working){seek(sec,audit);if(play)void startPlay()}})
const dialog=el<HTMLDialogElement>('export-dialog')
let bundle:Bundle, round:Round, sec=0, playing=false, rate=1, anchor=0, wall=0
let source='mirage', focus='', follow=false, muted=false, locked:Cue|undefined
let camera:'director'|'overview'='director'
let loading=0, working=false, playRequest=0, recording:Recording|undefined, stopAt=0
let playbackEnd=0
let lastHud='', lastUi=-1
let utterances:Bundle['tracks'][number]['utterances']=[]
const opt=(value:string,label:string)=>new Option(label,value)
const roundLength=()=>playbackEnd-round.start_sec
const rel=(t:number)=>t-round.start_sec
const report=(err:unknown)=>announce(err instanceof Error?err.message:String(err))
function stop(){
  ++playRequest;playing=false
  if(round)mixer.sync(sec,false,rate,round.round_num,select('listen').value)
  playState()
}
function playState(){
  const b=el('play')
  b.innerHTML=icon(playing?'pause':'play');b.setAttribute('aria-label',playing?'暂停回合':'播放回合')
  el('hero-play').innerHTML=icon(playing?'pause':'play')+'<span>'+(playing?'暂停回合':'播放回合')+'</span>'
}
function seek(time:number,audit?:Cue){
  radar.seek()
  stop();sec=Math.max(round.start_sec,Math.min(playbackEnd,time));locked=audit
  if(audit){
    radar.resetView()
    setFocus(focus,false);select('floor').value='auto'
  }
  anchor=sec;wall=performance.now();lastUi=-1
}
async function startPlay(){
  if(!bundle||working)return
  const token=++playRequest
  try{
    await mixer.unlock();await mixer.prepare(round.round_num)
    if(token!==playRequest)return
    if(sec>=playbackEnd)sec=round.start_sec
    locked=undefined;anchor=sec;wall=performance.now();playing=true;playState()
  }catch(error){if(token===playRequest){stop();report(error)}}
}
function toggle(){if(recording||working||!round)return;if(playing)stop();else void startPlay()}
function changeTime(t:number){if(!round||recording)return;const resume=playing;seek(t);if(resume)void startPlay()}
function setFocus(id:string,on:boolean){
  focus=id;follow=on
  const name=bundle.match.players.find(p=>p.steamid===id)?.display_name||id
  const btn=el('follow');btn.setAttribute('aria-pressed',String(on));btn.title='跟随 '+name
  btn.querySelector('span')!.textContent=on?'跟随 '+name:'跟随主角';lastHud=''
}
function hud(players:Position[]){
  const grouped=['T','CT'].map(team=>players.filter(p=>p.team===team))
  const nameMap=new Map(bundle.match.players.map(p=>[p.steamid,p.display_name||p.raw_name]))
  const rows:Position[]=[]
  for(let n=0;n<Math.max(...grouped.map(g=>g.length));n++)for(const g of grouped)if(g[n])rows.push(g[n])
  const html=rows.map(p=>'<button title="跟随 '+esc(nameMap.get(p.steamid))+'" data-id="'+esc(p.steamid)+'" class="player '+(!p.alive?'dead ':'')+(p.steamid===focus?'focus':'')+'"><i class="dot '+(p.team==='T'?'t':'ct')+'"></i><b>'+esc(nameMap.get(p.steamid)||p.steamid)+'</b><small>'+esc((p.weapon||'').replace(/^weapon_/,''))+'</small><span class="hp" style="--hp:'+Math.min(100,Math.max(0,p.hp||0))+'%">'+(p.alive?p.hp:'OUT')+'</span></button>').join('')
  if(lastHud!==html){el('roster').innerHTML=html;lastHud=html}
  el('alive').textContent='存活　T '+grouped[0].filter(p=>p.alive).length+' · CT '+grouped[1].filter(p=>p.alive).length
}
function paint(now:number){
  if(round){
    if(playing){
      const end=recording?stopAt:playbackEnd
      sec=Math.min(end,anchor+(now-wall)/1000*rate)
      if(sec>=end){stop();if(recording)void finishClip()}
    }
    const listen=select('listen').value
    mixer.sync(sec,playing,rate,round.round_num,listen)
    const active=intel.cues.filter(c=>kept(c)&&cueStart(c)<=sec&&sec<cueEnd(c))
    const audible=(id:string,team:string)=>listen==='all'||listen===id||listen===team
    const spoken=playing&&!muted?utterances.filter(u=>u.match_start_sec<=sec&&sec<u.match_end_sec&&audible(u.steamid,u.team)).map(u=>u.steamid):[]
    const hook=intel.update(sec,active.at(-1),locked)
    const positions=radar.draw(sec,{camera,layer:select('floor').value as RadarOptions['layer'],focus,follow:follow?focus:undefined,cues:active,speaking:spoken,hook,audit:locked||active.find(hasAudit)})
    if(recording){
      try{radar.visibleCaptions.forEach(checkCleanCaption)}
      catch(error){
        recording.cancel();recording=undefined;stop();restoreClip();report(error);return
      }
    }
    if(lastUi<0||now-lastUi>80){lastUi=now;input('scrub').value=String(rel(sec));el('elapsed').textContent=preciseClock(rel(sec));input('scrub').style.setProperty('--progress',(rel(sec)/Math.max(.001,roundLength())*100)+'%')
      hud(positions);if(recording)el('export').textContent='取消录制 · '+Math.ceil(stopAt-sec)+'s'
    }
  }
}
function draw(now:number){
  paint(now)
  requestAnimationFrame(draw)
}
function makeTimeline(){
  const length=Math.max(.001,roundLength()),bands=95
  const heights=Array.from({length:bands},(_,i)=>{
    const time=round.start_sec+length*(i+.5)/bands
    const active=utterances.filter(u=>u.match_start_sec<=time&&time<u.match_end_sec)
    return active.length?Math.max(3,Math.min(15,Math.round(19+Math.max(...active.map(u=>u.rms_db||-20))*.35))):2
  })
  el('timeline-bg').innerHTML=heights.map(h=>'<i style="height:'+h+'px"></i>').join('')
  const markers=[...intel.hooks.map(h=>({time:h.match_start_sec,title:h.title,audit:undefined as Cue|undefined})),...intel.audits.map(c=>({time:cueStart(c),title:c.fact_check!.claim,audit:c}))]
  el('markers').replaceChildren(...markers.map(m=>{
    const b=document.createElement('button');b.className='marker'+(m.audit?' audit-pin':'')
    b.style.left=Math.min(100,Math.max(0,rel(m.time)/length*100))+'%';b.title=clock(rel(m.time))+' '+m.title;b.ariaLabel=b.title
    b.onclick=()=>{if(!recording){seek(m.time,m.audit);if(!m.audit)void startPlay()}};return b
  }))
}
function applyRound(r:Round){
  round=r
  // Teams often talk after the win condition and before the next freeze time.
  const official=(r.official_end_tick||0)/bundle.match.tickrate
  playbackEnd=Math.max(r.end_sec,official)
  for(const frame of bundle.frames)if(frame.round_num===r.round_num)playbackEnd=Math.max(playbackEnd,frame.sec)
  for(const event of bundle.events)if(event.round_num===r.round_num)playbackEnd=Math.max(playbackEnd,event.sec)
  for(const cue of bundle.cues)if(cue.round_num===r.round_num&&kept(cue))playbackEnd=Math.max(playbackEnd,cueEnd(cue))
  for(const hook of bundle.hooks)if(hook.round_num===r.round_num)playbackEnd=Math.max(playbackEnd,hook.match_end_sec)
  const next=bundle.rounds[bundle.rounds.indexOf(r)+1]
  if(next)playbackEnd=Math.min(playbackEnd,next.start_sec)
  seek(r.start_sec);radar.setRound(r.round_num);radar.resetView()
  select('round').value=String(r.round_num);intel.setRound(bundle,r)
  utterances=roundAudio(bundle,r.round_num).flatMap(group=>group.utterances)
  input('scrub').max=String(roundLength());el('duration').textContent=clock(roundLength())
  el('score').innerHTML='<b>T '+esc(r.score_t_before)+'</b>　:　<b>'+esc(r.score_ct_before)+' CT</b>'
  setFocus(bundle.focusSteamid||intel.cues.find(c=>c.keep!==false)?.steamid||r.t_team_players?.[0]||bundle.match.players[0]?.steamid||'',false)
  makeTimeline()
}
async function load(pending:Promise<Bundle>,key:string){
  const token=++loading;stop();working=true
  announce('正在打开本地战局…')
  try{
    const next=await pending
    if(token!==loading)return
    bundle=next;source=key;radar.setBundle(next);mixer.setBundle(next)
    const map=next.match.map_name.replace(/^de_/,'').toLowerCase()
    el('hero').style.setProperty('--scene',['mirage','anubis'].includes(map)?'url("/scenes/'+map+'.jpg")':'linear-gradient(120deg,#22282b,#454139)')
    el('hero').classList.toggle('radar-cover',!['mirage','anubis'].includes(map))
    if(['nuke','ancient','vertigo','train','dust2','inferno'].includes(map))el('hero').style.setProperty('--scene','url("/radars/de_'+map+'.png")')
    el('map-title').textContent=map.toUpperCase()
    const opening=next.hooks.find(h=>h.hook_id===next.selectedHookId)
    const protagonist=next.match.players.find(p=>p.steamid===next.focusSteamid)
    const openingName=opening?[protagonist?.display_name,'R'+opening.round_num,opening.title.replace(/^队内配合\s*·\s*/,'')].filter(Boolean).join(' · '):next.match.match_id
    el('story-title').textContent=key==='mirage'?'荒漠迷城 · B 区双线夹击':key==='anubis'?'阿努比斯 · B 区假拆残局':openingName
    el('source-detail').textContent=key!=='import'||next.match.match_id?.startsWith('studio-reenactment-')?'编排回放 · 合成配音':'本地比赛回放'
    el('source-tag').textContent=key==='import'?'已导入战局':'示例战局'
    el('opening-hook').hidden=!opening
    select('sample').querySelector('[value="import"]')?.remove()
    if(key==='import')select('sample').append(opt('import','本地比赛'))
    select('sample').value=key
    select('round').replaceChildren(...next.rounds.map(r=>opt(String(r.round_num),'回合 '+String(r.round_num).padStart(2,'0'))))
    select('listen').replaceChildren(opt('all','全部语音'),opt('T','只听 T 队'),opt('CT','只听 CT 队'),...next.tracks.filter(t=>t.utterances.length).map(t=>opt(t.steamid,'独奏 · '+t.display_name)))
    el('floor-label').hidden=!['nuke','vertigo','train'].includes(map);select('floor').value='auto'
    applyRound(next.rounds[0]);announce('')
  }catch(error){if(token===loading){select('sample').value=source;report(error)}}
  finally{if(token===loading)working=false}
}
el('import').onclick=()=>{if(!recording)input('folder').click()}
input('folder').onchange=()=>{const files=Array.from(input('folder').files||[]);input('folder').value='';if(files.length)void load(loadFolder(files),'import')}
select('sample').onchange=()=>{const key=select('sample').value as 'mirage'|'anubis';void load(loadSample(key),key)}
select('round').onchange=()=>{const r=bundle.rounds.find(r=>r.round_num===Number(select('round').value));if(r)applyRound(r)}
el('play').onclick=toggle
el('hero-play').onclick=toggle
el('opening-hook').onclick=()=>{
  if(working||recording||!bundle)return
  const opening=bundle.hooks.find(h=>h.hook_id===bundle.selectedHookId)
  const r=opening&&bundle.rounds.find(r=>r.round_num===opening.round_num)
  if(opening&&r){applyRound(r);setCamera('director');seek(opening.match_start_sec);void startPlay()}
}
el('back').onclick=()=>changeTime(sec-5);el('next').onclick=()=>changeTime(sec+5)
input('scrub').oninput=()=>{if(round)changeTime(round.start_sec+Number(input('scrub').value))}
select('rate').onchange=()=>{anchor=sec;wall=performance.now();rate=parseFloat(select('rate').value)}
el('mute').onclick=()=>{muted=!muted;mixer.setVolume(muted?0:1);el('mute').innerHTML=icon(muted?'mute':'volume');el('mute').ariaLabel=muted?'取消静音':'静音';el('mute').title=el('mute').ariaLabel!}
el('follow').onclick=()=>{if(bundle)setFocus(focus,!follow)}
el('roster').onclick=e=>{const b=(e.target as HTMLElement).closest<HTMLElement>('[data-id]');if(b&&!recording)setFocus(b.dataset.id!,true)}
function setCamera(mode:typeof camera){
  camera=mode
  el('director').setAttribute('aria-pressed',String(mode==='director'))
  el('overview').setAttribute('aria-pressed',String(mode==='overview'))
  if(bundle){setFocus(focus,false);radar.resetView()}
}
el('director').onclick=()=>setCamera('director')
el('overview').onclick=()=>setCamera('overview')
el('minus').onclick=()=>radar.zoomBy(1/1.25);el('plus').onclick=()=>radar.zoomBy(1.25)
el('reset-view').onclick=()=>{if(bundle){setFocus(focus,false);radar.resetView()}}
el('full').onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await el('theater').requestFullscreen()}catch(e){report(e)}}
document.addEventListener('keydown',e=>{
  if(e.code==='Space'&&!e.repeat&&!dialog.open&&!(e.target as HTMLElement).closest('button,input,select,textarea,summary')){e.preventDefault();toggle()}
})
function fillRange(start:number,end:number){
  input('clip-start').value=String(Number(rel(start).toFixed(6)));input('clip-end').value=String(Number(rel(end).toFixed(6)))
}
function chooseRange(){
  const i=Number(select('clip-select').value),hook=intel.hooks[i]
  if(select('clip-select').value==='custom')return
  if(hook)fillRange(Math.max(round.start_sec,hook.match_start_sec),Math.min(playbackEnd,hook.match_end_sec));else fillRange(round.start_sec,playbackEnd)
}
function lockControls(on:boolean){
  for(const id of ['sample','round','play','hero-play','opening-hook','rate','scrub','listen','mute','back','next','import','floor','follow','director','overview','reset-view','plus','minus']){
    (el(id) as HTMLButtonElement).disabled=on
  }
}
let clipBefore:{time:number;rate:number;audit?:Cue}|undefined
function restoreClip(){
  const before=clipBefore;clipBefore=undefined;lockControls(false)
  if(before){rate=before.rate;seek(before.time,before.audit)}
  el('export').innerHTML=icon('download')+'导出短片'
}
async function finishClip(){
  const job=recording;if(!job)return
  recording=undefined
  try{const blob=await job.finish();saveRecording(blob,bundle.match.map_name+'-R'+round.round_num+'-'+input('clip-start').value+'-'+input('clip-end').value+'.webm');announce('短片已生成，请在浏览器下载记录中打开。')}
  catch(error){report(error)}finally{restoreClip()}
}
el('export').onclick=()=>{
  if(recording){stop();recording.cancel();recording=undefined;restoreClip();announce('已取消录制。');return}
  if(!round||working||clipBefore)return
  stop();el('clip-error').textContent=''
  select('clip-select').replaceChildren(opt('-1','整个回合'),...intel.hooks.map((h,i)=>opt(String(i),h.title)),opt('custom','自定义片段'))
  chooseRange();dialog.showModal()
}
select('clip-select').onchange=chooseRange
for(const id of ['clip-start','clip-end'])input(id).oninput=()=>{select('clip-select').value='custom'}
el('record').onclick=async()=>{
  const a=input('clip-start').valueAsNumber,b=input('clip-end').valueAsNumber
  if(!Number.isFinite(a)||!Number.isFinite(b)||a<0||b<=a||b>roundLength()+.00001){el('clip-error').textContent='请输入回合范围内的起点与终点，终点需晚于起点。';return}
  const btn=el<HTMLButtonElement>('record');btn.disabled=true
  try{
    await mixer.unlock();await mixer.prepare(round.round_num);if(!dialog.open)return
    clipBefore={time:sec,rate,audit:locked};seek(round.start_sec+a);rate=1;stopAt=round.start_sec+b
    paint(performance.now())
    radar.visibleCaptions.forEach(checkCleanCaption)
    recording=startRecording(canvas,mixer.stream);lockControls(true);dialog.close()
    anchor=sec;wall=performance.now();playing=true;playState()
    announce('正在实时录制，请保持影院在前台。')
  }catch(error){restoreClip();el('clip-error').textContent=error instanceof Error?error.message:String(error)}
  finally{btn.disabled=false}
}
document.addEventListener('visibilitychange',()=>{if(document.hidden&&playing){if(recording){recording.cancel();recording=undefined;restoreClip();announce('切换后台已取消本次录制，可重新导出。')}else stop()}})
window.addEventListener('pagehide',()=>{recording?.cancel();stop()})
requestAnimationFrame(draw)
void load(loadSample('mirage'),'mirage')
