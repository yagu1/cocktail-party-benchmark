import unittest, subprocess
from pathlib import Path
from cocktail.connected import run, conflicts, Reserved, POLICIES
from cocktail.model import Config
from cocktail.vendor.mapf_zoo.grid import GridWorld
from cocktail.vendor.mapf_zoo.space_time_astar import plan_path

class ConnectedTests(unittest.TestCase):
    def test_upstream_hash(self):
        import hashlib
        root=Path(__file__).resolve().parents[1]/'cocktail/vendor/mapf_zoo'
        for name,expected in [('grid.py','26a99fade0ca43840857dc0e1a9d51686f1a9984'),('space_time_astar.py','256a641bcfa2e7001d0139321a14ec4da979e96f')]:
            b=(root/name).read_bytes();self.assertEqual(hashlib.sha1(f'blob {len(b)}\0'.encode()+b).hexdigest(),expected)
    def test_wait_and_edge(self):
        g=GridWorld(3,2)
        path=plan_path(g,(0,0),(2,0),{((1,0),1)}, {((0,0),(1,0),2)},max_time=10)
        self.assertIsNotNone(path);self.assertNotEqual(path[1],(1,0));self.assertNotEqual(path[1:3],[(0,0),(1,0)])
    def test_conflicts(self):
        self.assertTrue(conflicts({'a':[(0,0),(1,0)],'b':[(1,0),(0,0)]}))
        self.assertTrue(conflicts({'a':[(0,0)],'b':[(1,0),(0,0)]}))
        self.assertFalse(conflicts({'a':[(0,0),(1,0)],'b':[(1,0),(2,0)]}))
    def test_all_methods(self):
        cfg=Config(profile='b0',robots=3,guests=8,capacity=2,steps=150,dt=.5,drink_time=20,observation='global')
        for policy in POLICIES:
            with self.subTest(policy=policy):
                m=run(cfg,policy,'upstream_st_astar');self.assertGreater(m['served'],0);self.assertEqual(m['path_checks'],cfg.steps)
    def test_replay(self):
        c=Config(profile='bl',robots=3,capacity=2,steps=100,dt=.5,observation='global')
        a=run(c,'token_swap','upstream_st_astar');b=run(c,'token_swap','upstream_st_astar');self.assertEqual(a,b)
        self.assertEqual(a['generated'],run(c,'gr','astar')['generated'])
