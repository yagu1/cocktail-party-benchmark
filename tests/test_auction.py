import unittest
from cocktail.auction import coordinate, AuctionAgent, Bid
from cocktail.recent import run
from cocktail.model import Config

class AuctionTests(unittest.TestCase):
    def test_unique_rebid(self):
        u={'R1':{'A':10,'B':1},'R2':{'A':9,'B':8}}
        for loss in [False,True]:
            a,m,ok=coordinate(u,loss)
            self.assertTrue(ok);self.assertEqual(a,{'R1':'A','R2':'B'});self.assertGreater(len(m),0)
    def test_loss_changes_winner(self):
        u={'R1':{'A':10,'B':9},'R2':{'A':8,'B':1}}
        self.assertEqual(coordinate(u,False)[0],{'R1':'A','R2':'B'})
        self.assertEqual(coordinate(u,True)[0],{'R1':'B','R2':'A'})
    def test_rectangular(self):
        for loss in [False,True]:
            a,m,ok=coordinate({'a':{'x':1},'b':{'x':1},'c':{}},loss)
            self.assertTrue(ok);self.assertEqual(a,{'a':'x'})
    def test_bound(self):
        a,m,ok=coordinate({'a':{'x':1},'b':{'x':1,'y':.5}},False,1)
        self.assertFalse(ok);self.assertEqual(a,{'a':'x'})
    def test_integration(self):
        for p in ('cbaa_adapt','acalm_adapt'):
            c=Config(profile='b0',robots=3,guests=8,capacity=2,steps=200,dt=.5,drink_time=20,observation='global')
            m=run(c,p)
            self.assertGreater(m['served'],0);self.assertGreater(m['auction_messages'],0);self.assertEqual(m,run(c,p))

if __name__=='__main__':unittest.main()
