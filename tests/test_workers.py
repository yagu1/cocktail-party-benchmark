import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from cocktail.model import Config
from cocktail.session import SimulationSession
from cocktail.mobile import HumanConfig
from cocktail.workers import (WorkerSpec, AlgorithmDecision, CommandDecision, LLMDecision,
                              CompositeDecision, NativeAlgorithmDecision, DecisionProposal, Command)


class WorkerTests(unittest.TestCase):
    def cfg(self, **kw):
        defaults=dict(profile="b0",robots=2,guests=8,capacity=2,steps=80,dt=.5,
                      drink_time=10,observation="global")
        defaults.update(kw)
        return Config(**defaults)

    def test_native_compatibility_all_seven(self):
        from cocktail.connected import POLICIES
        from cocktail.mobile import Mobile,MobileAuction,MobileReserved,MobileReservedAuction
        for policy in POLICIES:
            for planner in ("astar","upstream_st_astar"):
                with self.subTest(policy=policy,planner=planner):
                    cfg=self.cfg(steps=30)
                    cls=(MobileReservedAuction if policy.endswith("_adapt") else MobileReserved) if planner=="upstream_st_astar" else (MobileAuction if policy.endswith("_adapt") else Mobile)
                    e=cls(cfg,policy)
                    try:
                        with SimulationSession(cfg,profile="b0_mobile",planner=planner,policy=policy) as s:
                            for _ in range(cfg.steps):e.step();s.step()
                            self.assertEqual(e.events,s.engine.events)
                            self.assertEqual(e.metrics(),s.engine.metrics())
                            self.assertEqual(len(s.get_worker_models()),2)
                    finally:e.close()

    def test_central_command_all_profiles(self):
        specs=[WorkerSpec.physical(rid,command_from=("W001",),report_to=("W001",)) for rid in ("R001","R002")]
        specs.append(WorkerSpec("W001",roles=("coordinator",),capabilities=("command",),
                                command_to=("R001","R002"),report_from=("R001","R002")))
        decisions={"R001":CommandDecision(),"R002":CommandDecision(),"W001":AlgorithmDecision("greedy_coordinator")}
        for profile,planner in (("bl","legacy"),("b0","astar"),("b0_mobile","upstream_st_astar")):
            with self.subTest(profile=profile):
                with SimulationSession(self.cfg(),profile=profile,planner=planner,policy="gric",
                                       worker_specs=specs,worker_decisions=decisions) as s:
                    s.set_status("worker","R001",{"stock":0})
                    s.step(30)
                    c=s.get_worker_models("W001")["context"]
                    self.assertIsNone(c["self_state"]["position"])
                    self.assertEqual(c["observation"],{})
                    self.assertEqual(set(c["reports"]),{"R001","R002"})
                    self.assertGreater(sum(k["robot_units"] for k in s.get_kitchens()),0)
                    self.assertTrue(any(row.get("commands") for row in s.get_worker_decisions("W001")))
                    self.assertEqual(s.metrics()["decision_control"],"worker_models")

    def test_command_wait_and_operator(self):
        specs=[WorkerSpec.physical(rid,command_from=("operator",)) for rid in ("R001","R002")]
        with SimulationSession(self.cfg(),profile="b0_mobile",planner="astar",idle_mode="perimeter",
                               worker_specs=specs,worker_decisions={rid:CommandDecision() for rid in ("R001","R002")}) as s:
            initial=[r.pos for r in s.engine.robots.values()]
            s.step(3)
            self.assertEqual(initial,[r.pos for r in s.engine.robots.values()])
            s.submit_command("R001","HOME");s.step()
            self.assertTrue(any(d["destination"]=="HOME" for d in s.get_worker_decisions("R001")))
            with self.assertRaises(ValueError):s.configure_workers()

    def test_llm_context_and_invalid_output(self):
        seen=[]
        def backend(prompt):
            context=json.loads(prompt.split("\n",1)[1]);seen.append(context)
            return '{"destination":"NOT_A_SITE"}' if context["worker_id"]=="R001" else "not JSON"
        with SimulationSession(self.cfg(observation="local",radius=0),profile="b0",planner="legacy",
                               worker_decisions={rid:LLMDecision(backend,"mock") for rid in ("R001","R002")}) as s:
            s.step(2)
            self.assertEqual({x["worker_id"] for x in seen},{"R001","R002"})
            self.assertTrue(all(x["reports"]=={} and len(x["observation"]["peers"])==1 for x in seen))
            self.assertTrue(any(z["count"] is None for x in seen for z in x["demand"] if z["source"]=="prior"))
            self.assertTrue(all(not d["accepted"] and d["destination"]=="WAIT" for rid in ("R001","R002") for d in s.get_worker_decisions(rid)))
            self.assertEqual(s.engine.tick,2)

    def test_sqlite_and_authority(self):
        specs=[WorkerSpec.physical("R001",command_from=("operator",)),WorkerSpec.physical("R002"),
               WorkerSpec("C001",roles=("coordinator",),capabilities=("command",),command_to=("R002",))]
        with tempfile.TemporaryDirectory() as td:
            with SimulationSession(self.cfg(),status_dir=td,worker_specs=specs,
                  worker_decisions={"R001":CommandDecision(),"R002":CommandDecision(),
                      "C001":AlgorithmDecision("test",lambda ctx:DecisionProposal(commands=(Command("R002","HOME"),)))}) as s:
                s.submit_command("R001","HOME")
                with self.assertRaises(ValueError):s.submit_command("R002","HOME")
                s.step()
                audit=s.get_worker_decisions("C001")[-1]
                self.assertFalse(audit["accepted"])
                self.assertFalse(audit["commands"][0]["accepted"])
                path=s.engine.worker_runtime.directory/"C001.sqlite3"
                with sqlite3.connect(path) as con:
                    self.assertEqual(con.execute("SELECT count(*) FROM decisions").fetchone()[0],1)
                self.assertTrue(path.is_file())
                self.assertEqual(len(s.get_worker_models()),3)
                self.assertEqual(len(s.get_status("worker")),2)

    def test_composite_and_native_validation(self):
        calls=[]
        def coordinate(ctx):
            calls.append(ctx["phase"] if isinstance(ctx,dict) else ctx.phase)
            return DecisionProposal()
        with SimulationSession(self.cfg(),planner="astar",worker_decisions={
             "R001":CompositeDecision({"task_selection":NativeAlgorithmDecision("gric"),
                                        "coordination":AlgorithmDecision("coord",coordinate)})}) as s:
            s.step(3)
            self.assertEqual(calls,["coordination"]*3)
        with self.assertRaises(ValueError):
            SimulationSession(self.cfg(),planner="astar",policy="token",worker_decisions={"R001":CommandDecision()})
