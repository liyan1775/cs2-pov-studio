import type { Cue,Position } from './types';
import {verdict} from './ui';
import {mapPlace} from './map-places';
import {weaponName} from './weapon-name';
import { mono,sans,teamColor,unitRadius,type MarkerRole,type Point,type RenderMode } from './radar-marks';

export interface Rect {x:number;y:number;w:number;h:number}
export interface Marker {
  p:Position;
  point:Point;
  name:string;
  number:number;
  role?:MarkerRole;
  reported?:boolean;
  floor?:'upper'|'lower'|'roof';
  ghost?:boolean;
  damageAge?:number;
  deathAge?:number;
  route?:string;
  map?:string;
}
export type LabelMemory=Map<string,{side:string,until:number}>;
const clamp=(v:number,l:number,h:number)=>Math.max(l,Math.min(v,h));
const collide=(a:Rect,b:Rect,gap=3)=>a.x<b.x+b.w+gap&&a.x+a.w+gap>b.x&&a.y<b.y+b.h+gap&&a.y+a.h+gap>b.y;
export const fitted=(g:CanvasRenderingContext2D,s:string,max:number)=>{
  if(g.measureText(s).width<=max)return s;
  let left=0,right=s.length;
  while(left<right){const mid=Math.ceil((left+right)/2);if(g.measureText(s.slice(0,mid)+'…').width<=max)left=mid;else right=mid-1;}
  return s.slice(0,left)+'…';
};
export function wrap(g:CanvasRenderingContext2D,s:string,width:number,max:number){
  if(!s.trim())return [];
  const tokens=s.trim().match(/\s+|[\w'’.-]+|[^\s]/gu)??[],out:string[]=[];
  let line='';
  for(let i=0;i<tokens.length;i++){
    const word=tokens[i];
    if(line&&g.measureText(line+word).width>width){
      if(out.length===max-1){out.push(fitted(g,line+tokens.slice(i).join(''),width));return out;}
      out.push(line.trim());line='';
    }line+=line?word:word.trimStart();
  }
  if(line)out.push(fitted(g,line.trim(),width));return out;
}
function place(anchor:Point,bw:number,bh:number,area:Rect,occupied:Rect[],role:MarkerRole|undefined,short:boolean,
  memory?:LabelMemory,id='',sec=0):Rect|null{
  if(bw>area.w||bh>area.h)return null;
  const [x,y]=anchor,step=short?11:22,first=short?12:22;
  const candidates:Point[]=[];
  // Stable role-specific sides keep adjacent players' nameplates apart as they walk.
  for(const distance of [first,first+step,first+step*2.5,first+step*4]){
    const dx=distance,dy=distance*.78;
    const right:Point=[x+dx,y-bh/2],left:Point=[x-dx-bw,y-bh/2];
    const nw:Point=[x-dx-bw,y-dy-bh],sw:Point=[x-dx-bw,y+dy];
    const ne:Point=[x+dx,y-dy-bh],se:Point=[x+dx,y+dy];
    const above:Point=[x-bw/2,y-dy-bh],below:Point=[x-bw/2,y+dy];
    if(role==='target')candidates.push(right,ne,se,above,below,left,nw,sw);
    else if(role==='caller')candidates.push(nw,left,sw,above,below,ne,right,se);
    else if(role==='focus')candidates.push(sw,below,se,left,right,above,nw,ne);
    else candidates.push(below,above,right,left,se,nw,ne,sw);
  }
  const side=([xx,yy]:Point)=>Math.sign(xx+bw/2-x)+','+Math.sign(yy+bh/2-y);
  const previous=memory?.get(id);
  if(previous)candidates.sort((a,b)=>Number(side(b)===previous.side)-Number(side(a)===previous.side));
  for(const p of candidates){
    const [xx,yy]=p;
    const box={x:Math.round(clamp(xx,area.x,area.x+area.w-bw)),y:Math.round(clamp(yy,area.y,area.y+area.h-bh)),w:bw,h:bh};
    // While a new direction settles, prefer it even for a grazing 1–3 px gap.
    const sticky=previous?.side===side(p)&&sec<previous.until;
    if(!occupied.some(r=>collide(r,box,sticky?0:3))){
      if(memory&&previous?.side!==side(p))memory.set(id,{side:side(p),until:sec+.45});
      return box;
    }
  }
  return null;
}
function leader(g:CanvasRenderingContext2D,anchor:Point,box:Rect,color:string,radius:number){
  const ex=clamp(anchor[0],box.x+1,box.x+box.w-1),ey=clamp(anchor[1],box.y+1,box.y+box.h-1);
  const dx=ex-anchor[0],dy=ey-anchor[1],len=Math.hypot(dx,dy);
  if(len<radius+3)return;
  const sx=anchor[0]+dx*radius/len,sy=anchor[1]+dy*radius/len;
  g.beginPath();g.moveTo(sx,sy);g.lineTo(ex,ey);g.strokeStyle='#0b1923bb';g.lineWidth=2.5;g.stroke();
  g.strokeStyle=color+'a8';g.lineWidth=1;g.stroke();
}
const floorName=(floor:Marker['floor'])=>floor==='roof'?'高处':floor==='lower'?'下层':floor==='upper'?'上层':'';
const roleName:Record<MarkerRole,string>={caller:'发言人',target:'报点目标',focus:'主视角',support:'接应队友',attacker:'交火选手',victim:'受击目标'};
function nameplate(g:CanvasRenderingContext2D,m:Marker,key:boolean,ev:boolean,mode:RenderMode,
  area:Rect,occupied:Rect[],isFocus:boolean,memory?:LabelMemory,sec=0){
  const full=mode==='fullscreen',pip=mode==='pip',role=m.role||(isFocus?'focus':undefined);
  if(!m.p.alive)return;
  const color=teamColor(m.p.team),siteName=mapPlace(m.map??'',m.p.place),floor=floorName(m.floor);
  // Ordinary units keep a single name; broadcast isolates the call, target and response.
  if(!key){
    if(mode!=='web'||m.ghost)return;
    g.font='600 11px '+sans;
    const width=Math.min(122,Math.ceil(g.measureText(m.name).width+10)),height=16;
    const box=placeBox(width,height,true);
    if(!box)return;
    g.fillStyle='#10202ad9';g.fillRect(box.x,box.y,width,height);
    g.fillStyle='#cedce0';g.textBaseline='middle';g.fillText(fitted(g,m.name,width-8),box.x+5,box.y+height/2);
    return;
  }
  if(pip){
    const site=role==='target'&&siteName?' · '+siteName:'';
    const label=m.name+site,tag=role==='focus'?'主视角':role==='caller'?(m.reported?'报点':'发言人'):'';
    g.font='bold 12px '+sans;
    const tagW=tag?Math.ceil(g.measureText(tag).width)+9:0;
    g.font='bold 14px '+sans;
    const width=Math.min(163,Math.ceil(g.measureText(label).width+14+tagW)),height=23;
    // Separate role lanes along the margin keep the two friendly labels stable
    // when both players cross the same doorway. Every leader ends at its unit.
    const right=role==='target'||role==='victim';
    const sx=right?area.x+area.w-width-2:area.x+2;
    const lane=role==='caller'?.33:role==='focus'?.76:.55;
    const sy=Math.round(clamp((area.y+area.h*lane)*.72+m.point[1]*.28-height/2,area.y+30,area.y+area.h-height-2));
    let box:Rect|null=null;
    for(let d=0;d<area.h;d+=3){
      for(const sign of [1,-1]){
        const yy=sy+sign*d,candidate={x:sx,y:yy,w:width,h:height};
        if(yy<area.y+27||yy+height>area.y+area.h-1)continue;
        if(!occupied.some(r=>collide(r,candidate))){box=candidate;break;}
      }
      if(box)break;
    }
    if(box)occupied.push(box);else box=placeBox(width,height,true);
    if(!box)return;
    const leaderColor=role==='focus'?'#f2edda':color;
    leader(g,m.point,box,leaderColor,10);
    g.fillStyle='#0d1c29f3';g.fillRect(box.x,box.y,width,height);
    g.fillStyle=color;g.fillRect(box.x,box.y+2,2,height-4);
    if(tag){
      g.fillStyle=role==='focus'?'#e7e4d4':'#3f3730';g.fillRect(box.x+3,box.y+1,tagW,height-2);
      g.fillStyle=role==='focus'?'#15232a':'#ffcd8b';g.font='bold 12px '+sans;g.textBaseline='middle';
      g.fillText(tag,box.x+7,box.y+height/2);
    }
    g.fillStyle='#f6f5ef';g.font='bold 14px '+sans;
    g.textBaseline='middle';g.fillText(fitted(g,label,width-12-tagW),box.x+7+tagW,box.y+height/2);
    return;
  }
  const spacious=full || area.w>540;
  const nameSize=full?20:spacious?18:15;
  const pad=full?10:8,heading=role==='caller'&&m.reported?'报点':role?roleName[role]:ev?'证据目标':'主视角';
  const details=m.route||[siteName,floor&&floor!==siteName?floor:''].filter(Boolean).join(' · ');
  const stats=[m.p.hp+' HP',weaponName(m.p.weapon)].filter(Boolean).join(' · ');
  let detailLine=full?[details,stats].filter(Boolean).join(' · '):
    [ev?m.p.hp+' HP':'',details].filter(Boolean).join(' · ');
  g.font='600 '+(full?12:11)+'px '+sans;
  const floorW=g.measureText(detailLine).width;
  g.font='bold '+nameSize+'px '+sans;
  const nameW=g.measureText(m.name).width;
  const showDetail=full||!!detailLine;
  const width=full?Math.min(224,Math.max(175,Math.ceil(floorW+pad*2))):
    Math.ceil(Math.min(spacious?174:134,Math.max(90,nameW+pad*2,floorW+pad*2)));
  const height=full?56:spacious?(showDetail?55:42):(showDetail?49:37);
  const box=placeBox(width,height,!full);if(!box)return;
  const {x,y}=box,ink='#f4f5ef';
  leader(g,m.point,box,color,unitRadius(mode,true)+4);
  const plate=g.createLinearGradient(x,y,x+width,y+height);plate.addColorStop(0,'#182b38f7');plate.addColorStop(1,'#0b1721f2');
  g.fillStyle=plate;g.beginPath();g.moveTo(x,y);g.lineTo(x+width,y);g.lineTo(x+width,y+height-6);
  g.lineTo(x+width-6,y+height);g.lineTo(x,y+height);g.closePath();g.fill();g.strokeStyle=color+'78';g.lineWidth=1;g.stroke();
  g.fillStyle=color;g.fillRect(x,y,full?3:2,height);
  const tx=x+pad,inner=width-2*pad,hy=full?14:9;
  g.textBaseline='middle';g.font='600 '+(full?12:10)+'px '+sans;g.fillStyle=color;
  if(!full)g.fillText(heading,tx,y+hy);
  g.textAlign='right';g.font='bold '+(full?11:9)+'px '+sans;
  const badge=full?heading:m.p.team,badgeW=g.measureText(badge).width;
  g.fillText(badge,x+width-pad,y+(full?18:hy));g.textAlign='left';
  g.fillStyle=ink;g.font='bold '+nameSize+'px '+sans;
  g.fillText(fitted(g,m.name,inner-(full?badgeW+5:0)),tx,y+(full?18:spacious?28:25));
  if(showDetail){g.font='600 '+(full?12:11)+'px '+sans;g.fillStyle=role==='target'?'#caeef3':'#c4d1d7';
    if(full&&floorW>inner){
      const available=inner-g.measureText(' · '+stats).width;
      detailLine=available>g.measureText('…').width?fitted(g,details,available)+' · '+stats:stats;
    }
    g.fillText(fitted(g,detailLine,inner),tx,y+(full?41:spacious?45:40));}
  function placeBox(w:number,h:number,short:boolean){
    const box=place(m.point,w,h,area,occupied,role,short,memory,m.p.steamid,sec);if(box)occupied.push(box);return box;
  }
}
function bubble(g:CanvasRenderingContext2D,marker:Marker|undefined,cue:Cue,mode:RenderMode,area:Rect,occupied:Rect[],dead:boolean){
  const full=mode==='fullscreen',color=teamColor(cue.team);
  const maxW=Math.min(full?430:238,Math.max(154,area.w*.52)),pad=full?14:10;
  g.font='bold '+(full?22:14)+'px '+sans;const zh=wrap(g,cue.zh_text||'',maxW-pad*2,2);
  const zhW=Math.max(0,...zh.map(s=>g.measureText(s).width));
  g.font=(full?'16px ':'12px ')+sans;const raw=wrap(g,cue.raw_text||cue.en_text||'',maxW-pad*2,2);
  if(!zh.length&&!raw.length)raw.push('语音通话');
  const lineH=full?28:19,rawH=full?20:16,header=full?27:20;
  const name=cue.speaker||marker?.name||'COMMS';
  const badge=dead?' · 阵亡观战':'';
  const width=Math.ceil(Math.min(maxW,pad*2+Math.max(full?135:92,zhW,...raw.map(s=>g.measureText(s).width),g.measureText(name+badge).width+26)));
  const height=header+zh.length*lineH+raw.length*rawH+(full?8:6);
  const anchor=marker?.point??[area.x+area.w/2,area.y+area.h/2];
  let box:Rect|null=null;
  if(full||dead){
    // The spoken quote has its own lower-third channel, away from the engagement.
    const x=area.x+16,y=area.y+area.h-height-12;
    for(const px of [x,area.x+area.w-width-16,area.x+(area.w-width)/2]){
      const candidate={x:px,y,w:width,h:height};if(!occupied.some(r=>collide(r,candidate))){box=candidate;break;}
    }
  }
  if(!box&&!dead&&!full)box=place(anchor,width,height,area,occupied,undefined,false);
  if(!box)return;
  occupied.push(box);const {x,y}=box;
  if(marker?.p.alive&&!full&&!dead)leader(g,anchor,box,color,12);
  g.fillStyle='#0c1923f4';g.fillRect(x,y,width,height);g.strokeStyle='#71889688';g.lineWidth=1;g.strokeRect(x+.5,y+.5,width-1,height-1);
  g.fillStyle=color;g.fillRect(x,y,3,height);const tx=x+pad,cy=y+(full?15:11);
  const bars=[4,8,11,6,8];bars.forEach((v,i)=>g.fillRect(tx+i*2.4,cy-v/2,1.5,v));
  g.font='bold '+(full?13:11)+'px '+sans;
  const shown=fitted(g,name,width-pad*2-19-g.measureText(badge).width);
  g.fillText(shown,tx+18,cy);
  if(dead){g.fillStyle='#9babb1';g.fillText(badge,tx+18+g.measureText(shown).width,cy);}
  let by=y+header;
  g.font='bold '+(full?22:14)+'px '+sans;g.fillStyle='#f6f5ef';for(const s of zh){g.fillText(s,tx,by+lineH*.43);by+=lineH;}
  g.font=(full?'16px ':'12px ')+sans;g.fillStyle='#bdced7';for(const s of raw){g.fillText(s,tx,by+rawH*.4);by+=rawH;}
  return true;
}
export function drawAudit(g:CanvasRenderingContext2D,cue:Cue,width:number,height:number):Rect|null{
  const fact=cue.fact_check;if(!fact)return null;
  const [kind]=verdict(fact.verdict);
  const color=kind==='accurate'?'#8ed3b6':kind==='false'?'#ffaaa2':'#f6b97a',box={x:9,y:height-62,w:width-18,h:53};
  g.save();g.fillStyle='#10202bf4';g.fillRect(box.x,box.y,box.w,box.h);
  g.fillStyle=color;g.fillRect(box.x,box.y,3,box.h);
  g.textAlign='left';g.textBaseline='middle';g.font='bold 11px '+sans;
  g.fillStyle='#bbc8cf';g.fillText('语音报点',box.x+12,box.y+15);g.fillStyle=color;g.fillText('战局实测',box.x+12,box.y+36);
  g.font='13px '+sans;g.fillStyle='#ecf0ef';g.fillText(fitted(g,fact.claim,box.w-81),box.x+69,box.y+15);
  g.fillStyle=color;g.fillText(fitted(g,fact.truth,box.w-81),box.x+69,box.y+36);g.restore();return box;
}
export function drawLabels(g:CanvasRenderingContext2D,markers:Marker[],cues:Cue[],focus:string|undefined,
  evidence:Set<string>,w:number,h:number,reserved:Rect[],mode:RenderMode='web',memory?:LabelMemory,sec=0,deadIds=new Set<string>()){
  const pad=mode==='fullscreen'?10:5,area={x:pad,y:pad,w:w-pad*2,h:h-pad*2};
  const talkers=new Set(cues.map(c=>c.steamid));
  const key=(m:Marker)=>!!m.role||evidence.has(m.p.steamid)||focus===m.p.steamid;
  const occupied=[...reserved,...markers.filter(m=>m.p.alive||key(m)).map(m=>{
    const r=unitRadius(mode,key(m)||talkers.has(m.p.steamid))+5;
    return {x:m.point[0]-r,y:m.point[1]-r,w:r*2,h:r*2+7};
  })];
  const rank=(m:Marker)=>evidence.has(m.p.steamid)?6:m.role==='target'?5:m.role==='focus'||m.p.steamid===focus?4:m.role==='caller'?3:m.role?2:1;
  const sorted=[...markers].sort((a,b)=>rank(b)-rank(a));
  const displayed:Cue[]=[];
  g.save();g.textAlign='left';g.textBaseline='middle';
  if(mode!=='pip'){
    // Keep the middle of the reported line of play visible beneath live subtitles.
    const keyed=markers.filter(m=>key(m)&&m.p.alive);
    const corridors:Rect[]=[];
    for(let i=0;i<keyed.length;i++)for(let j=i+1;j<keyed.length;j++){
      const a=keyed[i].point,b=keyed[j].point;
      const steps=Math.min(22,Math.ceil(Math.hypot(a[0]-b[0],a[1]-b[1])/15));
      for(let k=1;k<steps;k++){
        const t=k/steps;
        corridors.push({x:a[0]+(b[0]-a[0])*t-5,y:a[1]+(b[1]-a[1])*t-5,w:10,h:10});
      }
    }
    const quoteArea=[...occupied,...corridors];
    const spoken=new Set<string>();
    for(const cue of cues){
      if(spoken.has(cue.steamid))continue;
      const marker=markers.find(m=>m.p.steamid===cue.steamid);
      if(bubble(g,marker,cue,mode,area,quoteArea,deadIds.has(cue.steamid))){
        occupied.push(quoteArea[quoteArea.length-1]);
        spoken.add(cue.steamid);displayed.push(cue);
        if(mode==='fullscreen')break;
      }
    }
  }
  for(const m of sorted.filter(key))nameplate(g,m,true,evidence.has(m.p.steamid),mode,area,occupied,m.p.steamid===focus,memory,sec);
  if(mode==='web')for(const m of sorted.filter(m=>!key(m)&&!talkers.has(m.p.steamid)))
    nameplate(g,m,false,false,mode,area,occupied,false,memory,sec);
  g.restore();
  return displayed;
}
