import type {Bundle, Cue, Frame, Hook, MatchEvent, Position} from './types';
import {lastAt, project, type MapSpec} from './radar-map';
import {callTargets} from './call-targets';
import {cueStart, cueEnd, kept} from './cue-timing';

type Role = 'caller'|'target'|'focus'|'support'|'attacker'|'victim';
export type CaptionCue = Cue & {partner_steamids?:string[]};
interface EvidenceHook extends Hook {
  evidence?:{decision?:string;teammate?:string;action_sec?:number;action?:string;reaction?:string}
}
interface Story { hook:EvidenceHook; call:Cue; action:MatchEvent }
export interface StoryView {
  roles:Map<string,Role>; links:{from:string;to:string;kind:'call'|'engage'|'support'}[];
  subject?:string; decision?:Cue;
}
interface Shot { x:number; y:number; wide:number; tall:number; sec:number }
const clamp=(v:number,a:number,b:number)=>Math.max(a,Math.min(b,v));
const isCombat=(e:MatchEvent)=>e.type==='kill'||e.type==='hurt';
const hasDialogue=(c:CaptionCue)=>kept(c)&&Boolean([c.zh_text,c.raw_text,c.en_text].some(line=>line?.trim()));

/** Resolve from demo time, including after an arbitrary seek or an offline frame request. */
export class Director {
  private stories:Story[]=[];
  private cues:CaptionCue[];
  private evidence=new Map<string,string[]>();
  private combat:MatchEvent[];
  private focusId?:string;
  private shots:Shot[]=[];
  private longestCue=0;

  constructor(private frames:Frame[],cues:CaptionCue[],events:MatchEvent[],
              hooks:EvidenceHook[],bundle:Bundle,private spec:MapSpec) {
    this.cues=cues.filter(hasDialogue).sort((a,b)=>cueStart(a)-cueStart(b));
    this.combat=events.filter(isCombat);
    const names=new Map(bundle.match.players.map(p=>[p.steamid,[p.raw_name,p.display_name].filter(Boolean)]));
    for(const c of this.cues){
      this.longestCue=Math.max(this.longestCue,cueEnd(c)-cueStart(c));
      this.evidence.set(c.cue_id,callTargets(c,this.frames,names,bundle.match.map_name));
    }
    for(const hook of hooks){
      const ev=hook.evidence,call=this.cues.find(c=>c.cue_id===ev?.decision);
      if(!call || ev?.action!=='kill' || ev.action_sec===undefined)continue;
      const ids=this.evidence.get(call.cue_id)??[];
      const matched=this.combat.filter(e=>e.type==='kill' && Math.abs(e.sec-ev.action_sec!)<=.00051
        && !!e.victim_steamid && ids.includes(e.victim_steamid) && e.actor_steamid);
      if(matched.length===1)this.stories.push({hook,call,action:matched[0]});
    }
    this.stories.sort((a,b)=>Number(b.hook.hook_id===bundle.selectedHookId)-Number(a.hook.hook_id===bundle.selectedHookId)||b.hook.score-a.hook.score);
  }

  private fights(sec:number,future=0) {
    const last=lastAt(this.combat,sec+future,e=>e.sec);
    const first=lastAt(this.combat,sec-2.2-1e-6,e=>e.sec)+1;
    return this.combat.slice(first,last+1);
  }

  scene(sec:number,players:Position[],focus?:string,audit?:CaptionCue|null,speaking:Iterable<string>=[]):StoryView {
    const roles=new Map<string,Role>(),links:StoryView['links']=[];
    const visibleFights=this.fights(sec,.15);
    const fights=visibleFights.filter(e=>e.sec<=sec);
    // A kill tick can precede the next 4 Hz hp/alive sample.
    const killed=new Set(fights.filter(e=>e.type==='kill').map(e=>e.victim_steamid));
    const live=new Map(players.filter(p=>p.alive&&!killed.has(p.steamid)).map(p=>[p.steamid,p]));
    const hero=focus&&live.has(focus)?focus:undefined;
    if(hero)roles.set(hero,'focus');
    const active:CaptionCue[]=[];
    for(let i=lastAt(this.cues,sec,cueStart);i>=0 && cueStart(this.cues[i])>=sec-this.longestCue;i--){
      const c=this.cues[i];
      if(sec<cueEnd(c))active.push(c);
    }
    const story=this.stories.find(s=>(!focus||s.action.actor_steamid===focus)
      && sec>=Math.max(s.hook.match_start_sec,cueStart(s.call),s.action.sec-1.4)
      && sec<Math.min(s.hook.match_end_sec,s.action.sec+.3));
    const cue=(audit&&hasDialogue(audit)?audit:undefined)??active[0]??story?.call;
    for(const id of [...active.map(c=>c.steamid),...speaking]){
      if(live.has(id)&&!roles.has(id))roles.set(id,'caller');
    }
    if(cue){
      const speaker=cue.steamid;
      if(live.has(speaker))roles.set(speaker,speaker===hero?'focus':'caller');
      for(const id of this.evidence.get(cue.cue_id)??[]){
        if(!live.has(id)||live.get(id)?.team===cue.team)continue;
        roles.set(id,'target');
        if(live.has(speaker))links.push({from:speaker,to:id,kind:'call'});
      }
      for(const id of cue.partner_steamids??[]){
        if(id===speaker || live.get(id)?.team!==cue.team)continue;
        if(!roles.has(id))roles.set(id,'support');
        if(live.has(speaker))links.push({from:speaker,to:id,kind:'support'});
      }
      if(story && cue===story.call && live.has(story.action.victim_steamid!) && live.has(story.action.actor_steamid!)){
        links.push({from:story.action.victim_steamid!,to:story.action.actor_steamid!,kind:'engage'});
      }
    }
    // Every simultaneous exchange counts even if narration is an unrelated reply.
    for(const e of visibleFights){
      if(e.actor_steamid)roles.set(e.actor_steamid,'attacker');
      if(e.victim_steamid)roles.set(e.victim_steamid,'victim');
    }
    const subject=[cue?.steamid,story?.action.actor_steamid,...fights.map(e=>e.actor_steamid).reverse(),
      hero,...roles.keys(),...live.keys()].find(id=>id&&live.has(id));
    if(subject&&!roles.has(subject))roles.set(subject,'focus');
    return {roles,links,subject,decision:cue};
  }

  private aim(frame:Frame,focus?:string):Shot {
    const scene=this.scene(frame.sec,frame.players,focus);
    const subject=frame.players.find(p=>p.steamid===scene.subject);
    const fights=this.fights(frame.sec,1.4),engaged=new Set<string>();
    const points:[number,number][]=[];
    const combatants=new Map(frame.players.map(p=>[p.steamid,p]));
    const killed=new Set(fights.filter(e=>e.type==='kill' && e.sec<=frame.sec).map(e=>e.victim_steamid));
    for(const e of fights){
      for(const [id,pos] of [[e.actor_steamid,e.actor_pos],[e.victim_steamid,e.victim_pos]] as const){
        if(!id)continue;
        const player=combatants.get(id);
        if(player?.alive&&!killed.has(id)){
          engaged.add(id);
          if(e.sec>=frame.sec-.15 && pos)points.push(project(this.spec,pos[0],pos[1]));
          else points.push(project(this.spec,player.x,player.y));
        } else if(e.type==='kill'&&id===e.victim_steamid&&Math.abs(frame.sec-e.sec)<=.15&&pos){
          // Preserve the impact endpoint itself. A historical corpse must never
          // continue to pull the shot while a spectator speaks over new action.
          points.push(project(this.spec,pos[0],pos[1]));
        }
      }
    }
    const [l,t,r,b]=this.spec.bounds,span=Math.max(r-l,b-t);
    const anchors=points.length?[...points]:subject?[project(this.spec,subject.x,subject.y)]:[];
    const live=frame.players.filter(p=>p.alive&&!killed.has(p.steamid));
    for(const p of live){
      const pt=project(this.spec,p.x,p.y);
      // Retain everyone in the local fight, including a silent defender before
      // a kill enters the look-ahead. Only isolated bystanders lose camera weight.
      const radius=span*(scene.roles.has(p.steamid)?.48:.32);
      if(engaged.has(p.steamid)||!anchors.length||anchors.some(a=>Math.hypot(a[0]-pt[0],a[1]-pt[1])<=radius))
        points.push(pt);
    }
    if(!points.length)return {sec:frame.sec,x:(l+r)/2,y:(t+b)/2,wide:0,tall:0};
    const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
    const minX=Math.min(...xs),maxX=Math.max(...xs),minY=Math.min(...ys),maxY=Math.max(...ys);
    return {sec:frame.sec,x:(minX+maxX)/2,y:(minY+maxY)/2,wide:maxX-minX,tall:maxY-minY};
  }

  private solve(focus?:string){
    this.focusId=focus;
    const keys=this.frames.map(f=>this.aim(f,focus));
    this.shots=keys.map((k,i)=>{
      let x=0,y=0,wide=0,tall=0,total=0;
      let from=i;while(from>0&&k.sec-keys[from-1].sec<=1.65)from--;
      for(let j=from;j<keys.length&&keys[j].sec-k.sec<=1.65;j++){
        const n=keys[j],delta=n.sec-k.sec,weight=Math.exp(-.5*(delta/.51)**2);
        x+=n.x*weight;y+=n.y*weight;wide+=n.wide*weight;tall+=n.tall*weight;total+=weight;
      }
      x/=total;y/=total;
      // Keep the unsmoothed engagement within the smoothed shot.
      return {sec:k.sec,x,y,wide:Math.max(wide/total,k.wide+2*Math.abs(x-k.x)),
        tall:Math.max(tall/total,k.tall+2*Math.abs(y-k.y))};
    });
  }

  camera(sec:number,focus:string|undefined,width:number,height:number,fit:number,centerY=.45){
    if(!this.shots.length||focus!==this.focusId)this.solve(focus);
    const i=Math.max(0,lastAt(this.shots,sec,s=>s.sec));
    const [l,t,r,b]=this.spec.bounds;
    const a=this.shots[i]??{sec,x:(l+r)/2,y:(t+b)/2,wide:0,tall:0},n=this.shots[i+1]??a;
    const u=clamp((sec-a.sec)/Math.max(.001,n.sec-a.sec),0,1);
    const lerp=(p:number,q:number)=>p+(q-p)*u;
    const sx=lerp(a.wide,n.wide),sy=lerp(a.tall,n.tall);
    const top=Math.min(84,height*.16),bottom=Math.min(158,height*.29);
    const usableHeight=2*Math.min(height*centerY-top,height*(1-centerY)-bottom);
    const zoom=clamp(Math.min(width*.82/(fit*(sx+33)),usableHeight/(fit*(sy+26))),1.15,2.45);
    return {x:lerp(a.x,n.x),y:lerp(a.y,n.y),zoom};
  }
}
