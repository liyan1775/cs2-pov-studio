import type {Cue, Frame, MatchEvent, Position} from './types';
import {lastAt} from './radar-map';
import {sans,teamColor,type MarkerRole,type Project} from './radar-marks';
import {fitted,wrap,type Rect} from './radar-labels';
import {mapPlace} from './map-places';
import {weaponName} from './weapon-name';

export function replayKill(g:CanvasRenderingContext2D,event:MatchEvent,w:number,slot:number):Rect{
  const title=event.headshot?'爆头击杀':'击杀';
  const names=[event.actor_name,event.victim_name].filter(Boolean).join('  ›  ');
  g.save();g.textAlign='left';g.textBaseline='middle';
  g.font='bold 19px '+sans;const width=Math.min(w*.38,Math.max(196,g.measureText(names).width+26));
  const x=w-24-width,y=76+slot*61;
  g.fillStyle='#14212af2';g.fillRect(x,y,width,55);
  g.fillStyle=event.actor_team?teamColor(event.actor_team):'#d2dce0';g.fillRect(x,y,3,55);
  g.font='bold 13px '+sans;g.fillText(fitted(g,title+'   /   '+weaponName(event.weapon),width-24),x+12,y+15);
  g.fillStyle='#faf2e4';g.font='bold 19px '+sans;g.fillText(fitted(g,names,width-24),x+12,y+37);
  g.restore();return {x:x-2,y:y-2,w:width+4,h:59};
}

/** Rebuild from the match clock so a seek and a sequential export agree. */
export function replayTrails(g:CanvasRenderingContext2D,frames:Frame[],current:Position[],sec:number,
  roles:Map<string,MarkerRole>,project:Project,map:string){
  const routes=new Map<string,string>(),span=4.25;
  const begin=Math.max(0,lastAt(frames,sec-span,f=>f.sec)),end=lastAt(frames,sec,f=>f.sec);
  for(const [id,role] of roles){
    if(!['focus','target','victim','attacker'].includes(role))continue;
    const unit=current.find(p=>p.steamid===id);
    if(!unit)continue;
    let prior:Position|undefined;
    g.save();g.lineCap='round';
    for(let i=begin;i<=end+1;i++){
      const now=i>end?sec:frames[i].sec;
      const p=i>end?unit:frames[i].players.find(player=>player.steamid===id);
      if(prior?.alive&&p?.alive&&Math.hypot(prior.x-p.x,prior.y-p.y)<420){
        const strength=Math.max(0,1-(sec-now)/span),a=project(prior.x,prior.y),b=project(p.x,p.y);
        g.globalAlpha=.2+.77*strength;g.beginPath();g.moveTo(...a);g.lineTo(...b);
        g.lineWidth=3+strength*4;g.strokeStyle='#071521';g.stroke();
        g.lineWidth=1.2+strength*2.6;g.strokeStyle=teamColor(p.team);g.stroke();
        if(prior.place && p.place && prior.place!==p.place && prior.z-p.z>24){
          routes.set(id,mapPlace(map,prior.place)+' → '+mapPlace(map,p.place));
          g.globalAlpha=.94;g.strokeStyle=teamColor(p.team);g.lineWidth=1.8;
          g.beginPath();g.arc(...b,6,0,Math.PI*2);g.stroke();
          for(const offset of [-13,-8]){
            g.beginPath();g.moveTo(b[0]-4,b[1]+offset);g.lineTo(b[0],b[1]+offset+3);
            g.lineTo(b[0]+4,b[1]+offset);g.stroke();
          }
        }
      }
      prior=p;
    }
    g.restore();
  }
  return routes;
}

/** A held subtitle uses its true onset. Overlapping speakers keep separate lanes. */
export function replayCaptions(g:CanvasRenderingContext2D,slots:(Cue|undefined)[],w:number,h:number,deadIds:Set<string>):Rect[]{
  const reserve:Rect[]=[];
  const pad=15,maxWidth=(w-60)/2,inner=maxWidth-2*pad;
  g.save();g.textAlign='left';g.textBaseline='middle';
  for(const [slot,c] of slots.entries()){
    if(!c)continue;
    const color=teamColor(c.team),x=24+slot*(maxWidth+12);
    g.font='bold 24px '+sans;
    const zh=wrap(g,c.zh_text||'',inner,2),zhWidths=zh.map(s=>g.measureText(s).width);
    g.font='17px '+sans;
    const raw=wrap(g,c.raw_text||c.en_text||'',inner,2),rawWidths=raw.map(s=>g.measureText(s).width);
    const badge=deadIds.has(c.steamid)?' · 阵亡观战':'';
    g.font='bold 14px '+sans;
    const width=Math.min(maxWidth,2*pad+Math.max(178,g.measureText(c.speaker+badge).width,...zhWidths,...rawWidths));
    const height=32+zh.length*28+raw.length*21+9,y=h-height-23;
    const bg=g.createLinearGradient(x,y,x+width,y+height);
    bg.addColorStop(0,'#132837fa');bg.addColorStop(1,'#09151ff7');
    g.fillStyle=bg;g.fillRect(x,y,width,height);g.strokeStyle='#8aafbb6b';g.lineWidth=1;
    g.strokeRect(x+.5,y+.5,width-1,height-1);g.fillStyle=color;g.fillRect(x,y,3,height);
    const speaker=fitted(g,c.speaker,width-pad*2-g.measureText(badge).width);
    g.fillText(speaker,x+pad,y+17);
    if(badge){g.fillStyle='#a7b6bb';g.fillText(badge,x+pad+g.measureText(speaker).width,y+17);}
    let top=y+30;
    g.fillStyle='#f5f6ef';g.font='bold 24px '+sans;
    for(const line of zh){g.fillText(line,x+pad,top+13);top+=28;}
    g.fillStyle='#c3d4da';g.font='17px '+sans;
    for(const line of raw){g.fillText(line,x+pad,top+10);top+=21;}
    reserve.push({x:x-3,y:y-4,w:width+6,h:height+8});
  }
  g.restore();return reserve;
}
