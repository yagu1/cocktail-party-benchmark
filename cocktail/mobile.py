"""Mobile cocktail-party guests on the existing normalized service engine.
Only global observation is supported, as in the normalized pilot.
Guest motion occurs after the robot phase of each tick. No prediction of guests.
"""
from collections import deque
from dataclasses import dataclass, asdict
from math import ceil, sqrt, isfinite
import argparse, csv, json, random
from pathlib import Path
from .model import Config, Grid, kitchen_args, parse_kitchens
from .normalized import Normalized, Timing, astar
from .recent import AuctionNormalized
from .connected import Reserved, ReservedAuction, POLICIES, conflicts
from .mapf_backend import GridWorld
from .policies import HOME
from .discovery import initial_volumes
from .circulation import Circulation

@dataclass(frozen=True)
class HumanConfig:
    conversation_min_s: float = 25.
    conversation_max_s: float = 90.
    conversation_drift: float = 1.
    conversation_noise: float = 2.
    move_period_s: float = 1.
    wait_limit_s: float = 30.
    self_service_s: float = 3.
    hold_during_robot_service: bool = True
    social_mobility: bool = True
    self_seek_enabled: bool = True
    talk_drink_factor: float = 1.0
    sip_noise: float = 0.35  # uniform relative variability, mean attempted rate unchanged
    def __post_init__(self):
        vals=asdict(self)
        if any(not isfinite(v) or v<0 for v in vals.values()):raise ValueError('invalid human parameters')
        if not 0<self.conversation_min_s<=self.conversation_max_s or self.conversation_drift<=0 or self.move_period_s<=0 or self.self_service_s<=0 or self.sip_noise>1 or self.talk_drink_factor>1:raise ValueError('invalid human timing')

@dataclass
class Person:
    id: str
    conversation: float = 0.
    social: str = 'seek'
    drink: str = 'drinking'
    avoid_people: tuple = ()
    avoid_tables: tuple = ()
    left_old: bool = True
    self_ticks: int = 0
    walked: int = 0
    conversations: int = 0
    self_served: int = 0
    destination: tuple | None = None
    facing: tuple | None = None
    links: tuple = ()
    table: int | None = None

class MobileMixin:
    supports_circulation=True
    def __init__(self,cfg,policy,timing=Timing(),human=HumanConfig(),idle_mode="legacy",patrol_period_s=2.0):
        if cfg.profile!='b0':raise ValueError('mobile guests use the B0 demand profile')
        if cfg.map_mode!='oracle' and idle_mode not in ('legacy','stationary'):
            raise ValueError('non-oracle maps require legacy or stationary idle mode; frontier exploration replaces oracle patrol')
        super().__init__(cfg,policy,timing)
        self.human=human
        if idle_mode not in ('legacy','patrol','perimeter','kitchen','stationary'):raise ValueError(idle_mode)
        if cfg.discovery.enabled and idle_mode not in ('legacy','stationary'):raise ValueError('I2 uses explicit observation tasks; use legacy/stationary idle mode')
        if not isfinite(patrol_period_s) or patrol_period_s<cfg.dt:raise ValueError('invalid patrol period')
        self.patrol_period_ticks=ceil(patrol_period_s/cfg.dt-1e-10)
        w,h=cfg.width,cfg.height
        self.perimeter_route=tuple([(x,0) for x in range(w)]+[(w-1,y) for y in range(1,h)]+[(x,h-1) for x in range(w-2,-1,-1)]+[(0,y) for y in range(h-2,0,-1)])
        self.perimeter_index={q:i for i,q in enumerate(self.perimeter_route)}
        self.idle_mode=idle_mode; self.idle_goals={}; self.idle_visits={}; self.idle_moves=0; self.patrol_moves=0; self.kitchen_moves=0
        self.talk_drink_ticks=0; self.other_drink_ticks=0; self.talk_consumed=0.; self.other_consumed=0.
        self.people={sid:Person(sid) for sid in self.sites}
        self.human_rng={sid:random.Random(cfg.seed*100003+9137+i*11939) for i,sid in enumerate(self.sites)}
        self.sip_rng={sid:random.Random(cfg.seed*100019+9173+i*17239) for i,sid in enumerate(self.sites)}
        self.self_served=0;self.self_wait_ticks=0;self.robot_wait_ticks=0
        self.path_resets=0;self.interrupted_service=0;self.human_moves=0
        self.human_grid=Grid(cfg.width,cfg.height,self.tables|self.kitchen)
        perimeter=tuple(sorted({q for p in self.kitchen for q in self.human_grid.neighbors(p)}))
        self.robot_ports={};self.guest_ports={}
        for kid,k in self.kitchens.items():
            ports=tuple(sorted({q for p in k.cells for q in self.human_grid.neighbors(p)}))
            if len(k.cells)==1:
                public=robot=tuple(self.human_grid.neighbors(k.anchor))
            else:
                public=tuple(q for q in ports if q[1]==k.y+k.height)
                # Explicit layouts can touch a wall: choose another side if south is unavailable.
                if cfg.kitchens is not None and (not public or len(public)==len(ports)):
                    for alternative in (tuple(q for q in ports if q[1]==k.y-1),
                                        tuple(q for q in ports if q[0]==k.x+k.width),
                                        tuple(q for q in ports if q[0]==k.x-1)):
                        if alternative and len(alternative)<len(ports):
                            public=alternative;break
                robot=tuple(q for q in ports if q not in public)
            if not public or not robot:raise ValueError(f'kitchen {kid} needs public and robot counters')
            self.guest_ports[kid]=public;self.robot_ports[kid]=robot
        self.station_access=self._all_ports(self.guest_ports)
        self.robot_access=self._all_ports(self.robot_ports)
        old_mean=sum(self.home_distances[k] for k in self.sites)/len(self.sites)
        self._refresh_geometry()
        if any(k not in self.home_distances for k in self.sites):raise ValueError('initial service site inaccessible from robot counter')
        new_mean=sum(self.home_distances[k] for k in self.sites)/len(self.sites)
        if timing.reference_route_m is None:self.reference_route_m+=2*cfg.cell_m*(new_mean-old_mean)
        excluded=set(perimeter)|set(self.guests)|set(self.kitchen)|set(self.tables)
        candidates=[(x,y) for x in range(cfg.width) for y in range(cfg.height) if (x,y) not in excluded]
        candidates.sort(key=lambda q:(min(abs(q[0]-p[0])+abs(q[1]-p[1]) for p in self.kitchen),q))
        self.kitchen_bays={rid:q for rid,q in zip(self.robots,candidates)}
        if len(self.kitchen_bays)<len(self.robots):raise ValueError('not enough kitchen waiting bays')
        if hasattr(self,'parking') and idle_mode!='legacy':self.parking=dict(self.kitchen_bays)
        self.table_parts=[];remaining=set(self.tables)
        while remaining:
            start=min(remaining);remaining.remove(start);q=[start];part={start}
            while q:
                x,y=q.pop()
                for n in ((x+1,y),(x-1,y),(x,y+1),(x,y-1)):
                    if n in remaining:remaining.remove(n);part.add(n);q.append(n)
            self.table_parts.append(frozenset(part))
        self.table_rings=[frozenset(n for p in part for n in self.human_grid.neighbors(p)) for part in self.table_parts]
        if cfg.initial_glass.mode=='reference':
            for s in self.sites.values():s.volume=1.
        else:initial_volumes(cfg.initial_glass,self.sites,cfg.seed)
        self._social_update(initial=True)
        # The final mobile public/robot counter split supersedes the base
        # fixed-guest setup; do not retain pre-initialization sensor records.
        self._init_worker_maps()
        if cfg.circulation.enabled:
            if idle_mode not in ('legacy','stationary'):raise ValueError('circulation requires legacy/stationary idle mode')
            self.circulation=Circulation(self)
        self.last_events=[];self._sense();self.check()

    def _social_graph(self):
        """Table circles or compact reciprocal groups in a 2x2 footprint.
        Each direct guest has at most two perpendicular links; tables use
        both ports. Existing valid links precede new links, with ID tie breaks.
        """
        ids=sorted(g for g,p in self.people.items() if p.drink not in ('self_seek','self_service'))
        pos={g:self.sites[g].pos for g in ids}; at={v:g for g,v in pos.items()}
        groups={}; links={g:set() for g in ids}; tables={}; facing={}
        for g in ids:
            p=self.people[g]
            choices=[i for i,ring in enumerate(self.table_rings) if pos[g] in ring and i not in p.avoid_tables]
            if choices:tables[g]=p.table if p.table in choices else min(choices)
        for i in sorted(set(tables.values())):
            gs=tuple(g for g in ids if tables.get(g)==i)
            for g in gs:
                groups[g]=(gs,(i,));x,y=pos[g]
                dirs=sorted((a-x,b-y) for a,b in self.table_parts[i] if abs(a-x)+abs(b-y)==1)
                facing[g]=self.people[g].facing if self.people[g].facing in dirs else dirs[0]
        direct=[g for g in ids if g not in tables];components={g:{g} for g in direct}
        def compatible(a,b):
            return b not in self.people[a].avoid_people and a not in self.people[b].avoid_people
        edges=[]
        for a in direct:
            for q in self.human_grid.neighbors(pos[a]):
                b=at.get(q)
                if b in components and a<b and compatible(a,b):
                    edges.append((not(b in self.people[a].links and a in self.people[b].links),a,b))
        for _,a,b in sorted(edges):
            union=components[a]|components[b];xs=[pos[g][0] for g in union];ys=[pos[g][1] for g in union]
            if max(xs)-min(xs)>1 or max(ys)-min(ys)>1:continue
            if any(not compatible(u,v) for u in union for v in union if u!=v):continue
            if len(links[a])>=2 or len(links[b])>=2:continue
            links[a].add(b);links[b].add(a)
            for g in union:components[g]=union
        for g in direct:
            gs=tuple(sorted(components[g]));groups[g]=(gs,());x,y=pos[g]
            dirs=sorted((pos[b][0]-x,pos[b][1]-y) for b in links[g])
            if dirs:facing[g]=self.people[g].facing if self.people[g].facing in dirs else dirs[0]
        return groups,links,tables,facing

    def _components(self):
        return self._social_graph()[0]

    def _leave(self,p,groups,reason):
        gs,ts=groups.get(p.id,((p.id,),()))
        p.avoid_people=tuple(g for g in gs if g!=p.id);p.avoid_tables=ts
        p.left_old=False;p.social='seek';p.conversation=0.;p.destination=None;p.links=();p.table=None;p.facing=None
        self._event('conversation_leave',guest=p.id,reason=reason)

    def _social_update(self,initial=False):
        groups,links,tables,facing=self._social_graph();h=self.human;dt=self.cfg.dt
        for gid,p in self.people.items():
            p.links=tuple(sorted(links.get(gid,())));p.table=tables.get(gid);p.facing=facing.get(gid)
        for gid,p in self.people.items():
            if p.drink in ('self_seek','self_service'):continue
            gs,ts=groups.get(gid,((gid,),()))
            contact=len(gs)>1
            anchored=bool(ts)
            if p.social=='talk':
                if not contact:self._leave(p,groups,'contact_lost');continue
                if initial:continue
                # Drift with signed increments; positive draws can extend a talk.
                p.conversation=max(0.,min(h.conversation_max_s,p.conversation-h.conversation_drift*dt+h.conversation_noise*sqrt(dt)*self.human_rng[gid].uniform(-1,1)))
                if p.conversation<=0:self._leave(p,groups,'gauge_depleted')
                continue
            same=bool(set(gs)&set(p.avoid_people) or set(ts)&set(p.avoid_tables))
            if not same:p.left_old=True
            if contact and (p.left_old or not same) and not same:
                # A direct pair needs no table. A singleton at a table lingers.
                p.social='talk';p.conversation=self.human_rng[gid].uniform(h.conversation_min_s,h.conversation_max_s)
                p.avoid_people=();p.avoid_tables=();p.left_old=True;p.destination=None;p.conversations+=1
                self._event('conversation_join',guest=gid,people=gs,tables=ts,gauge=p.conversation)
            elif anchored and not same:
                p.social='linger';p.destination=None
            else:
                p.social='seek' 

    def _social_goals(self,gid,occupied):
        p=self.people[gid];pos=self.sites[gid].pos
        groups,links,tables,_=self._social_graph();goals=set()
        for i,ring in enumerate(self.table_rings):
            if i not in p.avoid_tables:goals.update(ring)
        for other,(gs,ts) in groups.items():
            if other==gid or ts or len(links[other])>=2:continue
            if any(g in p.avoid_people or gid in self.people[g].avoid_people for g in gs):continue
            members=[self.sites[g].pos for g in gs if g!=gid]
            for q in self.human_grid.neighbors(self.sites[other].pos):
                coords=members+[q]
                if max(x for x,y in coords)-min(x for x,y in coords)<=1 and max(y for x,y in coords)-min(y for x,y in coords)<=1:goals.add(q)
        avoid=set().union(*(self.table_rings[i] for i in p.avoid_tables)) if p.avoid_tables else set()
        for other in p.avoid_people:avoid.update(self.human_grid.neighbors(self.sites[other].pos))
        return goals-occupied-set(self.station_access)-set(self.robot_access)-set(self.kitchen_bays.values() if self.idle_mode != "legacy" else ())-avoid-{pos}

    def _refresh_geometry(self):
        self.guests=frozenset(s.pos for s in self.sites.values())
        self.grid=Grid(self.cfg.width,self.cfg.height,self.human_grid.blocked|self.guests)
        self.home=tuple(p for p in self.robot_access if p not in self.guests);self.goals={s.id:tuple(self.grid.neighbors(s.pos)) for s in self.sites.values()};self.goals[HOME]=self.home
        self.home_map={}
        for p in self.home:
            d,_=self.grid.paths(p)
            for q,v in d.items():self.home_map[q]=min(v,self.home_map.get(q,v))
        self.home_distances={k:min(self.home_map[p] for p in ps if p in self.home_map) for k,ps in self.goals.items() if any(p in self.home_map for p in ps)}
        if self.observation_tasks is not None:self.observation_tasks.attach_goals(self)
        if hasattr(self,'resgrid'):self.resgrid=GridWorld(self.cfg.width,self.cfg.height,self.grid.blocked)

    def observation(self,rid):
        from dataclasses import replace
        o=super().observation(rid)
        if self.worker_maps:return o
        # A rate policy requires an estimated return path; temporary isolation
        # is represented as an unavailable candidate, not a fictitious distance.
        distances={k:v for k,v in o.distances.items() if k in self.home_distances or self._active_observation(k)}
        if self.circulation is None:return replace(o,distances=distances)
        c=self.circulation
        distances={k:v for k,v in distances.items() if self._active_observation(k) or c.candidate(rid,k)}
        discovery=dict(o.discovery)
        if not c.is_observer(rid):discovery['active_candidates']=[]
        return replace(o,distances=distances,discovery=discovery,circulation=c.worker_state(rid))

    def _rate(self,r):
        # If the station is temporarily fully occupied, loaded robots can still
        # wait safely rather than divide by a missing home distance.
        if self.circulation is not None:
            if self._needs_refill(r) and self.observation(r.id).home_distance is None:return 'WAIT'
            return super()._rate(r)
        if not self.worker_maps and self.observation(r.id).home_distance is None:
            if self.cfg.refill_threshold is None and not self.cfg.discovery.active_visits:
                if r.stock:return "WAIT"
            elif self._needs_refill(r) or not self.cfg.discovery.active_visits:return "WAIT"
        return super()._rate(r)

    def _token_decide(self,r):
        if not self.home and self._needs_refill(r):return
        return super()._token_decide(r)

    def _move(self,order,serviced):
        if self.worker_maps:return super()._move(order,serviced)
        if hasattr(self,'paths'):
            # A group reset discards every old future commitment atomically.
            # Each remaining active target must get a new valid path before motion.
            for rid in order:
                r=self.robots[rid]
                if rid in serviced or r.target is None or len(self.paths[rid])>1 or r.pos in self.goals[r.target]:continue
                path=self._path(rid,self.goals[r.target])
                if path is not None:self._commit_path(rid,path)
                else:
                    self.plan_failures+=1;self._event('plan_reject',robot=rid,target=r.target);self._release(r)
        if self.idle_mode=='legacy':return super()._move(order,serviced)
        reserved=hasattr(self,'paths')
        previous={rid:r.pos for rid,r in self.robots.items()}
        for rid in order:
            r=self.robots[rid]
            if r.target is not None or rid in serviced or rid in self.busy:
                self.idle_goals.pop(rid,None);continue
            # Explicit WAIT is a real wait for custom actor policies. Native
            # reference algorithms retain their configured idle/patrol behavior.
            if self.worker_runtime is not None and not self.worker_runtime.uses_native(rid):
                self.idle_goals.pop(rid,None);continue
            if self.idle_mode=='stationary':continue
            goal=self.idle_goals.get(rid)
            if goal==r.pos or goal in self.grid.blocked:self.idle_goals.pop(rid,None);goal=None
            if reserved and len(self.paths[rid])>1:continue
            if self.idle_mode=='kitchen' or not r.stock:
                choices=[self.kitchen_bays[rid]];kind='kitchen'
            else:
                choices=self._perimeter_candidates(r) if self.idle_mode=='perimeter' else self._patrol_candidates(r);kind='patrol'
            if self.idle_mode=='perimeter' and kind=='patrol' and r.pos in self.perimeter_index:
                self.idle_goals.pop(rid,None);goal=None
            if goal is not None:choices=[goal]+[q for q in choices if q!=goal]
            for dest in choices[:8]:
                if dest==r.pos:break
                if reserved:
                    path=self._path(rid,[dest])
                    if path is None:continue
                    if self.idle_mode=='perimeter' and kind=='patrol':
                        if r.pos in self.perimeter_index and any(q not in (r.pos,dest) for q in path):continue
                        # Slow actual reservations by inserting waits, then revalidate.
                        slow=[path[0]]
                        for a,b in zip(path,path[1:]):
                            if a!=b:slow.extend([a]*(self.patrol_period_ticks-1))
                            slow.append(b)
                        trial=dict(self.paths);trial[rid]=slow
                        if len(slow)-1>self.horizon or conflicts(trial):continue
                        path=slow
                    self._commit_path(rid,path)
                else:
                    path=astar(self.grid,r.pos,[dest],set(previous.values())-{r.pos})
                    if not path:continue
                    if self.idle_mode=='perimeter' and kind=='patrol' and r.pos in self.perimeter_index and len(path)!=1:continue
                if self.idle_goals.get(rid)!=dest:
                    self._event('idle_intent',robot=rid,mode=kind,destination=dest)
                self.idle_goals[rid]=dest;break
        if reserved:
            assert not conflicts(self.paths)
            self.path_checks+=1
            for rid,r in self.robots.items():
                path=self.paths[rid];assert path[0]==r.pos
                if rid in serviced:assert len(path)==1
                if len(path)>1:
                    r.pos=path[1];self.paths[rid]=path[1:]
                    if r.pos!=previous[rid]:
                        r.distance+=1;self._event('move',robot=rid,pos=r.pos)
                        if self._active_observation(r.target):
                            self.observation_tasks.active_moves+=1
                            self._event('observe_task_move',robot=rid,target=r.target,pos=r.pos)
                    else:self._event('reserved_wait',robot=rid,pos=r.pos)
        else:
            super()._move(order,serviced)
            occupied=set(previous.values())|{r.pos for r in self.robots.values()}
            for rid in order:
                r=self.robots[rid];goal=self.idle_goals.get(rid)
                if r.target is not None or rid in serviced or r.pos!=previous[rid] or goal is None:continue
                path=astar(self.grid,r.pos,[goal],occupied-{r.pos})
                if path and not (self.idle_mode=='perimeter' and r.stock and r.pos in self.perimeter_index and len(path)!=1) and (self.idle_mode!='perimeter' or not r.stock or self.tick%self.patrol_period_ticks==self.patrol_period_ticks-1):
                    r.pos=path[0];occupied.add(r.pos);r.distance+=1;self._event('move',robot=rid,pos=r.pos)
        now={rid:r.pos for rid,r in self.robots.items()}
        assert len(set(now.values()))==len(now)
        assert not any(now[a]==previous[b] and now[b]==previous[a] for a in now for b in now if a<b)
        for rid,r in self.robots.items():
            if r.pos!=previous[rid] and r.target is None and rid in self.idle_goals:
                self.idle_moves+=1;self.idle_visits[r.pos]=self.tick
                if self.idle_mode=='kitchen' or not r.stock:self.kitchen_moves+=1
                else:self.patrol_moves+=1

    def _perimeter_candidates(self,r):
        ring=self.perimeter_route;idx=self.perimeter_index;N=len(ring)
        if r.pos in idx:
            q=ring[(idx[r.pos]+1)%N]
            if q in self.grid.blocked:return []
            for other in self.robots.values():
                if other.id!=r.id and other.target is None and other.stock and other.pos in idx:
                    if 0<(idx[other.pos]-idx[r.pos])%N<=6:return []
            return [q]
        d,_=self.grid.paths(r.pos)
        occupied={o.pos for o in self.robots.values() if o.id!=r.id}
        other_indices=[idx[o.pos] for o in self.robots.values() if o.id!=r.id and o.pos in idx]
        other_indices += [idx[q] for rid,q in self.idle_goals.items() if rid!=r.id and q in idx]
        def rank(q):
            i=idx[q];gap=min((min((i-j)%N,(j-i)%N) for j in other_indices),default=N)
            return (d[q]+max(0,6-gap)*2,d[q],i)
        return sorted((q for q in ring if q in d and q not in occupied),key=rank)

    def _patrol_candidates(self,r):
        d,_=self.grid.paths(r.pos)
        excluded=set(self.robot_access)|set(self.station_access)|set(self.kitchen_bays.values())
        others=[o.pos for o in self.robots.values() if o.id!=r.id]
        others += [q for rid,q in self.idle_goals.items() if rid!=r.id]
        def score(q):
            sep=min((abs(q[0]-p[0])+abs(q[1]-p[1]) for p in others),default=8)
            age=min(100,self.tick-self.idle_visits.get(q,-100))
            return 2*min(sep,6)+.05*age-.1*abs(d[q]-5)
        return sorted((q for q,v in d.items() if 3<=v<=8 and q not in excluded and q not in others),key=lambda q:(-score(q),q))

    def _human_phase(self):
        h=self.human;dt=self.cfg.dt;groups=self._components();moves_before=self.human_moves
        oldpos={g:s.pos for g,s in self.sites.items()}
        for gid,p in self.people.items():
            s=self.sites[gid]
            if not s.queue:
                if p.drink in ('self_seek','self_service'):
                    p.self_ticks=0;p.destination=None;p.social='seek'
                p.drink='drinking'
                continue
            if self.circulation is not None and p.drink not in ('self_seek','self_service'):
                deposited=self.circulation.deposit(s)
                if deposited:self._leave(p,groups,'glass_deposited')
            if p.drink=='drinking':p.drink='waiting'
            if h.self_seek_enabled and p.drink=='waiting' and (self.tick-s.queue[0][1])*dt>=h.wait_limit_s:
                self._leave(p,groups,'drink_timeout');p.drink='self_seek';p.self_ticks=0
                self._event('self_seek',guest=gid)
        # Consume a finite amount of station access time. Robot and human
        # occupancy is mutually exclusive; robots may still intercept a seeker.
        for gid,p in self.people.items():
            s=self.sites[gid]
            if p.drink not in ('self_seek','self_service'):continue
            if s.pos not in self.station_access:p.drink='self_seek';p.self_ticks=0;continue
            p.drink='self_service';p.self_ticks+=1
            if p.self_ticks>=ceil(h.self_service_s/dt-1e-10) and s.queue:
                if self.circulation is not None:self.circulation.self_serve(s,self._kitchen_at(s.pos,guest=True))
                qid,start=s.queue.popleft();s.volume=1.;p.self_served+=1;self.self_served+=1
                w=self.tick-start;self.self_wait_ticks+=w;self.total_wait_completed+=w
                p.drink='drinking';p.social='seek';p.destination=None;p.self_ticks=0
                self._record_supply(s.pos,1,guest=True,visit=True);self._event('self_serve',guest=gid,request=qid,wait_ticks=w)
        # Social gauge evolves every physical tick; drinking does not stop conversation.
        self._social_update()
        period=max(1,ceil(h.move_period_s/dt-1e-10))
        if self.tick%period==0:
            ids=list(self.people);k=(self.tick//period)%len(ids);ids=ids[k:]+ids[:k]
            # Conservative occupancy: no entering any cell occupied at phase start.
            occupied=set(oldpos.values())|{r.pos for r in self.robots.values()}
            claimed=set()
            held={self.robots[rid].target for rid in self.busy if self.robots[rid].target!=HOME} if h.hold_during_robot_service else set()
            for gid in ids:
                p=self.people[gid];s=self.sites[gid]
                if gid in held or p.drink=='self_service':continue
                deposit_goals=self.circulation.deposit_goals(s) if self.circulation is not None and p.drink!='self_seek' else set()
                if p.drink!='self_seek' and not deposit_goals and (not h.social_mobility or p.social in ('talk','linger')):continue
                extra=(occupied|claimed)-{s.pos}
                goals=set(self.station_access)-extra if p.drink=='self_seek' else (deposit_goals-extra-{s.pos} if deposit_goals else self._social_goals(gid,extra))
                # Keep a destination until reached or invalidated. Randomize among
                # nearby alternatives on initial choice, biased toward proximity.
                d,parents=self.human_grid.paths(s.pos,extra)
                reachable=sorted((q for q in goals if q in d and d[q]>0),key=lambda q:(d[q],q))
                if not reachable:p.destination=None;continue
                if p.destination not in reachable:
                    p.destination=reachable[0] if p.drink=='self_seek' else self.human_rng[gid].choice(reachable[:min(4,len(reachable))])
                dest=p.destination;step=dest
                while parents[step]!=s.pos:step=parents[step]
                s.pos=step;claimed.add(step);p.walked+=1;self.human_moves+=1
                self._event('guest_move',guest=gid,pos=step,destination=dest)
                if step==dest:p.destination=None
            # Immediately form conversations when newly adjacent; do not apply
            # a second random-walk increment in the same tick.
            self._social_update(initial=True)
        if self.human_moves!=moves_before:
            self._refresh_geometry()
            if hasattr(self,'paths'):
                bad=any(any(q in self.guests for q in path) or (self.robots[rid].target is not None and path[-1] not in self.goals[self.robots[rid].target]) for rid,path in self.paths.items())
                if bad:
                    self.paths={rid:[r.pos] for rid,r in self.robots.items()};self.path_resets+=1
                    self._event('trajectory_invalidate',reason='guest_motion',robots=list(self.robots))
            # If the guest leaves during a transfer, do not deliver remotely.
            for rid in list(self.busy):
                r=self.robots[rid]
                if r.pos not in self.goals[r.target]:
                    del self.busy[rid];self.interrupted_service+=1;self._event('service_interrupted',robot=rid,target=r.target);self._release(r)
        # Cancel assignments whose request was fulfilled by another agent or
        # self-service. A moving reserved path cannot be truncated alone.
        stale=[] if self.worker_maps or self.observation_tasks is not None else [rid for rid,r in self.robots.items() if r.target is not None and r.target!=HOME and not self.sites[r.target].queue]
        if stale and hasattr(self,'paths') and any(len(self.paths[rid])>1 for rid in stale):
            self.paths={rid:[r.pos] for rid,r in self.robots.items()};self.path_resets+=1
            self._event('trajectory_invalidate',reason='request_already_fulfilled',robots=list(self.robots))
        for rid in stale:
            r=self.robots[rid]
            if rid in self.busy:
                del self.busy[rid];self.interrupted_service+=1;self._event('service_interrupted',robot=rid,target=r.target,reason='already_fulfilled')
            self._event('intent_cancel',robot=rid,target=r.target,reason='already_fulfilled');self._release(r)
        self._sense();self.check()

    def step(self,actions=None):
        if self.tick>=self.cfg.steps:return self.metrics()
        super().step(actions)
        offset=len(self.last_events)
        self._human_phase()
        self.events.extend(self.last_events[offset:])
        self._status_sync()
        return self.metrics()

    def _consume_guest(self,site,fresh):
        if site.id in fresh or site.volume<=0:return
        noise=self.human.sip_noise
        amount=self.cfg.dt/self.cfg.drink_time*self.sip_rng[site.id].uniform(1-noise,1+noise)
        if self.circulation is not None:amount*=self.circulation.types[self.circulation.requested[site.id]].consumption_factor
        talking=self.people[site.id].social=='talk'
        amount*=self.human.talk_drink_factor if talking else 1.
        actual=min(site.volume,amount)
        if talking:self.talk_drink_ticks+=1;self.talk_consumed+=actual
        else:self.other_drink_ticks+=1;self.other_consumed+=actual
        site.volume=max(0.,site.volume-amount)
        if site.volume<=1e-12:
            site.volume=0.
            if not site.queue:self._request(site)
        if self.circulation is not None:self.circulation.sync_guest(site)

    def check(self):
        if not hasattr(self,'people'):return super().check()
        pos=[r.pos for r in self.robots.values()]+[s.pos for s in self.sites.values()]
        assert len(pos)==len(set(pos))
        assert all(p not in self.human_grid.blocked and 0<=p[0]<self.cfg.width and 0<=p[1]<self.cfg.height for p in pos)
        assert all(0<=r.stock<=r.capacity and r.delivered_trip==r.capacity-r.stock for r in self.robots.values())
        ids=[q[0] for s in self.sites.values() for q in s.queue]
        assert len(ids)==len(set(ids));assert self.generated==self.served+self.self_served+len(ids)
        assert self.served==sum(r.served for r in self.robots.values())
        assert self.self_served==sum(p.self_served for p in self.people.values())
        assert all(len(s.queue)<=1 and 0<=s.volume<=1 and (not s.queue or s.volume==0) for s in self.sites.values())
        if self.circulation is not None:self.circulation.check()
        if hasattr(self,'paths'):
            assert not conflicts(self.paths)
            assert all(path[0]==self.robots[rid].pos and not any(q in self.guests for q in path) for rid,path in self.paths.items())

    def metrics(self):
        m=super().metrics()
        if not hasattr(self,'people'):return m
        if self.circulation is not None:m.update(self.circulation.metrics())
        n=self.served+self.self_served
        groups,links,tables,_=self._social_graph()
        m.update(direct_edges=sum(map(len,links.values()))//2, max_direct_group=max((len(gs) for gs,ts in groups.values() if not ts),default=0),max_table_group=max((len(gs) for gs,ts in groups.values() if ts),default=0),profile='b0_mobile',social_mobility=self.human.social_mobility,self_seek_enabled=self.human.self_seek_enabled,table_width=self.cfg.table_width,table_height=self.cfg.table_height,robot_served=self.served,self_served=self.self_served,total_fulfilled=n,pending=self.generated-n,
                 served_fraction=self.served/self.generated if self.generated else None,
                 fulfillment_fraction=n/self.generated if self.generated else None,
                 mean_completed_wait_seconds=self.total_wait_completed*self.cfg.dt/n if n else None,
                 mean_robot_wait_seconds=(self.total_wait_completed-self.self_wait_ticks)*self.cfg.dt/self.served if self.served else None,
                 mean_self_wait_seconds=self.self_wait_ticks*self.cfg.dt/self.self_served if self.self_served else None,
                 human_moves=self.human_moves,conversations=sum(p.conversations for p in self.people.values()),
                 conversation_clusters=sum(1 for g,(gs,ts) in self._components().items() if g==min(gs) and len(gs)>1),
                 talking=sum(p.social=='talk' for p in self.people.values()),self_seeking=sum(p.drink in ('self_seek','self_service') for p in self.people.values()),
                 path_resets=self.path_resets,interrupted_service=self.interrupted_service,
                 idle_mode=self.idle_mode,idle_moves=self.idle_moves,patrol_moves=self.patrol_moves,kitchen_moves=self.kitchen_moves,
                 table_count=self.cfg.table_count,patrol_speed_m_s=self.cfg.cell_m/(self.patrol_period_ticks*self.cfg.dt) if self.idle_mode=='perimeter' else self.cfg.cell_m/self.cfg.dt,kitchen_width=self.cfg.kitchen_width,kitchen_height=self.cfg.kitchen_height,talk_drink_factor=self.human.talk_drink_factor,
                 talk_drink_seconds=self.talk_drink_ticks*self.cfg.dt,other_drink_seconds=self.other_drink_ticks*self.cfg.dt,
                 talk_consumed=self.talk_consumed,other_consumed=self.other_consumed)
        return m

    def state(self):
        m=super().state();m['profile']='b0_mobile';m['human_config']=asdict(self.human)
        groups,links,tables,facing=self._social_graph()
        m['people']=[dict(asdict(p),pos=self.sites[g].pos,drink_gauge=self.sites[g].volume*100,pending=len(self.sites[g].queue),links=sorted(links.get(g,())),table=tables.get(g),facing=facing.get(g),group=list(groups.get(g,((g,),()))[0])) for g,p in self.people.items()]
        if self.circulation is not None:m['circulation']=self.circulation.snapshot()
        m['table_parts']=[sorted(part) for part in self.table_parts]
        m['paths']=getattr(self,'paths',{});m['robot_access']=self.robot_access;m['public_access']=self.station_access;m['kitchen_bays']=self.kitchen_bays;m['idle_goals']=self.idle_goals;m['perimeter_route']=self.perimeter_route if self.idle_mode=='perimeter' else [];return m

class Mobile(MobileMixin,Normalized):pass
class MobileAuction(MobileMixin,AuctionNormalized):pass
class MobileReserved(MobileMixin,Reserved):pass
class MobileReservedAuction(MobileMixin,ReservedAuction):pass

def run(cfg,policy,planner='upstream_st_astar',human=HumanConfig(),trace=None,idle_mode='legacy',patrol_period_s=2.0,status_dir=None):
    if planner not in ('astar','upstream_st_astar'):raise ValueError(planner)
    if cfg.map_mode!='oracle' and (planner!='astar' or policy not in ('nearest','gr','gric')):raise ValueError('non-oracle maps require astar and nearest/gr/gric')
    cls=(MobileReservedAuction if policy.endswith('_adapt') else MobileReserved) if planner=='upstream_st_astar' else (MobileAuction if policy.endswith('_adapt') else Mobile)
    e=cls(cfg,policy,human=human,idle_mode=idle_mode,patrol_period_s=patrol_period_s)
    try:
        if status_dir is not None:e.enable_status(status_dir)
        f=open(trace,'w',encoding='utf8') if trace else None
        try:
            if f:f.write(json.dumps(e.state())+'\n')
            for _ in range(cfg.steps):
                e.step()
                if f and e.tick%2==0:f.write(json.dumps(e.state())+'\n')
        finally:
            if f:f.close()
        assert e.wait_ticks==e.total_wait_completed+sum(e.tick-t for s in e.sites.values() for _,t in s.queue)
        m=e.metrics();m['planner']=planner;return m
    finally:e.close()

def main():
    p=argparse.ArgumentParser();p.add_argument('--seconds',type=int,default=300);p.add_argument('--guests',type=int,default=20);p.add_argument('--robots',type=int,default=3);p.add_argument('--capacity',type=int,default=5);p.add_argument('--drink-time',type=float,default=120);p.add_argument('--wait-limit',type=float,default=30);p.add_argument('--table-width',type=int,default=2);p.add_argument('--table-height',type=int,default=2);p.add_argument('--no-social-mobility',action='store_true');p.add_argument('--no-self-seek',action='store_true');p.add_argument('--seed',type=int,default=0);p.add_argument('--seeds',type=int,default=1);p.add_argument('--policies',nargs='+',choices=POLICIES,default=['gric']);p.add_argument('--planners',nargs='+',choices=['astar','upstream_st_astar'],default=['upstream_st_astar']);p.add_argument('--out',default='mobile.csv');p.add_argument('--trace');p.add_argument('--kitchen-width',type=int,default=4);p.add_argument('--kitchen-height',type=int,default=3);p.add_argument('--idle-mode',choices=['legacy','stationary','patrol','perimeter','kitchen'],default='patrol');p.add_argument('--talk-drink-factor',type=float,default=.5);p.add_argument('--table-count',type=int,choices=[4,6],default=4);p.add_argument('--patrol-period',type=float,default=2.0);kitchen_args(p);p.add_argument('--status-dir');p.add_argument('--map-mode',choices=['oracle','known_static','local','mapping'],default='oracle');p.add_argument('--map-radius',type=int,default=4);a=p.parse_args()
    if (a.trace or a.status_dir) and len(a.policies)*len(a.planners)*a.seeds!=1:p.error('trace/status-dir requires a single run')
    rows=[]
    for seed in range(a.seed,a.seed+a.seeds):
        cfg=Config(profile='b0',robots=a.robots,guests=a.guests,capacity=a.capacity,steps=a.seconds*2,dt=.5,drink_time=a.drink_time,observation='global' if a.map_mode=='oracle' else 'local',map_mode=a.map_mode,map_radius=a.map_radius,seed=seed,block_limit=16,table_count=a.table_count,table_width=a.table_width,table_height=a.table_height,kitchen_width=a.kitchen_width,kitchen_height=a.kitchen_height,kitchens=parse_kitchens(a.kitchen))
        for policy in a.policies:
            for planner in a.planners:
                row=run(cfg,policy,planner,HumanConfig(wait_limit_s=a.wait_limit,social_mobility=not a.no_social_mobility,self_seek_enabled=not a.no_self_seek,talk_drink_factor=a.talk_drink_factor),a.trace,a.idle_mode,a.patrol_period,a.status_dir);rows.append(row);print(policy,planner,seed,row['robot_served'],row['self_served'],flush=True)
    with open(a.out,'w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)));w.writeheader();w.writerows(rows)
if __name__=='__main__':main()
