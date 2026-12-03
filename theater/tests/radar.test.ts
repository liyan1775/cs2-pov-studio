import test from 'node:test';
import assert from 'node:assert/strict';
import {actualBundle,hasActual} from './actual-bundle';
import {Radar} from '../src/radar';
import {maps,sample} from '../src/radar-map';
import {mapPlace} from '../src/map-places';
import {FloorSelection,ongoingDefuse,radarUnits,recentEvents} from '../src/radar-state';
import {bombMark,eventMark,CT_COLOR,T_COLOR} from '../src/radar-marks';
import {drawLabels,type Marker} from '../src/radar-labels';
import type {MatchEvent,Position} from '../src/types';

// Record the player's dark backing disc at the actual fill call. Counting sampled
// positions alone would still pass if a later rendering mode discarded bystanders.
function probe(){
  const paint={discs:[] as number[],texts:[] as string[],strokes:[] as string[],dashes:[] as number[][]};
  const state={globalAlpha:1,fillStyle:'',strokeStyle:''},stack:typeof state[]=[];
  const ops:Record<string,Function>={
    save:()=>stack.push({...state}),restore:()=>Object.assign(state,stack.pop()),
    fill:()=>{if(state.fillStyle==='#061017')paint.discs.push(state.globalAlpha);},
    stroke:()=>paint.strokes.push(state.strokeStyle),setLineDash:(v:number[])=>paint.dashes.push(v),
    fillText:(v:string)=>paint.texts.push(v),measureText:(v:string)=>({width:(v||'').length*8}),
    createRadialGradient:()=>({addColorStop(){}}),createLinearGradient:()=>({addColorStop(){}}),
  };
  const g=new Proxy(state,{get:(s,k:string)=>s[k as keyof typeof s]??ops[k]??(()=>{})}) as unknown as CanvasRenderingContext2D;
  const canvas={getContext:()=>g,clientWidth:1920,clientHeight:1080,width:1920,height:1080,style:{},
    addEventListener(){}} as unknown as HTMLCanvasElement;
  return {paint,g,canvas};
}

for(const [folder,round] of [['wonderful_jl_mirage',18],['zywoo_nuke',12]] as const){
  test(folder+' real survivors and recent deaths in every radar mode',{skip:!hasActual(folder)},async t=>{
    const bundle=actualBundle(folder,round),{paint,canvas}=probe();
    const previous=['window','document','Path2D','fetch'].map(key=>[key,Object.getOwnPropertyDescriptor(globalThis,key)] as const);
    t.after(()=>{for(const [key,old] of previous){
      if(old)Object.defineProperty(globalThis,key,old);else Reflect.deleteProperty(globalThis,key);
    }});
    Object.assign(globalThis,{window:{devicePixelRatio:1},document:{fonts:{ready:Promise.resolve()},createElement:()=>probe().canvas},
      Path2D:class{},fetch:async()=>({ok:true,json:async()=>({surfaces:[]})})});
    const radar=new Radar(canvas);
    radar.setBundle(bundle);await radar.ready();
    const id=(name:string)=>bundle.match.players.find(p=>p.display_name===name)!.steamid;
    const focus=id(round===18?'w0nderful':'ZywOo');
    const points:{sec:number,required:string[]}[]=[];
    if(round===18){
      const kills=bundle.events.filter(e=>e.type==='kill'&&e.sec>=1800);
      assert.equal(kills.length,6);
      for(const e of kills)for(const offset of [-.1,.1]){
        points.push({sec:e.sec+offset,required:[e.actor_steamid!,e.victim_steamid!]});
      }
      for(const sec of [1822,1823,1824])points.push({sec,required:[id('kiy0o'),id('Libido-')]});
    }else{
      for(const [cue,who] of [['c328','-ToBy'],['c332','-ToBy'],['c335','CHRISM'],['c338','LogicseR']]){
        points.push({sec:bundle.cues.find(c=>c.cue_id===cue)!.match_start_sec+.1,required:[id(who)]});
      }
    }
    for(const {sec,required} of points){
      const sampled=sample(bundle.frames,sec);
      const units=radarUnits(sampled.players,recentEvents(bundle.events,sec),sec);
      for(const who of required)assert.ok(units.visible.some(p=>p.steamid===who),who+' at '+sec);
      for(const mode of ['web','fullscreen','replay','pip'] as const){
        paint.discs.length=0;paint.texts.length=0;
        radar.draw(sec,{focus,mode,speed:1.5});
        assert.equal(paint.discs.length,units.visible.filter(p=>p.alive).length,mode+' at '+sec);
        assert.ok(paint.discs.every(alpha=>alpha>=.55),mode+' token opacity');
        if(sampled.bomb?.pos)assert.ok(paint.texts.includes('C4'),mode+' C4');
      }
    }
    for(const place of new Set(bundle.frames.flatMap(f=>f.players.map(p=>p.place)).filter(Boolean))){
      assert.match(mapPlace(bundle.match.map_name,place),/[\u3400-\u9fff]/,place);
    }
    radar.destroy();
  });
}

test('compact replay plates preserve the weapon at both export sizes, even after a long route',()=>{
  for(const [w,h] of [[1920,1080],[1280,720]]){
    for(const [weapon,name] of [['Desert Eagle','DEAGLE'],['AK-47','AK-47'],['M4A1-S','M4A1-S'],['AWP','AWP']]){
      const {g,paint}=probe();
      const marker={p:{alive:true,steamid:'focus',team:'T',hp:48,weapon},role:'focus',point:[w/2,h/2],
        route:'B二楼 → B 点 → 超市 → 后巷 → 二楼入口',name:'w0nderful'} as Marker;
      drawLabels(g,[marker],[],'focus',new Set(),w,h,[],'fullscreen');
      assert.ok(paint.texts.some(text=>text.endsWith('48 HP · '+name)),w+': '+paint.texts.join(' / '));
    }
  }
});

test('a dead caller gets no entity plate or leader, and a held caption identifies spectating',()=>{
  const {g,paint}=probe();
  const marker={p:{alive:false,steamid:'jl',team:'T',hp:0},role:'caller',deathAge:.4,point:[500,400],name:'jL-'} as Marker;
  drawLabels(g,[marker],[],'jl',new Set(),1280,720,[],'fullscreen');
  assert.deepEqual(paint.texts,[]);assert.deepEqual(paint.strokes,[]);
  const cue={steamid:'jl',team:'T',speaker:'jL-',zh_text:'走',raw_text:'Go'} as never;
  drawLabels(g,[],[cue],'jl',new Set(),1280,720,[],'fullscreen',new Map(),0,new Set(['jl']));
  assert.ok(paint.texts.includes(' · 阵亡观战'));assert.ok(paint.texts.includes('jL-'));
});

test('floor selection rejects one-second reversals, all eight maps have sites',()=>{
  const floor=new FloorSelection();
  assert.equal(floor.choose(false,0),false);
  for(const time of [.1,.5,1.1])assert.equal(floor.choose(true,time),false);
  assert.equal(floor.choose(false,1.2),false);
  assert.equal(floor.choose(true,2),false);assert.equal(floor.choose(true,3.16),true);
  assert.equal(Object.keys(maps).length,8);
  for(const spec of Object.values(maps))for(const site of ['A','B'])assert.ok(spec.sites?.some(s=>s[0]===site));
});

test('cross-floor frags keep both team colors, remote C4 and true utility impact locations',()=>{
  const project=(x:number,y:number):[number,number]=>[x,y],onFloor=(z:number)=>z>0;
  for(const [color,team] of [[CT_COLOR,'CT'],[T_COLOR,'T']] as const){
    for(const z of [100,-100]){
      const {g,paint}=probe();
      const event={sec:10,type:'kill',actor_team:team,actor_pos:[0,0,z],victim_pos:[20,15,-z],weapon:'awp'} as MatchEvent;
      eventMark(g,event,10.1,project,1,[],onFloor,true);
      assert.ok(paint.strokes.includes(color));assert.ok(paint.dashes.some(v=>v.length));
    }
  }
  const {g,paint}=probe();
  eventMark(g,{sec:10,type:'smoke',actor_pos:[5,2,5]} as MatchEvent,10.1,project,1,[],onFloor);
  assert.deepEqual(paint.strokes,[]);
  bombMark(g,{state:'planted',pos:[1,2,-4],site:'B'},4,project,'lower');
  assert.ok(paint.dashes.some(v=>v.length));assert.ok(paint.texts.includes('↓ 下层'));
});

test('history excludes its preceding sample and defuse pulses stop on death, completion or round end',()=>{
  const event=(sec:number,type:string,more={})=>({sec,type,...more}) as MatchEvent;
  const old=event(.9,'kill',{victim_steamid:'old'}),start=event(17,'bomb_begindefuse',{actor_steamid:'d'});
  assert.deepEqual(recentEvents([old,start],20),[start]);
  assert.ok(ongoingDefuse(start,[start],24));
  for(const end of [event(23,'kill',{victim_steamid:'d'}),event(23,'bomb_defused')]){
    assert.equal(ongoingDefuse(start,[start,end],24),false);
  }
  assert.equal(ongoingDefuse(start,[start],24,23),false);
});
