import unittest
from dataclasses import replace
from cocktail.model import Config,Grid
from cocktail.normalized import Normalized,Timing,astar,run

class NormalizedTests(unittest.TestCase):
    def test_astar(self):
        g=Grid(5,5,{(2,1),(2,2),(2,3)})
        self.assertEqual(len(astar(g,(1,2),[(3,2)],set())),6)
    def test_handling_time(self):
        e=Normalized(Config(steps=30,dt=.5,robots=1,capacity=1,observation='global'),'token')
        try:
            for _ in range(3):e.step()
            self.assertEqual(e.robots['R001'].stock,0)
            e.step();self.assertEqual(e.robots['R001'].stock,1)
        finally:e.close()
    def test_replay_and_matched_arrivals(self):
        cfg=Config(steps=100,dt=.5,robots=2,capacity=2,observation='global')
        a=run(cfg,'gr');b=run(cfg,'gr');c=run(cfg,'token_swap')
        self.assertEqual(a,b);self.assertEqual(a['generated'],c['generated'])
        self.assertEqual(a['rho_ref'],c['rho_ref'])
if __name__=='__main__':unittest.main()
