import json
import sqlite3
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError

from cocktail.model import Config,KitchenSpec
from cocktail.engine import Engine
from cocktail.mobile import Mobile,HumanConfig
from cocktail.normalized import Normalized
from cocktail.session import SimulationSession
from cocktail.server import make_server

LAYOUT=(KitchenSpec("K001",1,1,2,2),KitchenSpec("K002",17,17,2,2))


class ObjectTests(unittest.TestCase):
    def cfg(self,**kw):
        return replace(Config(profile="b0",guests=8,robots=2,capacity=2,steps=80,dt=.5,
                              drink_time=10,observation="global",kitchen_width=2,kitchen_height=3),**kw)

    def test_layout_validation(self):
        for layout in ([],[dict(id="K001",x=19,y=19,width=2,height=2)],
                       [dict(id="K001",x=1,y=1),dict(id="K001",x=2,y=2)],
                       [dict(id="K001",x=1,y=1,width=2,height=2),dict(id="K002",x=2,y=2)]):
            with self.assertRaises(ValueError):self.cfg(kitchens=layout)
        with self.assertRaises(ValueError):
            Engine(self.cfg(kitchens=[KitchenSpec("K001",5,5,2,2)]))
        c=self.cfg(kitchens=LAYOUT)
        self.assertEqual(c,Config(**json.loads(json.dumps(c.to_dict()))))

    def test_legacy_layout_equivalence(self):
        for profile,cls in (("bl",Engine),("b0",Engine),("b0",Normalized),("b0",Mobile)):
            with self.subTest(profile=profile,cls=cls):
                c=self.cfg(profile=profile)
                d=replace(c,kitchens=c.kitchen_specs)
                a=cls(c) if cls is Engine else cls(c,"gric")
                b=cls(d) if cls is Engine else cls(d,"gric")
                try:
                    for _ in range(c.steps):a.step();b.step()
                    self.assertEqual(a.events,b.events)
                    self.assertEqual(a.metrics(),b.metrics())
                    self.assertEqual(a.state()["robots"],b.state()["robots"])
                    self.assertEqual(a.state()["sites"],b.state()["sites"])
                finally:a.close();b.close()

    def test_three_profiles_multiple_kitchens(self):
        for profile,planner in (("bl","legacy"),("bl","astar"),("b0","legacy"),("b0","upstream_st_astar"),
                                ("b0_mobile","astar"),("b0_mobile","upstream_st_astar")):
            with self.subTest(profile=profile,planner=planner):
                with SimulationSession(self.cfg(kitchens=LAYOUT),profile=profile,planner=planner,
                                       policy="gric",human=HumanConfig(wait_limit_s=2)) as s:
                    e=s.engine
                    self.assertEqual(set(e.kitchens),{"K001","K002"})
                    self.assertEqual(e.kitchen,LAYOUT[0].cells|LAYOUT[1].cells)
                    self.assertTrue(set(e.home).issubset(set(e._all_ports(e.robot_ports))))
                    for rid in e.robots:s.set_status("worker",rid,{"stock":0})
                    s.step(e.cfg.steps)
                    ks=s.get_kitchens()
                    self.assertGreater(sum(k["robot_units"] for k in ks),0)
                    self.assertEqual(sum(k["robot_refill_visits"] for k in ks),sum(r.refills for r in e.robots.values()))
                    self.assertEqual(sum(k["guest_units"] for k in ks),getattr(e,"self_served",0))
                    self.assertTrue(all(k["tick"]==e.tick for k in ks))

    def test_status_files_and_setters(self):
        with tempfile.TemporaryDirectory() as tmp:
            with SimulationSession(self.cfg(kitchens=LAYOUT),profile="b0",status_dir=tmp) as s:
                e=s.engine
                moved=s.set_kitchen("K001",x=2,y=1)
                self.assertEqual(moved["position"],[2,1])
                # Invalid layout does not replace the running session.
                with self.assertRaises(ValueError):s.set_kitchen("K001",x=19)
                self.assertEqual(s.get_status("kitchen","K001")["position"],[2,1])
                s.set_status("kitchen","K001",{"metadata":{"role":"bar"}})
                s.set_status("worker","R001",{"stock":1})
                self.assertEqual(s.engine.robots["R001"].delivered_trip,1)
                s.set_status("guest","G001",{"volume":.3})
                with self.assertRaises(ValueError):s.set_status("worker","R001",{"stock":3})
                s.step(3)
                self.assertEqual(s.get_status("kitchen","K001")["metadata"],{"role":"bar"})
                with self.assertRaises(ValueError):s.set_kitchen("K001",x=1)
                with self.assertRaises(ValueError):s.set_status("guest","G001",{"volume":.5})
                path=s.engine._status_registry.directory
                self.assertEqual(len(list(path.glob("*.sqlite3"))),12)
                with sqlite3.connect(path/"worker_R001.sqlite3") as conn:
                    tick,payload=conn.execute("SELECT tick,payload FROM status").fetchone()
                    self.assertEqual(tick,3);self.assertEqual(json.loads(payload)["id"],"R001")
                    self.assertEqual(conn.execute("SELECT count(*) FROM changes").fetchone()[0],1)
                self.assertNotIn("metadata",s.engine.observation("R001").as_dict())
            self.assertTrue((path/"worker_R001.sqlite3").is_file())

    def test_http(self):
        with SimulationSession(self.cfg(kitchens=LAYOUT)) as s:
            server=make_server(s,0)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            url=f"http://127.0.0.1:{server.server_port}"
            def request(path,method="GET",data=None):
                req=Request(url+path,method=method,data=json.dumps(data).encode() if data is not None else None,
                            headers={"Content-Type":"application/json"})
                with urlopen(req,timeout=10) as f:return json.load(f)
            try:
                self.assertEqual(len(request("/objects/kitchen")),2)
                self.assertEqual(request("/objects/kitchen/K001","PATCH",{"x":2})["x"],2)
                self.assertEqual(request("/objects/worker/R001","PATCH",{"label":"Runner"})["label"],"Runner")
                self.assertEqual(request("/step","POST",{"n":2})["tick"],2)
                self.assertEqual(request("/objects/worker/R001")["tick"],2)
                with self.assertRaises(HTTPError) as caught:request("/objects/kitchen/K001","PATCH",{"x":1})
                self.assertEqual(caught.exception.code,400)
            finally:server.shutdown();server.server_close();thread.join()
