from dataclasses import dataclass, asdict
from collections import deque
from pathlib import Path
import json, math, random

Pos = tuple[int, int]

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

    def __post_init__(self):
        if self.profile not in ('bl','b0'): raise ValueError('profile must be bl or b0')
        if self.policy not in ('random','gr','gric','nearest','sweep','external'): raise ValueError('unknown policy')
        if self.observation not in ('global','local_sync','local'): raise ValueError('unknown observation')
        for name in ('width','height','robots','capacity','steps','stride','speed','guests','block_limit','radius','seed','table_count','table_width','table_height','kitchen_width','kitchen_height'):
            v=getattr(self,name)
            if type(v) is not int or v < (0 if name in ('radius','seed') else 1): raise ValueError(f'invalid {name}')
        if self.table_count not in (4,6): raise ValueError('table_count must be 4 or 6')
        if min(self.width,self.height)<12: raise ValueError('minimum grid is 12 x 12')
        for name in ('dt','cell_m','lambda_mean','lambda_sd','lambda_min','lambda_est','drink_time','sip_probability','random_visit'):
            v=getattr(self,name)
            if not isinstance(v,(int,float)) or not math.isfinite(v) or v<0: raise ValueError(f'invalid {name}')
        if min(self.dt,self.cell_m,self.drink_time,self.sip_probability)<=0 or self.sip_probability>1 or self.random_visit>1: raise ValueError('invalid timing/probability')

    @classmethod
    def load(cls,path): return cls(**json.loads(Path(path).read_text(encoding='utf-8')))
    def to_dict(self): return asdict(self)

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
    count: int
    observed_tick: int
    source: str
    estimate: float
    rate_est: float

@dataclass(frozen=True)
class Peer:
    id: str
    pos: Pos
    stock: int
    target: str | None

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
    def as_dict(self): return asdict(self)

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
