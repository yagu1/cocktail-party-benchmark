import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from cocktail.model import Config,Peer
from cocktail.information import InformationConfig,I1_PRESETS,mask_peers,earmarked_units
from cocktail.engine import Engine
from cocktail.session import SimulationSession
from cocktail.connected import POLICIES
from cocktail.ablation import run_matrix,run_trial,pair_rows,unaffected


class InformationTests(unittest.TestCase):
    def cfg(self,**kw):
        opts=dict(profile="bl",robots=3,capacity=2,steps=80,dt=.5,
                  observation="global",lambda_mean=.04,lambda_sd=0,lambda_min=0,lambda_est=.04,block_limit=16)
        opts.update(kw)
        return Config(**opts)

    def test_independent_fields_and_null(self):
        own=Peer("R001",(1,1),2,None)
        near=Peer("R002",(2,1),0,None)
        far=Peer("R003",(9,9),4,"S001")
        raw=(own,near,far)
        self.assertEqual(mask_peers(raw,own,InformationConfig()),raw)
        x=mask_peers(raw,own,I1_PRESETS["I1-stock"])
        self.assertIsNone(x[1].stock);self.assertIsNone(x[2].stock)
        self.assertEqual(x[2].target,"S001");self.assertEqual(x[2].pos,(9,9))
        self.assertEqual(x[2].known_fields,("pos","target"))
        self.assertEqual(earmarked_units(raw,"R001","S001"),4)
        self.assertEqual(earmarked_units(x,"R001","S001"),0)
        y=mask_peers(raw,own,I1_PRESETS["I1-intent"])
        self.assertIsNone(y[2].target);self.assertEqual(y[2].stock,4)
        self.assertNotIn("target",y[1].known_fields)
        z=mask_peers(raw,own,InformationConfig(peer_intent="local",peer_stock="local",peer_position="local",peer_radius=1))
        self.assertEqual(z[1].known_fields,("pos","stock","target"));self.assertEqual(z[1].stock,0)
        self.assertEqual(z[2].known_fields,());self.assertIsNone(z[2].pos)
        self.assertEqual(z[0],own)

    def test_observation_only_and_context(self):
        cfg=self.cfg(information=InformationConfig(peer_position="hidden",peer_stock="hidden",peer_intent="hidden"))
        with SimulationSession(cfg,profile="bl",planner="astar") as s:
            r=s.engine.robots["R002"];r.target=next(iter(s.engine.sites));r.stock=1;r.delivered_trip=r.capacity-r.stock
            s.engine._sense()
            a=s.engine.observation("R001").as_dict()
            b=s.get_worker_models("R001")["context"]
            p=next(p for p in a["peers"] if p["id"]=="R002")
            self.assertEqual(p["known_fields"],())
            self.assertIsNone(p["stock"]);self.assertIsNone(p["target"]);self.assertIsNone(p["pos"])
            self.assertEqual(b["observation"]["peers"][1]["stock"],None)
            self.assertEqual(s.get_status("worker","R002")["stock"],1)
            self.assertTrue(a["distances"]);self.assertTrue(a["home_distances"])
            # Change hidden telemetry but not visible demand or geometry.
            r.target=None;r.stock=2;r.delivered_trip=0;s.engine._sense()
            self.assertEqual(a,s.engine.observation("R001").as_dict())

    def test_config_serialization_and_scope(self):
        c=self.cfg(information={"peer_stock":"hidden","peer_radius":2})
        self.assertEqual(c,Config(**json.loads(json.dumps(c.to_dict()))))
        with self.assertRaises(ValueError):self.cfg(information={"peer_stock":"bad"})
        with self.assertRaises(ValueError):self.cfg(observation="local",information={"peer_intent":"hidden"})
        with self.assertRaises(ValueError):self.cfg(observation="local",map_mode="mapping",information={"peer_intent":"hidden"})

    def test_matched_all_methods(self):
        # Exact negative controls: unchanged native token/auction mechanisms.
        c=self.cfg(steps=50)
        for planner in ("astar","upstream_st_astar"):
            for pol in POLICIES:
                with self.subTest(planner=planner,policy=pol):
                    a,_=run_trial(c,"bl",pol,planner,"I0",I1_PRESETS["I0"])
                    for case in ("I1-position","I1-stock","I1-intent","I1-local"):
                        b,_=run_trial(c,"bl",pol,planner,case,I1_PRESETS[case])
                        self.assertEqual(a["arrival_sha256"],b["arrival_sha256"])
                        if unaffected(pol,I1_PRESETS[case]):
                            self.assertEqual(a["behavior_sha256"],b["behavior_sha256"])

    def test_matrix_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"experiment"
            rows,pairs,audit=run_matrix(self.cfg(steps=40),"bl",["nearest","gric"],["astar"],[0,1],
                                          ["I0","I1-stock-intent"],out)
            self.assertEqual(len(rows),8);self.assertEqual(len(pairs),4)
            self.assertTrue(audit["bl_arrivals_matched"]);self.assertEqual(audit["audit_failures"],0)
            self.assertEqual(audit["failed"],0)
            for name in ("manifest.json","trials.csv","paired.csv","audit.json","observation_samples.jsonl"):
                self.assertTrue((out/name).is_file())
            self.assertTrue(all(p["behavior_match"] for p in pairs if p["policy"]=="nearest"))
            with self.assertRaises(ValueError):run_matrix(self.cfg(),"bl",["nearest"],["astar"],[0],["I1-intent"],Path(tmp)/"invalid")

    def test_b0_mobile_and_b0(self):
        c=self.cfg(profile="b0",guests=8,steps=30,drink_time=10)
        for profile in ("b0","b0_mobile"):
            row,_=run_trial(c,profile,"gric","astar","I1-stock",I1_PRESETS["I1-stock"])
            self.assertEqual(row["status"],"ok")
            self.assertEqual(row["tick"],c.steps)
