import unittest
from dataclasses import replace
from cocktail.model import Config
from cocktail.normalized import Normalized

class FixedGeometryTests(unittest.TestCase):
    def test_explicit_layout_and_obstacle(self):
        cfg=Config(profile="b0",observation="global",width=20,height=30,
                   dt=.5,steps=30,robots=2,guests=2,
                   fixed_guests=((2,2),(17,27)),fixed_robots=((10,14),(11,15)),
                   fixed_obstacles=((7,12),(7,13),(8,12),(8,13)))
        e=Normalized(cfg,"gric")
        try:
            self.assertEqual(tuple(s.pos for s in e.sites.values()),cfg.fixed_guests)
            self.assertEqual(tuple(r.pos for r in e.robots.values()),cfg.fixed_robots)
            self.assertTrue(set(cfg.fixed_obstacles)<=e.grid.blocked)
            self.assertTrue(set(cfg.fixed_obstacles)<=e.environment_map.static_blocked)
            self.assertEqual(set(map(tuple,e.state()["obstacles"])),set(cfg.fixed_obstacles))
            for _ in range(cfg.steps):e.step();e.check()
            self.assertEqual(e.tick,cfg.steps)
        finally:e.close()
        self.assertEqual(Config(**cfg.to_dict()),cfg)
        with self.assertRaises(ValueError):
            Normalized(replace(cfg,fixed_obstacles=((2,2),)),"gric")
    def test_legacy_serialization(self):
        self.assertNotIn("fixed_obstacles",Config().to_dict())
        self.assertNotIn("fixed_guests",Config().to_dict())
        self.assertNotIn("fixed_robots",Config().to_dict())

if __name__=="__main__":unittest.main()
