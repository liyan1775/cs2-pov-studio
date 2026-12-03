import { cueStart, cueEnd, kept } from './cue-timing'
import type { Bundle, Cue, Hook, MatchEvent, Round } from './types'
import { el, esc, input, clock, preciseClock, icon, verdict } from './ui'

type Entry={start:number; title:string; detail:string; speaker:string; team?:string; tags:string[]; keywords:string; cue?:Cue; hook?:Hook}
const filters=['全部','关键指挥','报点打假','残局','击杀']
export function hasAudit(cue:Cue){
  const fact=cue.fact_check
  return kept(cue)&&!!fact?.claim?.trim()&&!!fact.truth?.trim()&&fact.verdict!=='not_applicable'
}
const topics=[['闪','闪光','flash','给闪'],['烟','烟雾','smoke'],['拆包','拆弹','defuse','拆除'],['残局','clutch','一打','1v'],['补枪','trade','交叉'],['误报','打假','假拆','审计','fact'],['击杀','kill','击倒']]
function matchText(entry:Entry,query:string){
  const text=[entry.title,entry.detail,entry.speaker,entry.keywords,...entry.tags].join(' ').toLowerCase()
  return query.trim().toLowerCase().split(/\s+/).every(word=>text.includes(word)||topics.some(group=>group.includes(word)&&group.some(term=>text.includes(term))))
}
export class Intel {
  cues:Cue[]=[]
  hooks:Hook[]=[]
  events:MatchEvent[]=[]
  audits:Cue[]=[]
  private entries:Entry[]=[]
  private shown:Entry[]=[]
  private filter='全部'
  private index=0
  private start=0
  private hook?:Hook
  private activeHook?:Hook
  private nowCue?:Cue
  private lastAudit?:Cue
  constructor(private jump:(sec:number,play:boolean,audit?:Cue)=>void){
    el('filters').innerHTML=filters.map(f=>'<button>'+f+'</button>').join('')
    el('filters').onclick=e=>{const b=(e.target as HTMLElement).closest('button');if(b){this.filter=b.textContent!;this.list()}}
    input('search').oninput=()=>this.list()
    el('feed').onclick=e=>{const b=(e.target as HTMLElement).closest<HTMLElement>('[data-row]');if(b){const row=this.shown[Number(b.dataset.row)];this.jump(row.start,true)}}
    el('hook-play').onclick=()=>{if(this.hook)this.jump(this.hook.match_start_sec,true)}
    el('audit-body').onclick=e=>{
      const button=(e.target as HTMLElement).closest('button')
      if(!button)return
      if(button.dataset.nav){this.index=(this.index+Number(button.dataset.nav)+this.audits.length)%this.audits.length;this.auditCard()}
      else if(this.audits[this.index]){const cue=this.audits[this.index];this.jump(cueStart(cue),false,cue)}
    }
  }
  setRound(bundle:Bundle,round:Round){
    this.start=round.start_sec
    const inRound=(v:{round_num:number})=>v.round_num===round.round_num
    this.cues=bundle.cues.filter(inRound)
    this.hooks=bundle.hooks.filter(inRound)
    this.events=bundle.events.filter(inRound)
    this.audits=this.cues.filter(hasAudit)
    this.nowCue=undefined;this.lastAudit=undefined;this.filter='全部';input('search').value=''
    const disputed=this.audits.findIndex(c=>['false','exaggerated'].includes(verdict(c.fact_check!.verdict)[0]))
    this.index=Math.max(0,disputed)
    this.entries=this.cues.filter(kept).map(c=>({start:cueStart(c),title:c.zh_text||'语音未附译文',detail:c.raw_text,speaker:c.speaker,team:c.team,keywords:[c.tactical_note,c.fact_check?.truth,c.fact_check?.claim].join(' '),tags:[...(c.importance==='key'?['关键指挥']:[]),...(hasAudit(c)?['报点打假']:[]),...(/残局|假拆|clutch/i.test(c.tactical_note+c.zh_text)?['残局']:[])],cue:c}))
    this.entries.push(...this.hooks.map(h=>({start:h.match_start_sec,title:h.title,detail:h.reason,speaker:'高光',tags:[/残局|假拆|clutch/i.test(h.title+h.reason)?'残局':'关键指挥'],keywords:'',hook:h})))
    this.entries.push(...this.events.filter(e=>e.type==='kill').map(e=>({start:e.sec,title:(e.actor_name||'未知选手')+' 击杀 '+(e.victim_name||'对手'),detail:[e.weapon,e.victim_place].filter(Boolean).join(' · '),tags:['击杀'],speaker:'击杀',team:e.actor_team,keywords:''})))
    const windows=this.hooks.filter(h=>/残局|假拆|clutch/i.test(h.title+h.reason))
    const frames=bundle.frames.filter(inRound)
    this.entries.sort((a,b)=>a.start-b.start)
    let frameIndex=-1
    for(const entry of this.entries){
      while(frameIndex+1<frames.length&&frames[frameIndex+1].sec<=entry.start)frameIndex++
      const alive=frames[frameIndex]?.players.filter(p=>p.alive)||[]
      const t=alive.filter(p=>p.team==='T').length,ct=alive.length-t
      const window=windows.find(h=>h.match_start_sec<=entry.start&&entry.start<=h.match_end_sec)
      if(window||(t===1&&ct>=1)||(ct===1&&t>=1)){
        if(!entry.tags.includes('残局'))entry.tags.push('残局')
        if(window)entry.keywords+=' '+window.title+' '+window.reason
      }
    }
    this.activeHook=undefined
    this.list();this.auditCard();this.detail(undefined,undefined)
  }
  private list(){
    this.shown=this.entries.filter(e=>(this.filter==='全部'||e.tags.includes(this.filter))&&matchText(e,input('search').value))
    for(const b of el('filters').querySelectorAll('button')){b.classList.toggle('selected',b.textContent===this.filter);b.setAttribute('aria-pressed',String(b.textContent===this.filter))}
    el('cue-count').textContent=this.shown.length+' 条'
    el('feed').innerHTML=this.shown.map((r,i)=>'<button class="feed-row" data-row="'+i+'"><time class="cue-time">'+clock(r.start-this.start)+'</time><div><strong class="'+(r.team==='CT'?'defender':'')+'">'+esc(r.speaker)+'</strong><p>'+esc(r.title)+'</p><small>'+esc(r.detail)+'</small></div>'+icon(r.cue?'wave':r.hook?'flag':'target')+'</button>').join('')||'<p class="empty">没有匹配的通讯或事件。</p>'
    this.highlight()
  }
  private highlight(){
    const feed=el('feed')
    let row:HTMLElement|undefined
    for(const b of feed.querySelectorAll<HTMLElement>('[data-row]')){
      const current=!!this.nowCue&&this.shown[Number(b.dataset.row)]?.cue===this.nowCue
      b.classList.toggle('current',current)
      if(current)row=b
    }
    if(row){
      const bounds=feed.getBoundingClientRect(),active=row.getBoundingClientRect()
      if(active.top<bounds.top||active.bottom>bounds.bottom)feed.scrollTop+=active.top-bounds.top-12
    }
  }
  private auditCard(){
    const c=this.audits[this.index],f=c?.fact_check,box=el('audit-body')
    if(!f){box.innerHTML='<p class="empty">本回合未附报点核验。</p>';return}
    const [kind,label]=verdict(f.verdict)
    box.innerHTML='<button class="audit-entry" title="定格核对站位"><div class="audit-top"><span class="pill '+kind+'">'+label+'</span><span class="audit-speaker">'+esc(c.speaker)+'</span><time class="audit-time">'+icon('pin')+preciseClock(cueStart(c)-this.start)+'</time></div><div class="evidence"><small>口报</small><span>'+esc(f.claim)+'</span></div><div class="evidence truth"><small>实测</small><strong>'+esc(f.truth)+'</strong></div></button><div class="audit-nav"><button class="locate">'+icon('focus')+'定格核对</button><div><button data-nav="-1" aria-label="上一条审计">‹</button><span>'+(this.index+1)+' / '+this.audits.length+'</span><button data-nav="1" aria-label="下一条审计">›</button></div></div>'
  }
  update(time:number,cue?:Cue,locked?:Cue){
    const hook=this.hooks.filter(h=>h.match_start_sec<=time&&time<h.match_end_sec).at(-1)
    if(hook!==this.activeHook||cue!==this.nowCue){this.activeHook=hook;this.detail(cue,hook);this.highlight()}
    const audit=locked||this.audits.find(c=>cueStart(c)<=time&&time<cueEnd(c))
    if(audit&&audit!==this.lastAudit){this.index=this.audits.indexOf(audit);this.auditCard()}
    this.lastAudit=audit
    return hook
  }
  private detail(cue?:Cue,hook?:Hook){
    this.nowCue=cue;this.hook=hook||this.hooks.find(h=>h.match_start_sec>=(cue?.match_start_sec??0))||this.hooks.at(-1)
    el('hook-title').textContent=this.hook?.title||(cue?.tactical_note?'当前沟通':'回合解读')
    const note=cue?.tactical_note
    const reason=hook?.reason
    el('hook-reason').textContent=(note&&/[\u3400-\u9fff]/.test(note)?note:reason||note)||this.hook?.reason||'本回合未附战术注释，可在通讯记录中定位发言和击杀。'
    el('hook-play').hidden=!this.hook
    el('hook-range').textContent=this.hook?clock(this.hook.match_start_sec-this.start)+' – '+clock(this.hook.match_end_sec-this.start):''
  }
}
