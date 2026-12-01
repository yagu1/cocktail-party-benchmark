"""I2: explicit global/local demand observation, with matched discovery conditions."""
from dataclasses import replace
import argparse,json
from pathlib import Path
from .ablation import POLICIES,PLANNERS,PROFILES,run_trial,write_csv
from .discovery import DiscoveryConfig,InitialGlassConfig
from .model import Config
from .mobile import HumanConfig

def run_matrix(cfg,profile,policies,planners,seeds,windows,out_dir,period_ticks=1,
               duration_ticks=0,memory=True,predict=True,include_visits=False,human=None,include_active=False,
               visit_interval_ticks=30,visit_dwell_ticks=1):
    policies=list(policies);planners=list(planners);seeds=list(seeds);windows=list(windows)
    for seq,allowed,name in ((policies,POLICIES,"policies"),(planners,PLANNERS,"planners"),(seeds,None,"seeds"),(windows,None,"windows")):
        if not seq or len(set(seq))!=len(seq) or (allowed is not None and any(x not in allowed for x in seq)):
            raise ValueError("invalid "+name)
    if any(type(x) is not int or x<0 for x in seeds):raise ValueError("invalid seed")
    if cfg.discovery.enabled:raise ValueError("base configuration must use reference discovery")
    if cfg.map_mode!="oracle" or cfg.observation!="global":raise ValueError("I2 requires oracle geometry and global peer reference")
    if (duration_ticks or include_visits) and "upstream_st_astar" in planners:raise ValueError("nonzero duration/observation visits require astar")
    common=dict(period_ticks=period_ticks,duration_ticks=duration_ticks,memory=memory,predict=predict)
    cases={"I0":DiscoveryConfig(),"I2-global":DiscoveryConfig(scope="global",**common)}
    for w in windows:
        cases[f"I2-local-{w}"]=DiscoveryConfig(scope="local",window=w,**common)
        if include_visits:cases[f"C1-local-{w}-visit"]=DiscoveryConfig(scope="local",window=w,explore=True,**common)
        if include_active:cases[f"C2-local-{w}-active"]=DiscoveryConfig(scope="local",window=w,memory=memory,predict=predict,active_visits=True,visit_interval_ticks=visit_interval_ticks,visit_dwell_ticks=visit_dwell_ticks)
    out=Path(out_dir);out.mkdir(parents=True,exist_ok=False)
    manifest=[dict(profile=profile,policy=p,planner=pl,seed=s,case=c,discovery=d.to_dict())
              for s in seeds for pl in planners for p in policies for c,d in cases.items()]
    (out/"manifest.json").write_text(json.dumps({"base_config":cfg.to_dict(),"human":vars(human or HumanConfig()) if profile=="b0_mobile" else None,"trials":manifest},indent=2))
    rows=[]
    with (out/"observation_samples.jsonl").open("w",encoding="utf8") as stream, (out/"task_events.jsonl").open("w",encoding="utf8") as events:
        for m in manifest:
            case=m["case"];discovery=cases[case]
            try:
                c=replace(cfg,seed=m["seed"],discovery=discovery)
                row,probes=run_trial(c,profile,m["policy"],m["planner"],case,c.information,human,
                    event_sink=lambda ev:events.write(json.dumps({**m,"event":ev})+"\n"))
                row.update(discovery_scope=discovery.scope,discovery_window=discovery.window,
                           scan_period_ticks=discovery.period_ticks,scan_duration_ticks=discovery.duration_ticks,
                           demand_memory=discovery.memory,demand_prediction=discovery.predict,observation_explore=discovery.explore,
                           active_observation_tasks=discovery.active_visits,refill_threshold=c.refill_threshold,
                           information_scope="demand_discovery",expected_invariant=False)
                row["condition_json"]=json.dumps({"config":{k:v for k,v in c.to_dict().items() if k!="seed"},"profile":profile,
                    "human":vars(human or HumanConfig()) if profile=="b0_mobile" else None,"idle_mode":"legacy","information_scope":"demand_discovery"},sort_keys=True)
                rows.append(row)
                for probe in probes:stream.write(json.dumps({**m,**probe})+"\n")
            except Exception as exc:rows.append({**m,"status":"failed","error":repr(exc)})
            stream.flush();events.flush();write_csv(out/"trials.csv",rows)
            print(m["seed"],m["planner"],m["policy"],case,rows[-1]["status"],rows[-1].get("served",""),flush=True)
    index={(r["policy"],r["planner"],r["seed"],r["case"]):r for r in rows}
    pairs=[]
    for row in rows:
        case=row["case"]
        if case=="I0":continue
        base_case="I0" if case=="I2-global" else (case.replace("C1-","I2-").replace("-visit","") if case.startswith("C1-") else "I2-global")
        if case.startswith("C2-"):base_case=case.replace("C2-","I2-").replace("-active","")
        base=index[(row["policy"],row["planner"],row["seed"],base_case)]
        p={k:row[k] for k in ("profile","policy","planner","seed","case")}
        p["baseline_case"]=base_case
        if row["status"]!="ok" or base["status"]!="ok":pairs.append({**p,"status":"failed"});continue
        p.update(status="ok",baseline_served=base["served"],served=row["served"],
                 delta_served=row["served"]-base["served"],served_retention=row["served"]/base["served"] if base["served"] else None,
                 delta_pending=row["pending"]-base["pending"],delta_backlog_item_seconds=row["backlog_item_seconds"]-base["backlog_item_seconds"],
                 delta_distance_cells=row["distance_cells"]-base["distance_cells"],
                 arrival_match=row["arrival_sha256"]==base["arrival_sha256"])
        pairs.append(p)
    write_csv(out/"paired.csv",pairs)
    good=[r for r in rows if r["status"]=="ok"]
    groups={s:{r["arrival_sha256"] for r in good if r["seed"]==s} for s in seeds}
    audit={"expected":len(manifest),"completed":len(good),"failed":len(rows)-len(good),
           "bl_arrivals_matched":all(len(v)==1 for v in groups.values()) if profile=="bl" else None}
    audit["initial_glasses_matched"]=(all(len({r["initial_glass_sha256"] for r in good if r["seed"]==s})==1 for s in seeds) if profile!="bl" else None)
    (out/"audit.json").write_text(json.dumps(audit,indent=2))
    return rows,pairs,audit

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--profile",choices=PROFILES,default="bl");p.add_argument("--seconds",type=int,default=120)
    p.add_argument("--robots",type=int,default=3);p.add_argument("--guests",type=int,default=20)
    p.add_argument("--capacity",type=int,default=3);p.add_argument("--seed-count",type=int,default=2)
    p.add_argument("--windows",nargs="+",type=int,default=[3,5,9,15]);p.add_argument("--period",type=int,default=1);p.add_argument("--duration",type=int,default=0)
    p.add_argument("--memoryless",action="store_true");p.add_argument("--no-predict",action="store_true");p.add_argument("--visits",action="store_true")
    p.add_argument("--active-visits",action="store_true");p.add_argument("--visit-interval",type=int,default=30);p.add_argument("--visit-dwell",type=int,default=1)
    p.add_argument("--refill-threshold",type=int,default=None,help="refill at or below remaining units; default original policy")
    p.add_argument("--glass",choices=["reference","full","uniform"],default="reference")
    p.add_argument("--glass-min",type=float,default=.05);p.add_argument("--glass-max",type=float,default=1.)
    p.add_argument("--drink-time",type=float,default=60);p.add_argument("--policies",nargs="+",choices=POLICIES,default=list(POLICIES))
    p.add_argument("--planners",nargs="+",choices=PLANNERS,default=["astar"]);p.add_argument("--out",required=True)
    a=p.parse_args()
    cfg=Config(profile="bl" if a.profile=="bl" else "b0",robots=a.robots,guests=a.guests,capacity=a.capacity,steps=a.seconds*2,
               dt=.5,observation="global",drink_time=a.drink_time,initial_glass=InitialGlassConfig(a.glass,a.glass_min,a.glass_max),refill_threshold=a.refill_threshold,block_limit=16)
    rows,pairs,audit=run_matrix(cfg,a.profile,a.policies,a.planners,range(a.seed_count),a.windows,a.out,a.period,a.duration,not a.memoryless,not a.no_predict,a.visits,include_active=a.active_visits,visit_interval_ticks=a.visit_interval,visit_dwell_ticks=a.visit_dwell)
    print("AUDIT",json.dumps(audit),flush=True)
    for p in a.policies:
        for case in dict.fromkeys(r["case"] for r in rows):
            selected=[r for r in rows if r["status"]=="ok" and r["policy"]==p and r["case"]==case]
            print("SUMMARY",p,case,json.dumps([{"seed":r["seed"],"planner":r["planner"],"served":r["served"],"known":r.get("demand_ever_observed_fraction"),
                  "first_sd":r.get("first_request_sd_s"),"first_peak":r.get("first_request_peak_10s"),"visits":r.get("active_observation_completed"),"moves":r.get("active_observation_moves"),"refills":r.get("refills"),"targets_visited":r.get("active_observation_targets_visited")} for r in selected]),flush=True)
    if audit["failed"] or audit["bl_arrivals_matched"] is False or audit["initial_glasses_matched"] is False:raise SystemExit(1)

if __name__=="__main__":main()
