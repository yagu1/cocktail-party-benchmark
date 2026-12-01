"""Matched physical-time comparisons using pinned upstream Space-Time A*.

The original service policies and accounting are retained. The new reservation
adapter is ours, not an implementation of the original full TP/TPTS algorithm.
"""
from dataclasses import replace
import argparse, csv, json
from .normalized import Normalized, Timing, run as plain_run
from .recent import AuctionNormalized, run as recent_run
from .model import Config, kitchen_args, parse_kitchens
from .policies import HOME, WAIT
from .mapf_backend import GridWorld, plan_path, _reservations, SOURCE, REVISION

POLICIES=('nearest','gr','gric','token','token_swap','cbaa_adapt','acalm_adapt')


def conflicts(paths):
    """Check all committed future positions, including terminal holds."""
    ids=list(paths)
    for t in range(max(map(len,paths.values()))):
        here={r:p[min(t,len(p)-1)] for r,p in paths.items()}
        if len(set(here.values()))!=len(ids):return True
        if t:
            old={r:p[min(t-1,len(p)-1)] for r,p in paths.items()}
            if any(here[a]==old[b] and here[b]==old[a] for i,a in enumerate(ids) for b in ids[i+1:]):return True
    return False

class ReservedMixin:
    def __init__(self,cfg,policy,timing=Timing(),horizon=84):
        if cfg.circulation.enabled:raise ValueError('glass circulation currently requires A*')
        if cfg.map_mode!='oracle':raise ValueError('space-time reservations currently require oracle maps')
        if cfg.discovery.enabled and (cfg.discovery.duration_ticks or cfg.discovery.explore):raise ValueError('I2 nonzero scan duration/observation visits require astar; reservation-aware jobs not implemented')
        super().__init__(cfg,policy,timing)
        self.resgrid=GridWorld(cfg.width,cfg.height,self.grid.blocked)
        self.horizon=horizon
        self.paths={rid:[r.pos] for rid,r in self.robots.items()}
        self.reservation_updates=0;self.plan_failures=0;self.swap_rollbacks=0;self.parks=0;self.path_checks=0
        # Private parking cells are disjoint from all service access cells.
        excluded={p for goals in self.goals.values() for p in goals}
        candidates=[(x,y) for y in range(cfg.height) for x in range(cfg.width)
                    if (x in (0,cfg.width-1) or y in (0,cfg.height-1)) and self.resgrid.is_free((x,y)) and (x,y) not in excluded]
        if len(candidates)<len(self.robots):raise ValueError('not enough distinct parking cells')
        self.parking={}
        for rid,r in self.robots.items():
            p=min(candidates,key=lambda p:(abs(p[0]-r.pos[0])+abs(p[1]-r.pos[1]),p));candidates.remove(p);self.parking[rid]=p

    def _path(self,rid,goals,paths=None):
        paths=self.paths if paths is None else paths
        # Upstream's reservation convention: vertex/edge constraints with arrival time,
        # plus held endpoints. A parked endpoint cannot be a valid permanent goal.
        other={k:p for k,p in paths.items() if k!=rid}
        held={p[-1] for p in other.values()}
        goals=set(goals)-held
        if not goals:return None
        v,edge=_reservations(paths,paths.keys(),rid,self.horizon)
        start=self.robots[rid].pos
        best=None
        for goal in sorted(goals,key=lambda p:(abs(p[0]-start[0])+abs(p[1]-start[1]),p)):
            lower=abs(goal[0]-start[0])+abs(goal[1]-start[1])
            if best is not None and lower>=len(best)-1:continue
            p=plan_path(self.resgrid,start,goal,v,edge,max_time=self.horizon)
            if p is not None and (best is None or len(p)<len(best)):best=p
        return best

    def _commit_path(self,rid,path):
        self.paths[rid]=path;self.reservation_updates+=1
        self._event('trajectory_commit',robot=rid,start_tick=self.tick,path=path,owner='shared_path_token')

    def _set(self,r,target):
        if target==WAIT:return False
        p=self._path(r.id,self.goals[target])
        if p is None:
            self.plan_failures+=1;self._event('plan_reject',robot=r.id,target=target);return False
        self._commit_path(r.id,p)
        super()._set(r,target)
        return True

    def _reserve(self,r,s):
        if not self._set(r,s):return False
        self.token[s]=r.id;self.token_updates+=1
        self._event('token_commit',site=s,robot=r.id,owner='shared_token');return True

    def _release(self,r):
        # Transfers happen only at a reserved endpoint. Keep its hold until a
        # replacement route can be validated; never truncate a moving path here.
        assert len(self.paths[r.id])==1
        super()._release(r)

    def _token_decide(self,r):
        if self._needs_refill(r):self._set(r,HOME);return
        o=self.observation(r.id)
        for sid in self._token_candidates(r,o):
            owner=self.token.get(sid)
            if owner is None:
                if self._reserve(r,sid):return
                continue
            if self.variant!='token_swap' or owner==r.id or owner in self.busy or (self.observation_tasks is not None and owner in self.observation_tasks.visit_remaining):continue
            old=self.robots[owner]
            if len(self.paths[owner])<=1:continue # already arrived / service imminent
            # Plan a replacement for the displaced agent first, then a route
            # for the new owner. Only commit if both trajectories coexist and
            # the actual reserved arrival improves. On failure leave all state intact.
            tmp=dict(self.paths)
            retreat=self._path(owner,[self.parking[owner]],tmp)
            if retreat is None:self.swap_rollbacks+=1;continue
            tmp[owner]=retreat
            new=self._path(r.id,self.goals[sid],tmp)
            if new is None or len(new)>=len(self.paths[owner]):self.swap_rollbacks+=1;continue
            tmp[r.id]=new
            if conflicts(tmp):self.swap_rollbacks+=1;continue
            self._commit_path(owner,retreat);self._commit_path(r.id,new)
            # Use base release because moving path has already been safely replaced.
            Normalized._release(self,old)
            Normalized._set(self,r,sid)
            self.token[sid]=r.id;self.token_updates+=1;self.swaps+=1
            self._event('handover',site=sid,old=owner,new=r.id,owner='shared_token');return

    def _at_service(self,r):
        return super()._at_service(r) and len(self.paths[r.id])==1

    def _move(self,order,serviced):
        self._sense()
        # An idle robot may yield a service cell by moving to a non-task endpoint.
        # Keep this rule common to all space-time variants, including auctions.
        for rid in order:
            r=self.robots[rid]
            if rid in serviced or r.target is not None or len(self.paths[rid])>1 or r.pos==self.parking[rid]:continue
            p=self._path(rid,[self.parking[rid]])
            if p is not None:
                self._commit_path(rid,p);self.parks+=1
        assert not conflicts(self.paths),'incompatible committed paths'
        self.path_checks+=1
        prev={rid:r.pos for rid,r in self.robots.items()}
        for rid,r in self.robots.items():
            path=self.paths[rid]
            assert path[0]==r.pos
            if rid in serviced:assert len(path)==1
            if len(path)>1:
                r.pos=path[1];self.paths[rid]=path[1:]
                if r.pos!=prev[rid]:
                    r.distance+=1;self._event('move',robot=rid,pos=r.pos)
                    if self._active_observation(r.target):
                        self.observation_tasks.active_moves+=1
                        self._event('observe_task_move',robot=rid,target=r.target,pos=r.pos)
                else:self._event('reserved_wait',robot=rid,pos=r.pos)
        assert len(set(r.pos for r in self.robots.values()))==len(prev)
        assert not any(self.robots[a].pos==prev[b] and self.robots[b].pos==prev[a] for a in prev for b in prev if a<b)

    def metrics(self):
        m=super().metrics();m.update(planner='upstream_st_astar',reservation_updates=self.reservation_updates,plan_failures=self.plan_failures,swap_rollbacks=self.swap_rollbacks,parks=self.parks,path_checks=self.path_checks);return m

class Reserved(ReservedMixin,Normalized):pass
class ReservedAuction(ReservedMixin,AuctionNormalized):pass

def run(cfg,policy,planner,timing=Timing(),trace=None):
    if planner=='astar' and trace is None:
        result=recent_run(cfg,policy,timing);result['planner']='astar';return result
    if planner=='astar':cls=AuctionNormalized if policy.endswith('_adapt') else Normalized
    elif planner=='upstream_st_astar':cls=ReservedAuction if policy.endswith('_adapt') else Reserved
    else:raise ValueError(planner)
    e=cls(cfg,policy,timing)
    try:
        for _ in range(cfg.steps):e.step()
        assert e.wait_ticks==e.total_wait_completed+sum(e.tick-t for s in e.sites.values() for _,t in s.queue)
        if trace:
            with open(trace,'w',encoding='utf8') as f:
                for ev in e.events:f.write(json.dumps(ev)+'\n')
        m=e.metrics();m['planner']=planner;return m
    finally:e.close()

def _job(args):
    cfg,policy,planner=args
    m=run(cfg,policy,planner)
    print(cfg.profile,cfg.capacity,cfg.drink_time,cfg.seed,policy,planner,m['served'],flush=True)
    return m

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--seconds',type=int,default=300);p.add_argument('--seeds',type=int,default=3);p.add_argument('--workers',type=int,default=4);p.add_argument('--capacities',nargs='+',type=int,default=[1,5]);p.add_argument('--drink-times',nargs='+',type=int,default=[120]);p.add_argument('--profiles',nargs='+',default=['bl','b0'],choices=['bl','b0']);p.add_argument('--policies',nargs='+',default=POLICIES,choices=POLICIES);p.add_argument('--planners',nargs='+',default=['astar','upstream_st_astar'],choices=['astar','upstream_st_astar']);kitchen_args(p);a=p.parse_args()
    jobs=[]
    for profile in a.profiles:
        for c in a.capacities:
            for tau in a.drink_times:
                for seed in range(a.seeds):
                    cfg=Config(profile=profile,robots=3,guests=20,capacity=c,drink_time=tau,dt=.5,cell_m=.5,steps=a.seconds*2,seed=seed,observation='global',lambda_mean=20/tau/25,lambda_sd=0,lambda_min=0,lambda_est=20/tau/25,block_limit=16,kitchens=parse_kitchens(a.kitchen))
                    for policy in a.policies:
                        for planner in a.planners:jobs.append((cfg,policy,planner))
    from concurrent.futures import ProcessPoolExecutor
    # Write rows incrementally so completed trials survive interruption.
    fields=None
    with ProcessPoolExecutor(max_workers=a.workers) as pool,open(a.out,'w',newline='') as f:
        for row in pool.map(_job,jobs):
            if fields is None:
                fields=list(dict.fromkeys([*row,'reservation_updates','plan_failures','swap_rollbacks','parks','path_checks','auction_messages','auction_epochs','auction_rounds','auction_unconverged']))
                w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
            w.writerow(row);f.flush()
if __name__=='__main__':main()
