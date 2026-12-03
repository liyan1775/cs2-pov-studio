import type {Cue, Frame, MatchEvent, Position} from './types';
import {lastAt} from './radar-map';
import {mono,sans,teamColor,type MarkerRole,type Project} from './radar-marks';
import type {Rect} from './radar-labels';

export function replayKill(g:CanvasRenderingContext2D,event:MatchEvent,w:number,h:number):Rect{
  const title=event.headshot?'爆头击杀':'击杀';
  const names=[event.actor_name,event.victim_name].filter(Boolean).join('  ›  ');
  g.save();g.textAlign='left';g.textBaseline='middle';
  g.font='bold 24px '+sans;const width=Math.min(w*.38,Math.max(196,g.measureText(names).width+32));
  const x=w-24-width,y=h-104;
  g.fillStyle='#1e2329f7';g.fillRect(x,y,width,80);g.fillStyle='#ffbf80';g.fillRect(x,y,width,2);
  g.font='bold 15px '+sans;g.fillText(title+'   /   '+(event.weapon||'').toUpperCase(),x+15,y+22,width-30);
  g.fillStyle='#faf2e4';g.font='bold 24px '+sans;g.fillText(names,x+15,y+53,width-30);
  g.restore();return {x:x-4,y:y-4,w:width+8,h:88};
}

/** Rebuild from the match clock so a seek and a sequential export agree. */
export function replayTrails(g:CanvasRenderingContext2D,frames:Frame[],current:Position[],sec:number,
  roles:Map<string,MarkerRole>,project:Project){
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
        if(prior.place==='HutRoof'&&p.place==='BombsiteA'&&prior.z>p.z){
          routes.set(id,'黄房顶 → A 点');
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
export function replayCaptions(g:CanvasRenderingContext2D,cues:Cue[],sec:number,speed:number,w:number,h:number):Rect[]{
  const visible=cues.filter(c=>c.keep!==false&&(c.zh_text||c.raw_text)&&c.match_start_sec<=sec&&
    sec<Math.max(c.match_end_sec,c.match_start_sec+1.25*speed)).slice(-2);
  const reserve:Rect[]=[];
  const height=103,y=h-height-23,pad=17,maxWidth=(w-66)/2;
  let x=24;
  g.save();g.textAlign='left';g.textBaseline='middle';
  for(const c of visible){
    const color=teamColor(c.team);
    g.font='bold 27px '+sans;
    const zhWidth=g.measureText(c.zh_text).width;
    g.font='18px '+sans;
    const width=Math.min(maxWidth,Math.max(240,zhWidth+pad*2,g.measureText(c.raw_text).width+pad*2));
    const bg=g.createLinearGradient(x,y,x+width,y+height);
    bg.addColorStop(0,'#132837fa');bg.addColorStop(1,'#09151ff7');
    g.fillStyle=bg;g.fillRect(x,y,width,height);g.strokeStyle='#8aafbb6b';g.lineWidth=1;
    g.strokeRect(x+.5,y+.5,width-1,height-1);g.fillStyle=color;g.fillRect(x,y,3,height);
    g.font='bold 14px '+mono;g.fillText(c.speaker,x+pad,y+17,width-pad*2);
    g.fillStyle='#f5f6ef';g.font='bold 27px '+sans;g.fillText(c.zh_text,x+pad,y+49,width-pad*2);
    g.fillStyle='#c3d4da';g.font='18px '+sans;g.fillText(c.raw_text,x+pad,y+81,width-pad*2);
    reserve.push({x:x-3,y:y-4,w:width+6,h:height+8});x+=width+10;
  }
  g.restore();return reserve;
}
