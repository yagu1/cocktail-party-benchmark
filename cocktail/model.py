from dataclasses import dataclass, asdict
from collections import deque
from pathlib import Path
import json, math, random, re
from .information import InformationConfig
from .discovery import DiscoveryConfig, InitialGlassConfig
from .circulation import CirculationConfig

Pos = tuple[int, int]

@dataclass(frozen=True)
class KitchenSpec:
    """Rectangular kitchen footprint; x,y are the top-left grid cell."""
    id: str
    x: int
    y: int
    width: int = 1
    height: int = 1

    def __post_init__(self):
        if not isinstance(self.id, str) or not re.fullmatch(r"K[A-Za-z0-9_-]{1,63}", self.id):
            raise ValueError("kitchen id must start with K and contain only letters, digits, _ or -")
        if any(type(v) is not int for v in (self.x,self.y,self.width,self.height)):
            raise ValueError("kitchen geometry must use integer cells")
        if min(self.x,self.y)<0 or min(self.width,self.height)<1:
            raise ValueError("invalid kitchen geometry")

    @property
    def cells(self):
        return frozenset((self.x+a,self.y+b) for a in range(self.width) for b in range(self.height))

    @property
    def anchor(self):
        return (self.x+(self.width-1)//2,self.y+(self.height-1)//2)


def kitchen_args(parser):
    parser.add_argument("--kitchen", action="append", nargs=5, metavar=("ID","X","Y","WIDTH","HEIGHT"),
                        help="repeat to configure rectangular kitchens; positions are top-left cells")


def parse_kitchens(args):
    return None if args is None else tuple(KitchenSpec(a[0],*(int(v) for v in a[1:])) for a in args)


@dataclass(frozen=True)
class Config:
    profile: str = 'bl'
    width: int = 20
    height: int = 20
    robots: int = 2
    capacity: int = 5
    steps: int = 1000
    seed: int = 0
    dt: float = 1.0
    cell_m: float = 0.5
    stride: int = 4
    speed: int = 1  # collision-checked cells per tick
    lambda_mean: float = .015
    lambda_sd: float = .008
    lambda_min: float = .001
    lambda_est: float = .015
    guests: int = 8
    drink_time: float = 120.0
    sip_probability: float = 1.0
    observation: str = 'local_sync'  # global, local_sync, local
    radius: int = 4
    policy: str = 'gric'
    random_visit: float = .5
    block_limit: int = 8
    table_count: int = 4
    table_width: int = 2
    table_height: int = 2
    kitchen_width: int = 1
    kitchen_height: int = 1
    # None preserves the original single centered kitchen and its legacy dimensions.
    kitchens: tuple[KitchenSpec, ...] | None = None
    map_mode: str = 'oracle'  # oracle, known_static, local, mapping
    map_radius: int = 4       # Manhattan sensor radius in cells
    information: InformationConfig = InformationConfig()
    discovery: DiscoveryConfig = DiscoveryConfig()
    initial_glass: InitialGlassConfig = InitialGlassConfig()
    refill_threshold: int | None = None  # None: original policy, otherwise mandatory refill at <= threshold
    circulation: CirculationConfig = CirculationConfig()
    # Optional explicit static B0 geometry; defaults retain legacy layout.
    fixed_obstacles: tuple[Pos, ...] = ()
    fixed_guests: tuple[Pos, ...] | None = None
    fixed_robots: tuple[Pos, ...] | None = None

    @property
    def kitchen_specs(self):
        if self.kitchens is not None:
            return self.kitchens
        return (KitchenSpec("K001",self.width//2-(self.kitchen_width-1)//2,
                            self.height//2-(self.kitchen_height-1)//2,
                            self.kitchen_width,self.kitchen_height),)

    def __post_init__(self):
        for name,cls in (("discovery",DiscoveryConfig),("initial_glass",InitialGlassConfig),("circulation",CirculationConfig)):
            value=getattr(self,name)
            if isinstance(value,dict):object.__setattr__(self,name,cls(**value))
            if not isinstance(getattr(self,name),cls):raise ValueError(f"invalid {name}")
        if self.circulation.enabled:
            if self.profile!="b0" or not self.discovery.active_visits or self.map_mode!="oracle" or self.observation!="global":raise ValueError("circulation requires B0-mobile with active local observation and oracle geometry")
            if self.circulation.scout_count>=self.robots:raise ValueError("at least one delivery worker required")
            if len(self.circulation.beverages)>self.capacity:raise ValueError("initial balanced loading requires at least one slot per beverage type")
        if self.discovery.enabled and (self.map_mode!="oracle" or self.observation!="global"):
            raise ValueError("I2 discovery requires oracle map and global peer reference; demand is independently sensed")
        if self.refill_threshold is not None and (type(self.refill_threshold) is not int or not 0<=self.refill_threshold<self.capacity):
            raise ValueError("refill_threshold must be 0..capacity-1 or None")
        if self.refill_threshold is not None and self.map_mode!="oracle":raise ValueError("refill threshold experiment requires oracle map for now")
        if self.profile=="bl" and self.initial_glass.mode!="reference":
            raise ValueError("B-L has no initial glass state")
        if isinstance(self.information,dict):object.__setattr__(self,'information',InformationConfig(**self.information))
        if not isinstance(self.information,InformationConfig):raise ValueError('information must be InformationConfig or a dictionary')
        if self.information.restricted and (self.map_mode!='oracle' or self.observation!='global'):
            raise ValueError('I1 peer ablation requires oracle map and global demand observation; do not mix coupled spatial modes yet')
        if self.profile not in ('bl','b0'): raise ValueError('profile must be bl or b0')
        if self.policy not in ('random','gr','gric','nearest','sweep','external'): raise ValueError('unknown policy')
        if self.observation not in ('global','local_sync','local'): raise ValueError('unknown observation')
        if self.map_mode not in ('oracle','known_static','local','mapping'):raise ValueError('unknown map mode')
        if type(self.map_radius) is not int or self.map_radius<1:raise ValueError('map_radius must be a positive integer')
        if self.map_mode!='oracle' and (self.observation!='local' or self.speed!=1):
            raise ValueError('non-oracle maps require local observation and one cell/tick')
        for name in ('width','height','robots','capacity','steps','stride','speed','guests','block_limit','radius','seed','table_count','table_width','table_height','kitchen_width','kitchen_height'):
            v=getattr(self,name)
            if type(v) is not int or v < (0 if name in ('radius','seed') else 1): raise ValueError(f'invalid {name}')
        for name,count in (("fixed_obstacles",None),("fixed_guests",self.guests),("fixed_robots",self.robots)):
            value=getattr(self,name)
            if value is None and name!="fixed_obstacles":continue
            if not isinstance(value,(list,tuple)):raise ValueError("invalid "+name)
            if any(not isinstance(p,(list,tuple)) or len(p)!=2 or any(type(v) is not int for v in p) for p in value):
                raise ValueError("invalid cell in "+name)
            cells=tuple(tuple(p) for p in value)
            if len(set(cells))!=len(cells) or any(not (0<=x<self.width and 0<=y<self.height) for x,y in cells):
                raise ValueError("duplicate or out-of-bounds cell in "+name)
            if count is not None and len(cells)!=count:raise ValueError("wrong count in "+name)
            object.__setattr__(self,name,cells)
        if (self.fixed_obstacles or self.fixed_guests is not None or self.fixed_robots is not None) and (self.profile!="b0" or self.discovery.enabled or self.circulation.enabled or self.map_mode!="oracle" or self.observation!="global"):
            raise ValueError("explicit geometry currently supports static B0 global oracle only")
        if self.table_count not in (4,6): raise ValueError('table_count must be 4 or 6')
        if min(self.width,self.height)<12: raise ValueError('minimum grid is 12 x 12')
        if self.kitchens is not None:
            if not isinstance(self.kitchens,(tuple,list)) or not self.kitchens:
                raise ValueError("kitchens must be a nonempty list, or None for legacy layout")
            specs=tuple(k if isinstance(k,KitchenSpec) else KitchenSpec(**k) for k in self.kitchens)
            object.__setattr__(self,"kitchens",specs)
        ids=set(); occupied=set()
        for k in self.kitchen_specs:
            if k.id in ids: raise ValueError("duplicate kitchen id")
            if k.x+k.width>self.width or k.y+k.height>self.height:
                raise ValueError("kitchen outside field")
            if occupied & k.cells: raise ValueError("overlapping kitchens")
            ids.add(k.id); occupied.update(k.cells)
        for name in ('dt','cell_m','lambda_mean','lambda_sd','lambda_min','lambda_est','drink_time','sip_probability','random_visit'):
            v=getattr(self,name)
            if not isinstance(v,(int,float)) or not math.isfinite(v) or v<0: raise ValueError(f'invalid {name}')
        if min(self.dt,self.cell_m,self.drink_time,self.sip_probability)<=0 or self.sip_probability>1 or self.random_visit>1: raise ValueError('invalid timing/probability')

    @classmethod
    def load(cls,path): return cls(**json.loads(Path(path).read_text(encoding='utf-8')))
    def to_dict(self):
        result=asdict(self)
        for key in ("fixed_obstacles","fixed_guests","fixed_robots"):
            if result[key] in (None,()):result.pop(key)
        return result

@dataclass
class Site:
    id: str
    pos: Pos
    rate: float
    queue: deque
    volume: float=0.0  # B0 only: normalized remaining beverage

@dataclass
class Robot:
    id: str
    pos: Pos
    capacity: int
    stock: int
    target: str | None=None
    blocked: int=0
    delivered_trip: int=0
    last_site: str | None=None
    served: int=0
    distance: int=0
    refills: int=0

@dataclass(frozen=True)
class SiteView:
    id: str
    pos: Pos
    count: int | None
    observed_tick: int | None
    source: str
    estimate: float | None
    rate_est: float

@dataclass(frozen=True)
class Peer:
    id: str
    pos: Pos | None
    stock: int | None
    target: str | None
    known_fields: tuple[str,...] | None = None  # None denotes original unmasked record

@dataclass(frozen=True)
class Observation:
    tick: int
    robot: Peer
    capacity: int
    delivered_trip: int
    last_site: str | None
    sites: tuple[SiteView,...]
    peers: tuple[Peer,...]
    distances: dict[str,int]
    home_distances: dict[str,int]
    home_distance: int | None
    speed: int
    profile: str
    spatial: dict | None = None
    discovery: dict | None = None
    refill_threshold: int | None = None
    circulation: dict | None = None
    def as_dict(self):
        result=asdict(self)
        if self.circulation is None:result.pop('circulation')
        if self.refill_threshold is None:result.pop('refill_threshold')
        if self.discovery is None:result.pop('discovery')
        if self.spatial is None:result.pop('spatial')  # preserve reference observation schema
        for peer in (result['robot'],*result['peers']):
            if peer['known_fields'] is None:peer.pop('known_fields')
        return result

class Grid:
    def __init__(self,w,h,blocked=()): self.w=w; self.h=h; self.blocked=frozenset(blocked)
    def neighbors(self,p):
        x,y=p
        return [(a,b) for a,b in ((x+1,y),(x,y+1),(x-1,y),(x,y-1)) if 0<=a<self.w and 0<=b<self.h and (a,b) not in self.blocked]
    def paths(self,start,extra=()):
        extra=set(extra)-{start}; parent={start:None}; dist={start:0}; q=deque([start])
        while q:
            p=q.popleft()
            for n in self.neighbors(p):
                if n not in parent and n not in extra:
                    parent[n]=p; dist[n]=dist[p]+1; q.append(n)
        return dist,parent
    def path(self,start,goals,extra=()):
        dist,parent=self.paths(start,extra); valid=[p for p in goals if p in dist]
        if not valid: return None
        p=min(valid,key=lambda p:(dist[p],p)); path=[]
        while parent[p] is not None: path.append(p); p=parent[p]
        return list(reversed(path))

def poisson(rng,mean):
    # Sum independent Poisson variates to avoid underflow for large rates.
    total=0
    while mean>0:
        m=min(mean,20); mean-=m; lim=math.exp(-m); prod=1.; k=0
        while prod>lim: k+=1; prod*=rng.random()
        total+=k-1
    return total
