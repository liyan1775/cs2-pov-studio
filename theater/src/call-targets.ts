import type {Cue, Frame} from './types';
import {lastAt} from './radar-map';
import {cueStart} from './cue-timing';
import {mapPlaceEntries} from './map-places';

// Older bundles carry free-form fact checks. Use only locations heard in the
// line itself: a reviewer's description may mention rotations in unrelated rooms.
const areas: Record<string, [RegExp, string[]][]> = {
  de_mirage: [
    [/宫殿|A\s*二楼|\bpalace\b|палас/iu, ['PalaceInterior']],
    [/二楼|屋里|\b(apps|apartments|house)\b|апсы|дом(?:е|а)?(?:\s|[?.!]|$)/iu, ['Apartments','House','BackAlley']],
    [/超市|厨房|\b(kitchen|market|shop)\b|кухн/iu, ['Shop','Market']],
    [/VIP|狙击窗|中窗|\b(window|nest)\b|окно/iu, ['SnipersNest']],
    [/白车|货车|\b(van|truck)\b|машина/iu, ['Truck','Van']],
    [/B小|\b(short|catwalk)\b|шорт/iu, ['Catwalk']],
    [/拱门|\bconnector\b|коннектор/iu, ['Connector']],
    [/下水道|\bunderpass\b|андер/iu, ['Underpass']],
  ],
  de_nuke: [
    [/三楼下|\bhell\b/iu, ['Hell']],
    [/三楼|\bheaven\b|хевен/iu, ['Heaven']],
    [/正门|\b(main|mini)\b|мейн/iu, ['Mini']],
    [/外场|\b(outside|yard)\b|улица/iu, ['Outside']],
    [/管道|\bvents?\b|вент/iu, ['Vents']],
    [/黄房顶|\bhut ?roof\b/iu, ['HutRoof']],
    [/黄房|\bhut\b|будка/iu, ['Hut']],
    [/铁板|\bramp\b|рампа/iu, ['Ramp']],
    [/K1|\bsecret\b|секрет/iu, ['Secret']],
    [/铁门|\bsqueaky\b/iu, ['Squeaky']],
  ],
  de_dust2: [[/\blong\b|длина|A大/iu,['LongA']],[/\b(short|catwalk)\b|шорт|A小/iu,['Catwalk','ExtendedA']]],
  de_inferno: [[/\bapps\b|апсы|二楼/iu,['Apartments']],[/\bbanana\b|банан|香蕉道/iu,['Banana']]],
  de_anubis: [[/\b(canal|water)\b|вода|水道/iu,['Canal','Water']]],
  de_ancient: [[/\bdonut\b|пончик|甜甜圈/iu,['House']],[/\bcave\b|пещера|黑屋/iu,['Cave']]],
  de_vertigo: [[/\belevators?\b|лифт|电梯/iu,['Elevator','Elevators']]],
  de_train: [[/\bivy\b|зелень|绿通/iu,['Ivy']]],
};
const commonAreas:[RegExp,string[]][]=[
  [/\b(a[ -]site|site a)\b|A\s*点|плент А/iu,['BombsiteA']],
  [/\b(b[ -]site|site b)\b|B\s*点|плент Б/iu,['BombsiteB']],
  [/\b(mid|middle)\b|мид|中路/iu,['Middle','Mid']],
];
const negative = /\b(clear|nothing|nobody|no[ -]?one|empty)\b|никого|пусто|нет|没人|无人|没有人|空|不对/iu;
const utility = /\b(smoke|flash(?:ing)?|molly|planting|rotate)\b|我封|我烧|给闪|封烟/iu;
const enemyCall = /\b(one|two|three|enemy|enemies|player|sniper)\b|один|двое|враг|有人|[一两三]个|[一两三]人|敌人/iu;
const spoken = (c:Cue & {en_text?:string}) => [c.raw_text,c.en_text,c.zh_text].filter(Boolean).join(' ');
function contains(text:string, word:string) {
  if (!word) return false;
  const escaped=word.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  return new RegExp('(?<![a-zа-яё0-9_])'+escaped+'(?![a-zа-яё0-9_])','iu').test(text);
}

export function callTargets(cue:Cue, frames:Frame[], names:Map<string,string[]>, map:string):string[] {
  const fact=cue.fact_check, text=spoken(cue), supplied=cue.evidence_steamids;
  if (negative.test(text) || utility.test(text) || ['inaccurate','false'].includes(fact?.verdict??'')) return [];
  if (supplied===undefined ? fact?.verdict!=='accurate' : !supplied.length) return [];
  const start=cueStart(cue), end=lastAt(frames,start,f=>f.sec);
  if (end<0 || start-frames[end].sec>1) return [];
  const route=frames.slice(lastAt(frames,start-2-1e-6,f=>f.sec)+1,end+1);
  const known=[...(areas[map]??[]),...commonAreas].find(([matches])=>matches.test(text))?.[1];
  const normalized=(p:string)=>(p||'').toLowerCase().replace(/[ _-]/g,'');
  const places=new Set((known??mapPlaceEntries(map).filter(([id,zh])=>contains(text,id)||text.includes(zh))
    .map(([id])=>id)).map(normalized));
  if(!places.size){
    for(const frame of route)for(const p of frame.players)if(contains(text,p.place))places.add(normalized(p.place));
  }
  const nearby=new Set(route.flatMap(f=>f.players.filter(p=>p.alive&&places.has(normalized(p.place))).map(p=>p.steamid)));
  const live=frames[end].players.filter(p=>p.alive&&(p.team==='T'||p.team==='CT')&&p.team!==cue.team);
  if(supplied!==undefined)return live.filter(p=>supplied.includes(p.steamid)&&(!places.size||nearby.has(p.steamid))).map(p=>p.steamid);
  const named=new Set([...names].filter(([,aliases])=>aliases.some(a=>contains(fact?.truth||'',a))).map(([id])=>id));
  return live.filter(p=>nearby.has(p.steamid)&&(named.size?named.has(p.steamid):enemyCall.test(text+' '+(fact?.claim??''))))
    .map(p=>p.steamid);
}
