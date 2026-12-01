import unittest,tempfile
from pathlib import Path
from dataclasses import replace
from cocktail.model import Config
from cocktail.discovery import DiscoveryConfig,InitialGlassConfig
from cocktail.circulation import CirculationConfig,BeverageType
from cocktail.session import SimulationSession
from cocktail.mobile import Mobile,HumanConfig
from cocktail.ablation import make_engine
from cocktail.connected import POLICIES

class CirculationTests(unittest.TestCase):
    def cfg(self,**kwargs):
        d=dict(profile="b0",observation="global",robots=3,guests=12,capacity=5,steps=160,dt=.5,
               drink_time=10,refill_threshold=2,block_limit=16,
               initial_glass=InitialGlassConfig("uniform",.05,.9),
               discovery=DiscoveryConfig(scope="local",window=7,active_visits=True,visit_interval_ticks=10),
               circulation=CirculationConfig(enabled=True,beverages=(BeverageType("water","Water"),BeverageType("tea","Tea")),sharing="peer",scout_count=1))
        d.update(kwargs);return Config(**d)

    def test_all_seven_ownership_and_roles(self):
        for pol in POLICIES:
            with self.subTest(policy=pol):
                cfg=self.cfg()
                e=make_engine(cfg,"b0_mobile",pol,"astar",HumanConfig(wait_limit_s=15))
                try:
                    c=e.circulation
                    for _ in range(cfg.steps):e.step()
                    c.check()
                    self.assertEqual(c.roles["R001"],"scout_collector")
                    self.assertEqual(e.robots["R001"].stock,0)
                    self.assertGreater(e.observation_tasks.active_completed,0)
                    self.assertGreater(c.counts["observation_messages"],0)
                    self.assertTrue(all(ev["robot"]=="R001" for ev in e.events if ev["type"]=="observe_task_assign"))
                    self.assertTrue(all(ev["robot"]!="R001" for ev in e.events if ev["type"]=="glass_delivery"))
                    self.assertEqual(e.served,c.counts["direct_exchanges"]+c.counts["handfree_deliveries"])
                    self.assertEqual(c.counts["glass_deposited"],c.counts["table_collected"]+sum(len(t.glasses) for t in c.tables.values()))
                finally:e.close()

    def test_exchange_table_capacity_collection_unload_and_kitchen(self):
        cfg=self.cfg(circulation=CirculationConfig(enabled=True,table_capacity=1,collection_capacity=1,collection_ticks=1,unload_ticks=1,scout_count=0,deposit_seek=False))
        e=Mobile(cfg,"nearest",human=HumanConfig(social_mobility=False))
        try:
            c=e.circulation;t=next(iter(c.tables.values()));r=e.robots["R001"]
            a,b=list(e.sites.values())[:2]
            for s in (a,b):
                s.volume=0.;e._request(s);c.sync_guest(s)
            # Force adjacent contact for an isolated transition test (no step).
            p=next(q for q in e.human_grid.neighbors(t.cells[0]))
            a.pos=p;b.pos=p
            self.assertEqual(c.deposit(a),t.id);self.assertIsNone(c.held[a.id])
            self.assertIsNone(c.deposit(b));self.assertIsNotNone(c.held[b.id])
            self.assertEqual(t.remaining_capacity,0)
            r.pos=p
            self.assertTrue(c.collect_at_visit(r,"OBS:"+t.id))
            self.assertEqual(c.remaining(r.id),0)
            self.assertEqual(t.remaining_capacity,1)
            # A full collection tray prevents direct exchange but not handing
            # a fresh glass to an empty-handed guest.
            gid=c.create("water","worker",r.id,"FILLED");c.full[r.id].append(gid);r.stock=1;r.delivered_trip=4
            self.assertFalse(c.feasible(r,b));self.assertTrue(c.feasible(r,a))
            self.assertTrue(c.exchange(r,a));a.queue.popleft();r.stock-=1;r.delivered_trip+=1
            self.assertEqual(c.glasses[c.held[a.id]].volume_ml,200.)
            r.pos=e.home[0];r.target="HOME"
            while r.target is not None:c.kitchen_step(r)
            self.assertEqual(r.stock,r.capacity);self.assertEqual(c.remaining(r.id),1)
            self.assertTrue(c.exchange(r,b));b.queue.popleft();r.stock-=1;r.delivered_trip+=1
            self.assertEqual(c.counts["direct_exchanges"],1)
            self.assertEqual(c.glasses[c.held[b.id]].volume_ml,200.)
            # Kitchen accepts both an empty-held and an empty-handed guest.
            a.volume=0;c.sync_guest(a);c.self_serve(a,next(iter(e.kitchens)))
            b.volume=0;c.sync_guest(b);self.assertEqual(c.deposit(b),t.id);c.self_serve(b,next(iter(e.kitchens)))
            self.assertEqual(a.volume,1.);self.assertEqual(b.volume,1.)
            c.check()
        finally:e.close()

    def test_sharing_boundary_and_dynamic_status(self):
        for sharing in ("none","peer","central"):
            cfg=self.cfg(circulation=replace(self.cfg().circulation,sharing=sharing))
            with tempfile.TemporaryDirectory() as tmp:
                with SimulationSession(cfg,profile="b0_mobile",planner="astar",policy="nearest",status_dir=tmp) as s:
                    e=s.engine;c=e.circulation;site=next(iter(e.sites.values()))
                    self.assertEqual(len(s.get_status("glass")),cfg.guests)
                    self.assertFalse(s.get_worker_models("R002")["context"]["observation"]["circulation"]["observed_guests"])
                    c.report("R001",[site.id])
                    self.assertEqual(site.id in c.belief["R002"],sharing!="none")
                    self.assertEqual(site.id in c.central_guests,sharing=="central")
                    s.step(20)
                    glasses=s.get_status("glass");self.assertGreater(len(glasses),cfg.guests)
                    self.assertEqual(len(list(Path(tmp).rglob("glass_*.sqlite3"))),len(glasses))
                    self.assertEqual(len(s.get_status("table")),4)
                    self.assertEqual(len(s.get_status("beverage")),2)
                    with self.assertRaises(ValueError):s.set_status("worker","R002",{"stock":0})

    def test_reject_unsupported(self):
        with self.assertRaises(ValueError):make_engine(self.cfg(),"b0","nearest","astar")
        with self.assertRaises(ValueError):make_engine(self.cfg(),"b0_mobile","nearest","upstream_st_astar")
        with self.assertRaises(ValueError):self.cfg(circulation=CirculationConfig(enabled=True,scout_count=3))
