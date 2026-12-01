"""Explicit demand observation tasks, independent of location/map knowledge."""
from dataclasses import dataclass,asdict
import random, math

@dataclass(frozen=True)
class DiscoveryConfig:
    scope: str = "reference"  # reference, global, local
    window: int = 5           # odd square side in grid cells
    period_ticks: int = 1
    duration_ticks: int = 0
    memory: bool = True
    predict: bool = True
    explore: bool = False     # optional scan-visit compensation

    def __post_init__(self):
        if self.scope not in ("reference","global","local"):raise ValueError("invalid discovery scope")
        if type(self.window) is not int or self.window<1 or self.window%2==0:raise ValueError("window must be a positive odd side length")
        if type(self.period_ticks) is not int or self.period_ticks<1:raise ValueError("period_ticks must be positive")
        if type(self.duration_ticks) is not int or not 0<=self.duration_ticks<self.period_ticks:raise ValueError("require 0 <= duration_ticks < period_ticks")
        if any(type(v) is not bool for v in (self.memory,self.predict,self.explore)):raise ValueError("boolean discovery switches required")
        if self.explore and self.scope!="local":raise ValueError("observation visits require local scope")
    @property
    def enabled(self):return self.scope!="reference"
    def to_dict(self):return asdict(self)

@dataclass(frozen=True)
class InitialGlassConfig:
    mode: str = "reference"
    minimum: float = .05
    maximum: float = 1.
    def __post_init__(self):
        if self.mode not in ("reference","full","uniform"):raise ValueError("invalid initial glass mode")
        if any(type(x) not in (int,float) or not math.isfinite(x) for x in (self.minimum,self.maximum)) or not 0<self.minimum<=self.maximum<=1:raise ValueError("initial glass bounds require 0 < minimum <= maximum <= 1")
    def to_dict(self):return asdict(self)

def initial_volumes(config,sites,seed):
    rng=random.Random(seed+840193)  # independent from layout and consumption
    if config.mode=="reference":return
    for s in sites.values():s.volume=1. if config.mode=="full" else rng.uniform(config.minimum,config.maximum)

class ObservationTasks:
    """Scheduled jobs sample at completion; positive duration occupies idle bodies."""
    def __init__(self,config,ids):
        self.cfg=config
        self.next_due={rid:0 for rid in ids}
        self.remaining={};self.blocked=set();self.visit_goals={}
        self.completed=0;self.started=0;self.scan_robot_ticks=0
        self.records=0;self.contact_records=0;self.explore_moves=0
        self.ever_seen={rid:set() for rid in ids}
        self.last_scan={rid:set() for rid in ids}

    def sample(self,e,rid):
        r=e.robots[rid];rad=self.cfg.window//2
        rows=[(s.id,len(s.queue),e.tick,"scan:"+rid) for s in e.sites.values()
              if self.cfg.scope=="global" or max(abs(s.pos[0]-r.pos[0]),abs(s.pos[1]-r.pos[1]))<=rad]
        if not self.cfg.memory:e.memories[rid].clear()
        e.memories[rid].update(rows)
        self.last_scan[rid]={row[0] for row in rows}
        self.ever_seen[rid].update(self.last_scan[rid])
        self.completed+=1;self.records+=len(rows)
        e._event("observe_complete",robot=rid,scope=self.cfg.scope,window=self.cfg.window,site_ids=[row[0] for row in rows])

    def begin(self,e):
        self.blocked=set()
        for rid,r in e.robots.items():
            if rid not in self.remaining:
                if e.tick<self.next_due[rid]:continue
                if self.cfg.duration_ticks and (r.target is not None or rid in getattr(e,"busy",{})):continue
                self.started+=1;self.next_due[rid]=e.tick+self.cfg.period_ticks
                e._event("observe_start",robot=rid,scope=self.cfg.scope,duration_ticks=self.cfg.duration_ticks)
                if not self.cfg.duration_ticks:
                    self.sample(e,rid);continue
                self.remaining[rid]=self.cfg.duration_ticks
            self.blocked.add(rid);self.scan_robot_ticks+=1
            self.remaining[rid]-=1
            if self.remaining[rid]==0:
                del self.remaining[rid];self.sample(e,rid)

    def contact(self,e,rid,site):
        e.memories[rid].update([(site.id,len(site.queue),e.tick,"contact:"+rid)])
        self.ever_seen[rid].add(site.id);self.contact_records+=1

    def move_visits(self,e,order,serviced):
        # Optional exploration, distinct from pure information ablation.
        if not self.cfg.explore:return
        occupied={r.pos for r in e.robots.values()};claimed=set()
        for rid in order:
            r=e.robots[rid]
            if r.target is not None or rid in serviced or rid in self.blocked:
                self.visit_goals.pop(rid,None);continue
            if not r.stock:continue
            o=e.observation(rid)
            candidates=[s for s in o.sites if s.id in o.distances and o.distances[s.id]>0 and
                        max(abs(s.pos[0]-r.pos[0]),abs(s.pos[1]-r.pos[1]))>self.cfg.window//2]
            candidates.sort(key=lambda s:(s.observed_tick is not None,s.observed_tick if s.observed_tick is not None else -1,o.distances[s.id],s.id))
            if not candidates:self.visit_goals.pop(rid,None);continue
            old=self.visit_goals.get(rid)
            target=next((s for s in candidates if s.id==old),candidates[0])
            if old!=target.id:e._event("observe_visit",robot=rid,site=target.id)
            self.visit_goals[rid]=target.id
            path=e.grid.path(r.pos,e.goals[target.id],occupied-{r.pos})
            if path and path[0] not in claimed and path[0] not in occupied:
                r.pos=path[0];r.distance+=1;claimed.add(r.pos);self.explore_moves+=1
                e._event("observe_move",robot=rid,pos=r.pos,site=target.id)
            serviced.add(rid)

    def view(self,rid,tick):
        return {**self.cfg.to_dict(),"next_due_tick":self.next_due[rid],
                "remaining_ticks":self.remaining.get(rid,0),"observing":rid in self.blocked,
                "last_scan_site_ids":sorted(self.last_scan[rid]),"visit_goal":self.visit_goals.get(rid)}

    def metrics(self,e):
        n=len(e.sites)*len(e.robots)
        records=[row for m in e.memories.values() for row in m.records()]
        return {"observation_jobs_started":self.started,"observation_jobs_completed":self.completed,
                "observation_robot_ticks":self.scan_robot_ticks,"observation_records":self.records,
                "contact_observation_records":self.contact_records,"observation_visit_moves":self.explore_moves,
                "demand_ever_observed_fraction":sum(map(len,self.ever_seen.values()))/n,
                "demand_known_fraction":len(records)/n,
                "mean_demand_age_ticks":sum(e.tick-row[2] for row in records)/len(records) if records else None}
