import type { Frame, MatchEvent, Position, Vec3 } from './types';

export type Point = [number, number];
export type Project = (x:number,y:number) => Point;
export type RenderMode='web'|'fullscreen'|'pip';
export type MarkerRole='caller'|'target'|'focus'|'support'|'attacker'|'victim';
export interface UnitStyle {
  mode?:RenderMode;
  role?:MarkerRole;
  ghost?:boolean;
  damageAge?:number;
  deathAge?:number;
}
export const T_COLOR='#ffba67', CT_COLOR='#6bd5ec';
export const teamColor=(team:string)=>team==='T'?T_COLOR:CT_COLOR;
export const mono='"Cascadia Mono",Consolas,monospace';
export const sans='"Segoe UI","Microsoft YaHei UI","Microsoft YaHei",sans-serif';
export const display='"Barlow Condensed","Arial Narrow",Arial,sans-serif';
const tau=Math.PI*2;
const cut=(v:number)=>Math.max(0,Math.min(1,v));
function disk(g:CanvasRenderingContext2D,x:number,y:number,r:number){
  g.beginPath();g.arc(x,y,r,0,tau);
}
function ring(g:CanvasRenderingContext2D,x:number,y:number,r:number,color:string,width:number){
  disk(g,x,y,r);g.strokeStyle=color;g.lineWidth=width;g.stroke();
}
function ray(g:CanvasRenderingContext2D,x:number,y:number,dx:number,dy:number) {
  g.beginPath();g.moveTo(x,y);g.lineTo(dx,dy);g.stroke();
}
export function unitRadius(mode:RenderMode,important:boolean){
  return mode==='fullscreen'?(important?16:10.5):mode==='pip'?(important?8:5.5):(important?12:8.5);
}
// The white weapon shape stays upright; the notch and light cone carry world yaw.
function weaponGlyph(g:CanvasRenderingContext2D,weapon:string,r:number,number:number){
  const w=(weapon||'').toLowerCase();
  g.save();g.scale(r/12,r/12);g.fillStyle='#10222c';g.strokeStyle='#10222c';g.lineWidth=1.55;
  if(/deagle|eagle|usp|glock|pistol|p250|p2000|beretta|tec.?9|five.?seven|cz75|revolver/.test(w)){
    g.beginPath();g.moveTo(-7,-3.8);g.lineTo(7.3,-3.8);g.lineTo(7.3,-1);g.lineTo(.2,-.5);
    g.lineTo(-1,1.5);g.lineTo(-2,2);g.lineTo(-2.5,5.5);g.lineTo(-6,5.5);g.lineTo(-5,0);g.lineTo(-7,0);g.fill();
    g.beginPath();g.arc(-1.4,.5,1.8,0,Math.PI);g.stroke();
  }else if(/awp|ssg|scar|g3sg|scout/.test(w)){
    g.fillRect(-8,-1.7,12,2.8);g.fillRect(3,-1.45,7.5,1.25);
    g.fillRect(-3,-4.5,5.8,1.6);g.fillRect(-1.8,-3.5,1.3,2);
    g.beginPath();g.moveTo(-8,-1);g.lineTo(-10,0);g.lineTo(-10,3.4);
    g.lineTo(-4,1);g.lineTo(-4,3.4);g.lineTo(-2,3.4);g.lineTo(-1.4,.4);g.fill();
  }else if(/rifle|47|m4|sg|aug|famas|galil|mp[579]|mac|ump|bizon|90|nova|mag-?7|xm10|negev|m249|sawed|ak/.test(w)){
    g.beginPath();g.moveTo(-9,-2);g.lineTo(-5,-2);g.lineTo(-4,-3.4);g.lineTo(4,-3.4);
    g.lineTo(5,-2.2);g.lineTo(9,-2.2);g.lineTo(9,-.7);g.lineTo(4,-.7);g.lineTo(3,.3);g.lineTo(1,.3);
    g.lineTo(2.2,4.2);g.lineTo(.2,4.8);g.lineTo(-2,1);g.lineTo(-3,1);g.lineTo(-4,4);g.lineTo(-6,4);
    g.lineTo(-5,.5);g.lineTo(-9,2);g.fill();
  }else{
    g.font='bold 12px '+mono;g.textAlign='center';g.textBaseline='middle';g.fillText(String(number),0,.4);
  }
  g.restore();
}
function cornerSight(g:CanvasRenderingContext2D,r:number,size:number,color:string){
  g.save();g.strokeStyle=color;g.lineWidth=1.45;g.beginPath();
  for(let i=0;i<4;i++){g.moveTo(-r,-r+size);g.lineTo(-r,-r);g.lineTo(-r+size,-r);g.rotate(Math.PI/2);}
  g.stroke();g.restore();
}

export function player(g:CanvasRenderingContext2D,pos:Point,p:Position,number:number,
  sec:number,focus:boolean,speaking:boolean,evidence:boolean,extra:UnitStyle={}) {
  const [x,y]=pos,color=teamColor(p.team),mode=extra.mode??'web';
  const key=!!(focus||speaking||evidence||extra.role),r=unitRadius(mode,key);
  const angle=-p.yaw*Math.PI/180,damage=cut(1-(extra.damageAge??100)/.52);
  g.save();g.translate(x,y);
  if(!p.alive){
    const age=extra.deathAge??12;
    g.globalAlpha*=Math.max(key?.40:.12,1-cut(Math.max(0,age-.35)/2));
    g.strokeStyle=key?color:'#91a9b4';g.lineWidth=key?2.6:1.6;
    const cross=key?r*.62:3.4;
    ray(g,-cross,-cross,cross,cross);ray(g,cross,-cross,-cross,cross);
    g.restore();return;
  }
  const opacity=g.globalAlpha*(extra.ghost ? .56 : key ? 1 : .82);
  g.globalAlpha=opacity;
  const length=r*(key?4.8:3.2);
  g.save();g.rotate(angle);
  const cone=g.createRadialGradient(0,0,r*.5,0,0,length);
  cone.addColorStop(0,color+'82');cone.addColorStop(.55,color+'3b');cone.addColorStop(1,color+'00');
  g.fillStyle=cone;g.beginPath();g.moveTo(0,0);g.arc(0,0,length,-.47,.47);g.closePath();g.fill();
  g.fillStyle=color;g.beginPath();g.moveTo(r+7,0);g.lineTo(r-1,-4);g.lineTo(r-1,4);g.closePath();g.fill();
  g.restore();
  if(speaking){for(const phase of [0,.5]){const a=(sec*.93+phase)%1;
    g.globalAlpha=opacity*(1-a)*.84;ring(g,0,0,r+3+a*(mode==='pip'?9:17),color,1.6);}}
  g.globalAlpha=opacity;
  disk(g,0,1.4,r+2);g.fillStyle='#061017';g.fill();
  const face=g.createLinearGradient(-r,-r,r,r);face.addColorStop(0,p.team==='T'?'#ffe1a8':'#c2f2ff');face.addColorStop(.52,color);face.addColorStop(1,p.team==='T'?'#d18442':'#389bbd');
  disk(g,0,0,r);g.fillStyle=face;g.fill();
  if(extra.ghost)g.setLineDash([2,3]);
  ring(g,0,0,r+1,damage?'#fff1e0':focus?'#f5f5e6':'#152932',focus?1.9:1.15);g.setLineDash([]);
  weaponGlyph(g,p.weapon,r,number);
  if(p.flashed>0)ring(g,0,0,r+3,'#fffbd4',1.75);
  if(evidence||extra.role==='target')cornerSight(g,r+4,mode==='pip'?3.2:5.1,evidence?'#ffad85':color);
  if(key||p.hp<100){
    const width=r*1.8,by=r+(mode==='pip'?4:6);
    g.fillStyle='#071117';g.fillRect(-width/2-1,by-1,width+2,4.8);
    g.fillStyle='#475861';g.fillRect(-width/2,by,width,2.7);
    g.fillStyle=damage>.2?'#ff7053':p.hp<26?'#fa8369':color;
    g.fillRect(-width/2,by,width*cut(p.hp/100),2.7);
    if(damage){g.globalAlpha=damage;ring(g,0,0,r+5+(1-damage)*7,'#ffc59a',1.8);}
  }
  g.restore();
}

export function cooperation(g:CanvasRenderingContext2D,a:Point,b:Point,sec:number,
  kind:'call'|'engage'|'support'='support',mode:RenderMode='web'){
  const dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy);
  if(len<16)return;
  // Opposite ends of the exchange travel in opposite directions. Bending both
  // toward their own left separates the call and response as two distinct arcs.
  const bend=kind==='call'?Math.min(mode==='pip'?24:50,len*.39):
    kind==='engage'?Math.min(mode==='pip'?17:36,len*.27):Math.min(17,len*.10);
  const mx=(a[0]+b[0])/2-dy/len*bend,my=(a[1]+b[1])/2+dx/len*bend;
  const hi=kind==='engage'?'#ffe0a2':kind==='call'?'#9ce2ed':'#e8ba82';
  const width=mode==='pip'?1.35:mode==='fullscreen'?2.2:1.7;
  g.save();g.beginPath();g.moveTo(...a);g.quadraticCurveTo(mx,my,...b);
  g.lineWidth=width+2.5;g.strokeStyle='#0d1823a8';g.stroke();
  g.lineWidth=width;g.strokeStyle=hi;g.globalAlpha=.80;g.setLineDash(kind==='engage'?[9,5]:[3,6]);
  g.lineDashOffset=-sec*(kind==='call'?13:18);g.stroke();g.setLineDash([]);
  // A brief directional packet follows the actual quadratic, staying clear of both endpoints.
  const t=.12+((sec*.67+(kind==='engage'?.45:0))%1)*.76;
  const x=(1-t)**2*a[0]+2*(1-t)*t*mx+t*t*b[0],y=(1-t)**2*a[1]+2*(1-t)*t*my+t*t*b[1];
  g.translate(x,y);g.rotate(Math.atan2((1-t)*(my-a[1])+t*(b[1]-my),(1-t)*(mx-a[0])+t*(b[0]-mx)));
  g.globalAlpha=.97;g.fillStyle=hi;g.beginPath();g.moveTo(3.4,0);g.lineTo(-2.4,-2.3);g.lineTo(-2.4,2.3);g.fill();
  g.restore();
}

const lifetime:Record<string,number>={smoke:18,flash:1.25,he:.85,molotov:7,weapon_fire_burst:.19,
  kill:1.65,hurt:.30,bomb_planted:2.4,bomb_defused:3.2,bomb_begindefuse:10};
const firearms=new Set(('ak47 aug awp bizon cz75a deagle elite famas fiveseven g3sg1 galilar glock hkp2000 m249 m4a1 '+
  'm4a1_silencer mac10 mag7 mp5sd mp7 mp9 negev nova p250 p90 revolver sawedoff scar20 sg556 ssg08 tec9 ump45 usp_silencer xm1014').split(' '));
export const hasGunTrace=(event:MatchEvent)=>firearms.has((event.weapon||'').toLowerCase().replace(/^weapon_/,''));
type Plume='smoke'|'molotov'|'he'|'flash';
const sprites=new Map<Plume,HTMLCanvasElement>();
function plume(type:Plume){
  const cached=sprites.get(type);if(cached)return cached;
  const im=document.createElement('canvas');im.width=im.height=96;const ctx=im.getContext('2d')!;
  const stops:Record<Plume,string[]>={smoke:['#d5e1e7c2','#a2b6c2aa','#657c8e4c','#33485600'],
    molotov:['#ffe793bd','#ff973a99','#fa4b2637','#ff450000'],he:['#fff5caed','#ffb66bc7','#ff783a52','#ed652100'],
    flash:['#ffffffee','#fffde8b0','#fff8c851','#fff6d900']};
  const glow=ctx.createRadialGradient(44,40,1,48,48,48);
  [.0,.38,.73,1].forEach((p,i)=>glow.addColorStop(p,stops[type][i]));
  ctx.fillStyle=glow;ctx.fillRect(0,0,96,96);sprites.set(type,im);return im;
}
function utility(g:CanvasRenderingContext2D,type:Plume,x:number,y:number,r:number,age:number,seed:number){
  const tex=plume(type),life=lifetime[type],fade=Math.min(1,(life-age)/(type==='smoke'?2.4:.7));
  g.save();g.translate(x,y);g.globalAlpha*=fade;
  if(type==='smoke'||type==='molotov'){
    const smoke=type==='smoke',count=smoke?8:7;
    for(let i=0;i<count;i++){
      const phase=i*2.39996+seed*.23;
      const spread=i===0?.02:.45+.09*Math.sin(phase*2.3);
      const speed=smoke?.15:1.3;
      const px=Math.cos(phase+age*speed*.15)*r*spread;
      const py=Math.sin(phase+age*speed*.15)*r*spread+Math.cos(age*speed+i)*r*.047;
      const s=r*(smoke?.72:.68)*(1+.075*Math.sin(phase+age*speed));
      g.drawImage(tex,px-s,py-s,s*2,s*2);
    }
    g.lineWidth=1;g.strokeStyle=smoke?'#bbd0dc66':'#ffa65e69';g.setLineDash([2,4]);disk(g,0,0,r);g.stroke();g.setLineDash([]);
    g.beginPath();g.arc(0,0,r+2,-Math.PI/2,-Math.PI/2+tau*(1-age/life));
    g.strokeStyle=smoke?'#b8d2ddd6':'#ffa270b8';g.lineWidth=2;g.stroke();
  }else{
    g.drawImage(tex,-r,-r,r*2,r*2);
    g.globalAlpha*=1-age/life;ring(g,0,0,r*.88,type==='flash'?'#fffbd7':'#ffb273',1.5);
  }g.restore();
}

export function eventMark(g:CanvasRenderingContext2D,e:MatchEvent,sec:number,project:Project,
  pxPerUnit:number,positions:Position[],onFloor:(z:number)=>boolean,replay=false){
  const age=sec-e.sec,life=lifetime[e.type]??0;if(age<0||age>=life)return;
  const actor=positions.find(p=>p.steamid===e.actor_steamid);
  const actorPos:Vec3|undefined=e.actor_pos??(actor?[actor.x,actor.y,actor.z]:undefined);
  const hit=positions.find(p=>p.steamid===e.victim_steamid);
  const victim:Vec3|undefined=e.victim_pos??(hit?[hit.x,hit.y,hit.z]:undefined);
  const isUtil=['smoke','flash','he','molotov'].includes(e.type);
  const combat=e.type==='kill'||e.type==='hurt';
  const primary=isUtil?e.pos:(combat?victim??actorPos:e.pos??actorPos);
  if(!primary)return;
  const remote=!onFloor(primary[2]),actorHere=!!actorPos&&onFloor(actorPos[2]);
  if(remote&&!isUtil&&!(combat&&actorHere))return;
  const [x,y]=project(primary[0],primary[1]);g.save();
  if(isUtil){
    const type=e.type as Plume;
    const extent={smoke:145,flash:220,he:175,molotov:155}[type];
    const growth=Math.min(1,.18+age*(type==='smoke'?2.2:5.0));
    if(remote){g.globalAlpha=.40;g.setLineDash([3,4]);}
    utility(g,type,x,y,Math.max(5,extent*pxPerUnit*growth),age,e.tick%131);
  }else if(e.type.startsWith('bomb_')){
    const defusing=e.type==='bomb_begindefuse',phase=defusing?age%1:age;
    g.globalAlpha=defusing?1-phase*.8:1-age/life;
    ring(g,x,y,10+phase*17,e.type==='bomb_planted'?'#f7cc80':CT_COLOR,2);
  }else{
    const traceLife=replay&&e.type==='kill'?.62:.17;
    const color=teamColor(e.actor_team??actor?.team??'CT');
    if(actorPos&&hasGunTrace(e)&&age<traceLife){
      const a=project(actorPos[0],actorPos[1]),yaw=-(actor?.yaw??0)*Math.PI/180;
      const b=victim?project(victim[0],victim[1]):[a[0]+Math.cos(yaw)*78,a[1]+Math.sin(yaw)*78];
      const mid:Point=[(a[0]+b[0])/2,(a[1]+b[1])/2],bright=1-age/traceLife;
      const stroke=(start:Point,end:Point,ghost:boolean)=>{
        g.globalAlpha=bright*(ghost?.52:1);g.setLineDash(ghost?[5,4]:[]);
        if(replay&&e.type==='kill'){g.strokeStyle=color+'68';g.lineWidth=6;ray(g,...start,...end);}
        g.strokeStyle=color;g.lineWidth=e.type==='kill'?2.5:1.8;ray(g,...start,...end);
      };
      stroke(a,mid,!actorHere);stroke(mid,[b[0],b[1]],remote);
      g.setLineDash([]);
    }
    if(e.type==='kill'){
      g.translate(x,y);g.globalAlpha=(1-age/life)*(remote?.60:1);
      if(remote)g.setLineDash([3,2]);
      g.strokeStyle=color;g.lineWidth=2.2;
      ray(g,-6,-6,6,6);ray(g,6,-6,-6,6);
    }
  }g.restore();
}

export function bombMark(g:CanvasRenderingContext2D,bomb:Frame['bomb'],sec:number,project:Project,otherFloor?:'upper'|'lower'){
  if(!bomb?.pos||!['carried','dropped','planted','planting','defusing','defused'].includes(bomb.state))return;
  let [x,y]=project(bomb.pos[0],bomb.pos[1]);g.save();
  if(bomb.state==='carried'){x+=13;y-=13;}
  const color=bomb.state.startsWith('defus')?CT_COLOR:'#ffd68b';
  if(['planted','planting','defusing'].includes(bomb.state)){
    for(const shift of [0,.5]){
      const t=(sec*(bomb.state==='defusing'?1.4:.8)+shift)%1;
      g.globalAlpha=(otherFloor?.47:.88)*(1-t);ring(g,x,y,8+t*24,color,1.8);
    }
  }
  g.globalAlpha=otherFloor?.65:1;g.fillStyle='#152328';g.strokeStyle=color;g.lineWidth=1.15;
  if(otherFloor)g.setLineDash([3,2]);
  g.fillRect(x-8,y-5,16,10);g.strokeRect(x-8,y-5,16,10);
  g.fillStyle=color;g.font='bold 8px '+mono;g.textBaseline='middle';g.textAlign='center';g.fillText('C4',x,y+.4);
  if(otherFloor){
    g.font='bold 11px '+sans;g.textAlign='left';g.fillText(otherFloor==='lower'?'↓ 下层':'↑ 上层',x+11,y);
  }
  g.restore();
}
