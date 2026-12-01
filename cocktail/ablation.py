"""Matched I0/I1 information-ablation experiments with auditable pairing."""
from collections import Counter
from dataclasses import replace
import argparse
import csv
import hashlib
import json
from pathlib import Path

from .model import Config
from .information import InformationConfig,I1_PRESETS
from .connected import POLICIES,Reserved,ReservedAuction
from .normalized import Normalized
from .recent import AuctionNormalized
from .mobile import Mobile,MobileAuction,MobileReserved,MobileReservedAuction,HumanConfig

PLANNERS=("astar","upstream_st_astar")
PROFILES=("bl","b0","b0_mobile")


def _json(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)


def digest(x):
    return hashlib.sha256(_json(x).encode()).hexdigest()


def unaffected(policy,information):
    """Prediction from direct task-telemetry dependencies, not observed performance."""
    if policy in ("nearest","token","token_swap"):return True
    if policy in ("gr","gric"):
        return information.peer_stock==information.peer_intent=="reference"
    if policy in ("cbaa_adapt","acalm_adapt"):
        return information.peer_intent=="reference"
    raise ValueError(policy)


def make_engine(cfg,profile,policy,planner,human=None):
    if profile not in PROFILES or policy not in POLICIES or planner not in PLANNERS:
        raise ValueError("invalid profile/policy/planner")
    if cfg.profile!=("bl" if profile=="bl" else "b0"):
        raise ValueError("profile and Config.profile disagree")
    if cfg.map_mode!="oracle" or cfg.observation!="global":
        raise ValueError("I1 requires oracle map and global demand observation")
    auction=policy.endswith("_adapt")
    reserved=planner=="upstream_st_astar"
    if profile=="b0_mobile":
        cls=(MobileReservedAuction if auction else MobileReserved) if reserved else (MobileAuction if auction else Mobile)
        return cls(cfg,policy,human=human or HumanConfig(),idle_mode="legacy")
    cls=(ReservedAuction if auction else Reserved) if reserved else (AuctionNormalized if auction else Normalized)
    return cls(cfg,policy)


def run_trial(cfg,profile,policy,planner,case,information,human=None,event_sink=None):
    """Returns result row and actual task-observation samples (operator audit only)."""
    cfg=replace(cfg,information=information)
    e=make_engine(cfg,profile,policy,planner,human)
    try:
        initial_glasses={s.id:s.volume for s in e.sites.values()} if profile!='bl' else {}
        rid=next(iter(e.robots))
        probes=[{"tick":0,"worker":rid,"observation":e.observation(rid).as_dict()}]
        duplicate=0;contended=0;unassigned=0;active=0
        for i in range(cfg.steps):
            e.step()
            assignments=Counter(r.target for r in e.robots.values() if r.target in e.sites)
            duplicate+=sum(max(0,n-1) for n in assignments.values())
            contended+=sum(n>1 for n in assignments.values())
            active+=sum(assignments.values())
            unassigned+=sum(r.target is None for r in e.robots.values())
            if e.tick==max(1,cfg.steps//2):
                probes.append({"tick":e.tick,"worker":rid,"observation":e.observation(rid).as_dict()})
        probes.append({"tick":e.tick,"worker":rid,"observation":e.observation(rid).as_dict()})
        assert e.wait_ticks==e.total_wait_completed+sum(e.tick-t for s in e.sites.values() for _,t in s.queue)
        m=e.metrics()
        requests=[x for x in e.events if x["type"]=="request"]
        state=e.state()
        row={**m,"profile":profile,"policy":policy,"planner":planner,"case":case,"status":"ok",
             "seed":cfg.seed,"robots":cfg.robots,"guests":cfg.guests if profile!="bl" else None,
             "site_count":len(e.sites),"width":cfg.width,"height":cfg.height,
             **information.to_dict(),"information_scope":"task_selection_peer_telemetry",
             "duplicate_target_robot_ticks":duplicate,"contended_site_ticks":contended,
             "active_target_robot_ticks":active,"unassigned_robot_ticks":unassigned,
             "arrival_sha256":digest(requests),"behavior_sha256":digest({"events":e.events,"robots":state["robots"],"sites":state["sites"]}),
             "expected_invariant":unaffected(policy,information),
             "condition_json":_json({"config":{k:v for k,v in cfg.to_dict().items() if k!="seed"},
                                     "profile":profile,"human":vars(human or HumanConfig()) if profile=="b0_mobile" else None,
                                     "idle_mode":"legacy","information_scope":"task_selection_peer_telemetry"})}
        if profile!="bl" or cfg.discovery.enabled:
            import statistics
            first={}
            for ev in requests:first.setdefault(ev["site"],ev["tick"]*cfg.dt)
            times=list(first.values())
            row.update(initial_glass_sha256=digest(initial_glasses),initial_glass_mean=statistics.mean(initial_glasses.values()) if initial_glasses else None,
                       initial_glass_sd=statistics.pstdev(initial_glasses.values()) if initial_glasses else None,
                       first_request_count=len(times),first_request_mean_s=statistics.mean(times) if times else None,
                       first_request_sd_s=statistics.pstdev(times) if times else None,
                       first_request_peak_10s=max(Counter(int(t//10) for t in times).values(),default=0),
                       initial_glass_mode=cfg.initial_glass.mode)
        if event_sink is not None:
            for event in e.events:
                if event["type"].startswith("observe_task_") or event["type"]=="refill_intent":event_sink(event)
        return row,probes
    finally:e.close()


def pair_rows(rows):
    baselines={(r["profile"],r["policy"],r["planner"],r["seed"]):r for r in rows if r["case"]=="I0" and r["status"]=="ok"}
    pairs=[]
    for row in rows:
        if row["case"]=="I0":continue
        key=(row["profile"],row["policy"],row["planner"],row["seed"])
        base=baselines.get(key)
        p={k:row[k] for k in ("profile","policy","planner","seed","case")}
        if row["status"]!="ok" or base is None:
            pairs.append({**p,"status":"trial_failed" if row["status"]!="ok" else "missing_baseline"})
            continue
        # B-L arrivals are exogenous; for B0/mobile divergence can be legitimate.
        match=base["arrival_sha256"]==row["arrival_sha256"]
        same=base["behavior_sha256"]==row["behavior_sha256"]
        p.update(status="ok",baseline_served=base["served"],served=row["served"],
                 delta_served=row["served"]-base["served"],
                 served_retention=row["served"]/base["served"] if base["served"] else None,
                 delta_pending=row["pending"]-base["pending"],
                 delta_backlog_item_seconds=row["backlog_item_seconds"]-base["backlog_item_seconds"],
                 delta_distance_cells=row["distance_cells"]-base["distance_cells"],
                 delta_duplicate_target_robot_ticks=row["duplicate_target_robot_ticks"]-base["duplicate_target_robot_ticks"],
                 arrival_match=match,behavior_match=same,expected_invariant=row["expected_invariant"])
        p["audit_ok"]=(match or row["profile"]!="bl") and (same or not row["expected_invariant"])
        pairs.append(p)
    return pairs


def write_csv(path,rows):
    if not rows:return
    fields=list(dict.fromkeys(k for row in rows for k in row))
    with Path(path).open("w",newline="",encoding="utf8") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)


def run_matrix(cfg,profile,policies,planners,seeds,cases,out_dir,peer_radius=4,human=None):
    """Run one factor at a time; preserve failures and raw per-trial results."""
    policies=list(policies);planners=list(planners);seeds=list(seeds);cases=list(cases)
    for values,allowed,label in ((policies,POLICIES,"policies"),(planners,PLANNERS,"planners"),(cases,I1_PRESETS,"cases")):
        if not values or len(set(values))!=len(values) or any(v not in allowed for v in values):raise ValueError(f"invalid {label}")
    if not seeds or len(set(seeds))!=len(seeds) or any(type(s) is not int or s<0 for s in seeds):raise ValueError("invalid seeds")
    if "I0" not in cases:raise ValueError("I0 is required for paired comparisons")
    if cfg.information.restricted:raise ValueError("base Config must use reference peer information")
    if profile not in PROFILES or cfg.profile!=("bl" if profile=="bl" else "b0") or cfg.map_mode!="oracle" or cfg.observation!="global":
        raise ValueError("I1 requires a matching profile, oracle map and global demand observation")
    conditions={case:replace(I1_PRESETS[case],peer_radius=peer_radius) for case in cases}
    out=Path(out_dir);out.mkdir(parents=True,exist_ok=False)
    manifest=[{"profile":profile,"policy":pol,"planner":pl,"seed":sd,"case":case,**conditions[case].to_dict()}
              for sd in seeds for pl in planners for pol in policies for case in cases]
    (out/"manifest.json").write_text(json.dumps({"base_config":cfg.to_dict(),"human":vars(human or HumanConfig()) if profile=="b0_mobile" else None,
                                                 "trials":manifest},indent=2))
    rows=[]
    with (out/"observation_samples.jsonl").open("w",encoding="utf8") as samples:
        for item in manifest:
            pol=item["policy"];pl=item["planner"];sd=item["seed"];case=item["case"]
            try:
                row,probes=run_trial(replace(cfg,seed=sd),profile,pol,pl,case,conditions[case],human)
                rows.append(row)
                for probe in probes:samples.write(_json({**item,**probe})+"\n")
            except Exception as exc:
                rows.append({**item,"status":"failed","error":repr(exc)})
            samples.flush()
            write_csv(out/"trials.csv",rows)
            print(sd,pl,pol,case,rows[-1]["status"],rows[-1].get("served",""),flush=True)
    pairs=pair_rows(rows)
    write_csv(out/"paired.csv",pairs)
    failures=[r for r in rows if r["status"]!="ok"]
    write_csv(out/"failures.csv",failures)
    # Verify identical exogenous request streams across *all* matched B-L methods.
    arrival_groups={}
    for row in rows:
        if row["status"]=="ok" and profile=="bl":
            arrival_groups.setdefault(row["seed"],set()).add(row["arrival_sha256"])
    audit={"expected":len(manifest),"completed":len(rows)-len(failures),"failed":len(failures),
           "paired":len(pairs),"audit_failures":sum(p.get("audit_ok") is False for p in pairs),
           "bl_arrivals_matched":all(len(h)==1 for h in arrival_groups.values()) if profile=="bl" else None}
    (out/"audit.json").write_text(json.dumps(audit,indent=2))
    return rows,pairs,audit


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--profile",choices=PROFILES,default="bl");p.add_argument("--seconds",type=int,default=120)
    p.add_argument("--robots",type=int,default=3);p.add_argument("--guests",type=int,default=20)
    p.add_argument("--capacity",type=int,default=3);p.add_argument("--seed",type=int,default=0)
    p.add_argument("--seed-count",type=int,default=3);p.add_argument("--peer-radius",type=int,default=4)
    p.add_argument("--lambda-mean",type=float,default=.015)
    p.add_argument("--policies",nargs="+",choices=POLICIES,default=list(POLICIES))
    p.add_argument("--planners",nargs="+",choices=PLANNERS,default=["astar"])
    p.add_argument("--cases",nargs="+",choices=tuple(I1_PRESETS),default=list(I1_PRESETS))
    p.add_argument("--out",required=True)
    a=p.parse_args()
    cfg=Config(profile="bl" if a.profile=="bl" else "b0",robots=a.robots,guests=a.guests,
               capacity=a.capacity,steps=a.seconds*2,dt=.5,observation="global",
               lambda_mean=a.lambda_mean,lambda_est=a.lambda_mean,block_limit=16)
    rows,pairs,audit=run_matrix(cfg,a.profile,a.policies,a.planners,range(a.seed,a.seed+a.seed_count),a.cases,a.out,a.peer_radius)
    print("AUDIT",json.dumps(audit),flush=True)
    for pol in a.policies:
        for case in a.cases:
            good=[r for r in rows if r["status"]=="ok" and r["policy"]==pol and r["case"]==case]
            for pl in a.planners:
                values=[r["served"] for r in good if r["planner"]==pl]
                if values:print("SUMMARY",pl,pol,case,json.dumps(values),flush=True)
    if audit["failed"] or audit["audit_failures"] or audit["bl_arrivals_matched"] is False:raise SystemExit(1)


if __name__=="__main__":main()
