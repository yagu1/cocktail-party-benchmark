import unittest
from dataclasses import replace
from cocktail.model import Config, Grid
from cocktail.engine import Engine
from cocktail.policies import rate_score
from cocktail.memory import Memory

class Tests(unittest.TestCase):
    def test_scores(self):
        self.assertEqual(rate_score(2,20,5,4),1.25)
        self.assertEqual(rate_score(2,20,5,4,True),5.5)
    def test_path(self):
        g=Grid(5,5,{(2,1),(2,2),(2,3)})
        p=g.path((1,2),[(3,2)])
        self.assertEqual(len(p),6); self.assertTrue(all(x not in g.blocked for x in p))
    def test_memory_timestamp(self):
        m=Memory();m.update([('a',5,3,'R1')]);m.update([('a',1,2,'R2')]);self.assertEqual(m.records(),[('a',5,3,'R1')]);m.close()
    def test_sync_and_truth(self):
        e=Engine(Config(radius=0,observation='local_sync',robots=2))
        try:
            a,b=e.memories.values();self.assertEqual(a.records(),b.records())
            for s in e.observation('R001').sites:self.assertEqual(s.rate_est,e.cfg.lambda_est)
            self.assertTrue(any(s.source=='prior' for s in e.observation('R001').sites))
        finally:e.close()
    def test_local_isolation(self):
        e=Engine(Config(radius=0,observation='local',robots=2))
        try:
            self.assertEqual(len(e.observation('R001').peers),1)
            self.assertEqual(len(e.observation('R002').peers),1)
        finally:e.close()
    def test_replay_and_accounting(self):
        for profile in ['bl','b0']:
            c=Config(profile=profile,steps=100,robots=3,capacity=3,policy='gric',observation='global')
            a,b=Engine(c),Engine(c)
            try:
                for _ in range(c.steps):a.step();b.step()
                self.assertEqual(a.state(),b.state());self.assertEqual(a.events,b.events)
                self.assertGreater(a.served,0);self.assertEqual(a.generated,a.served+a.metrics()['pending'])
                ids=[x['request'] for x in a.events if x['type']=='serve'];self.assertEqual(len(ids),len(set(ids)))
                self.assertEqual(a.wait_ticks,a.total_wait_completed+sum(a.tick-t for s in a.sites.values() for _,t in s.queue))
            finally:a.close();b.close()
    def test_policies_share_arrivals(self):
        c=Config(steps=80,robots=2)
        a,b=Engine(c),Engine(replace(c,policy='random'))
        try:
            for _ in range(c.steps):a.step();b.step()
            self.assertEqual([x for x in a.events if x['type']=='request'],[x for x in b.events if x['type']=='request'])
        finally:a.close();b.close()
    def test_external(self):
        e=Engine(Config(policy='external',steps=3))
        try:
            e.step({'R001':'not-a-site'});self.assertEqual(e.invalid,1)
            target=next(iter(e.observation('R001').distances));e.step({'R001':target});self.assertTrue(any(x['type']=='intent' for x in e.last_events))
            e.step();before=e.tick;e.step();self.assertEqual(e.tick,before)
        finally:e.close()

if __name__=='__main__':unittest.main()
