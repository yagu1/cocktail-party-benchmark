import unittest
from dataclasses import replace
from cocktail.mobile import Mobile, MobileReserved, HumanConfig, run
from cocktail.connected import POLICIES
from cocktail.model import Config

C=Config(profile='b0',guests=8,robots=3,capacity=3,dt=.5,steps=100,drink_time=20,observation='global',kitchen_width=4,kitchen_height=3)

class HospitalityTests(unittest.TestCase):
    def test_kitchen_ports(self):
        e=MobileReserved(C,'gric',idle_mode='patrol')
        try:
            self.assertEqual(len(e.kitchen),12)
            self.assertEqual(len(e.robot_access),10)
            self.assertEqual(len(e.station_access),4)
            self.assertFalse(set(e.robot_access)&set(e.station_access))
            self.assertFalse(set(e.kitchen_bays.values())&(set(e.robot_access)|set(e.station_access)))
        finally:e.close()
    def test_conversation_drinking_rate(self):
        e=Mobile(C,'nearest',human=HumanConfig(talk_drink_factor=.5,sip_noise=0))
        try:
            g=next(iter(e.sites.values()));p=e.people[g.id]
            p.social='talk';e._consume_guest(g,set());a=1-g.volume
            p.social='seek';v=g.volume;e._consume_guest(g,set());b=v-g.volume
            self.assertAlmostEqual(a,b/2)
        finally:e.close()
    def test_idle_modes_before_demand(self):
        cfg=replace(C,drink_time=1000,steps=80)
        for planner in ('astar','upstream_st_astar'):
            for mode in ('patrol','kitchen','stationary'):
                m=run(cfg,'nearest',planner,HumanConfig(talk_drink_factor=.5),idle_mode=mode)
                self.assertEqual(m['generated'],0)
                if mode=='patrol':self.assertGreater(m['patrol_moves'],0)
                elif mode=='kitchen':self.assertGreater(m['kitchen_moves'],0)
                else:self.assertEqual(m['idle_moves'],0)
    def test_all_policies(self):
        for policy in POLICIES:
            for planner in ('astar','upstream_st_astar'):
                with self.subTest(policy=policy,planner=planner):
                    m=run(C,policy,planner,HumanConfig(talk_drink_factor=.5,wait_limit_s=8),idle_mode='patrol')
                    self.assertEqual(m['generated'],m['robot_served']+m['self_served']+m['pending'])
if __name__=='__main__':unittest.main()
