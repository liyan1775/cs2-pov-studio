import { display,mono,sans,type RenderMode } from './radar-marks';
import type { Rect } from './radar-labels';

interface Hud {
  mode:RenderMode|'replay';
  speed?:number;
  map:string;
  round:number;
  floor?:'upper'|'lower';
  reenacted:boolean;
  sec:number;
  director:boolean;
}
function chamfer(g:CanvasRenderingContext2D,x:number,y:number,w:number,h:number,cut:number){
  g.beginPath();g.moveTo(x,y);g.lineTo(x+w,y);g.lineTo(x+w,y+h-cut);
  g.lineTo(x+w-cut,y+h);g.lineTo(x,y+h);g.closePath();
}
function sigil(g:CanvasRenderingContext2D,x:number,y:number,s:number){
  g.save();g.translate(x,y);g.scale(s,s);g.fillStyle='#ffc77c';
  for(let i=0;i<3;i++){g.beginPath();g.moveTo(i*5.4,0);g.lineTo(i*5.4+3.2,0);
    g.lineTo(i*5.4+6.8,-9);g.lineTo(i*5.4+3.7,-9);g.fill();}
  g.restore();
}
function time(sec:number){
  const t=Math.max(0,sec),minutes=Math.floor(t/60),seconds=Math.floor(t)%60;
  return String(minutes).padStart(2,'0')+':'+String(seconds).padStart(2,'0');
}
export function drawBroadcastHUD(g:CanvasRenderingContext2D,w:number,h:number,v:Hud):Rect[]{
  const replay=v.mode==='replay',pip=v.mode==='pip',full=v.mode==='fullscreen'||replay,pad=full?24:pip?9:12;
  const title=replay?'TACTICAL REPLAY':v.director?'TACTICAL CAM':'MAP OVERVIEW',loc=v.map.replace(/^de_/i,'').toUpperCase();
  const floor=v.floor?.toUpperCase(),mapFloor=replay?'上帝视角复盘'+(v.speed&&v.speed!==1?' · '+v.speed+'x':''):loc+(floor?'   /   '+floor:'');
  const reserved:Rect[]=[];
  g.save();g.textAlign='left';g.textBaseline='middle';
  if(v.mode!=='web'){
    const thickness=pip?2:1;
    g.strokeStyle=pip?'#9fb6c8':'#6e8a98a3';g.lineWidth=thickness;g.strokeRect(thickness/2,thickness/2,w-thickness,h-thickness);
    g.fillStyle='#ffd49a';
    for(const [cx,cy,dx,dy] of [[0,0,1,1],[w,h,-1,-1]]){
      g.fillRect(cx,cy,dx*(pip?24:46),dy*3);g.fillRect(cx,cy,dx*3,dy*(pip?9:15));
    }
  }
  const nameSize=pip?15:full?24:17;
  g.font='italic 700 '+nameSize+'px '+display;
  const titleWidth=Math.ceil(g.measureText(title).width);
  const locationFont='600 '+(replay?18:pip?12:full?14:11)+'px '+(replay?sans:mono);
  g.font=locationFont;
  const locWidth=Math.ceil(g.measureText(mapFloor).width);
  const width=Math.ceil((pip?25:full?48:33)+titleWidth+(pip?16:25)+locWidth+(full?20:12));
  const height=full?44:pip?25:31;
  const cx=pad,cy=pad;
  const wash=g.createLinearGradient(cx,cy,cx+width,cy+height);
  wash.addColorStop(0,'#192e3bf5');wash.addColorStop(1,'#0b1721ee');
  chamfer(g,cx,cy,width,height,full?9:5);g.fillStyle=wash;g.fill();
  g.strokeStyle='#7593a366';g.lineWidth=1;g.stroke();g.fillStyle='#ffba68';g.fillRect(cx,cy,3,height);
  const center=cy+height/2;
  sigil(g,cx+(full?12:7),center+(full?5:3.5),full?1.12:pip?.76:.90);
  let tx=cx+(pip?25:full?43:31);
  g.font='italic 700 '+nameSize+'px '+display;g.fillStyle='#f2f4ee';g.fillText(title,tx,center);
  tx+=titleWidth+(full?13:7);g.fillStyle='#607e8e';g.fillRect(tx,cy+height*.28,1,height*.44);
  tx+=full?11:7;g.font=locationFont;g.fillStyle='#b9d6e7';g.fillText(mapFloor,tx,center+.5);
  reserved.push({x:cx-2,y:cy-2,w:width+4,h:height+4});
  if(v.reenacted){
    g.font='600 '+(full?13:11)+'px '+sans;
    const label='示例演绎 · 合成配音',sw=Math.ceil(g.measureText(label).width+16),sy=cy+height+2;
    g.fillStyle='#101b23ef';g.fillRect(cx,sy,sw,19);g.fillStyle='#e6bd91';g.fillText(label,cx+8,sy+9.5);
    reserved.push({x:cx-1,y:sy-1,w:sw+2,h:21});
  }
  if(!pip && w>600){
    const size=full?16:12;g.font='600 '+size+'px '+mono;
    const id=(replay?loc+' / '+(floor?floor+' / ':''):'')+'R'+String(v.round).padStart(2,'0'),clock=time(v.sec);
    const widthR=Math.ceil(g.measureText(id+'   '+clock).width+23),xx=w-pad-widthR;
    g.fillStyle='#101c26de';g.fillRect(xx,cy,widthR,height);
    g.fillStyle='#edc48b';g.fillText(id,xx+9,center);
    g.fillStyle='#e1e8e9';g.textAlign='right';g.fillText(clock,w-pad-9,center);
    reserved.push({x:xx-1,y:cy-1,w:widthR+2,h:height+2});
  }
  g.restore();return reserved;
}
