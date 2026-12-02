"""Authoritative simulation, observation boundary, and common execution."""
from collections import deque
from dataclasses import asdict
import random, math, json
from .model import Config, Grid, Site, Robot, Peer, Observation, poisson
from .memory import Memory
from .policies import Policy, HOME, WAIT
from .spatial import EnvironmentMap, WorkerMap, parse_waypoint
from .information import mask_peers
from .discovery import ObservationTasks, initial_volumes

class Engine:
    def __init__(self,cfg:Config):
        if cfg.circulation.enabled and not getattr(self,'supports_circulation',False):raise ValueError('glass circulation currently requires B0-mobile A*')
        self.circulation=None
        self.cfg=cfg; self.tick=0; self.generated=0; self.served=0; self.wait_ticks=0; self.conflicts=0; self.invalid=0
        self.seq=0; self.events=[]; self.last_events=[]; self.total_wait_completed=0
        self.arrival_rng=random.Random(cfg.seed+10001); self.layout_rng=random.Random(cfg.seed+20003)
        self.kitchens={k.id:k for k in cfg.kitchen_specs}
        self.station=cfg.kitchen_specs[0].anchor  # compatibility: first kitchen anchor
        self.kitchen=frozenset().union(*(k.cells for k in self.kitchens.values()))
        self.kitchen_usage={kid:dict(robot_units=0,guest_units=0,robot_refill_visits=0,guest_refills=0)
                            for kid in self.kitchens}
        self._status_registry=None
        self.worker_runtime=None
        tables=set()
        if cfg.profile=='b0':
            for x in (cfg.width//4,3*cfg.width//4):
                for y in ((cfg.height//4,3*cfg.height//4) if cfg.table_count==4 else (cfg.height//6,cfg.height//2-1,3*cfg.height//4)):
                    part={(x+a,y+b) for a in range(cfg.table_width) for b in range(cfg.table_height)}
                    if part & tables or part & self.kitchen or any(not (0<=u<cfg.width and 0<=v<cfg.height) for u,v in part):
                        raise ValueError('table footprint overlaps another table, station, or boundary')
                    tables.update(part)
        self.tables=frozenset(tables)
        self.obstacles=frozenset(cfg.fixed_obstacles)
        if self.obstacles & (self.tables|self.kitchen):raise ValueError('obstacle overlaps fixed equipment')
        if (self.obstacles or cfg.fixed_guests is not None or cfg.fixed_robots is not None) and hasattr(self,'people'):raise ValueError('explicit geometry is static B0 only')
        self.environment_map=EnvironmentMap(cfg.width,cfg.height,self.tables|self.kitchen|self.obstacles)
        self.worker_maps={}
        if cfg.map_mode!='oracle' and cfg.policy not in ('nearest','gr','gric','external'):
            raise ValueError('non-oracle maps support nearest/gr/gric/external only')
        self.grid=Grid(cfg.width,cfg.height,tables|self.kitchen|self.obstacles)
        self.robot_ports=self._ports(self.grid)
        self.guest_ports=dict(self.robot_ports)
        self.home=self._all_ports(self.robot_ports); self.sites={}
        if cfg.profile=='bl':
            positions=[(x,y) for y in range(0,cfg.height,cfg.stride) for x in range(0,cfg.width,cfg.stride) if (x,y) not in self.grid.blocked]
        else:
            candidates=[(x,y) for y in range(1,cfg.height-1) for x in range(1,cfg.width-1) if (x,y) not in self.grid.blocked and (x,y) not in self.home and min(abs(x-k.anchor[0])+abs(y-k.anchor[1]) for k in self.kitchens.values())>2]
            if cfg.guests>len(candidates): raise ValueError('too many guests')
            if cfg.fixed_guests is None:
                positions=self.layout_rng.sample(candidates,cfg.guests)
            else:
                positions=list(cfg.fixed_guests)
                if not set(positions)<=set(candidates):raise ValueError("fixed guest overlaps equipment or kitchen exclusion")
        for n,pos in enumerate(positions):
            name=f'S{n+1:03d}' if cfg.profile=='bl' else f'G{n+1:03d}'
            rate=max(cfg.lambda_min,self.layout_rng.gauss(cfg.lambda_mean,cfg.lambda_sd)) if cfg.profile=='bl' else 0.
            volume=self.layout_rng.uniform(.05,1) if cfg.profile=='b0' else 0.
            self.sites[name]=Site(name,pos,rate,deque(),volume)
        if not self.sites: raise ValueError('no demand sites')
        self.guests=frozenset(s.pos for s in self.sites.values()) if cfg.profile=='b0' else frozenset()
        self.grid=Grid(cfg.width,cfg.height,self.grid.blocked|self.guests)
        self.home=self._all_ports(self._ports(self.grid))
        if not self.home: raise ValueError('station inaccessible')
        self.goals={s.id:tuple(self.grid.neighbors(s.pos)) if cfg.profile=='b0' else (s.pos,) for s in self.sites.values()}
        self.goals[HOME]=self.home
        free=[(x,y) for y in range(cfg.height) for x in range(cfg.width) if (x,y) not in self.grid.blocked]
        # Start at distinct cells near the station, with full payload.
        free.sort(key=lambda p:(min(abs(p[0]-k.anchor[0])+abs(p[1]-k.anchor[1]) for k in self.kitchens.values()),p))
        if cfg.robots>len(free): raise ValueError('too many robots')
        starts=free[:cfg.robots] if cfg.fixed_robots is None else list(cfg.fixed_robots)
        if not set(starts)<=set(free):raise ValueError("fixed robot overlaps occupied cell")
        self.robots={f'R{i+1:03d}':Robot(f'R{i+1:03d}',starts[i],cfg.capacity,cfg.capacity) for i in range(cfg.robots)}
        self._init_worker_maps()
        self.memories={r:Memory() for r in self.robots}; self.peer_records={r:{} for r in self.robots}
        if cfg.profile=='b0':initial_volumes(cfg.initial_glass,self.sites,cfg.seed)
        self.observation_tasks=ObservationTasks(cfg.discovery,self.robots) if cfg.discovery.enabled else None
        self.policies={r:Policy(cfg.policy,random.Random(cfg.seed+30011+i),cfg.dt,cfg.random_visit) for i,r in enumerate(self.robots)}
        # For static geometry, distances for each possible service cell can be computed once.
        self.home_map={}
        for p in self.home:
            d,_=self.grid.paths(p)
            for q,v in d.items(): self.home_map[q]=min(v,self.home_map.get(q,v))
        self.home_distances={k:min(self.home_map[p] for p in ps if p in self.home_map) for k,ps in self.goals.items() if any(p in self.home_map for p in ps)}
        if any(s not in self.home_distances for s in self.sites): raise ValueError('unreachable demand site in layout')
        if cfg.fixed_robots is not None and any(r.pos not in self.home_map for r in self.robots.values()):raise ValueError('unreachable fixed robot start')
        if self.observation_tasks is not None:self.observation_tasks.attach_goals(self)
        self._sense(); self.check()
    def _init_worker_maps(self):
        c=self.cfg
        if c.map_mode!='oracle':
            self.worker_maps={rid:WorkerMap(c.width,c.height,c.map_mode,
                              self.environment_map.static_blocked if c.map_mode=='known_static' else ())
                              for rid in self.robots}

    def _ports(self,grid):
        result={}
        for kid,k in self.kitchens.items():
            ports=(tuple(grid.neighbors(k.anchor)) if len(k.cells)==1 else
                   tuple(sorted({q for p in k.cells for q in grid.neighbors(p)})))
            if not ports: raise ValueError(f"kitchen {kid} has no accessible counter")
            result[kid]=ports
        return result

    @staticmethod
    def _all_ports(ports):
        if len(ports)==1: return next(iter(ports.values()))
        return tuple(sorted({p for group in ports.values() for p in group}))

    def _kitchen_at(self,pos,guest=False):
        ports=self.guest_ports if guest else self.robot_ports
        # A shared access cell is attributed deterministically to the first configured kitchen.
        return next((kid for kid,cells in ports.items() if pos in cells),None)

    def _record_supply(self,pos,units,guest=False,visit=False):
        kid=self._kitchen_at(pos,guest)
        if kid is None: raise RuntimeError("supply outside kitchen access cells")
        usage=self.kitchen_usage[kid]
        usage["guest_units" if guest else "robot_units"]+=units
        if visit: usage["guest_refills" if guest else "robot_refill_visits"]+=1

    def kitchen_statuses(self):
        return [dict(asdict(k),position=(k.x,k.y),size=(k.width,k.height),
                     cells=sorted(k.cells),robot_access=list(self.robot_ports[k.id]),
                     guest_access=list(self.guest_ports[k.id]),status="available",
                     inventory="unlimited",**self.kitchen_usage[k.id]) for k in self.kitchens.values()]

    def enable_status(self,directory=None):
        """Enable a per-object SQLite snapshot store; no decision-policy access."""
        if self._status_registry is not None:
            raise RuntimeError("status registry is already enabled")
        from .status import StatusRegistry
        self._status_registry=StatusRegistry(self,directory)
        return self._status_registry

    def configure_workers(self,specs=None,decisions=None,directory=None):
        """Install worker actors at tick zero; native algorithms remain reference adapters."""
        if self.tick!=0:raise ValueError("worker configuration requires tick 0")
        from .workers import WorkerRuntime
        from pathlib import Path
        from uuid import uuid4
        if directory is None and self._status_registry is not None and self._status_registry.directory is not None:
            directory=Path(self._status_registry.directory)/f"worker_models_{uuid4().hex}"
        new=WorkerRuntime(self,specs,decisions,directory)
        old=self.worker_runtime;self.worker_runtime=new
        if old is not None:old.close()
        return new

    def _status_sync(self):
        if self.worker_runtime is not None:self.worker_runtime.finish_tick()
        if self._status_registry is not None: self._status_registry.sync()

    def get_status(self,kind,object_id=None):
        if self._status_registry is None: self.enable_status()
        self._status_registry.sync()
        return self._status_registry.get(kind,object_id)

    def set_status(self,kind,object_id,patch):
        if self._status_registry is None: self.enable_status()
        value=self._status_registry.set(kind,object_id,patch)
        if self.worker_runtime is not None:self.worker_runtime.finish_tick()
        return value

    def close(self):
        if self.worker_runtime is not None:
            self.worker_runtime.close();self.worker_runtime=None
        if self._status_registry is not None:
            self._status_registry.close();self._status_registry=None
        for m in self.memories.values(): m.close()
    def _event(self,kind,**data):
        self.last_events.append({'tick':self.tick,'type':kind,**data})
    def _request(self,s):
        self.seq+=1; s.queue.append((self.seq,self.tick)); self.generated+=1
        self._event('request',site=s.id,request=self.seq)
    def _arrivals(self):
        c=self.cfg
        for s in self.sites.values():
            if c.profile=='bl':
                for _ in range(poisson(self.arrival_rng,s.rate*c.dt)): self._request(s)
            else:
                if s.volume>0:
                    if self.arrival_rng.random()<c.sip_probability:
                        s.volume=max(0.,s.volume-c.dt/c.drink_time/c.sip_probability)
                    if s.volume<=1e-12:
                        s.volume=0.
                        if not s.queue:self._request(s)
    def _peer(self,r):return Peer(r.id,r.pos,r.stock,r.target)
    def _sense(self):
        cfg=self.cfg; packets={}
        if self.worker_maps:
            for rid,m in self.worker_maps.items():
                packet=self.environment_map.sense(self,rid,cfg.map_radius)
                m.ingest(packet)
                self.memories[rid].update([(s.id,s.count,s.observed_tick,s.source) for s in packet.sites])
                self.peer_records[rid]={p.id:p for p in packet.peers}
            return
        for r in self.robots.values():
            visible=lambda p: cfg.observation=='global' or abs(p[0]-r.pos[0])+abs(p[1]-r.pos[1])<=cfg.radius
            if self.observation_tasks is None:
                rows=[(s.id,len(s.queue),self.tick,r.id) for s in self.sites.values() if visible(s.pos)]
                self.memories[r.id].update(rows);packets[r.id]=rows
            for other in self.robots.values():
                if visible(other.pos) or other.id==r.id or cfg.observation=='local_sync':
                    self.peer_records[r.id][other.id]=self._peer(other)
        if cfg.observation=='local_sync' and self.observation_tasks is None:
            rows=[row for packet in packets.values() for row in packet]
            for m in self.memories.values():m.update(rows)
        # Local-only mode exposes only currently observed peers (not hidden or stale intentions).
        if cfg.observation=='local':
            for r in self.robots.values():
                self.peer_records[r.id]={o.id:self._peer(o) for o in self.robots.values() if abs(o.pos[0]-r.pos[0])+abs(o.pos[1]-r.pos[1])<=cfg.radius}
    def observation(self,rid):
        r=self.robots[rid]
        if self.worker_maps:
            return self.worker_maps[rid].observation(r,self.cfg.profile,self.tick,self.cfg.lambda_est,self.cfg.dt,self.cfg.speed)
        dist,_=self.grid.paths(r.pos)
        ds={k:min(dist[p] for p in ps if p in dist) for k,ps in self.goals.items() if any(p in dist for p in ps)}
        sites=(self.memories[rid].discovery_views(self.sites.values(),self.tick,self.cfg.lambda_est,self.cfg.dt,self.cfg.profile,self.cfg.discovery.predict) if self.observation_tasks is not None else self.memories[rid].views(self.sites.values(),self.tick,self.cfg.lambda_est,self.cfg.dt,self.cfg.profile))
        discovery=self.observation_tasks.view(rid,self.tick) if self.observation_tasks is not None else None
        if discovery is not None:discovery["active_candidates"]=self.observation_tasks.candidates(self,rid,ds)
        return Observation(self.tick,self._peer(r),r.capacity,r.delivered_trip,r.last_site,sites,mask_peers(self.peer_records[rid].values(),self._peer(r),self.cfg.information),{k:v for k,v in ds.items() if k!=HOME},self.home_distances.copy(),ds.get(HOME),self.cfg.speed,self.cfg.profile,discovery=discovery,refill_threshold=self.cfg.refill_threshold)
    def get_environment_map(self):
        return self.environment_map.snapshot(self)

    def get_worker_map(self,rid):
        if rid in self.worker_maps:return self.worker_maps[rid].snapshot()
        if rid not in self.robots:raise KeyError(rid)
        # Administrative oracle view; the original policy observation schema is unchanged.
        m=WorkerMap(self.cfg.width,self.cfg.height,'oracle')
        m.ingest(self.environment_map.oracle(self,rid))
        return m.snapshot()

    def _begin_observation_tasks(self):
        if self.observation_tasks is not None:self.observation_tasks.begin(self)

    def _observing(self,rid):
        return self.observation_tasks is not None and rid in self.observation_tasks.blocked

    def _observe_contact(self,rid,site):
        if self.observation_tasks is not None:self.observation_tasks.contact(self,rid,site)

    def _observation_visits(self,order,serviced):
        if self.observation_tasks is not None:self.observation_tasks.move_visits(self,order,serviced)

    def _needs_refill(self,r):
        if self.circulation is not None:return self.circulation.needs_home(r)
        threshold=self.cfg.refill_threshold
        return r.stock==0 if threshold is None else r.stock<=threshold

    def _active_observation(self,target):
        return self.observation_tasks is not None and target in self.observation_tasks.targets

    def _active_candidates(self,r,o=None):
        if self.observation_tasks is None or not self.cfg.discovery.active_visits:return []
        o=self.observation(r.id) if o is None else o
        return self.observation_tasks.rank((o.discovery or {}).get("active_candidates",[]),getattr(self,"variant",self.cfg.policy))

    def _valid_destination(self,r,target,o):
        if not isinstance(target,str):return False
        if target==WAIT:return True
        if target==HOME:return o.home_distance is not None and (self.circulation is not None and self._needs_refill(r) or self.circulation is None and (self.cfg.refill_threshold is None or self._needs_refill(r)))
        if (self.cfg.refill_threshold is not None or self.circulation is not None) and self._needs_refill(r):return False
        if self._active_observation(target):return any(q["id"]==target for q in (o.discovery or {}).get("active_candidates",[]))
        if self.worker_maps and parse_waypoint(target) is not None:
            return any(q['id']==target for q in o.spatial['frontiers'])
        return target in o.distances and r.stock>0

    def _frontier(self,r,o=None):
        o=self.observation(r.id) if o is None else o
        return next((q['id'] for q in (o.spatial or {}).get('frontiers',())),WAIT)

    def _local_service_ready(self,r,release):
        """Only verify physical contact when a worker reaches its believed goal."""
        if r.target is None:return False
        m=self.worker_maps[r.id]
        if r.pos not in m.target_goals(r.target,self.cfg.profile):return False
        if parse_waypoint(r.target) is not None:
            self._event('waypoint_reached',robot=r.id,target=r.target);release(r);return False
        if r.pos not in self.goals.get(r.target,()):
            self._event('service_reject',robot=r.id,reason='contact_unavailable')
            if hasattr(self,'busy'):self.busy.pop(r.id,None)
            release(r);return False
        return True

    def _local_move(self,order,serviced,release,planner=None):
        """Plan only on each belief map; true occupancy is a rejection gate."""
        self._sense()
        occupied={r.pos for r in self.robots.values()}
        claimed=set()
        for rid in order:
            r=self.robots[rid]
            if rid in serviced or r.target is None:continue
            m=self.worker_maps[rid]
            if r.target not in (HOME,WAIT) and parse_waypoint(r.target) is None:
                s=m.sites.get(r.target)
                if s is None or (s.observed_tick==self.tick and s.count==0):
                    self._event('intent_cancel',robot=rid,target=r.target,reason='observed_target_unavailable')
                    if hasattr(self,'busy'):self.busy.pop(rid,None)
                    release(r);continue
            goals=m.target_goals(r.target,self.cfg.profile)
            if r.pos in goals:continue
            grid=m.grid()
            path=(grid.path(r.pos,goals) if planner is None else planner(grid,r.pos,goals,set()))
            if path:
                q=path[0]
                # Do not reveal obstacle identity or location beyond the attempted cell;
                # no alternate route is calculated from the truth.
                if q not in claimed and q not in occupied and q in self.grid.neighbors(r.pos):
                    r.pos=q;claimed.add(q);r.distance+=1;r.blocked=0
                    self._event('move',robot=rid,pos=q);continue
                self._event('motion_reject',robot=rid,cell=q,reason='execution_constraint')
            else:self._event('belief_path_unavailable',robot=rid,target=r.target)
            r.blocked+=1;self.conflicts+=1
            if r.blocked>=self.cfg.block_limit:
                self._event('release',robot=rid,target=r.target)
                if hasattr(self,'busy'):self.busy.pop(rid,None)
                release(r)

    def _release_local_legacy(self,r):
        r.target=None;r.blocked=0

    def observations(self):return {r:self.observation(r).as_dict() for r in self.robots}
    def _order(self):
        ids=list(self.robots); shift=self.tick%len(ids); return ids[shift:]+ids[:shift]
    def step(self,actions=None):
        if self.tick>=self.cfg.steps: return self.metrics()
        actions={} if actions is None else actions
        if not isinstance(actions,dict) or any(r not in self.robots for r in actions):raise ValueError('actions must map known robot IDs to destination IDs')
        self.last_events=[]; self._sense(); order=self._order()
        self._begin_observation_tasks()
        runtime=self.worker_runtime
        if runtime is not None:
            if actions and not runtime.all_native():
                raise ValueError("use worker commands instead of legacy external actions")
            runtime.begin_tick()
        # External proposals are taken only for robots with no active destination.
        for rid in order:
            r=self.robots[rid]
            if self._observing(rid):continue
            if r.target is not None:
                if rid in actions:self.invalid+=1;self._event('invalid',robot=rid,reason='active operation')
                continue
            o=self.observation(rid)
            if runtime is not None and not runtime.uses_native(rid):
                target=runtime.choose(rid)
            else:
                target=actions.get(rid,WAIT) if self.cfg.policy=='external' else self.policies[rid].choose(o,refill_threshold=self.cfg.refill_threshold)
                if self.cfg.policy!='external':
                    if self.cfg.refill_threshold is not None:
                        if self._needs_refill(r):target=HOME if o.home_distance is not None else WAIT
                        elif target==HOME:target=WAIT
                    candidates=self._active_candidates(r,o) if not self._needs_refill(r) else []
                    if candidates:target=candidates[0]['id']
                if self.worker_maps and self.cfg.policy!='external' and (target==WAIT or not self._valid_destination(r,target,o)):
                    target=self._frontier(r,o)
                if runtime is not None:runtime.record_native(rid,target)
            if not self._valid_destination(r,target,o):
                self.invalid+=1;self._event('invalid',robot=rid,reason='invalid destination');target=WAIT
            if target!=WAIT:
                r.target=target; self._event('intent',robot=rid,target=target)
                if target==HOME and self.cfg.refill_threshold is not None:self._event('refill_intent',robot=rid,stock=r.stock,threshold=self.cfg.refill_threshold)
                if self._active_observation(target):self.observation_tasks.assigned(self,r,target)
                # Broadcast the new intent before the next sequential policy choice (explicit approximation).
                if self.cfg.observation in ('global','local_sync'):
                    for repo in self.peer_records.values():repo[rid]=self._peer(r)
        # Transfers take one tick. A visit can fulfill several requests in B-L.
        serviced=set(self.observation_tasks.blocked) if self.observation_tasks is not None else set()
        for rid in order:
            r=self.robots[rid]
            if self.worker_maps:
                if not self._local_service_ready(r,self._release_local_legacy):continue
            elif r.target is None or r.pos not in self.goals[r.target]:continue
            target=r.target
            if self._active_observation(target):
                serviced.add(rid)
                if self.observation_tasks.arrived(self,r):r.target=None;r.blocked=0
                continue
            if target==HOME:
                self._record_supply(r.pos,r.capacity-r.stock,visit=True);r.stock=r.capacity;r.delivered_trip=0;r.refills+=1;self._event('refill',robot=rid,stock=r.stock)
            else:
                s=self.sites[target]; n=min(r.stock,len(s.queue))
                for _ in range(n):
                    qid,start=s.queue.popleft();r.stock-=1;r.delivered_trip+=1;r.served+=1;self.served+=1;self.total_wait_completed+=self.tick-start
                    self._event('serve',robot=rid,site=target,request=qid,wait_ticks=self.tick-start)
                if self.cfg.profile=='b0' and n:s.volume=1.
                self._observe_contact(rid,s)
                r.last_site=target;self._event('visit',robot=rid,site=target,delivered=n)
            r.target=None;r.blocked=0;serviced.add(rid)
        # Refresh after transfers so that departed/fulfilled demand observations are not stale.
        self._sense()
        self._observation_visits(order,serviced)
        progress=set()
        if self.worker_maps:self._local_move(order,serviced,self._release_local_legacy)
        for _ in range(0 if self.worker_maps else self.cfg.speed):
            occupied={r.pos for r in self.robots.values()};proposals={}
            for rid in order:
                r=self.robots[rid]
                if rid in serviced or r.target is None or r.pos in self.goals[r.target]:continue
                path=self.grid.path(r.pos,self.goals[r.target],occupied-{r.pos})
                if path:proposals[rid]=path[0]
                else:self.conflicts+=1;self._event('blocked',robot=rid,target=r.target)
            claimed=set()
            for rid in order:
                if rid not in proposals:continue
                p=proposals[rid];r=self.robots[rid]
                if p in claimed or p in occupied:
                    self.conflicts+=1;self._event('conflict',robot=rid,cell=p);continue
                claimed.add(p);r.pos=p;r.distance+=1;progress.add(rid);self._event('move',robot=rid,pos=p)
                if self._active_observation(r.target):
                    self.observation_tasks.active_moves+=1
                    self._event('observe_task_move',robot=rid,target=r.target,pos=r.pos)
        for rid,r in self.robots.items():
            if self.worker_maps or r.target is None:continue
            if rid in progress or r.pos in self.goals[r.target]:r.blocked=0
            else:r.blocked+=1
            if r.blocked>=self.cfg.block_limit:
                self._event('release',robot=rid,target=r.target);r.target=None;r.blocked=0
                if self.observation_tasks is not None:self.observation_tasks.visit_remaining.pop(rid,None)
        self.wait_ticks+=sum(len(s.queue) for s in self.sites.values())
        self.tick+=1;self._arrivals();self._sense();self.check();self.events.extend(self.last_events)
        self._status_sync()
        return self.metrics()
    def check(self):
        positions=[r.pos for r in self.robots.values()]
        assert len(set(positions))==len(positions)
        assert all(p not in self.grid.blocked and 0<=p[0]<self.cfg.width and 0<=p[1]<self.cfg.height for p in positions)
        assert all(0<=r.stock<=r.capacity and r.delivered_trip==r.capacity-r.stock for r in self.robots.values())
        ids=[q[0] for s in self.sites.values() for q in s.queue]
        assert len(ids)==len(set(ids)); assert self.generated==self.served+len(ids)
        assert self.served==sum(r.served for r in self.robots.values())
        if self.cfg.profile=='b0':assert all(len(s.queue)<=1 and (not s.queue or s.volume==0) for s in self.sites.values())
    def metrics(self):
        result={'profile':self.cfg.profile,'policy':self.cfg.policy,'seed':self.cfg.seed,'tick':self.tick,'sim_seconds':self.tick*self.cfg.dt,'generated':self.generated,'served':self.served,'pending':self.generated-self.served,'served_fraction':self.served/self.generated if self.generated else None,'backlog_item_seconds':self.wait_ticks*self.cfg.dt,'mean_completed_wait_seconds':self.total_wait_completed*self.cfg.dt/self.served if self.served else None,'distance_cells':sum(r.distance for r in self.robots.values()),'refills':sum(r.refills for r in self.robots.values()),'blocked_or_conflict_events':self.conflicts,'invalid':self.invalid,'kitchen_count':len(self.kitchens),'kitchen_layout':json.dumps([asdict(k) for k in self.kitchens.values()],separators=(',',':'))}
        if self.cfg.refill_threshold is not None:result['refill_threshold']=self.cfg.refill_threshold
        if self.observation_tasks is not None:
            result.update(active_observation_tasks=self.cfg.discovery.active_visits,visit_interval_ticks=self.cfg.discovery.visit_interval_ticks,visit_dwell_ticks=self.cfg.discovery.visit_dwell_ticks,discovery_scope=self.cfg.discovery.scope,discovery_window=self.cfg.discovery.window,
                          scan_period_ticks=self.cfg.discovery.period_ticks,scan_duration_ticks=self.cfg.discovery.duration_ticks,
                          demand_memory=self.cfg.discovery.memory,demand_prediction=self.cfg.discovery.predict,
                          observation_explore=self.cfg.discovery.explore,**self.observation_tasks.metrics(self))
        if self.cfg.initial_glass.mode!="reference":
            result.update(initial_glass_mode=self.cfg.initial_glass.mode,initial_glass_min=self.cfg.initial_glass.minimum,initial_glass_max=self.cfg.initial_glass.maximum)
        if self.cfg.information.restricted:
            result.update(information_scope='task_selection_peer_telemetry',**self.cfg.information.to_dict())
        if self.worker_maps:
            result.update(map_mode=self.cfg.map_mode,map_radius=self.cfg.map_radius,
                          mean_known_fraction=sum(len(m.static)/(m.width*m.height) for m in self.worker_maps.values())/len(self.worker_maps),
                          mean_observed_fraction=sum(len(m.observed)/(m.width*m.height) for m in self.worker_maps.values())/len(self.worker_maps))
        return result
    def state(self):
        return {'tick':self.tick,'config':self.cfg.to_dict(),'station':self.station,'kitchen':sorted(self.kitchen),'kitchens':self.kitchen_statuses(),'tables':sorted(self.tables),**({'obstacles':sorted(self.obstacles)} if self.obstacles else {}),'sites':[{'id':s.id,'pos':s.pos,'rate':s.rate,'pending':len(s.queue),'volume':s.volume} for s in self.sites.values()],'robots':[asdict(r) for r in self.robots.values()],'metrics':self.metrics()}
    def text(self):
        a=[['.' for _ in range(self.cfg.width)] for _ in range(self.cfg.height)]
        for x,y in self.tables:a[y][x]='T'
        for x,y in self.obstacles:a[y][x]='#'
        for x,y in self.kitchen:a[y][x]='S'
        for s in self.sites.values():
            x,y=s.pos;a[y][x]=('!' if s.queue else 'G') if self.cfg.profile=='b0' else (str(min(9,len(s.queue))) if s.queue else ':')
        for r in self.robots.values():x,y=r.pos;a[y][x]='R'+str(int(r.id[1:]))
        return '\n'.join(' '.join(f'{v:>3}' for v in row) for row in a)
