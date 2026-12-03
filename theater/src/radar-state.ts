import type { MatchEvent, Position } from './types';
import {lastAt} from './radar-map';
import type {Marker} from './radar-labels';
import {unitRadius,type Point,type RenderMode} from './radar-marks';

export function recentEvents(events:MatchEvent[],sec:number) {
  const start=Math.max(0,lastAt(events,sec-19,e=>e.sec));
  return events.slice(start,lastAt(events,sec,e=>e.sec)+1).filter(e=>sec-e.sec<=19);
}

// At 4 Hz the last position sample can precede a kill by several ticks.
// Use the event's contact until the corpse fades, including demos which discard dead units.
export function radarUnits(players:Position[],history:MatchEvent[],sec:number) {
  const deaths=new Map<string,MatchEvent>(),injuries=new Map<string,number>();
  for(const e of history){
    if(!e.victim_steamid)continue;
    if(e.type==='hurt')injuries.set(e.victim_steamid,sec-e.sec);
    if(e.type==='kill')deaths.set(e.victim_steamid,e);
  }
  const ids=new Set(players.map(p=>p.steamid));
  const corrected=players.map(p=>{
    const death=deaths.get(p.steamid);
    if(!death)return p;
    const [x,y,z]=death.victim_pos??[p.x,p.y,p.z];
    return {...p,alive:false,hp:0,x,y,z};
  });
  for(const [steamid,e] of deaths){
    if(ids.has(steamid)||sec-e.sec>2.5||!e.victim_pos||!e.victim_team)continue;
    const [x,y,z]=e.victim_pos;
    corrected.push({steamid,team:e.victim_team,x,y,z,alive:false,hp:0,place:e.victim_place??'',
      yaw:0,weapon:'',flashed:0,armor:0,money:0});
  }
  const visible=corrected.filter(p=>p.alive||sec-(deaths.get(p.steamid)?.sec??-Infinity)<=2.5);
  return {corrected,visible,deaths,injuries};
}

export function ongoingDefuse(e:MatchEvent,history:MatchEvent[],sec:number,roundEnd?:number) {
  if(e.type!=='bomb_begindefuse')return true;
  return (roundEnd===undefined||sec<=roundEnd)&&!history.some(later=>later!==e&&later.sec>=e.sec&&(
    ['bomb_defused','bomb_exploded','bomb_abortdefuse'].includes(later.type)||
    later.type==='bomb_begindefuse'&&later.sec>e.sec||
    later.type==='kill'&&later.victim_steamid===e.actor_steamid));
}

export function battleFloor(players:Position[],history:MatchEvent[],cutoff:number,sec:number) {
  let upper=0,lower=0;
  for(const e of history){
    if(!['kill','hurt'].includes(e.type)||sec-e.sec>2.2)continue;
    for(const pos of [e.actor_pos,e.victim_pos]){
      if(pos){if(pos[2]<cutoff)lower++;else upper++;}
    }
  }
  if(upper!==lower)return lower>upper;
  const live=players.filter(p=>p.alive);
  return live.filter(p=>p.z<cutoff).length>live.length/2;
}

export class FloorSelection {
  private lower?:boolean;
  private pendingSince?:number;
  choose(desired:boolean,sec:number){
    if(this.lower===undefined)this.lower=desired;
    if(desired===this.lower)this.pendingSince=undefined;
    else if(this.pendingSince===undefined)this.pendingSince=sec;
    else if(sec-this.pendingSince>=1.15){this.lower=desired;this.pendingSince=undefined;}
    return this.lower;
  }
}

export function spreadMarkers(g:CanvasRenderingContext2D,markers:Marker[],mode:RenderMode) {
  const occupied:{point:Point,radius:number}[][]=[[],[]];
  for(const m of markers){
    if(!m.p.alive)continue;
    const contacts=occupied[m.ghost?1:0],anchor=m.point,radius=unitRadius(mode,!!m.role)+2;
    const gap=(p:Point)=>Math.min(...contacts.map(c=>Math.hypot(p[0]-c.point[0],p[1]-c.point[1])-radius-c.radius));
    if(gap(anchor)<0){
      let best=anchor,bestGap=gap(anchor);
      for(const distance of [radius,2*radius,3*radius]){
        for(let i=0;i<12;i++){
          const angle=i*Math.PI/6;
          const point:Point=[anchor[0]+Math.cos(angle)*distance,anchor[1]+Math.sin(angle)*distance];
          const clearance=gap(point);
          if(clearance>bestGap){best=point;bestGap=clearance;}
          if(bestGap>=0)break;
        }
        if(bestGap>=0)break;
      }
      m.point=best;g.save();g.strokeStyle='#d0dcde94';g.lineWidth=1;
      g.beginPath();g.moveTo(...anchor);g.lineTo(...best);g.stroke();g.restore();
    }
    contacts.push({point:m.point,radius});
  }
}
