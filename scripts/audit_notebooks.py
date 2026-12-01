"""Execute real notebook Python cells with parameter overrides in fresh CPU processes.

This is a headless Jupyter-compatible audit, not a Colab browser or GPU test.
No fake simulator. Only Notebook 06 substitutes a deterministic inference backend
for model installation/loading/generation. Drive mounting is deliberately off.
"""
import argparse
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
LAYOUT=json.dumps([dict(id="BarA",x=1,y=1,width=2,height=2),dict(id="BarB",x=17,y=1,width=2,height=2)])
# Kitchen IDs must begin with K.
LAYOUT=LAYOUT.replace("BarA","KA").replace("BarB","KB")
CASES={
 "circulation":("14",dict(seconds=20,robots=3,guests=8,drink_time=8,collection_capacity=2,table_capacity=2,RUN_MATRIX=True,seed_count=1),None),
 "active_observation":("13",dict(seconds=20,robots=2,guests=8,capacity=3,refill_threshold=0,window=5,visit_interval_s=5),None),
 "active_reserved":("13",dict(profile="bl",policy="token_swap",planner="upstream_st_astar",seconds=20,robots=2,capacity=5,refill_threshold=2,window=3,visit_interval_s=5),None),
 "discovery_local":("12",dict(profile="bl",seconds=15,seed_count=1,windows_json="[3,9]",include_visits=True,policies_json='["nearest","gric","token_swap","cbaa_adapt"]'),None),
 "discovery_duration":("12",dict(profile="b0_mobile",seconds=12,seed_count=1,windows_json="[5]",period_ticks=4,duration_ticks=2,memory=False,include_visits=True,policies_json='["nearest","gric"]'),None),
 "ablation_all":("11",dict(seconds=20,seed_count=1,robots=3),None),
 "ablation_changed":("11",dict(seconds=10,seed_count=2,robots=2,peer_radius=0,policies_json='["nearest","gric"]',cases_json='["I0","I1-stock","I1-local"]',planners_json='["astar","upstream_st_astar"]'),None),
 "spatial_mapping":("10",dict(seconds=12,map_mode="mapping",robots=2,map_radius=2),None),
 "spatial_local":("10",dict(seconds=10,map_mode="local",profile="bl",robots=1,map_radius=2),None),
 "spatial_known":("10",dict(seconds=10,map_mode="known_static",profile="b0",robots=2),None),
 "spatial_oracle":("10",dict(seconds=5,map_mode="oracle",robots=1),None),
 "setup":("00",{},None),
 "interactive_default":("01",{},None),
 "interactive_changed":("01",dict(seconds=25,width=24,height=24,guests=12,robots=4,capacity=2,seed=3,policy="token_swap",planner="upstream_st_astar",table_count=6,kitchen_layout_json=LAYOUT,social_mobility=False,self_seek=False,persist_object_status=True),None),
 "interactive_stationary":("01",dict(seconds=15,guests=8,robots=1,capacity=1,seed=4,policy="nearest",idle_mode="stationary",kitchen_width=1,kitchen_height=1,drink_time=5),None),
 "interactive_bad_layout":("01",dict(seconds=5,kitchen_layout_json='[{"id":"K001","x":19,"y":19,"width":2,"height":2}]'),"kitchen outside field"),
 "baseline_default":("02",{},None),
 "baseline_both":("02",dict(seconds=15,guests=8,robots=2,capacity=2,drink_time=5,seed=2,seed_count=2,compare_both_planners=True,kitchen_layout_json=LAYOUT),None),
 "baseline_subset":("02",dict(seconds=10,guests=8,robots=2,policies_json='["nearest","acalm_adapt"]',seed_count=1),None),
 "scale_default":("03",{},None),
 "scale_changed":("03",dict(sizes_json="[16,24]",densities_json="[0.04,0.08]",seeds_json="[1,2]",policies_json='["nearest"]',seconds=10,robots=2,capacity=2,drink_time=5,table_count=4),None),
 "drinks_empty":("04",{},None),
 "drinks_csv":("04",dict(CSV_PATH="@fixture"),None),
 "observations_default":("05",{},None),
 "observations_local":("05",dict(profile="bl",steps=20,radius=0,seed=2,robots=3,capacity=2,policy="gric"),None),
 "llm_mock":("06",dict(RUN_LEGACY_DEMO=True,RUN_MOBILE_WORKER_DEMO=True,mobile_robots=3,mobile_guests=8,mobile_seconds=10),None),
 "analysis_default":("07",{},None),
 "analysis_csv":("07",dict(CSV_PATH="@fixture",metric="served"),None),
 "objects_default":("08",{},None),
 "objects_bl":("08",dict(profile="bl",planner="legacy",seconds=10,robots=3,capacity=2,persist_sqlite=False,kitchen_layout_json=LAYOUT,move_kitchen=True,new_x=2,new_y=1),None),
 "objects_b0":("08",dict(profile="b0",planner="upstream_st_astar",seconds=10,step_count=20,robots=3,kitchen_layout_json=LAYOUT,move_kitchen=True,new_x=2),None),
 "objects_invalid":("08",dict(profile="b0_mobile",planner="legacy"),"B0-mobile requires"),
 "workers_default":("09",{},None),
 "workers_native":("09",dict(mode="native",profile="b0_mobile",planner="upstream_st_astar",policy="token_swap",seconds=10,robots=3),None),
 "workers_central_llm":("09",dict(mode="central_mock_llm",profile="b0_mobile",planner="upstream_st_astar",seconds=10,robots=3,kitchen_layout_json=LAYOUT),None),
 "workers_distributed_llm":("09",dict(mode="distributed_mock_llm",profile="b0",planner="legacy",seconds=10,robots=1),None),
 "workers_distributed_algorithm":("09",dict(mode="distributed_algorithm",profile="bl",planner="astar",seconds=10,robots=3),None),
 "workers_invalid":("09",dict(mode="central_algorithm",policy="token"),"custom decisions/legacy"),
}
GROUPS={
 "setup-interactive":["spatial_mapping","spatial_local","spatial_known","spatial_oracle","setup","interactive_default","interactive_changed","interactive_stationary","interactive_bad_layout"],
 "baseline":["circulation","active_observation","active_reserved","discovery_local","discovery_duration","baseline_default","baseline_both","baseline_subset","ablation_all","ablation_changed"],
 "scale":["scale_default","scale_changed"],
 "data":["drinks_empty","drinks_csv","observations_default","observations_local","analysis_default","analysis_csv"],
 "objects":["objects_default","objects_bl","objects_b0","objects_invalid"],
 "workers":["workers_default","workers_native","workers_central_llm","workers_distributed_llm","workers_distributed_algorithm","workers_invalid","llm_mock"],
}

def replace_params(source,overrides,seen):
    # Only replace simple top-level assignments marked as form parameters.
    lines=source.splitlines(keepends=True)
    for node in ast.parse(source).body:
        if not isinstance(node,ast.Assign) or len(node.targets)!=1 or not isinstance(node.targets[0],ast.Name):continue
        name=node.targets[0].id
        if name in overrides and "@param" in lines[node.lineno-1]:
            assert node.lineno==node.end_lineno
            lines[node.lineno-1]=f"{name} = {overrides[name]!r} # @param audit override\n"
            seen.add(name)
    return "".join(lines)

def execute(name):
    os.environ["MPLBACKEND"]="Agg"
    from IPython.display import display
    import pandas as pd
    import matplotlib.pyplot as plt
    prefix,overrides,expected=CASES[name]
    overrides=dict(overrides)
    path=next((ROOT/"Notebooks").glob(prefix+"_*.ipynb"))
    data=json.loads(path.read_text(encoding="utf-8"))
    ns={"display":display,"__name__":"__main__"}
    seen=set()
    with tempfile.TemporaryDirectory(prefix="notebook-audit-") as tmp:
        os.environ["HOME"]=tmp
        fixture=Path(tmp)/"input.csv"
        # Synthetic import fixture only, never treated as simulation output.
        pd.DataFrame([dict(profile="b0",policy="nearest",seed=0,served=1),dict(profile="b0",policy="nearest",seed=1,served=2)]).to_csv(fixture,index=False)
        overrides={k:str(fixture) if v=="@fixture" else v for k,v in overrides.items()}
        try:
            for i,cell in enumerate(data["cells"]):
                if cell["cell_type"]!="code":continue
                s=cell["source"];s="".join(s) if isinstance(s,list) else s
                # Notebook 06 only: do not install packages or access gated/GPU models.
                if prefix=="06" and ("Install inference libraries" in s or "Select model and load once" in s or "def infer(prompt)" in s):
                    if "Install inference libraries" in s:
                        exec('run_dir=new_run("llm_mock")\nmodel_run_dir=run_dir\nmodel_id="AUDIT_MOCK"\n'
                             'def infer(prompt):\n'
                             '    if "Select exactly one allowed destination" in prompt:\n'
                             '        return json.loads(prompt.split("\\n",1)[1])["allowed"][-1]\n'
                             '    ctx=json.loads(prompt.split("\\n",1)[1])\n'
                             '    return json.dumps({"destination":ctx["allowed_actions"][-1],"commands":[]})\n',ns)
                    continue
                s=replace_params(s,overrides,seen)
                print(f"RUN {name} cell {i}",flush=True)
                exec(compile(s,str(path)+f":cell{i}","exec"),ns)
                plt.close("all")
        except Exception as exc:
            if expected and expected in str(exc):
                print(f"PASS {name}: expected rejection: {exc}",flush=True);return
            raise
        if expected:raise AssertionError("expected rejection did not occur")
        assert set(overrides)==seen, f"unapplied parameters {set(overrides)-seen}"
        run=ns["run_dir"]
        assert (run/"provenance.json").is_file()
        if prefix=="00":assert len(pd.read_csv(run/"smoke.csv"))==1
        if prefix=="01":
            df=pd.read_csv(run/"result.csv");assert len(df)==1
            assert len(ns["frames"])>=2 and ns["frames"][-1]["state"]["tick"]==ns["cfg"].steps
            assert df.iloc[0].sim_seconds==ns["seconds"]
            assert df.iloc[0].robots==ns["robots"]
            assert df.iloc[0].generated==df.iloc[0].robot_served+df.iloc[0].self_served+df.iloc[0].pending
            if not ns["social_mobility"] and not ns["self_seek"]:assert df.iloc[0].human_moves==0
            if ns["persist_object_status"]:assert list((run/"object_status").glob("*.sqlite3"))
            # Exercise plot with a different frame and worker, not just initial rendering.
            ns["show_frame"](len(ns["frames"])-1,list(ns["frames"][-1]["observations"])[-1])
            # Repeat the same experiment cell to ensure outputs are not overwritten.
            old=run
            src=next(c["source"] for c in data["cells"] if c["cell_type"]=="code" and "frame_stride =" in c["source"])
            if name=="interactive_stationary":
                exec(compile(replace_params(src,overrides,seen),str(path)+":rerun","exec"),ns)
                assert ns["run_dir"]!=old and (old/"result.csv").is_file()
        if prefix=="02":
            batch=json.loads((run/"batch.json").read_text());assert batch["failed"]==0,batch
            assert batch["completed"]==len(batch["policies"])*len(batch["seeds"])*len(batch["planners"])
            assert len(pd.read_csv(run/"comparison.csv"))==batch["completed"]
            assert (run/"summary.csv").is_file()
        if prefix=="03":
            expected_rows=len(pd.read_csv(run/"manifest.csv"));df=pd.read_csv(run/"scale_pilot.csv")
            assert len(df)==expected_rows,(len(df),expected_rows)
            assert not (run/"failures.csv").exists()
        if prefix=="04" and overrides.get("CSV_PATH"):assert (run/"source_sha256.txt").is_file()
        if prefix=="05":
            df=pd.read_csv(run/"legacy_observations.csv");assert set(df["mode"])=={"global","local","local_sync"}
            if ns["radius"]==0:assert df.loc[df["mode"]=="local","observed_count"].isna().any()
        if prefix=="06":
            assert (run/"mobile_worker_metrics.json").is_file()
            assert len(list(run.glob("*_mobile_decisions.json")))==ns["mobile_robots"]
            assert list(run.parent.glob("legacy_llm_*/legacy_llm.csv"))
        if prefix=="07":assert (run/"summary.csv").is_file() and (run/"comparison.png").is_file()
        if prefix=="08":
            kitchens=json.loads((run/"kitchen_status.json").read_text()); workers=json.loads((run/"worker_status.json").read_text())
            assert len(workers)==ns["robots"]
            assert len(kitchens)==len(ns["cfg"].kitchen_specs)
            if ns["move_kitchen"]:assert next(k for k in kitchens if k["id"]==ns["kitchen_id"])["x"]==ns["new_x"]
            if ns["persist_sqlite"]:assert list((run/"status").rglob("*.sqlite3"))
        if prefix=="14":
            assert ns["metrics"]["glass_created"]>=ns["cfg"].guests
            assert ns["metrics"]["active_observation_completed"]>0
            ns["show_frame"](len(ns["frames"])-1,ns["ids"][-1])
            assert (run/"events.jsonl").is_file()
        if prefix=="13":
            assert ns["metrics"]["active_observation_completed"]>0
            assert ns["metrics"]["active_observation_moves"]>0
            assert all(ev["stock"]<=ns["refill_threshold"] for ev in ns["events"] if ev["type"]=="refill_intent")
            ns["show_frame"](len(ns["frames"])-1,ns["ids"][-1])
        if prefix=="12":
            assert ns["audit"]["expected"]==ns["audit"]["completed"] and ns["audit"]["failed"]==0
            assert ns["audit"]["bl_arrivals_matched"] is not False
            assert (run/"discovery"/"paired.csv").is_file()
        if prefix=="11":
            assert ns["audit"]["expected"]==ns["audit"]["completed"] and ns["audit"]["failed"]==0
            assert ns["audit"]["audit_failures"]==0 and ns["audit"]["bl_arrivals_matched"] is True
            assert (run/"ablation"/"paired.csv").is_file()
        if prefix=="10":
            assert len(ns["frames"])>=2 and ns["frames"][-1]["tick"]==ns["cfg"].steps
            first=ns["frames"][0]["workers"][ns["ids"][0]]
            last=ns["frames"][-1]["workers"][ns["ids"][0]]
            if ns["map_mode"] in ("mapping","local"):assert first["known_fraction"]<1
            if ns["map_mode"]=="mapping":assert last["known_fraction"]>=first["known_fraction"]
            ns["show_frame"](len(ns["frames"])-1,ns["ids"][-1])
            assert (run/"frames.jsonl").is_file()
        if prefix=="09":
            metrics=json.loads((run/"metrics.json").read_text())
            assert metrics["tick"]==ns["cfg"].steps
            assert len(list(run.glob("*_decisions.json")))==ns["robots"]+int(ns["mode"].startswith("central"))
            if ns["mode"]!="native":assert metrics["decision_control"]=="worker_models"
            if ns["mode"].startswith("central"):
                context=json.loads((run/"C001_decisions.json").read_text())[-1]["context"]
                assert context["self_state"]["position"] is None and len(context["reports"])==ns["robots"]
        print(f"PASS {name}",flush=True)

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--group",choices=list(GROUPS));parser.add_argument("--case",choices=list(CASES));args=parser.parse_args()
    if args.case:execute(args.case);return
    cases=GROUPS[args.group] if args.group else list(CASES)
    failed=[]
    for name in cases:
        result=subprocess.run([sys.executable,str(Path(__file__).resolve()),"--case",name],cwd=ROOT)
        if result.returncode:failed.append(name)
    print(json.dumps({"passed":len(cases)-len(failed),"total":len(cases),"failed":failed}),flush=True)
    if failed:raise SystemExit(1)

if __name__=="__main__":main()
