"""Physical-time pilot with GR/GRIC and TP-inspired site reservations.
Not a reproduction of 2017 MAPD: no time-space path reservation or recursive swap.
"""
from dataclasses import dataclass, replace
from heapq import heappush, heappop
from math import ceil
import argparse, csv
from .engine import Engine
from .model import Config, kitchen_args, parse_kitchens
from .policies import HOME, WAIT
from .information import earmarked_units

@dataclass(frozen=True)
class Timing:
    serve_s: float = 3.
    load_s: float = 2.
    reference_route_m: float | None = None
    collect_s: float = 3.  # reserved; collection not implemented
    def ticks(self, seconds, dt): return max(1, ceil(seconds/dt-1e-10))

def astar(grid, start, goals, occupied):
    goals=set(goals)-set(occupied); occupied=set(occupied)-{start}
    if not goals: return None
    def h(p): return min(abs(p[0]-q[0])+abs(p[1]-q[1]) for q in goals)
    queue=[(h(start),0,start)]; dist={start:0}; parent={start:None}
    while queue:
        _,g,p=heappop(queue)
        if g!=dist[p]: continue
        if p in goals:
            path=[]
            while parent[p] is not None: path.append(p); p=parent[p]
            return path[::-1]
        for q in grid.neighbors(p):
            if q not in occupied and g+1<dist.get(q,10**9):
                dist[q]=g+1; parent[q]=p; heappush(queue,(g+1+h(q),g+1,q))
    return None

class Normalized(Engine):
    def __init__(self,cfg,policy,timing=Timing()):
        super().__init__(replace(cfg,policy='gric'))
        if policy not in ('gr','gric','nearest','token','token_swap'): raise ValueError(policy)
        if cfg.speed!=1 or (cfg.map_mode=='oracle' and cfg.observation!='global'): raise ValueError('matched oracle pilot requires one cell/tick and global observations')
        if cfg.map_mode!='oracle' and policy not in ('gr','gric','nearest'):raise ValueError('non-oracle maps support nearest/gr/gric only')
        self.variant=policy; self.timing=timing
        self.busy={}; self.token={}; self.swaps=0; self.token_updates=0
        for r in self.robots.values(): r.stock=0; r.delivered_trip=r.capacity
        self._sense(); self.check()
        # Policy-independent approximate route: home-to-site, C-1 inter-site legs, return.
        sites=list(self.sites)
        distances=[]
        for key in sites:
            maps=[self.grid.paths(p)[0] for p in self.goals[key]]
            for dest in sites:
                if key!=dest:
                    distances.append(min((d[p] for d in maps for p in self.goals[dest] if p in d),default=10**6))
        home_mean=sum(self.home_distances[k] for k in sites)/len(sites)
        inter_mean=sum(distances)/len(distances) if distances else 0.
        self.reference_route_m=(timing.reference_route_m if timing.reference_route_m is not None else
            cfg.cell_m*(2*home_mean+(cfg.capacity-1)*inter_mean))
    def _distance(self,r,target):
        d,_=self.grid.paths(r.pos)
        return min((d[p] for p in self.goals[target] if p in d),default=10**6)
    def _set(self,r,target):
        if target!=WAIT:
            r.target=target; self._event('intent',robot=r.id,target=target,owner='local_agent')
            if target==HOME and self.cfg.refill_threshold is not None and (self.circulation is None or (self.circulation.is_delivery(r.id) and r.stock<=self.cfg.refill_threshold)):self._event('refill_intent',robot=r.id,stock=r.stock,threshold=self.cfg.refill_threshold)
            if target==HOME and self.circulation is not None:self._event('kitchen_return_intent',robot=r.id,stock=r.stock,empty=len(self.circulation.empty[r.id]))
            if self._active_observation(target):self.observation_tasks.assigned(self,r,target)
            if not self.worker_maps:
                for repo in self.peer_records.values(): repo[r.id]=self._peer(r)
    def _rate(self,r):
        if self._needs_refill(r):
            if self.worker_maps:
                o=self.observation(r.id)
                return HOME if o.home_distance is not None else self._frontier(r,o)
            return HOME
        o=self.observation(r.id); dt=self.cfg.dt; tm=self.timing; y=r.delivered_trip
        candidates=self._active_candidates(r,o)
        if candidates:return candidates[0]['id']
        best=HOME if self.circulation is None and self.cfg.refill_threshold is None and y and o.home_distance else WAIT
        bestv=y/(o.home_distance*dt+y*tm.load_s) if best==HOME else 0.
        if self.variant=='nearest':
            sites=[s for s in o.sites if s.count is not None and s.count>0 and s.id in o.distances]
            return min(sites,key=lambda s:(o.distances[s.id],s.id)).id if sites else (self._frontier(r,o) if self.worker_maps else WAIT)
        for s in o.sites:
            if s.estimate is None or s.id not in o.distances or s.id not in o.home_distances:continue
            trip=o.distances[s.id]*dt
            expected=max(0,s.estimate+s.rate_est*trip-earmarked_units(o.peers,r.id,s.id))
            if expected<=0:continue
            delivered=min(r.stock,expected)
            units=y+expected if self.variant=='gric' else y+delivered
            cost=trip+o.home_distances[s.id]*dt+delivered*tm.serve_s+(y+delivered)*tm.load_s
            score=units/max(dt,cost)
            if score>bestv+1e-12:best,bestv=s.id,score
        return self._frontier(r,o) if self.worker_maps and best==WAIT else best
    def _reserve(self,r,s):
        self.token[s]=r.id; self.token_updates+=1
        self._event('token_commit',site=s,robot=r.id,owner='shared_token'); self._set(r,s)
    def _release(self,r):
        if self.token.get(r.target)==r.id:
            del self.token[r.target]; self.token_updates+=1
        r.target=None; r.blocked=0
        if self.circulation is not None:self.circulation.collect_progress.pop(r.id,None)
        if self.observation_tasks is not None:self.observation_tasks.visit_remaining.pop(r.id,None)
        if not self.worker_maps:
            for repo in self.peer_records.values():repo[r.id]=self._peer(r)
    def _token_candidates(self,r,o):
        visits=[q['id'] for q in self._active_candidates(r,o)]
        services=[s.id for s in sorted((s for s in o.sites if s.count is not None and s.count>0 and s.id in o.distances),key=lambda s:(o.distances[s.id],s.id))]
        return visits+services

    def _token_decide(self,r):
        if self._needs_refill(r):self._set(r,HOME);return
        o=self.observation(r.id)
        candidates=self._token_candidates(r,o)
        for sid in candidates:
            owner=self.token.get(sid)
            if owner is None:self._reserve(r,sid);return
            if self.variant!='token_swap' or owner==r.id or owner in self.busy or (self.observation_tasks is not None and owner in self.observation_tasks.visit_remaining):continue
            peer=self.robots[owner]
            if o.distances[sid]+1<self._distance(peer,sid):
                self._release(peer);self._reserve(r,sid);self.swaps+=1
                self._event('handover',site=sid,old=owner,new=r.id);return
    def _move(self,order,serviced):
        if self.worker_maps:return self._local_move(order,serviced,self._release,astar)
        self._sense();occupied={r.pos for r in self.robots.values()};claimed=set()
        for rid in order:
            r=self.robots[rid]
            if rid in serviced or r.target is None:continue
            path=astar(self.grid,r.pos,self.goals[r.target],occupied-{r.pos})
            if path and path[0] not in claimed:
                r.pos=path[0];claimed.add(r.pos);r.distance+=1;r.blocked=0
                self._event('move',robot=rid,pos=r.pos)
                if self._active_observation(r.target):
                    self.observation_tasks.active_moves+=1
                    self._event('observe_task_move',robot=rid,target=r.target,pos=r.pos)
            elif r.pos not in self.goals[r.target]:
                r.blocked+=1;self.conflicts+=1
                if r.blocked>=self.cfg.block_limit:self._release(r)
    def _at_service(self,r):
        if self.worker_maps:return self._local_service_ready(r,self._release)
        return r.target is not None and r.pos in self.goals[r.target]
    def step(self,actions=None):
        if self.tick>=self.cfg.steps:return self.metrics()
        self.last_events=[];self._sense();order=self._order();tm=self.timing;dt=self.cfg.dt
        self._begin_observation_tasks()
        runtime=self.worker_runtime
        if runtime is not None:
            if actions:raise ValueError("normalized engine requires worker commands instead of legacy actions")
            runtime.begin_tick()
        for rid in order:
            r=self.robots[rid]
            if r.target is None and rid not in self.busy and not self._observing(rid):
                if runtime is not None and not runtime.uses_native(rid):
                    target=runtime.choose(rid)
                    # The observation/action model is not the execution gate.
                    # Check the live route and stock again before setting an intent.
                    o=self.observation(rid)
                    if not self._valid_destination(r,target,o):
                        self.invalid+=1;self._event('invalid',robot=rid,reason='invalid worker destination');target=WAIT
                    self._set(r,target)
                else:
                    if self.variant.startswith('token'):self._token_decide(r)
                    else:self._set(r,self._rate(r))
                    if runtime is not None:runtime.record_native(rid,r.target)
        serviced=set(self.observation_tasks.blocked) if self.observation_tasks is not None else set()
        for rid in order:
            r=self.robots[rid];target=r.target
            if not self._at_service(r):continue
            serviced.add(rid)
            if self._active_observation(target):
                if self.observation_tasks.arrived(self,r):self._release(r)
                continue
            if self.circulation is not None and target==HOME:
                self.circulation.kitchen_step(r);continue
            if self.circulation is not None and target!=HOME and not self.circulation.feasible(r,self.sites[target]):
                self.busy.pop(rid,None);self._observe_contact(rid,self.sites[target]);self._event('glass_service_reject',robot=rid,guest=target);self._release(r);continue
            if rid not in self.busy:
                n=r.capacity-r.stock if target==HOME else min(r.stock,len(self.sites[target].queue))
                if n==0:
                    if target!=HOME:self._observe_contact(rid,self.sites[target])
                    self._release(r);continue
                self.busy[rid]=[tm.ticks(tm.load_s if target==HOME else tm.serve_s,dt),n]
            b=self.busy[rid];b[0]-=1
            if b[0]>0:continue
            if target==HOME:
                self._record_supply(r.pos,1);r.stock+=1;r.delivered_trip-=1;self._event('load',robot=rid,stock=r.stock)
            else:
                s=self.sites[target]
                if s.queue and r.stock:
                    if self.circulation is not None:assert self.circulation.exchange(r,s)
                    qid,started=s.queue.popleft();r.stock-=1;r.delivered_trip+=1;r.served+=1;self.served+=1
                    self.total_wait_completed+=self.tick+1-started
                    self._event('serve',robot=rid,site=target,request=qid,wait_ticks=self.tick+1-started)
                    if self.cfg.profile=='b0':s.volume=1.
                self._observe_contact(rid,s)
            b[1]-=1
            if b[1]>0 and (target==HOME or self.sites[target].queue):b[0]=tm.ticks(tm.load_s if target==HOME else tm.serve_s,dt)
            else:
                del self.busy[rid]
                if target==HOME:r.refills+=1;self._record_supply(r.pos,0,visit=True)
                else:r.last_site=target
                self._release(r)
        self._observation_visits(order,serviced)
        self._move(order,serviced)
        completed=sum(e['type']=='serve' for e in self.last_events)
        self.wait_ticks+=sum(len(s.queue) for s in self.sites.values())+completed
        fresh={e['site'] for e in self.last_events if e['type']=='serve'}
        self.tick+=1
        if self.cfg.profile=='bl':self._arrivals()
        else:
            for site in self.sites.values():self._consume_guest(site,fresh)
        self._sense();self.check();self.events.extend(self.last_events)
        assert all(self.robots[rid].target==s for s,rid in self.token.items())
        # Mobile subclasses finish their human phase before publishing object status.
        if not hasattr(self,'people'):self._status_sync()
        return self.metrics()
    def _consume_guest(self,site,fresh):
        c=self.cfg
        sip=self.arrival_rng.random()<c.sip_probability
        if site.id not in fresh and site.volume>0 and sip:
            site.volume=max(0.,site.volume-c.dt/c.drink_time/c.sip_probability)
            if site.volume<=1e-12:
                site.volume=0.
                if not site.queue:self._request(site)
    def metrics(self):
        m=super().metrics();c=self.cfg;tm=self.timing
        m['policy']=self.variant;m['swaps']=self.swaps;m['token_updates']=self.token_updates
        v=c.cell_m/c.dt;cycle=self.reference_route_m/v+c.capacity*(tm.load_s+tm.serve_s)
        rate=sum(s.rate for s in self.sites.values()) if c.profile=='bl' else c.guests/c.drink_time
        m.update(dt=c.dt,speed_m_s=v,capacity=c.capacity,drink_time=c.drink_time,potential_rate_s=rate,
                 rho_ref=rate*cycle/(c.robots*c.capacity),reference_route_m=self.reference_route_m,guest_density=c.guests/((c.width*c.height-len(self.tables)-len(self.kitchen)-len(self.obstacles))*c.cell_m**2) if c.profile=='b0' else None,
                 eta=max(c.width,c.height)*c.cell_m/(v*c.drink_time),served_per_min=self.served*60/max(c.dt,self.tick*c.dt),
                 wait_per_guest_s=self.wait_ticks*c.dt/c.guests if c.profile=='b0' else None)
        return m

def run(cfg,policy,timing=Timing()):
    e=Normalized(cfg,policy,timing)
    try:
        for _ in range(cfg.steps):e.step()
        assert e.wait_ticks==e.total_wait_completed+sum(e.tick-t for s in e.sites.values() for _,t in s.queue)
        return e.metrics()
    finally:e.close()

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',default='normalized.csv');p.add_argument('--seconds',type=int,default=600);p.add_argument('--seeds',type=int,default=3);p.add_argument('--profile',choices=['b0','bl'],default='b0');kitchen_args(p);a=p.parse_args()
    rows=[]
    for capacity in (1,5):
        for tau in (120,240):
            for seed in range(a.seeds):
                cfg=Config(profile=a.profile,robots=3,guests=20,capacity=capacity,drink_time=tau,dt=.5,cell_m=.5,steps=a.seconds*2,seed=seed,observation='global',lambda_mean=20/tau/25,lambda_sd=0,lambda_min=0,lambda_est=20/tau/25,block_limit=16,kitchens=parse_kitchens(a.kitchen))
                for policy in ('gr','gric','nearest','token','token_swap'):
                    rows.append(run(cfg,policy));print(capacity,tau,seed,policy,rows[-1]['served'],flush=True)
    with open(a.out,'w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
if __name__=='__main__':main()
