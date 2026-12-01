import unittest
from cocktail.model import Config
from cocktail.mobile import MobileReserved, Mobile, HumanConfig
from cocktail.connected import conflicts

class PerimeterTests(unittest.TestCase):
    def make(self, cls):
        return cls(Config(profile='b0', guests=40, robots=5, capacity=5, steps=180, dt=.5, drink_time=10000, observation='global', table_count=6, kitchen_width=2, kitchen_height=3), 'nearest', human=HumanConfig(social_mobility=False, self_seek_enabled=False), idle_mode='perimeter', patrol_period_s=2)
    def test_layout_and_loop(self):
        e=self.make(MobileReserved)
        try:
            self.assertEqual(len(e.table_parts),6)
            self.assertEqual(len(e.tables),24)
            self.assertEqual(len(e.kitchen),6)
            ring=e.perimeter_route
            self.assertEqual(len(ring),76)
            self.assertEqual(len(set(ring)),76)
            self.assertTrue(all(sum(abs(x-y) for x,y in zip(a,b))==1 for a,b in zip(ring,ring[1:]+ring[:1])))
        finally:e.close()
    def test_clockwise_and_slow(self):
        for cls in (MobileReserved,Mobile):
            with self.subTest(cls=cls.__name__):
                e=self.make(cls)
                try:
                    last_move={}; clockwise=0
                    for _ in range(e.cfg.steps):
                        old={rid:(r.pos,r.target,r.stock) for rid,r in e.robots.items()}
                        e.step()
                        for rid,r in e.robots.items():
                            p,target,stock=old[rid]
                            if p==r.pos or target is not None or not stock or r.target is not None:continue
                            if rid in last_move:self.assertGreaterEqual(e.tick-last_move[rid],4)
                            last_move[rid]=e.tick
                            if p in e.perimeter_index and r.pos in e.perimeter_index:
                                self.assertEqual((e.perimeter_index[r.pos]-e.perimeter_index[p])%76,1);clockwise+=1
                        if hasattr(e,'paths'):self.assertFalse(conflicts(e.paths))
                    self.assertGreater(clockwise,0)
                    self.assertGreater(e.patrol_moves,0)
                finally:e.close()
if __name__=='__main__':unittest.main()
