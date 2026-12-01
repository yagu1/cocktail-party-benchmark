import unittest
from dataclasses import replace
from cocktail.model import Config
from cocktail.discovery import DiscoveryConfig,InitialGlassConfig
from cocktail.ablation import make_engine
from cocktail.connected import POLICIES

class ActiveObservationTests(unittest.TestCase):
    def test_all_seven_and_refill_threshold(self):
        for profile,planner in (("bl","astar"),("b0_mobile","astar"),("bl","upstream_st_astar")):
            for policy in POLICIES:
                with self.subTest(profile=profile,planner=planner,policy=policy):
                    cfg=Config(profile="bl" if profile=="bl" else "b0",robots=2,guests=8,capacity=5,steps=100,dt=.5,
                               observation="global",drink_time=10,refill_threshold=2,block_limit=16,
                               discovery=DiscoveryConfig(scope="local",window=5,active_visits=True,visit_interval_ticks=10))
                    e=make_engine(cfg,profile,policy,planner)
                    try:
                        self.assertTrue(all(s.count is None for s in e.observation("R001").sites))
                        for _ in range(cfg.steps):e.step()
                        m=e.metrics()
                        self.assertGreater(m["active_observation_completed"],0)
                        self.assertGreater(m["active_observation_moves"],0)
                        self.assertEqual(m["active_observation_completed"],sum(m["active_observation_per_worker"].values()))
                        events=[ev for ev in e.events if ev["type"]=="refill_intent"]
                        self.assertTrue(events)
                        self.assertTrue(all(ev["stock"]<=2 for ev in events))
                        prefix="OBS:S" if profile=="bl" else "OBS:T"
                        self.assertTrue(all(ev["target"].startswith(prefix) for ev in e.events if ev["type"]=="observe_task_complete"))
                        if policy in ("token","token_swap"):
                            self.assertTrue(any(ev["type"]=="token_commit" and ev["site"].startswith("OBS:") for ev in e.events))
                        if policy.endswith("_adapt"):
                            self.assertTrue(any(ev["type"]=="auction_commit" and ev["site"].startswith("OBS:") for ev in e.events))
                    finally:e.close()

    def test_threshold_zero_and_two(self):
        for threshold in (0,2):
            for policy in POLICIES:
                cfg=Config(profile="bl",robots=1,capacity=5,steps=120,dt=.5,observation="global",refill_threshold=threshold)
                e=make_engine(cfg,"bl",policy,"astar")
                try:
                    r=e.robots["R001"]
                    r.stock=3;r.delivered_trip=2;e._sense()
                    if policy.startswith("token"):
                        e._token_decide(r);self.assertNotEqual(r.target,"HOME")
                    else:self.assertNotEqual(e._rate(r),"HOME")
                    r.target=None;r.stock=threshold;r.delivered_trip=r.capacity-threshold;e._sense()
                    if policy.startswith("token"):
                        e._token_decide(r);self.assertEqual(r.target,"HOME")
                    else:self.assertEqual(e._rate(r),"HOME")
                finally:e.close()
        with self.assertRaises(ValueError):Config(capacity=2,refill_threshold=2)
