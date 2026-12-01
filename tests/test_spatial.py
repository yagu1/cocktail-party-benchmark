import json
import unittest
from dataclasses import replace
from cocktail.model import Config, Grid, SiteView
from cocktail.engine import Engine
from cocktail.spatial import WorkerMap, SensorPacket, EnvironmentMap, waypoint
from cocktail.session import SimulationSession
from cocktail.mobile import Mobile, MobileReserved, HumanConfig
from cocktail.workers import WorkerSpec, LLMDecision, CommandDecision, AlgorithmDecision


class SpatialTests(unittest.TestCase):
    def cfg(self,**kwargs):
        opts=dict(profile="b0",robots=2,guests=8,capacity=2,steps=100,dt=.5,
                  drink_time=8,observation="local",map_mode="mapping",map_radius=3,policy="nearest")
        opts.update(kwargs)
        return Config(**opts)

    def test_information_boundary_hidden_changes(self):
        e=Engine(self.cfg(map_radius=2))
        try:
            rid="R001";m=e.worker_maps[rid]
            a=e.observation(rid).as_dict()
            hidden=[s for s in e.sites.values() if s.pos not in m.visible]
            self.assertTrue(hidden)
            s=hidden[0]
            self.assertNotIn(s.id,{x["id"] for x in a["sites"]})
            far=next((x,y) for x in range(e.cfg.width) for y in range(e.cfg.height)
                     if (x,y) not in m.visible and (x,y) not in e.grid.blocked)
            e.environment_map=EnvironmentMap(e.cfg.width,e.cfg.height,e.environment_map.static_blocked|{far})
            e.grid=Grid(e.cfg.width,e.cfg.height,e.grid.blocked|{far})
            # Change an unseen site's demand and location without changing the packet.
            q=next((x,y) for x in range(e.cfg.width) for y in range(e.cfg.height)
                   if (x,y) not in m.visible and (x,y) not in e.grid.blocked and (x,y)!=s.pos)
            s.pos=q;s.queue.append((999,0))
            e._sense()
            self.assertEqual(a,e.observation(rid).as_dict())
            self.assertNotIn(far,e.worker_maps[rid].static)
            self.assertIn(far,e.get_environment_map()["static_blocked"])
        finally:e.close()

    def test_map_modes_and_dynamic_layer(self):
        def packet(tick,pos,cells,dynamic=(),sites=()):
            return SensorPacket(tick,pos,tuple(cells),tuple(dynamic),tuple(sites),(),())
        a=WorkerMap(5,5,"mapping");b=WorkerMap(5,5,"local")
        first=packet(0,(1,1),[((1,1),False),((2,1),False),((1,2),True)],
                     [("G001",(2,1),"guest")],[SiteView("G001",(2,1),1,0,"R001",1.,0.)])
        second=packet(1,(2,1),[((2,1),False),((3,1),False)])
        for m in (a,b):
            m.ingest(first)
            self.assertIn((2,1),m.grid().blocked)
            m.ingest(second)
            self.assertNotIn((2,1),m.grid().blocked)
            self.assertNotIn("G001",m.sites)
            self.assertNotIn((4,4),m.static)
            self.assertIn((4,4),m.grid().blocked)
        self.assertIn((1,2),a.static);self.assertNotIn((1,2),b.static)
        c=WorkerMap(5,5,"known_static",{(4,4)})
        c.ingest(second)
        self.assertEqual(len(c.static),25)
        self.assertIsNone(c.static[(4,4)][1])
        self.assertEqual(len(c.observed),2)

    def test_true_map_rejects_without_replanning(self):
        e=Engine(self.cfg(robots=1,map_radius=2))
        try:
            r=e.robots["R001"];m=e.worker_maps[r.id]
            q=next(p for p in m.grid().neighbors(r.pos))
            r.target=waypoint(q)
            # Simulate an obstacle appearing after sensor sampling.
            e.grid=Grid(e.cfg.width,e.cfg.height,e.grid.blocked|{q})
            e._sense=lambda:None
            calls=[]
            def planner(grid,start,goals,occupied):
                calls.append((grid,start,goals,occupied))
                self.assertNotIn(q,grid.blocked)
                self.assertNotIn(q,occupied)
                return [q]
            before=r.pos;e._local_move([r.id],set(),e._release_local_legacy,planner)
            self.assertEqual(r.pos,before)
            self.assertEqual(len(calls),1)
            self.assertTrue(any(x["type"]=="motion_reject" for x in e.last_events))
        finally:e.close()

    def test_profiles_and_modes(self):
        for profile,planner in (("bl","legacy"),("bl","astar"),("b0","legacy"),("b0","astar"),("b0_mobile","astar")):
            for mode in ("local","mapping","known_static"):
                with self.subTest(profile=profile,planner=planner,mode=mode):
                    cfg=self.cfg(map_mode=mode)
                    with SimulationSession(cfg,profile=profile,planner=planner,policy="nearest",
                                           human=HumanConfig(wait_limit_s=4)) as s:
                        initial=s.get_worker_map("R001")
                        self.assertIs(s.engine.worker_runtime.workers["R001"].spatial,s.engine.worker_maps["R001"])
                        self.assertIsNot(s.engine.worker_maps["R001"],s.engine.worker_maps["R002"])
                        s.step(cfg.steps)
                        final=s.get_worker_map("R001")
                        self.assertGreater(s.metrics()["distance_cells"],0)
                        self.assertEqual(s.metrics()["generated"],s.metrics()["served"]+s.metrics()["pending"]+getattr(s.engine,"self_served",0))
                        if mode=="mapping":self.assertGreaterEqual(final["known_fraction"],initial["known_fraction"])
                        if mode=="known_static":self.assertEqual(final["known_fraction"],1)
                        self.assertTrue(any(x["type"]=="waypoint_reached" for x in s.engine.events) or s.metrics()["served"]>0)
                        self.assertEqual(s.get_worker_models("R001")["context"]["observation"]["spatial"],json.loads(json.dumps(final)))

    def test_llm_and_coordinator_contexts(self):
        seen=[]
        def backend(prompt):
            ctx=json.loads(prompt.split("\n",1)[1]);seen.append(ctx)
            a=ctx["allowed_actions"];stock=ctx["resource"]["own"]["stock"]
            target="HOME" if not stock and "HOME" in a else next((v for v in a if v.startswith("WP:")),"WAIT")
            return json.dumps({"destination":target})
        cfg=self.cfg(steps=30,map_radius=2)
        with SimulationSession(cfg,profile="b0_mobile",planner="astar",worker_decisions={
            rid:LLMDecision(backend,"MOCK") for rid in ("R001","R002")}) as s:
            s.step(cfg.steps)
            self.assertTrue(seen)
            self.assertTrue(any(any(a.startswith("WP:") for a in x["allowed_actions"]) for x in seen))
            self.assertTrue(all(x["observation"]["spatial"]["known_fraction"]<1 for x in seen))
            self.assertTrue(all(len(x["observation"]["sites"])<=len(x["observation"]["spatial"]["sites"]) for x in seen))
        specs=[WorkerSpec.physical(r,report_to=("C001",),command_from=("C001",)) for r in ("R001","R002")]
        specs.append(WorkerSpec("C001",capabilities=("command",),command_to=("R001","R002"),report_from=("R001","R002")))
        with SimulationSession(cfg,profile="b0_mobile",planner="astar",worker_specs=specs,
                worker_decisions={"C001":AlgorithmDecision("greedy_coordinator"),"R001":CommandDecision(),"R002":CommandDecision()}) as s:
            s.step(10)
            c=s.get_worker_models("C001")["context"]
            self.assertEqual(c["observation"],{})
            self.assertIsNone(s.get_worker_map("C001")["map"])
            self.assertEqual(set(c["reports"]),{"R001","R002"})
            self.assertTrue(all("spatial" in r["observation"] for r in c["reports"].values()))

    def test_invalid_combinations(self):
        with self.assertRaises(ValueError):self.cfg(observation="global")
        with self.assertRaises(ValueError):self.cfg(speed=2)
        with self.assertRaises(ValueError):MobileReserved(self.cfg(),"nearest")
        with self.assertRaises(ValueError):Mobile(self.cfg(),"token")
        with self.assertRaises(ValueError):Mobile(self.cfg(),"nearest",idle_mode="patrol")

    def test_mobile_ports_are_final(self):
        e=Mobile(self.cfg(kitchen_width=2,kitchen_height=3,map_radius=6),"nearest")
        try:
            for m in e.worker_maps.values():
                self.assertTrue(all(p in e.robot_ports[k] for k,ps in m.ports.items() for p in ps))
        finally:e.close()
