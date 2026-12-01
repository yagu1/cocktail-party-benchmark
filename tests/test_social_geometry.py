import unittest
from cocktail.mobile import Mobile
from cocktail.model import Config

class SocialGeometryTests(unittest.TestCase):
    def setUp(self):
        self.e=Mobile(Config(profile='b0',guests=8,robots=1,capacity=1,steps=10,dt=.5,observation='global'),'nearest')
    def tearDown(self):self.e.close()
    def layout(self, positions):
        for i,(g,s) in enumerate(self.e.sites.items()):
            p=self.e.people[g];p.links=();p.facing=None;p.table=None;p.avoid_people=();p.avoid_tables=();p.social='seek';p.drink='drinking' if i<len(positions) else 'self_seek'
            if i<len(positions):s.pos=positions[i]
        return self.e._social_graph()
    def sizes(self,groups):return sorted(len(gs) for g,(gs,ts) in groups.items() if g==min(gs))
    def test_line_no_chain(self):
        g,l,t,f=self.layout([(1,1),(2,1),(3,1),(4,1),(5,1),(6,1)])
        self.assertEqual(self.sizes(g),[2,2,2])
    def test_staircase_no_chain(self):
        g,l,t,f=self.layout([(1,1),(2,1),(2,2),(3,2),(3,3),(4,3)])
        self.assertLessEqual(max(self.sizes(g)),3)
    def test_square_reciprocal(self):
        g,l,t,f=self.layout([(1,1),(2,1),(1,2),(2,2)])
        self.assertEqual(self.sizes(g),[4]);self.assertTrue(all(len(v)==2 for v in l.values()))
        self.assertTrue(all(a in l[b] for a,bs in l.items() for b in bs))
    def test_table_not_bridge(self):
        ring=sorted(self.e.table_rings[0]);outside=next(q for a in ring for q in self.e.human_grid.neighbors(a) if q not in ring and all(q not in r for r in self.e.table_rings))
        g,l,t,f=self.layout(ring[:7]+[outside]);self.assertEqual(self.sizes(g),[1,7]);self.assertTrue(all(not l[a] for a in t))
    def test_front_pair(self):
        g,l,t,f=self.layout([(1,1),(2,1)])
        self.assertEqual(sorted(f.values()),[(-1,0),(1,0)])

if __name__=='__main__':unittest.main()
