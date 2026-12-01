"""Matched fixed-role / sharing / circulation pilot; preserve all seven policies."""
import argparse,json
from pathlib import Path
from dataclasses import replace
from .model import Config
from .circulation import CirculationConfig,BeverageType
from .discovery import DiscoveryConfig,InitialGlassConfig
from .ablation import make_engine,write_csv,POLICIES,digest
from .mobile import HumanConfig

def run_matrix(cfg,policies,seeds,sharing_modes,scout_counts,out_dir,human=None):
    policies=list(policies);seeds=list(seeds);sharing_modes=list(sharing_modes);scout_counts=list(scout_counts)
    if not cfg.circulation.enabled:raise ValueError("enable circulation")
    for values in (policies,seeds,sharing_modes,scout_counts):
        if not values or len(set(values))!=len(values):raise ValueError("nonempty unique matrix axes required")
    if any(p not in POLICIES for p in policies):raise ValueError("invalid policy")
    out=Path(out_dir);out.mkdir(parents=True,exist_ok=False)
    manifest=[dict(policy=p,seed=s,sharing=m,scouts=n) for s in seeds for p in policies for m in sharing_modes for n in scout_counts]
    (out/"manifest.json").write_text(json.dumps({"config":cfg.to_dict(),"human":vars(human or HumanConfig()),"trials":manifest},indent=2))
    rows=[]
    with (out/"task_events.jsonl").open("w") as events:
        for case in manifest:
            e=None
            try:
                c=replace(cfg,seed=case["seed"],circulation=replace(cfg.circulation,sharing=case["sharing"],scout_count=case["scouts"]))
                e=make_engine(c,"b0_mobile",case["policy"],"astar",human)
                initial=digest({s.id:s.volume for s in e.sites.values()})
                for _ in range(c.steps):e.step()
                e.circulation.check()
                row={**e.metrics(),**case,"status":"ok","initial_glass_sha256":initial}
                for ev in e.events:
                    if ev["type"].startswith(("glass_","observation_report","observe_task_","kitchen_return")):
                        events.write(json.dumps({**case,"event":ev})+"\n")
                rows.append(row)
            except Exception as ex:
                rows.append({**case,"status":"failed","error":repr(ex)})
            finally:
                if e is not None:e.close()
            write_csv(out/"trials.csv",rows);events.flush()
            print("TRIAL",json.dumps(rows[-1],default=str),flush=True)
    good=[r for r in rows if r["status"]=="ok"]
    audit={"expected":len(manifest),"completed":len(good),"failed":len(rows)-len(good),
           "initial_glasses_matched":all(len({r["initial_glass_sha256"] for r in good if r["seed"]==s})==1 for s in seeds)}
    (out/"audit.json").write_text(json.dumps(audit,indent=2))
    return rows,audit

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seconds",type=int,default=120);p.add_argument("--robots",type=int,default=3);p.add_argument("--guests",type=int,default=20)
    p.add_argument("--capacity",type=int,default=5);p.add_argument("--collection-capacity",type=int,default=5);p.add_argument("--table-capacity",type=int,default=8)
    p.add_argument("--refill-threshold",type=int,default=2);p.add_argument("--seed-count",type=int,default=2);p.add_argument("--window",type=int,default=7)
    p.add_argument("--policies",nargs="+",choices=POLICIES,default=list(POLICIES));p.add_argument("--sharing",nargs="+",choices=["none","peer","central"],default=["none","peer"])
    p.add_argument("--scouts",nargs="+",type=int,default=[0,1]);p.add_argument("--beverages",nargs="+",default=["water","tea"]);p.add_argument("--out",required=True)
    a=p.parse_args()
    cfg=Config(profile="b0",observation="global",dt=.5,steps=a.seconds*2,robots=a.robots,guests=a.guests,capacity=a.capacity,drink_time=30,
               refill_threshold=a.refill_threshold,block_limit=16,initial_glass=InitialGlassConfig("uniform"),
               discovery=DiscoveryConfig(scope="local",window=a.window,active_visits=True,visit_interval_ticks=20),
               circulation=CirculationConfig(enabled=True,beverages=tuple(BeverageType(x,x) for x in a.beverages),
                   table_capacity=a.table_capacity,collection_capacity=a.collection_capacity))
    rows,audit=run_matrix(cfg,a.policies,range(a.seed_count),a.sharing,a.scouts,a.out)
    print("AUDIT",json.dumps(audit),flush=True)
    if audit["failed"] or not audit["initial_glasses_matched"]:raise SystemExit(1)
if __name__=="__main__":main()
