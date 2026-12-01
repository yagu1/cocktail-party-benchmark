import unittest
from dataclasses import replace
from cocktail.model import Config
from cocktail.discovery import DiscoveryConfig,InitialGlassConfig
from cocktail.engine import Engine
from cocktail.mobile import Mobile,MobileReserved,HumanConfig
from cocktail.ablation import make_engine
from cocktail.connected import POLICIES

class DiscoveryTests(unittest.TestCase):
    def cfg(self,**kw):
        opts=dict(profile="bl",robots=2,capacity=2,steps=40,dt=.5,observation="global",lambda_mean=.04,
                  discovery=DiscoveryConfig(scope="local",window=3,period_ticks=3),block_limit=8)
        opts.update(kw);return Config(**opts)

    def test_explicit_scan_no_passive_truth(self):
        e=Engine(self.cfg())
        try:
            r=e.robots["R001"]
            self.assertTrue(all(s.count is None for s in e.observation(r.id).sites))
            e._begin_observation_tasks()
            a=e.observation(r.id)
            for s in a.sites:
                visible=max(abs(s.pos[0]-r.pos[0]),abs(s.pos[1]-r.pos[1]))<=1
                self.assertEqual(s.count is not None,visible)
                if not visible:self.assertIsNone(s.estimate)
            hidden=next(s for s in e.sites.values() if max(abs(s.pos[0]-r.pos[0]),abs(s.pos[1]-r.pos[1]))>1)
            e._request(hidden);e._sense()
            self.assertEqual(a.as_dict(),e.observation(r.id).as_dict())
            self.assertEqual(e.observation_tasks.completed,2)
        finally:e.close()

    def test_global_and_duration(self):
        cfg=self.cfg(discovery=DiscoveryConfig(scope="global",period_ticks=4,duration_ticks=2))
        e=make_engine(cfg,"bl","nearest","astar")
        try:
            initial=[r.pos for r in e.robots.values()]
            e.step()
            self.assertEqual([r.pos for r in e.robots.values()],initial)
            self.assertEqual(e.observation_tasks.completed,0)
            e.step()
            self.assertEqual(e.observation_tasks.scan_robot_ticks,4)
            self.assertEqual(e.observation_tasks.completed,2)
            self.assertTrue(all(s.count is not None for s in e.observation("R001").sites))
            e.step()
            self.assertTrue(any(r.target is not None for r in e.robots.values()))
        finally:e.close()

    def test_memory_and_prediction(self):
        for memory in (True,False):
            e=Engine(self.cfg(robots=1,discovery=DiscoveryConfig(scope="local",window=1,memory=memory,predict=False)))
            try:
                r=e.robots["R001"];sites=list(e.sites.values());r.pos=sites[0].pos;e._begin_observation_tasks()
                e.tick=1;r.pos=sites[-1].pos;e._begin_observation_tasks()
                a=e.observation(r.id)
                self.assertEqual(a.sites[0].count is not None,memory)
                self.assertEqual(a.sites[-1].rate_est,0)
            finally:e.close()

    def test_all_seven(self):
        for pol in POLICIES:
            for planner in ("astar","upstream_st_astar"):
                e=make_engine(self.cfg(),"bl",pol,planner)
                try:
                    for _ in range(e.cfg.steps):e.step()
                    self.assertGreater(e.observation_tasks.completed,0)
                    self.assertEqual(e.generated,e.served+sum(len(s.queue) for s in e.sites.values()))
                finally:e.close()

    def test_initial_glass_reproducible(self):
        c=self.cfg(profile="b0",observation="global",guests=12,discovery=DiscoveryConfig(),initial_glass=InitialGlassConfig("uniform",.1,.9))
        a=Mobile(c,"nearest");b=Mobile(c,"gric");ref=Mobile(replace(c,initial_glass=InitialGlassConfig()),"nearest")
        try:
            av=[s.volume for s in a.sites.values()]
            self.assertEqual(av,[s.volume for s in b.sites.values()])
            self.assertTrue(all(.1<=v<=.9 for v in av))
            self.assertGreater(len(set(av)),1)
            self.assertTrue(all(s.volume==1 for s in ref.sites.values()))
            self.assertEqual([s.pos for s in a.sites.values()],[s.pos for s in ref.sites.values()])
        finally:a.close();b.close();ref.close()

    def test_refills_are_full_not_randomized(self):
        cfg=self.cfg(profile="b0",guests=1,robots=1,capacity=2,drink_time=30,
                     initial_glass=InitialGlassConfig("uniform",.1,.3),discovery=DiscoveryConfig())
        e=Mobile(cfg,"nearest",human=HumanConfig(social_mobility=False,self_seek_enabled=False))
        try:
            s=next(iter(e.sites.values()));r=e.robots["R001"]
            self.assertLessEqual(s.volume,.3)
            s.volume=0.;e._request(s)
            r.pos=e.goals[s.id][0];r.stock=1;r.delivered_trip=1;r.target=s.id
            for _ in range(8):
                e.step()
                if any(ev["type"]=="serve" for ev in e.last_events):break
            self.assertEqual(e.served,1)
            self.assertEqual(s.volume,1.)
        finally:e.close()
        e=Mobile(cfg,"nearest",human=HumanConfig(social_mobility=False,self_service_s=.5,wait_limit_s=0))
        try:
            s=next(iter(e.sites.values()));r=e.robots["R001"]
            s.pos=next(p for p in e.station_access if p!=r.pos)
            e._refresh_geometry()
            s.volume=0.;e._request(s)
            e.people[s.id].drink="self_seek"
            e._human_phase()
            self.assertEqual(e.self_served,1)
            self.assertEqual(s.volume,1.)
        finally:e.close()

    def test_compensation_and_restriction(self):
        c=self.cfg(discovery=DiscoveryConfig(scope="local",window=3,period_ticks=2,explore=True))
        e=make_engine(c,"bl","nearest","astar")
        try:
            for _ in range(c.steps):e.step()
            self.assertGreater(e.observation_tasks.explore_moves,0)
        finally:e.close()
        with self.assertRaises(ValueError):make_engine(c,"bl","nearest","upstream_st_astar")
        with self.assertRaises(ValueError):DiscoveryConfig(scope="local",window=4)
