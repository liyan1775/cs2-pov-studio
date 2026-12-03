import type { Bundle, Cue, Frame, Hook, MatchEvent, Position } from './types';
import {Director} from './director';
import {drawBroadcastHUD} from './broadcast';
import {replayCaptions,replayKill,replayTrails} from './replay-overlay';
import { drawPlate, preparePlate, maps, project, sample, unknownMap } from './radar-map';
import { bombMark, cooperation, eventMark, hasGunTrace, player, type Point } from './radar-marks';
import { drawAudit, drawLabels, type Marker, type Rect,type LabelMemory } from './radar-labels';
import {buildCaptionSchedule,captionSlotsAt,cueStart,cueEnd,kept} from './cue-timing';
import {roundClock} from './round-clock';
import {FloorSelection,battleFloor,ongoingDefuse,radarUnits,recentEvents,spreadMarkers} from './radar-state';

export interface RadarOptions {
  camera?:'director'|'overview';
  mode?:'web'|'fullscreen'|'pip'|'replay';
  speed?:number;
  follow?:string;
  layer?:'auto'|'upper'|'lower';
  cues?:Cue[];
  audit?:Cue|null;
  focus?:string;
  hook?:Hook|null;
  speaking?:string[];
}

/** The stage and MediaRecorder both use this canvas, including captions and audits. */
export class Radar {
  private readonly g:CanvasRenderingContext2D;
  private readonly canvas:HTMLCanvasElement;
  private bundle?:Bundle;
  private frames:Frame[]=[];
  private events:MatchEvent[]=[];
  private cues:Cue[]=[];
  private spec=maps.de_mirage;
  private director?:Director;
  private focusMap='';
  private roundNo=0;
  private reenacted=false;
  private names=new Map<string,string>();
  private numbers=new Map<string,number>();
  private scale=1;
  private zoom=1;
  private pan:Point=[0,0];
  private drag?:{x:number,y:number,id:number};
  private follow=false;
  private lastSize:Point=[0,0];
  private grid?:HTMLCanvasElement;
  private readonly cleanup=new AbortController();
  private labelMemory:LabelMemory=new Map();
  private floors=new FloorSelection();
  private lastSec?:number;
  private captionSpeed?:number;
  private schedule:ReturnType<typeof buildCaptionSchedule>=[[],[]];
  private displayed:Cue[]=[];
  get visibleCaptions():ReadonlyArray<Cue>{return this.displayed;}

  constructor(canvas:HTMLCanvasElement) {
    this.canvas=canvas;
    this.g=canvas.getContext('2d',{alpha:false})!;
    canvas.style.touchAction='none';
    const signal=this.cleanup.signal;
    canvas.addEventListener('wheel',e=>{
      e.preventDefault();
      const factor=Math.exp(-e.deltaY*.0017), old=this.zoom;
      this.zoomBy(factor);
      const b=canvas.getBoundingClientRect(),m=this.zoom/old;
      if(!this.follow){
        this.pan[0]=(e.clientX-b.left-b.width/2)*(1-m)+this.pan[0]*m;
        this.pan[1]=(e.clientY-b.top-b.height/2)*(1-m)+this.pan[1]*m;
      }
    },{passive:false,signal});
    canvas.addEventListener('pointerdown',e=>{
      if(e.button!==0||this.follow)return;
      this.drag={x:e.clientX,y:e.clientY,id:e.pointerId};
      canvas.setPointerCapture(e.pointerId);canvas.style.cursor='grabbing';
    },{signal});
    canvas.addEventListener('pointermove',e=>{
      if(!this.drag||this.drag.id!==e.pointerId)return;
      this.pan[0]+=e.clientX-this.drag.x;this.pan[1]+=e.clientY-this.drag.y;
      this.drag.x=e.clientX;this.drag.y=e.clientY;
    },{signal});
    const release=()=>{this.drag=undefined;canvas.style.cursor='grab';};
    canvas.addEventListener('lostpointercapture',release,{signal});
    canvas.addEventListener('pointercancel',release,{signal});
    canvas.addEventListener('pointerup',release,{signal});
    canvas.style.cursor='grab';
  }

  setBundle(bundle:Bundle) {
    this.bundle=bundle;this.focusMap=bundle.match.map_name.toLowerCase();
    this.reenacted=bundle.match.match_id?.startsWith('studio-reenactment-')??false;
    this.spec=Object.hasOwn(maps,this.focusMap)?maps[this.focusMap]:unknownMap(bundle.frames);
    this.names=new Map(bundle.match.players.map(p=>[p.steamid,p.display_name||p.raw_name||p.steamid]));
    this.resetView();
    this.setRound(bundle.rounds[0]?.round_num??0);
  }
  setRound(roundNum:number){
    if(!this.bundle)return;
    this.roundNo=roundNum;
    this.frames=this.bundle.frames.filter(f=>f.round_num===roundNum);
    this.events=this.bundle.events.filter(e=>e.round_num===roundNum);
    this.cues=this.bundle.cues.filter(c=>c.round_num===roundNum);
    this.seek();this.captionSpeed=undefined;
    const r=this.bundle.rounds.find(r=>r.round_num===roundNum);
    this.director=new Director(this.frames,this.cues,this.events,this.bundle.hooks.filter(h=>h.round_num===roundNum),this.bundle,this.spec);
    this.numbers.clear();
    for(const team of ['T','CT'] as const){
      const list=team==='T'?r?.t_team_players:r?.ct_team_players;
      const ids=list?.length?list:this.bundle.match.players.filter(p=>p.team_initial===team).map(p=>p.steamid);
      ids.forEach((id,i)=>this.numbers.set(id,i+1));
    }
  }
  async ready(){
    const jobs:Promise<unknown>[]=[preparePlate(this.focusMap),document.fonts.ready];
    if(this.spec.cutoff!==undefined)jobs.push(preparePlate(this.focusMap+'_lower'));
    await Promise.all(jobs);
  }
  resetView(){this.zoom=1;this.pan=[0,0];}
  seek(){this.labelMemory.clear();this.floors=new FloorSelection();this.lastSec=undefined;this.displayed=[];}
  zoomBy(factor:number){this.zoom=Math.min(5,Math.max(.65,this.zoom*factor));}
  destroy(){this.cleanup.abort();}

  private prepare(w:number,h:number,dpr:number) {
    const c=this.canvas,g=this.g,pw=Math.round(w*dpr),ph=Math.round(h*dpr);
    if(c.width!==pw || c.height!==ph){c.width=pw;c.height=ph;}
    if(this.lastSize[0]!==w || this.lastSize[1]!==h || !this.grid) {
      this.lastSize=[w,h];
      this.grid=document.createElement('canvas');
      this.grid.width=pw;this.grid.height=ph;
      const bg=this.grid.getContext('2d')!;
      bg.scale(dpr,dpr);
      const wash=bg.createRadialGradient(w*.5,h*.48,4,w*.5,h*.48,Math.max(w,h)*.7);
      wash.addColorStop(0,'#1b2c34');wash.addColorStop(1,'#0a131c');
      bg.fillStyle=wash;bg.fillRect(0,0,w,h);
      bg.strokeStyle='rgba(146,177,174,.075)';bg.lineWidth=.7;
      bg.beginPath();
      for(let x=w/2%26;x<w;x+=26){bg.moveTo(x,0);bg.lineTo(x,h);}
      for(let y=h/2%26;y<h;y+=26){bg.moveTo(0,y);bg.lineTo(w,y);}
      bg.stroke();
      bg.strokeStyle='rgba(160,189,182,.24)';bg.lineWidth=1;
      bg.beginPath();
      for(let x=w/2%104;x<w;x+=104) for(let y=h/2%104;y<h;y+=104){
        bg.moveTo(x-2,y);bg.lineTo(x+2,y);bg.moveTo(x,y-2);bg.lineTo(x,y+2);
      }
      bg.stroke();
    }
    g.setTransform(1,0,0,1,0,0);g.drawImage(this.grid,0,0,pw,ph);g.setTransform(dpr,0,0,dpr,0,0);
  }
  draw(sec:number,options:RadarOptions={}):Position[] {
    const c=this.canvas,g=this.g,w=c.clientWidth,h=c.clientHeight;
    this.displayed=[];
    if(!w || !h || !this.director)return [];
    if(this.lastSec!==undefined&&(sec<this.lastSec||sec-this.lastSec>1))this.seek();
    this.lastSec=sec;
    this.prepare(w,h,Math.min(2,window.devicePixelRatio||1));
    const outputMode=options.mode??'web',replay=outputMode==='replay';
    const mode=replay?'fullscreen':outputMode,direct=options.camera!=='overview';
    const spec=this.spec,state=sample(this.frames,sec);
    const audit=options.audit?.fact_check?.verdict==='not_applicable'?null:options.audit;
    const speed=options.speed??1;
    if(replay&&this.captionSpeed!==speed){
      this.schedule=buildCaptionSchedule(this.cues,speed);this.captionSpeed=speed;
    }
    const slots=replay?captionSlotsAt(this.schedule,sec):[];
    const audible=outputMode==='web'?options.speaking??[]:[];
    const active=options.cues??this.cues.filter(c=>cueStart(c)<=sec&&sec<cueEnd(c));
    const cues=replay?slots.filter((c):c is Cue=>!!c):active.filter(c=>kept(c)&&
      (c.zh_text?.trim()||c.raw_text?.trim()||c.en_text?.trim()||audible.includes(c.steamid)));
    const speaking=new Set([...cues.map(c=>c.steamid),...audible]);
    const history=recentEvents(this.events,sec);
    const units=radarUnits(state.players,history,sec);
    const followed=units.corrected.find(p=>p.alive&&p.steamid===options.follow);
    this.follow=Boolean(followed);
    const selected=followed?.steamid??options.focus??this.bundle?.focusSteamid;
    const scene=this.director.scene(sec,units.corrected,selected,audit,speaking);
    const anchor=followed??units.corrected.find(p=>p.alive&&p.steamid===selected);
    const floor=options.layer??'auto';
    const lower=spec.cutoff!==undefined&&(floor==='lower'||floor==='auto'&&this.floors.choose(
      anchor?anchor.z<spec.cutoff:battleFloor(units.corrected,history,spec.cutoff,sec),sec));
    const onFloor=(z:number)=>spec.cutoff===undefined||(z<spec.cutoff)===lower;
    const [l,t,r,b]=spec.bounds,viewH=h;
    const fit=Math.min((w-32)/(r-l),(viewH-22)/(b-t));
    const centerY=replay?.45:direct?.53:.5;
    const shot=direct?this.director.camera(sec,selected,w,viewH,fit,centerY):{x:(l+r)/2,y:(t+b)/2,zoom:1};
    const center=followed?project(spec,followed.x,followed.y):[shot.x,shot.y];
    this.scale=fit*(followed?2.35:shot.zoom)*this.zoom;
    const ox=w/2-center[0]*this.scale+(followed?0:this.pan[0]);
    const oy=viewH*centerY-center[1]*this.scale+(followed?0:this.pan[1]);
    const screen=(x:number,y:number):Point=>{
      const [mx,my]=project(spec,x,y);
      return [mx*this.scale+ox,my*this.scale+oy];
    };
    g.save();g.translate(ox,oy);g.scale(this.scale,this.scale);
    const key=this.focusMap+(lower?'_lower':'');
    if(spec.cutoff!==undefined){
      g.save();g.globalAlpha=.20;
      drawPlate(g,this.focusMap+(lower?'':'_lower'));g.restore();
    }
    drawPlate(g,key);g.restore();
    const reserved:Rect[]=[];
    for(const [label,mx,my,deck] of spec.sites??[]){
      if(deck&&deck!==(lower?'lower':'upper'))continue;
      const x=mx*this.scale+ox,y=my*this.scale+oy;
      const size=label==='A'||label==='B'?(direct?24:18):(direct?15:12);
      g.save();g.textAlign='center';g.textBaseline='middle';g.font='700 '+size+'px sans-serif';
      const width=g.measureText(label).width;
      g.fillStyle='#e9d8a98c';g.fillText(label,x,y);g.restore();
      reserved.push({x:x-width/2-2,y:y-size/2-2,w:width+4,h:size+4});
    }
    const routes=replay?replayTrails(g,this.frames,units.corrected,sec,scene.roles,screen,this.focusMap):undefined;
    const round=this.bundle?.rounds.find(r=>r.round_num===this.roundNo);
    const paintEvent=(e:MatchEvent)=>eventMark(g,e,sec,screen,this.scale/spec.scale,units.corrected,onFloor,replay);
    for(const e of history){
      if(e.type!=='kill'&&ongoingDefuse(e,history,sec,round?.end_sec))paintEvent(e);
    }
    const markers:Marker[]=units.visible.map((p,i)=>{
      const death=units.deaths.get(p.steamid);
      return {p,point:screen(p.x,p.y),name:this.names.get(p.steamid)??p.steamid,number:this.numbers.get(p.steamid)??i+1,
        role:scene.roles.get(p.steamid),map:this.focusMap,floor:spec.cutoff===undefined?undefined:p.z<spec.cutoff?'lower':'upper',
        route:routes?.get(p.steamid),ghost:!onFloor(p.z),reported:scene.links.some(l=>l.kind==='call'&&l.from===p.steamid),
        damageAge:units.injuries.get(p.steamid),deathAge:death?sec-death.sec:undefined};
    });
    spreadMarkers(g,markers,mode);
    for(const link of scene.links){
      const from=markers.find(m=>m.p.steamid===link.from),to=markers.find(m=>m.p.steamid===link.to);
      if(from&&to&&from.p.alive&&to.p.alive)cooperation(g,from.point,to.point,sec,link.kind,mode);
    }
    const evidence=new Set<string>();
    if(audit)for(const m of markers)if(m.role==='target')evidence.add(m.p.steamid);
    markers.sort((a,b)=>Number(b.ghost)-Number(a.ghost)||Number(!!a.role)-Number(!!b.role));
    for(const m of markers){
      player(g,m.point,m.p,m.number,sec,m.p.steamid===selected,speaking.has(m.p.steamid),evidence.has(m.p.steamid),
        {mode,role:m.role,ghost:m.ghost,damageAge:m.damageAge,deathAge:m.deathAge});
    }
    for(const e of history)if(e.type==='kill')paintEvent(e);
    if(state.bomb?.pos)bombMark(g,state.bomb,sec,screen,onFloor(state.bomb.pos[2])?undefined:lower?'upper':'lower');
    reserved.push(...drawBroadcastHUD(g,w,h,{mode:outputMode,speed,map:this.focusMap.replace(/^de_/,''),round:this.roundNo,
      floor:spec.cutoff===undefined?undefined:lower?'lower':'upper',reenacted:this.reenacted,clock:roundClock(round,this.events,sec),director:direct}));
    if(!Object.hasOwn(maps,this.focusMap)){
      g.save();g.fillStyle='#c2cfcd';g.font='12px sans-serif';g.fillText('坐标视图 · 此地图无底图',14,h-16);g.restore();
    }
    if(audit&&mode==='web'){const box=drawAudit(g,audit,w,h);if(box)reserved.push(box);}
    const onScreen=markers.filter(m=>m.point[0]>=0&&m.point[0]<=w&&m.point[1]>=0&&m.point[1]<=h);
    const spectators=new Set(units.corrected.filter(p=>!p.alive&&!units.visible.includes(p)).map(p=>p.steamid));
    for(const c of cues)if(!units.corrected.some(p=>p.steamid===c.steamid)&&
      this.events.some(e=>e.type==='kill'&&e.victim_steamid===c.steamid&&sec-e.sec>2.5))spectators.add(c.steamid);
    if(replay){
      reserved.push(...replayCaptions(g,slots,w,h,spectators));
      const kills=history.filter(e=>e.type==='kill'&&sec-e.sec<=2).slice(-2).reverse();
      kills.forEach((kill,slot)=>{
        reserved.push(replayKill(g,kill,w,slot));
        if(hasGunTrace(kill)&&kill.actor_pos&&kill.victim_pos&&sec-kill.sec<.62){
          const a=screen(kill.actor_pos[0],kill.actor_pos[1]),b=screen(kill.victim_pos[0],kill.victim_pos[1]);
          const steps=Math.ceil(Math.hypot(a[0]-b[0],a[1]-b[1])/16);
          for(let i=1;i<steps;i++){
            const t=i/steps;
            reserved.push({x:a[0]+(b[0]-a[0])*t-4,y:a[1]+(b[1]-a[1])*t-4,w:8,h:8});
          }
        }
      });
    }
    const labels=drawLabels(g,onScreen,replay?[]:cues,selected,evidence,w,h,reserved,mode,this.labelMemory,sec,spectators);
    this.displayed=replay?cues:labels;
    return units.corrected;
  }
}
