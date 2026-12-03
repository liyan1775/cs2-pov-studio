import outlines from './radar-outlines.json';
import type { Frame, Position } from './types';

export interface MapSpec {
  x: number;
  y: number;
  scale: number;
  bounds: [number, number, number, number];
  cutoff?: number;
  sites?: [string, number, number, ('upper'|'lower')?][];
}

export const maps: Record<string, MapSpec> = {
  de_mirage: {x:-3230, y:1713, scale:5, bounds:[104,150,990,880], sites:[['B',235,285], ['A',556,779], ['超市',263,450], ['B二楼',341,195]]},
  de_dust2: {x:-2476, y:3239, scale:4.4, bounds:[50,15,975,1005], sites:[['B',209,135],['A',818,170]]},
  de_anubis: {x:-2796, y:3328, scale:5.22, bounds:[154,28,885,985], sites:[['B',335,505], ['A',766,271]]},
  de_inferno: {x:-2087, y:3870, scale:4.9, bounds:[70,66,973,949], sites:[['B',492,218],['A',826,691]]},
  de_nuke: {x:-3453, y:2887, scale:7, cutoff:-495, bounds:[55,265,1010,790], sites:[['A',590,548,'upper'],['B',606,568,'lower'],['黄房',547,549,'upper'],['铁板',575,373,'upper']]},
  de_ancient: {x:-2953, y:2164, scale:5, bounds:[128,77,873,937], sites:[['A',297,287],['B',779,402]]},
  de_vertigo: {x:-3168, y:1762, scale:4, cutoff:11700, bounds:[117,145,818,866], sites:[['B',242,290,'upper'],['A',717,625,'upper']]},
  de_train: {x:-2308, y:2078, scale:4.082077, cutoff:-50, bounds:[29,69,1006,955], sites:[['A',663,509],['B',782,852]]},
};

export function project(spec: MapSpec, x: number, y: number): [number, number] {
  return [(x-spec.x)/spec.scale, (spec.y-y)/spec.scale];
}

export function lastAt<T>(list: T[], time: number, getTime: (item: T) => number) {
  let lo=0, hi=list.length;
  while (lo<hi) {
    const mid=(lo+hi)>>>1;
    if (getTime(list[mid])<=time) lo=mid+1;
    else hi=mid;
  }
  return lo-1;
}

export function sample(frames: Frame[], time: number): {players: Position[], bomb: Frame['bomb']|null} {
  const i=lastAt(frames,time,f=>f.sec), a=frames[i], b=frames[i+1];
  if (!a) return {players:[], bomb:null};
  if (!b || time===a.sec || b.sec<=a.sec || b.sec-a.sec>1.1) return {players:a.players, bomb:a.bomb};
  const t=(time-a.sec)/(b.sec-a.sec);
  const players=a.players.map(p=>{
    const q=b.players.find(next=>next.steamid===p.steamid);
    if (!q || !p.alive || !q.alive || Math.hypot(q.x-p.x,q.y-p.y)>512) return p;
    const delta=((q.yaw-p.yaw+540)%360)-180;
    return {...p,x:p.x+(q.x-p.x)*t,y:p.y+(q.y-p.y)*t,z:p.z+(q.z-p.z)*t,yaw:p.yaw+delta*t};
  });
  let bomb=a.bomb;
  if (bomb?.pos && b.bomb?.pos && bomb.state===b.bomb.state) {
    const q=b.bomb.pos, p=bomb.pos;
    bomb={...bomb, pos:[p[0]+(q[0]-p[0])*t,p[1]+(q[1]-p[1])*t,p[2]+(q[2]-p[2])*t]};
  }
  return {players,bomb};
}

export function unknownMap(frames: Frame[]): MapSpec {
  let left=Infinity,right=-Infinity,top=-Infinity,bottom=Infinity;
  for (const frame of frames) for (const p of frame.players) {
    left=Math.min(left,p.x); right=Math.max(right,p.x);
    top=Math.max(top,p.y); bottom=Math.min(bottom,p.y);
  }
  if (!Number.isFinite(left)) return {x:-3000,y:3000,scale:6,bounds:[0,0,1024,1024]};
  const scale=Math.max(right-left,top-bottom,1500)/900;
  return {x:(left+right)/2-512*scale,y:(top+bottom)/2+512*scale,scale,bounds:[0,0,1024,1024]};
}

// Color grade the actual radar once at native resolution. Keep doors, clutter and
// interior height changes visible when the 1024-unit plate is scaled down.
function plate(image: HTMLImageElement) {
  const layer=document.createElement('canvas');
  layer.width=layer.height=1024;
  const g=layer.getContext('2d')!;
  g.drawImage(image,0,0,1024,1024);
  const pixels=g.getImageData(0,0,1024,1024), out=pixels.data, src=new Uint8ClampedArray(out);
  for (let index=0;index<src.length;index+=4) {
    const alpha=src[index+3];
    if (alpha<6) continue;
    const r=src[index], gr=src[index+1], b=src[index+2];
    const light=.28*r+.54*gr+.18*b;
    const edge=index>8192 && index+8192<src.length && index%4096>7 && index%4096<4088;
    const outer=edge && Math.min(src[index-5],src[index-8189],src[index+11],src[index+8195])<alpha-95;
    const bevel=edge?Math.max(0,gr-Math.min(src[index-7],src[index-8191],src[index+9],src[index+8193])-5):0;
    const detail=Math.min(54,bevel*1.5), warm=Math.max(0,r-b);
    const x=index/4%1024,y=Math.floor(index/4096);
    const seam=x%32===0||y%32===0?3.7:0;
    const grain=((x*29+y*47+x*y*3)%17)/17*2;
    const shade=outer?132:6+light*.43+detail*.75+seam+grain;
    out[index]=shade+warm*.22;
    out[index+1]=shade+9;
    out[index+2]=shade+15-warm*.18;
  }
  g.putImageData(pixels,0,0);
  return layer;
}

const plates=new Map<string,HTMLCanvasElement|null>();
const vectors=new Map<string,Path2D>();
const loading=new Map<string,Promise<void>>();
interface Architecture {footprint:string;surfaces:string[];ink:string;material:string}

// Rasterize the measured vectors at 3× only once. Internal contours stay crisp
// at the director's maximum crop without tracing a full map on every video frame.
function architecture(shape:Architecture,key:string){
  const side=3072, layer=document.createElement('canvas');
  layer.width=layer.height=side;
  const g=layer.getContext('2d')!,footprint=new Path2D(shape.footprint),walls=new Path2D(shape.ink);
  g.scale(3,3);g.lineJoin='round';g.lineCap='round';
  g.fillStyle='#101f2a';g.fill(footprint,'evenodd');
  g.save();g.clip(footprint,'evenodd');
  const colors=['#182a36','#1d303e','#233846','#273e4b','#2c4653','#334d59','#395561','#435f6a','#4b6974'];
  shape.surfaces.forEach((s,i)=>{
    const path=new Path2D(s),color=colors[Math.round(i*8/Math.max(1,shape.surfaces.length-1))];
    g.fillStyle=color;g.fill(path,'evenodd');
  });
  const material=new Path2D(shape.material);
  g.fillStyle='#a8855030';g.fill(material,'evenodd');
  g.save();g.clip(material,'evenodd');g.lineWidth=.18;g.strokeStyle='#e4cc9d33';
  g.beginPath();for(let x=-1024;x<=1024;x+=6){g.moveTo(x,1024);g.lineTo(x+1024,0);}
  g.stroke();g.restore();
  // A measured leading edge, a shallow lip, and the actual wall footprint.
  g.save();g.translate(.80,1.12);g.fillStyle='#0b1b26b3';g.fill(walls,'evenodd');g.restore();
  g.save();g.translate(-.50,-.53);g.fillStyle='#829eaaac';g.fill(walls,'evenodd');g.restore();
  g.fillStyle='#192e3cdc';g.fill(walls,'evenodd');
  g.lineWidth=.18;g.strokeStyle='#b2d0d940';
  g.beginPath();
  for(let n=0;n<=1024;n+=16){g.moveTo(n,0);g.lineTo(n,1024);g.moveTo(0,n);g.lineTo(1024,n);}
  g.stroke();
  g.strokeStyle='#a6cadb45';g.lineWidth=.32;g.beginPath();
  for(let x=0;x<1024;x+=64)for(let y=0;y<1024;y+=64){
    g.moveTo(x-1.4,y);g.lineTo(x+1.4,y);g.moveTo(x,y-1.4);g.lineTo(x,y+1.4);
  }
  g.stroke();g.restore();
  g.lineWidth=.57;g.strokeStyle='#91a9b4bb';g.stroke(footprint);
  if(key==='de_nuke'){
    // The two bright circular reactor caps occupy 17×17 pixels in the source
    // at (576,504) and (594,504). Preserve those curves at broadcast zoom.
    for(const x of [584,602]){
      const y=512,r=8.5;
      g.fillStyle='#122632';g.beginPath();g.ellipse(x+.4,y+1.1,r+.9,r+.9,0,0,2*Math.PI);g.fill();
      const drum=g.createLinearGradient(x-r,y-r,x+r,y+r);
      drum.addColorStop(0,'#718c97');drum.addColorStop(.37,'#506a77');drum.addColorStop(1,'#354c59');
      g.fillStyle=drum;g.strokeStyle='#95aeb8';g.lineWidth=.52;
      g.beginPath();g.arc(x,y,r,0,2*Math.PI);g.fill();g.stroke();
      g.strokeStyle='#253d4c';g.lineWidth=.35;g.beginPath();g.arc(x,y,r-1.25,0,2*Math.PI);g.stroke();
    }
  }
  return layer;
}

export function preparePlate(key:string):Promise<void>{
  if(!(outlines as Record<string,string>)[key])return Promise.resolve();
  let job=loading.get(key);
  if(!job){
    plates.set(key,null);
    job=(async()=>{
      try{
        const res=await fetch('/radars/geometry/'+key+'.json');
        if(!res.ok)throw new Error('missing geometry');
        const data=await res.json() as Architecture;
        plates.set(key,architecture(data,key));
      }catch{
        const image=new Image();image.src='/radars/'+key+'.png';
        try{await image.decode();plates.set(key,plate(image));}catch{/* embedded silhouette */}
      }
      // Limit retained high-resolution surfaces when browsing many matches.
      while(plates.size>4){
        const oldest=plates.keys().next().value as string;
        plates.delete(oldest);loading.delete(oldest);
      }
    })();
    loading.set(key,job);
  }
  return job;
}
export function drawPlate(g: CanvasRenderingContext2D, key: string) {
  const source=(outlines as Record<string,string>)[key];
  if (!source) return;
  if (!plates.has(key))void preparePlate(key);
  let path=vectors.get(key);
  if (!path) {path=new Path2D(source); vectors.set(key,path);}
  g.save();
  g.translate(0,3);
  g.fillStyle='#081116';
  g.fill(path,'evenodd');
  g.lineWidth=1;g.strokeStyle='#53707970';g.stroke(path);
  g.restore();
  const bitmap=plates.get(key);
  if (bitmap) g.drawImage(bitmap,0,0,1024,1024);
  else {
    g.fillStyle='#3b484b'; g.fill(path,'evenodd');
    g.strokeStyle='#869695'; g.lineWidth=1.6; g.stroke(path);
  }
}
