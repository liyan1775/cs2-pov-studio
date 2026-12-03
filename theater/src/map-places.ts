// Demo last_place_name values are map-specific (Catwalk on Nuke is not Mirage B short).
const common: Record<string,string> = {
  BombsiteA:'A 点',BombsiteB:'B 点',CTSpawn:'警家',TSpawn:'匪家',Middle:'中路',TopofMid:'中路顶',
  Connector:'连接',Ramp:'坡道',Ladder:'梯子',Stairs:'楼梯',Outside:'外场',BackAlley:'后巷',
  Alley:'小巷',Tunnel:'隧道',UpperTunnel:'上层隧道',LowerTunnel:'下层隧道',TunnelStairs:'隧道楼梯',
  Walkway:'走道',Water:'水下',Roof:'屋顶',Bridge:'桥',Kitchen:'厨房',Heaven:'高台',Main:'正门',
  TRamp:'匪家斜坡',Balcony:'阳台',Apartments:'公寓',Catwalk:'高架走道',SnipersNest:'狙击位',
};
const byMap: Record<string,Record<string,string>> = {
  de_mirage:{
    Apartments:'B二楼',House:'二楼入口',BackAlley:'二楼后巷',Van:'白车',Truck:'白车',Shop:'超市',Market:'超市',
    Catwalk:'B小',Connector:'拱门',SnipersNest:'跳台窗口',SideAlley:'侧巷',PalaceAlley:'宫殿外巷',
    PalaceInterior:'A二楼',PalaceTunnel:'宫殿通道',Scaffolding:'木板',Underpass:'下水道',
    Jungle:'丛林',Ladder:'梯子房',Stairs:'跳台',TRamp:'A坡',TopofMid:'中路远点',TicketBooth:'售票亭',
  },
  de_nuke:{
    Admin:'控制室外',Catwalk:'外场猫道',Control:'控制室',Crane:'吊车',Decon:'消毒间',Garage:'大仓',
    Heaven:'三楼',Hell:'三楼下',Hut:'黄房',HutRoof:'黄房顶',Lobby:'大厅',LockerRoom:'更衣室',
    Mini:'正门',Observation:'观察室',Rafters:'横梁',Ramp:'铁板',Secret:'秘密通道',Silo:'油罐',
    Squeaky:'铁门',Trophy:'奖杯房',Tunnels:'地下通道',Vending:'贩卖机',Vents:'通风管',
  },
  de_dust2:{
    ARamp:'A坡',BDoors:'B门',Catwalk:'A小',ExtendedA:'A小平台',Hole:'B狗洞',LongA:'A大',
    LongDoors:'A大门',MidDoors:'中门',OutsideLong:'A门外',OutsideTunnel:'B洞外',Pit:'A大坑',
    ShortStairs:'A小楼梯',Side:'侧道',UnderA:'A平台下',UpperTunnel:'B洞',LowerTunnel:'中洞',
  },
  de_inferno:{
    Apartments:'A二楼',Arch:'拱门',Banana:'香蕉道',Deck:'露台',Library:'书房',LowerMid:'中路下段',
    Pit:'大坑',Quad:'四方位',Ruins:'教堂',SecondMid:'侧道',Underpass:'下水道',Upstairs:'二楼楼梯',
  },
  de_anubis:{
    BackofB:'B后点',Bricks:'砖墙',CTSideUpper:'警家高台',Canal:'运河',Fountain:'喷泉',Main:'A门',
    MidDoors:'中门',OutsideLong:'长道外',Palace:'宫殿',Ruins:'遗迹',Street:'大街',TSideUpper:'匪家高台',TStairs:'匪家楼梯',
  },
  de_ancient:{
    House:'甜甜圈',MainHall:'A厅',Ramp:'B坡',Ruins:'遗迹',SideEntrance:'侧门',SideHall:'侧厅',
    TSideLower:'匪侧下层',TSideUpper:'匪侧高台',Alley:'小道',TopofMid:'中路顶',
  },
  de_vertigo:{
    ARamp:'A坡',BSite:'B点',BackofA:'A后点',BackofB:'B后点',BigCrane:'大吊车',Bridge:'桥面',
    Crane:'吊车',CraneRoom:'吊车房',Elevator:'电梯',Elevators:'电梯间',Generator:'发电机',
    LowerArea:'下层',Scaffolding:'脚手架',Side:'侧道',SideHall:'侧厅',Stairs:'B楼梯',
    TStairs:'匪家楼梯',TopofStairs:'楼梯顶',Underpass:'下层通道',Mid:'中路',MidBoost:'中路双架',
    Tunnels:'隧道',LadderBottom:'梯子底',LadderTop:'梯子顶',Construction:'施工区',Pit:'大坑',TCorridorUp:'匪侧上层走廊',
    BackDoor:'后门',APlatform:'A平台',BPlatform:'B平台',
  },
  de_train:{
    BackofA:'A后点',BackofB:'B后点',Ivy:'绿通',Ladder:'红楼梯',PopDog:'狗洞',
    TMain:'匪口',Train:'火车',TrainYard:'车场',BombTrain:'包车',ElectricalBox:'电箱',EBox:'电箱',
    ZConnector:'Z连接',UpperRamp:'高坡',LowerRamp:'低坡',Tunnel1:'一号通道',Tunnel2:'二号通道',
    Alley:'小巷',OldTrain:'旧火车',Tunnels:'隧道',Dumpster:'垃圾箱',Kitchen:'厨房',Showers:'淋浴间',
    LadderTop:'红楼梯上',LadderBottom:'红楼梯下',Scaffolding:'脚手架',TStairs:'匪家楼梯',
    BPlatform:'B平台',LockerRoom:'更衣室',
  },
};

const normalize=(id:string)=>id.replace(/[ _-]/g,'').toLowerCase();
const index=(table:Record<string,string>)=>new Map(Object.entries(table).map(([id,zh])=>[normalize(id),zh]));
const shared=index(common);
const areas=new Map(Object.entries(byMap).map(([map,table])=>[map,index(table)]));
export function mapPlaceEntries(map:string):[string,string][] {
  return Object.entries({...common,...byMap[map]});
}
export function mapPlace(map:string,place:string) {
  const id=normalize(place||'');
  return areas.get(map)?.get(id)??shared.get(id)??place??'';
}
