"""2025-inspired auction references in the unchanged normalized pilot engine."""
from dataclasses import replace
import argparse,csv,json
from pathlib import Path
from .normalized import Normalized,Timing,run as baseline_run
from .model import Config, kitchen_args, parse_kitchens
from .policies import HOME,WAIT
from .auction import coordinate

class AuctionNormalized(Normalized):
    def __init__(self,cfg,policy,timing=Timing(),max_rounds=64):
        if policy not in ('cbaa_adapt','acalm_adapt'):raise ValueError(policy)
        if cfg.map_mode!='oracle':raise ValueError('auction reference currently requires oracle maps')
        super().__init__(cfg,'nearest',timing)
        self.variant=policy
        self.max_rounds=max_rounds
        self.auction_tick=-1
        self.plan={}
        self.message_count=0;self.auctions=0;self.unconverged=0;self.round_count=0
    def _rate(self,r):
        if self.auction_tick!=self.tick:
            self.auction_tick=self.tick
            utilities={}
            for rid,robot in self.robots.items():
                if robot.target is not None or rid in self.busy or self._needs_refill(robot) or self._observing(rid):continue
                o=self.observation(rid)
                # Observed active intents are treated as unavailable sites.
                # Both auction variants use this identical commitment convention.
                active={p.target for p in o.peers if p.id!=rid and p.target is not None}
                utilities[rid]={s.id:1/(1+o.distances[s.id]*self.cfg.dt+self.timing.serve_s)
                                for s in o.sites if s.count is not None and s.count>0 and s.id in o.distances and s.id not in active}
                visits=[q for q in self._active_candidates(robot,o) if q['id'] not in active]
                if visits:
                    # Due observation task tier, then native bid/consensus ranking.
                    utilities[rid]={q['id']:1/(1+q['distance']*self.cfg.dt+self.cfg.discovery.visit_dwell_ticks*self.cfg.dt) for q in visits}
            self.plan,trace,ok=coordinate(utilities,self.variant=='acalm_adapt',self.max_rounds)
            if utilities:
                self.auctions+=1;self.unconverged+=not ok
                self.message_count+=len(trace)
                self.round_count+=max((b.round+1 for _,b in trace),default=1)
                for recipient,b in trace:
                    self._event('auction_message',sender=b.agent,receiver=recipient,site=b.site,bid=b.value,round=b.round)
                for rid,target in self.plan.items():self._event('auction_commit',robot=rid,site=target,owner='local_consensus')
        return HOME if self._needs_refill(r) else self.plan.get(r.id,WAIT)
    def metrics(self):
        m=super().metrics()
        m.update(auction_messages=self.message_count,auction_epochs=self.auctions,auction_rounds=self.round_count,auction_unconverged=self.unconverged)
        return m

def run(cfg,policy,timing=Timing()):
    if policy not in ('cbaa_adapt','acalm_adapt'):return baseline_run(cfg,policy,timing)
    e=AuctionNormalized(cfg,policy,timing)
    try:
        for _ in range(cfg.steps):e.step()
        assert e.wait_ticks==e.total_wait_completed+sum(e.tick-t for s in e.sites.values() for _,t in s.queue)
        return e.metrics()
    finally:e.close()

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',default='recent.csv');p.add_argument('--seconds',type=int,default=300);p.add_argument('--seeds',type=int,default=3);p.add_argument('--profiles',nargs='+',default=['b0','bl'],choices=['b0','bl']);p.add_argument('--policies',nargs='+',default=['cbaa_adapt','acalm_adapt']);p.add_argument('--workers',type=int,default=1);kitchen_args(p);a=p.parse_args()
    jobs=[]
    for profile in a.profiles:
        for capacity in (1,5):
            for tau in (120,240):
                for seed in range(a.seeds):
                    cfg=Config(profile=profile,robots=3,guests=20,capacity=capacity,drink_time=tau,dt=.5,cell_m=.5,steps=a.seconds*2,seed=seed,observation='global',lambda_mean=20/tau/25,lambda_sd=0,lambda_min=0,lambda_est=20/tau/25,block_limit=16,kitchens=parse_kitchens(a.kitchen))
                    for policy in a.policies:jobs.append((cfg,policy))
    if a.workers>1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=a.workers) as pool:rows=list(pool.map(_job,jobs))
    else:rows=[_job(j) for j in jobs]
    fields=list(dict.fromkeys(k for row in rows for k in row))
    with open(a.out,'w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)

def _job(job):
    cfg,policy=job
    r=run(cfg,policy);print(cfg.profile,cfg.capacity,cfg.drink_time,cfg.seed,policy,r['served'],flush=True);return r

if __name__=='__main__':main()
