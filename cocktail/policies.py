"""Destination policies; never mutate environment state.
GR/GRIC are adaptations of Liemhetcharat et al. (2015), Algorithms 1/3.
"""
from math import ceil
from .information import earmarked_units

HOME='HOME'
WAIT='WAIT'

def rate_score(delivered, expected, capacity, travel_ticks, ignore_capacity=False):
    """GR caps the trip's total delivered units; GRIC removes only the score cap."""
    units=delivered+max(0.,expected)
    if not ignore_capacity: units=min(capacity,units)
    return units/max(1,travel_ticks)

class Policy:
    def __init__(self,name,rng,dt=1.,random_visit=.5): self.name=name; self.rng=rng; self.dt=dt; self.random_visit=random_visit
    def choose(self,o,refill_threshold=None):
        if o.robot.stock<=(refill_threshold if refill_threshold is not None else 0): return HOME if o.home_distance is not None else WAIT
        reachable=[s for s in o.sites if s.id in o.distances and s.id in o.home_distances]
        if not reachable: return HOME if refill_threshold is None and o.home_distance not in (None,0) else WAIT
        if self.name=='random':
            if refill_threshold is None and o.delivered_trip>0 and o.home_distance not in (None,0) and self.rng.random()>=self.random_visit: return HOME
            return self.rng.choice(reachable).id
        if self.name=='sweep':  # deterministic cyclic sweep, NOT original CAS reproduction
            keys=[s.id for s in reachable]; return keys[(keys.index(o.last_site)+1)%len(keys)] if o.last_site in keys else keys[0]
        if self.name=='nearest':
            candidates=[s for s in reachable if s.estimate is not None and s.estimate>0]
            if candidates: return min(candidates,key=lambda s:(o.distances[s.id],s.id)).id
            return WAIT
        if self.name not in ('gr','gric'): return WAIT
        # For the delivery adaptation, y is delivered since leaving home; remaining payload = C-y.
        best=HOME if refill_threshold is None and o.home_distance is not None and o.delivered_trip>0 else WAIT
        best_score=o.delivered_trip/max(1,ceil(o.home_distance/o.speed)+1) if best==HOME else 0.
        for s in reachable:
            if s.estimate is None:continue
            travel=ceil(o.distances[s.id]/o.speed)
            # Earmark all observed teammates' remaining inventory en route to this site.
            earmarked=earmarked_units(o.peers,o.robot.id,s.id)
            expected=max(0.,s.estimate+s.rate_est*self.dt*travel-earmarked)
            if expected<=0: continue
            # Grid adaptation counts one service tick and one refill tick in the loop.
            ticks=travel+ceil(o.home_distances[s.id]/o.speed)+2
            score=rate_score(o.delivered_trip,expected,o.capacity,ticks,self.name=='gric')
            if score>best_score+1e-12: best,best_score=s.id,score
        return best
