import type {Bundle, Cue, Frame, Hook, MatchEvent, Position} from './types';
import {lastAt, project, type MapSpec} from './radar-map';

type Role = 'caller'|'target'|'focus'|'support'|'attacker'|'victim';
export type CaptionCue = Cue & {evidence_steamids?:string[]; partner_steamids?:string[]};
interface EvidenceHook extends Hook {
  evidence?:{decision?:string;teammate?:string;action_sec?:number;action?:string;reaction?:string}
}
interface Story {
  hook:EvidenceHook; call:Cue; action:MatchEvent; enemy:string;
}
export interface StoryView {
  roles:Map<string,Role>; links:{from:string;to:string;kind:'call'|'engage'|'support'}[];
  subject?:string; decision?:Cue;
}
interface Shot { x:number; y:number; wide:number; tall:number; sec:number }
const clamp=(v:number,a:number,b:number)=>Math.max(a,Math.min(b,v));
const named=(text:string,name:string)=>!!name && new RegExp('(^|[^a-z0-9_])'+
  name.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'(?=$|[^a-z0-9_])','i').test(text);

/** Shots are solved once on the demo clock. Seeking, pausing and offline rendering
 * all evaluate the same continuous camera path, independent of the last draw. */
export class Director {
  private stories:Story[]=[];
  private focusId?:string;
  private shots:Shot[]=[];
  private names:Map<string,string>;
  private preferred?:string;

  constructor(private frames:Frame[],private cues:CaptionCue[],private events:MatchEvent[],
              hooks:EvidenceHook[],bundle:Bundle,private spec:MapSpec) {
    this.names=new Map(bundle.match.players.map(p=>[p.steamid,p.display_name||p.raw_name]));
    this.preferred=(bundle as Bundle & {selectedHookId?:string}).selectedHookId;
    for(const hook of hooks){
      const ev=hook.evidence;
      const call=cues.find(c=>c.cue_id===ev?.decision&&c.keep!==false);
      if(!call || ev?.action!=='kill' || ev.action_sec===undefined)continue;
      const matched=events.filter(e=>{
        if(e.type!=='kill'||Math.abs(e.sec-ev.action_sec!)>.00051||!e.victim_steamid||!e.actor_steamid)return false;
        const name=this.names.get(e.victim_steamid)||e.victim_name||'';
        return call.evidence_steamids?.includes(e.victim_steamid) ||
          (call.fact_check?.verdict==='accurate'&&named(call.fact_check.truth,name));
      });
      // Never assign a simultaneous frag to a guessed speaker or victim.
      if(matched.length!==1)continue;
      const action=matched[0],enemy=action.victim_steamid!;
      this.stories.push({hook,call,action,enemy});
    }
    this.stories.sort((a,b)=>Number(b.hook.hook_id===this.preferred)-Number(a.hook.hook_id===this.preferred)||b.hook.score-a.hook.score);
  }

  scene(sec:number,players:Position[],focus?:string,audit?:CaptionCue|null):StoryView {
    const roles=new Map<string,Role>(),links:StoryView['links']=[];
    const live=players.filter(p=>p.alive);
    const story=this.stories.find(s=>s.hook.match_start_sec<=sec&&sec<s.hook.match_end_sec&&
      (!focus||s.action.actor_steamid===focus));
    if(story && (!audit||audit.cue_id===story.call.cue_id)){
      const hero=story.action.actor_steamid!,caller=story.call.steamid,enemy=story.enemy;
      roles.set(hero,'focus');roles.set(caller,'caller');
      if(sec>=story.call.match_start_sec){
        roles.set(enemy,'target');
        if(sec<story.action.sec+.3){
          links.push({from:caller,to:enemy,kind:'call'},{from:enemy,to:hero,kind:'engage'});
        }
      }
      return {roles,links,subject:hero,decision:sec>=story.call.match_start_sec?story.call:undefined};
    }
    let cue=audit;
    if(!cue){
      let i=lastAt(this.cues,sec,c=>c.match_start_sec);
      while(i>=0 && sec-this.cues[i].match_end_sec<1.55){
        const c=this.cues[i--];
        if(c.keep!==false && (c.zh_text||c.raw_text||c.partner_steamids?.length)){cue=c;break;}
      }
    }
    const hero=live.find(p=>p.steamid===focus);
    if(hero)roles.set(hero.steamid,'focus');
    if(cue){
      const speaker=cue.steamid, fact=cue.fact_check;
      roles.set(speaker,speaker===hero?.steamid?'focus':'caller');
      const targets=cue.evidence_steamids?.length ? cue.evidence_steamids :
        live.filter(p=>p.team!==cue.team&&fact?.truth&&fact.verdict!=='uncertain'&&
          fact.verdict!=='not_applicable'&&named(fact.truth,this.names.get(p.steamid)||'')).map(p=>p.steamid);
      for(const id of targets.slice(0,2)){
        roles.set(id,'target');links.push({from:speaker,to:id,kind:'call'});
      }
      const helpers=cue.partner_steamids??live.filter(p=>p.team===cue.team&&p.steamid!==speaker&&
        named(cue.tactical_note||'',this.names.get(p.steamid)||'')).map(p=>p.steamid);
      for(const id of helpers.slice(0,2)){
        if(!roles.has(id))roles.set(id,'support');
        links.push({from:speaker,to:id,kind:'support'});
      }
    }
    if(!cue || roles.size<2){
      const idx=lastAt(this.events,sec,e=>e.sec);
      for(let i=idx;i>=0&&sec-this.events[i].sec<2.2;i--){
        const e=this.events[i];
        if(!['kill','hurt','weapon_fire_burst'].includes(e.type)||!e.actor_steamid)continue;
        if(!roles.has(e.actor_steamid))roles.set(e.actor_steamid,'attacker');
        if(e.victim_steamid&&!roles.has(e.victim_steamid))roles.set(e.victim_steamid,'victim');
        break;
      }
    }
    const attacker=players.find(p=>roles.get(p.steamid)==='attacker');
    const subject=cue?.steamid??attacker?.steamid??hero?.steamid??[...roles.keys()][0]??live[0]?.steamid;
    if(subject&&!roles.has(subject))roles.set(subject,'focus');
    return {roles,links,subject,decision:cue??undefined};
  }

  private aim(frame:Frame,focus?:string):Shot {
    const story=this.scene(frame.sec,frame.players,focus);
    const subject=frame.players.find(p=>p.steamid===story.subject);
    let actors=frame.players.filter(p=>story.roles.has(p.steamid));
    if(subject && actors.length<2){
      // Include nearby moving teammates in quiet moments rather than framing empty geometry.
      const near=frame.players.filter(p=>p.alive&&p.steamid!==subject.steamid)
        .map(p=>({p,d:Math.hypot(p.x-subject.x,p.y-subject.y)}))
        .filter(v=>v.d<950).sort((a,b)=>a.d-b.d).slice(0,2);
      actors=[subject,...near.map(n=>n.p)];
    }
    // Remote reports may originate across the map. Keep the actual engagement in frame.
    const combat=actors.find(p=>story.roles.get(p.steamid)==='target'||story.roles.get(p.steamid)==='victim')??subject;
    if(combat)actors=actors.filter(p=>Math.hypot(p.x-combat.x,p.y-combat.y)<1900);
    const points=actors.map(p=>project(this.spec,p.x,p.y));
    if(!points.length){
      const [l,t,r,b]=this.spec.bounds;
      return {sec:frame.sec,x:(l+r)/2,y:(t+b)/2,wide:0,tall:0};
    }
    const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
    const minX=Math.min(...xs),maxX=Math.max(...xs),minY=Math.min(...ys),maxY=Math.max(...ys);
    return {sec:frame.sec,x:(minX+maxX)/2,y:(minY+maxY)/2,wide:maxX-minX,tall:maxY-minY};
  }

  private solve(focus?:string){
    this.focusId=focus;
    const keys=this.frames.map(f=>this.aim(f,focus));
    // A symmetric time-domain Gaussian damps jumps when narration changes and
    // yields the same shot on a first frame, a scrubbing jump, or continuous playback.
    this.shots=keys.map((k,i)=>{
      let x=0,y=0,wide=0,tall=0,total=0;
      let from=i;while(from>0&&k.sec-keys[from-1].sec<=1.65)from--;
      for(let j=from;j<keys.length&&keys[j].sec-k.sec<=1.65;j++){
        const n=keys[j],delta=n.sec-k.sec,weight=Math.exp(-.5*(delta/.51)**2);
        x+=n.x*weight;y+=n.y*weight;wide+=n.wide*weight;tall+=n.tall*weight;total+=weight;
      }
      return {sec:k.sec,x:x/total,y:y/total,wide:wide/total,tall:tall/total};
    });
  }

  camera(sec:number,focus:string|undefined,width:number,height:number,fit:number){
    if(!this.shots.length||focus!==this.focusId)this.solve(focus);
    const i=Math.max(0,lastAt(this.shots,sec,s=>s.sec));
    const [l,t,r,b]=this.spec.bounds;
    const a=this.shots[i]??{sec,x:(l+r)/2,y:(t+b)/2,wide:0,tall:0},n=this.shots[i+1]??a;
    const u=clamp((sec-a.sec)/Math.max(.001,n.sec-a.sec),0,1);
    const lerp=(p:number,q:number)=>p+(q-p)*u;
    const sx=lerp(a.wide,n.wide),sy=lerp(a.tall,n.tall);
    const zoom=clamp(Math.min(width*.69/(fit*(sx+33)),height*.60/(fit*(sy+26))),1.8,2.6);
    return {x:lerp(a.x,n.x),y:lerp(a.y,n.y),zoom};
  }
}
