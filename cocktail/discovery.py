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
    explore: bool = False     # historical idle-only visit compensation
    active_visits: bool = False  # first-class observation tasks
    visit_interval_ticks: int = 30  # minimum interval after a completed visit
    visit_dwell_ticks: int = 1

    def __post_init__(self):
        if self.scope not in ("reference","global","local"):raise ValueError("invalid discovery scope")
        if type(self.window) is not int or self.window<1 or self.window%2==0:raise ValueError("window must be a positive odd side length")
        if type(self.period_ticks) is not int or self.period_ticks<1:raise ValueError("period_ticks must be positive")
        if type(self.duration_ticks) is not int or not 0<=self.duration_ticks<self.period_ticks:raise ValueError("require 0 <= duration_ticks < period_ticks")
        if any(type(v) is not bool for v in (self.memory,self.predict,self.explore)):raise ValueError("boolean discovery switches required")
        if (self.explore or self.active_visits) and self.scope!="local":raise ValueError("observation visits require local scope")
        if type(self.active_visits) is not bool or (self.active_visits and self.explore):raise ValueError("choose active or idle-only visits")
        if any(type(v) is not int or v<1 for v in (self.visit_interval_ticks,self.visit_dwell_ticks)):raise ValueError("positive visit interval and dwell required")
        if self.active_visits and self.duration_ticks:raise ValueError("active visits use visit_dwell_ticks, not scheduled scan duration")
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
        self.targets={};self.visit_last={rid:{} for rid in ids};self.next_visit={rid:0 for rid in ids}
        self.visit_remaining={};self.active_started=0;self.active_completed=0;self.active_moves=0;self.active_dwell=0
        self.visit_counts={rid:0 for rid in ids};self.target_counts={};self.target_ids_by_worker={rid:set() for rid in ids}

    def sample(self,e,rid):
        r=e.robots[rid];rad=self.cfg.window//2
        rows=[(s.id,len(s.queue),e.tick,"scan:"+rid) for s in e.sites.values()
              if self.cfg.scope=="global" or max(abs(s.pos[0]-r.pos[0]),abs(s.pos[1]-r.pos[1]))<=rad]
        if not self.cfg.memory:e.memories[rid].clear()
        e.memories[rid].update(rows)
        self.last_scan[rid]={row[0] for row in rows}
        self.ever_seen[rid].update(self.last_scan[rid])
        if e.circulation is not None:
            table_ids=[t.id for t in e.circulation.tables.values() if any(max(abs(x-r.pos[0]),abs(y-r.pos[1]))<=rad for x,y in t.cells) or e.circulation.table_adjacent(r.pos,t)]
            e.circulation.report(rid,sorted(self.last_scan[rid]),table_ids,reset=not self.cfg.memory)
        self.completed+=1;self.records+=len(rows)
        e._event("observe_complete",robot=rid,scope=self.cfg.scope,window=self.cfg.window,site_ids=[row[0] for row in rows])

    def begin(self,e):
        self.blocked=set()
        if self.cfg.active_visits:return  # observation is obtained at visits/contact only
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
        if e.circulation is not None:e.circulation.contact(rid,site)

    def move_visits(self,e,order,serviced):
        # Optional exploration, distinct from pure information ablation.
        if not self.cfg.explore:return
        occupied={r.pos for r in e.robots.values()};claimed=set()
        for rid in order:
            r=e.robots[rid]
            if r.target is not None or rid in serviced or rid in self.blocked:
                self.visit_goals.pop(rid,None);continue
            if e._needs_refill(r):continue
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

    def attach_goals(self,e):
        """Known table footprints (B0) or demand nodes (B-L); no demand read."""
        if not self.cfg.active_visits:return
        if not self.targets:
            if e.cfg.profile=="bl":
                self.targets={"OBS:"+s.id:{"kind":"site","cells":(s.pos,)} for s in e.sites.values()}
            else:
                remaining=set(e.tables);parts=[]
                while remaining:
                    start=min(remaining);remaining.remove(start);part={start};todo=[start]
                    while todo:
                        x,y=todo.pop()
                        for q in ((x+1,y),(x-1,y),(x,y+1),(x,y-1)):
                            if q in remaining:remaining.remove(q);part.add(q);todo.append(q)
                    parts.append(tuple(sorted(part)))
                self.targets={f"OBS:T{i+1:03d}":{"kind":"table","cells":part} for i,part in enumerate(parts)}
        for key,v in self.targets.items():
            if v["kind"]=="site":goals=tuple(p for p in v["cells"] if p not in e.grid.blocked)
            else:
                # Table perimeter and one extra cell beyond it (vantage points).
                # Geometry/occupancy remain oracle in I2, never demand counts.
                goals=tuple(sorted({(x+dx,y+dy) for x,y in v["cells"] for dx in range(-2,3) for dy in range(-2,3)
                              if 0<abs(dx)+abs(dy)<=(1 if e.cfg.circulation.enabled else 2) and 0<=x+dx<e.cfg.width and 0<=y+dy<e.cfg.height
                              and (x+dx,y+dy) not in e.grid.blocked}))
            e.goals[key]=goals
            distances=[e.home_map[p] for p in goals if p in e.home_map]
            if distances:e.home_distances[key]=min(distances)

    def candidates(self,e,rid,distances):
        if not self.cfg.active_visits or e.tick<self.next_visit[rid]:return []
        last=self.visit_last[rid]
        # Prioritize never visited, then stale targets; all candidates are
        # visible to the allocation mechanism, including auction/token.
        rows=[{"id":key,"kind":v["kind"],"cells":v["cells"],"distance":distances[key],
               "last_visit_tick":last.get(key),
               "age_ticks":e.tick-last[key] if key in last else e.tick+self.cfg.visit_interval_ticks}
              for key,v in self.targets.items() if key in distances]
        # Unvisited targets first, then those whose age meets the interval.
        fresh=[q for q in rows if q["last_visit_tick"] is None]
        return fresh or [q for q in rows if q["age_ticks"]>=self.cfg.visit_interval_ticks]

    def rank(self,candidates,policy):
        if policy in ("gr","gric"):
            return sorted(candidates,key=lambda q:(-q["age_ticks"]/(1+q["distance"]+self.cfg.visit_dwell_ticks),q["id"]))
        return sorted(candidates,key=lambda q:(q["last_visit_tick"] is not None,q["distance"],q["id"]))

    def assigned(self,e,r,target):
        if target not in self.targets:return
        self.active_started+=1
        e._event("observe_task_assign",robot=r.id,target=target,target_kind=self.targets[target]["kind"],stock=r.stock)

    def arrived(self,e,r):
        target=r.target
        if target not in self.targets:return False
        if r.id not in self.visit_remaining:
            self.visit_remaining[r.id]=self.cfg.visit_dwell_ticks
            e._event("observe_task_start",robot=r.id,target=target)
        self.active_dwell+=1
        if self.visit_remaining[r.id]>0:self.visit_remaining[r.id]-=1
        if self.visit_remaining[r.id]==0:
            if e.circulation is not None and not e.circulation.collect_at_visit(r,target):return False
            self.visit_remaining.pop(r.id)
            self.started+=1;self.sample(e,r.id)
            self.active_completed+=1;self.visit_counts[r.id]+=1
            self.target_counts[target]=self.target_counts.get(target,0)+1
            self.target_ids_by_worker[r.id].add(target)
            self.visit_last[r.id][target]=e.tick
            self.next_visit[r.id]=e.tick+self.cfg.visit_interval_ticks
            e._event("observe_task_complete",robot=r.id,target=target,site_ids=sorted(self.last_scan[r.id]))
            return True
        return False

    def view(self,rid,tick):
        return {**self.cfg.to_dict(),"next_due_tick":self.next_due[rid],
                "remaining_ticks":self.remaining.get(rid,0),"observing":rid in self.blocked,
                "last_scan_site_ids":sorted(self.last_scan[rid]),"visit_goal":self.visit_goals.get(rid),
                "next_visit_tick":self.next_visit[rid],"active_visit_remaining":self.visit_remaining.get(rid,0)}

    def metrics(self,e):
        n=len(e.sites)*len(e.robots)
        records=[row for m in e.memories.values() for row in m.records()]
        return {"observation_jobs_started":self.started,"observation_jobs_completed":self.completed,
                "observation_robot_ticks":self.scan_robot_ticks,"observation_records":self.records,
                "contact_observation_records":self.contact_records,"observation_visit_moves":self.explore_moves,
                "active_observation_assignments":self.active_started,"active_observation_completed":self.active_completed,
                "active_observation_moves":self.active_moves,"active_observation_dwell_ticks":self.active_dwell,
                "active_observation_targets_visited":len(self.target_counts),"active_observation_target_count":len(self.targets),
                "active_observation_worker_target_pairs":sum(map(len,self.target_ids_by_worker.values())),
                "active_observation_per_worker":dict(self.visit_counts),"active_observation_per_target":dict(self.target_counts),
                "demand_ever_observed_fraction":sum(map(len,self.ever_seen.values()))/n,
                "demand_known_fraction":len(records)/n,
                "mean_demand_age_ticks":sum(e.tick-row[2] for row in records)/len(records) if records else None}
