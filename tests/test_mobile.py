import unittest
from dataclasses import replace
from cocktail.mobile import Mobile, MobileReserved, HumanConfig, run
from cocktail.model import Config
from cocktail.connected import POLICIES


def cfg(**kw):
    return replace(Config(profile='b0',guests=8,robots=2,capacity=3,dt=.5,steps=140,drink_time=20,observation='global'),**kw)

class MobileTests(unittest.TestCase):
    def test_full_initial_drinks_and_table_ring(self):
        for width,height in ((2,2),(3,2)):
            e=Mobile(cfg(table_width=width,table_height=height),'nearest')
            try:
                self.assertTrue(all(s.volume==1 for s in e.sites.values()))
                self.assertEqual([len(r) for r in e.table_rings],[2*(width+height)]*4)
            finally:e.close()
    def test_contact_without_table(self):
        e=Mobile(cfg(guests=2),'nearest',human=HumanConfig(conversation_min_s=1,conversation_max_s=1,conversation_noise=0))
        try:
            for s,p in zip(e.sites.values(),((1,1),(1,2))):s.pos=p
            e._refresh_geometry()
            for p in e.people.values():p.social='seek';p.avoid_people=();p.avoid_tables=()
            e._social_update(initial=True)
            self.assertTrue(all(p.social=='talk' and p.conversation==1 for p in e.people.values()))
            e._social_update();e._social_update()
            self.assertTrue(all(p.social=='seek' and p.conversation==0 for p in e.people.values()))
            e._social_update(initial=True)
            self.assertTrue(all(p.social=='seek' for p in e.people.values()))
        finally:e.close()
    def test_self_service_and_accounting(self):
        e=MobileReserved(cfg(steps=180,drink_time=6),'nearest',human=HumanConfig(wait_limit_s=1,self_service_s=1))
        try:
            for _ in range(e.cfg.steps):e.step()
            m=e.metrics();self.assertGreater(m['self_served'],0);self.assertGreater(m['human_moves'],0)
            self.assertEqual(m['generated'],m['robot_served']+m['self_served']+m['pending'])
            self.assertEqual(e.wait_ticks,e.total_wait_completed+sum(e.tick-t for s in e.sites.values() for _,t in s.queue))
        finally:e.close()
    def test_all_policies_both_planners(self):
        for policy in POLICIES:
            for planner in ('astar','upstream_st_astar'):
                with self.subTest(policy=policy,planner=planner):
                    m=run(cfg(),policy,planner,HumanConfig(wait_limit_s=8))
                    self.assertGreater(m['total_fulfilled'],0);self.assertGreater(m['human_moves'],0)
    def test_matched_static_control(self):
        m=run(cfg(),'nearest','astar',HumanConfig(social_mobility=False,self_seek_enabled=False))
        self.assertEqual(m['human_moves'],0);self.assertEqual(m['self_served'],0)
    def test_replay(self):
        c=cfg(steps=100)
        self.assertEqual(run(c,'token_swap'),run(c,'token_swap'))

if __name__=='__main__':unittest.main()
