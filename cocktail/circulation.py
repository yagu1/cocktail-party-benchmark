"""Opt-in B0-mobile glass circulation, scoped demand reports and fixed roles.

Glass identity/ownership is authoritative here; scalar stock and guest volume are
compatibility mirrors checked after each phase. Unlimited new kitchen supply;
returned glasses are retained, not silently reused or destroyed.
"""
from dataclasses import dataclass,asdict,field
from collections import Counter
import random
import math
import re

@dataclass(frozen=True)
class BeverageType:
    id: str
    name: str
    capacity_ml: float = 200.
    glass_type: str = "standard"
    consumption_factor: float = 1.
    def __post_init__(self):
        if not isinstance(self.id,str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}",self.id) or not isinstance(self.name,str) or not self.name:
            raise ValueError("beverage id and name required")
        if not isinstance(self.glass_type,str) or not self.glass_type:raise ValueError("glass type required")
        if any(type(x) not in (float,int) or not math.isfinite(x) or x<=0 for x in (self.capacity_ml,self.consumption_factor)):
            raise ValueError("positive beverage capacity and consumption factor required")

@dataclass(frozen=True)
class CirculationConfig:
    enabled: bool = False
    beverages: tuple[BeverageType,...] = (BeverageType("water","Water"),)
    table_capacity: int | None = 8  # None: unlimited
    collection_capacity: int = 5
    collection_enabled: bool = True
    deposit_probability: float = 1.
    deposit_seek: bool = True
    collection_ticks: int = 2
    unload_ticks: int = 2
    sharing: str = "none"  # none, peer, central
    scout_count: int = 0  # zero: every worker hybrid
    def __post_init__(self):
        if any(type(getattr(self,k)) is not bool for k in ("enabled","collection_enabled","deposit_seek")):raise ValueError("boolean circulation switches required")
        if not isinstance(self.beverages,(tuple,list)) or not self.beverages:raise ValueError("beverages required")
        types=tuple(x if isinstance(x,BeverageType) else BeverageType(**x) for x in self.beverages)
        if len({x.id for x in types})!=len(types):raise ValueError("duplicate beverage IDs")
        object.__setattr__(self,"beverages",types)
        if self.table_capacity is not None and (type(self.table_capacity) is not int or self.table_capacity<0):raise ValueError("invalid table capacity")
        if any(type(v) is not int or v<1 for v in (self.collection_capacity,self.collection_ticks,self.unload_ticks)):raise ValueError("positive collection capacity and times required")
        if not isinstance(self.deposit_probability,(int,float)) or not 0<=self.deposit_probability<=1:raise ValueError("invalid deposit probability")
        if type(self.scout_count) is not int or self.scout_count<0:raise ValueError("invalid scout count")
        if self.sharing not in ("none","peer","central"):raise ValueError("invalid sharing mode")

@dataclass
class Glass:
    id: str
    glass_type: str
    capacity_ml: float
    beverage_type: str
    volume_ml: float
    state: str
    holder_type: str
    holder_id: str
    last_updated_tick: int

@dataclass
class Table:
    id: str
    cells: tuple
    glass_capacity: int | None
    glasses: list[str] = field(default_factory=list)

    @property
    def remaining_capacity(self):
        return None if self.glass_capacity is None else self.glass_capacity-len(self.glasses)

class Circulation:
    def __init__(self,e):
        self.e=e;self.cfg=e.cfg.circulation
        self.types={x.id:x for x in self.cfg.beverages}
        self.glasses={};self.seq=0
        self.tables={key[4:]:Table(key[4:],tuple(v["cells"]),self.cfg.table_capacity)
                     for key,v in e.observation_tasks.targets.items() if v["kind"]=="table"}
        self.held={};self.requested={}
        self.full={rid:[] for rid in e.robots};self.empty={rid:[] for rid in e.robots}
        self.returned={kid:[] for kid in e.kitchens}
        self.roles={rid:("scout_collector" if i<self.cfg.scout_count else "delivery" if self.cfg.scout_count else "hybrid")
                    for i,rid in enumerate(e.robots)}
        self.load_cursor={rid:i%len(self.types) for i,rid in enumerate(e.robots)}
        self.belief={rid:{} for rid in e.robots};self.table_belief={rid:{} for rid in e.robots}
        self.central_guests={};self.central_tables={}
        self.rng={sid:random.Random(e.cfg.seed+947123+i*617) for i,sid in enumerate(e.sites)}
        self.deposit_blocked=set();self.collect_progress={}
        self.counts=Counter();self.by_type=Counter()
        for i,s in enumerate(e.sites.values()):
            typ=tuple(self.types)[i%len(self.types)]
            self.requested[s.id]=typ
            self.held[s.id]=self.create(typ,"guest",s.id,"IN_USE",s.volume)
        self.check()

    def create(self,typ,holder,oid,state,fraction=1.):
        b=self.types[typ];self.seq+=1;gid=f"GL{self.seq:07d}"
        self.glasses[gid]=Glass(gid,b.glass_type,b.capacity_ml,typ,b.capacity_ml*fraction,state,holder,oid,self.e.tick)
        return gid

    def transfer(self,gid,holder,oid,state):
        g=self.glasses[gid];g.holder_type=holder;g.holder_id=oid;g.state=state;g.last_updated_tick=self.e.tick

    def sync_guest(self,s):
        gid=self.held[s.id]
        if gid is None:return
        g=self.glasses[gid];volume=s.volume*g.capacity_ml
        if g.volume_ml!=volume:
            g.volume_ml=volume;g.last_updated_tick=self.e.tick
        if not s.volume:g.state="EMPTY_HELD"

    def is_delivery(self,rid):return self.roles[rid]!="scout_collector"
    def is_observer(self,rid):return self.roles[rid]!="delivery"
    def is_collector(self,rid):return self.cfg.collection_enabled and self.is_observer(rid)
    def remaining(self,rid):return self.cfg.collection_capacity-len(self.empty[rid])

    def needs_home(self,r):
        threshold=self.e.cfg.refill_threshold
        low=self.is_delivery(r.id) and r.stock<=(threshold if threshold is not None else 0)
        return low or self.remaining(r.id)==0

    def table_adjacent(self,pos,t):
        return any(abs(pos[0]-x)+abs(pos[1]-y)==1 for x,y in t.cells)

    def deposit(self,s):
        gid=self.held[s.id]
        if not self.cfg.collection_enabled or gid is None or s.volume!=0:return None
        adjacent=[t for t in self.tables.values() if self.table_adjacent(s.pos,t)]
        if not adjacent:return None
        free=[t for t in adjacent if t.remaining_capacity is None or t.remaining_capacity>0]
        if not free:
            if s.id not in self.deposit_blocked:
                self.counts["table_deposit_blocked"]+=1;self.deposit_blocked.add(s.id)
                self.e._event("glass_deposit_blocked",guest=s.id,tables=[t.id for t in adjacent])
            return None
        if self.rng[s.id].random()>=self.cfg.deposit_probability:return None
        t=free[0];t.glasses.append(gid);self.held[s.id]=None;self.deposit_blocked.discard(s.id)
        self.transfer(gid,"table",t.id,"DEPOSITED");self.counts["glass_deposited"]+=1
        self.e._event("glass_deposit",guest=s.id,table=t.id,glass=gid)
        return t.id

    def deposit_goals(self,s):
        if not self.cfg.collection_enabled or not self.cfg.deposit_seek or self.cfg.deposit_probability<=0 or self.held[s.id] is None or s.volume!=0:return set()
        # Humans may visit any known table; only nearby full tables are excluded.
        return {q for t in self.tables.values()
                if not (self.table_adjacent(s.pos,t) and t.remaining_capacity==0)
                for p in t.cells for q in self.e.human_grid.neighbors(p)}

    def observe_guest(self,s):
        g=self.glasses.get(self.held[s.id])
        return {"id":s.id,"count":len(s.queue),"beverage_type":self.requested[s.id],
                "held_glass_id":self.held[s.id],"requires_exchange":g is not None and s.volume==0,
                "observed_tick":self.e.tick}

    def observe_table(self,t):
        return {"id":t.id,"empty_glasses":len(t.glasses),"glass_capacity":t.glass_capacity,
                "remaining_capacity":t.remaining_capacity,"observed_tick":self.e.tick}

    def _merge(self,d,rows):
        for row in rows:
            old=d.get(row["id"])
            if old is None or old["observed_tick"]<=row["observed_tick"]:d[row["id"]]=dict(row)

    def report(self,rid,site_ids,table_ids=(),reset=False):
        e=self.e
        guests=[dict(self.observe_guest(e.sites[sid]),source=rid) for sid in site_ids]
        tables=[dict(self.observe_table(self.tables[tid]),source=rid) for tid in table_ids]
        if reset:
            self.belief[rid].clear();self.table_belief[rid].clear()
        self._merge(self.belief[rid],guests);self._merge(self.table_belief[rid],tables)
        if self.cfg.sharing=="none":return
        # Ideal reliable, instantaneous messages. Central is a broker, not a controller.
        if self.cfg.sharing=="central":
            self._merge(self.central_guests,guests);self._merge(self.central_tables,tables)
            self.counts["observation_messages"]+=1
            e._event("observation_report",sender=rid,recipient="broker",guests=guests,tables=tables)
        for other in e.robots:
            if other==rid:continue
            self._merge(self.belief[other],guests);self._merge(self.table_belief[other],tables)
            e.memories[other].update([(g["id"],g["count"],g["observed_tick"],"report:"+rid) for g in guests])
            self.counts["observation_messages"]+=1
            e._event("observation_report",sender=rid if self.cfg.sharing=="peer" else "broker",
                     origin=rid,recipient=other,guests=guests,tables=tables)

    def contact(self,rid,s):self.report(rid,[s.id])

    def candidate(self,rid,sid):
        # Policy checks only received/observed type and exchange requirement.
        if not self.is_delivery(rid):return False
        known=self.belief[rid].get(sid)
        if known is None or not known["count"]:return False
        return any(self.glasses[g].beverage_type==known["beverage_type"] for g in self.full[rid]) and (not known["requires_exchange"] or self.remaining(rid)>0)

    def feasible(self,r,s):
        # Physical execution gate, not policy input.
        return bool(s.queue and s.volume==0 and self.is_delivery(r.id)
                    and any(self.glasses[g].beverage_type==self.requested[s.id] for g in self.full[r.id])
                    and (self.held[s.id] is None or self.remaining(r.id)>0))

    def exchange(self,r,s):
        if not self.feasible(r,s):return False
        old=self.held[s.id]
        new=next(g for g in self.full[r.id] if self.glasses[g].beverage_type==self.requested[s.id])
        if old is not None:
            self.empty[r.id].append(old);self.transfer(old,"worker",r.id,"COLLECTED")
            self.counts["direct_exchanges"]+=1
        else:self.counts["handfree_deliveries"]+=1
        self.full[r.id].remove(new);self.held[s.id]=new;self.deposit_blocked.discard(s.id)
        self.transfer(new,"guest",s.id,"IN_USE")
        s.volume=1.;self.by_type[self.requested[s.id]]+=1
        self.e._event("glass_delivery",robot=r.id,guest=s.id,full_glass=new,empty_glass=old,beverage_type=self.requested[s.id])
        return True

    def self_serve(self,s,kid):
        old=self.held[s.id]
        if old is not None:
            self.returned[kid].append(old);self.transfer(old,"kitchen",kid,"RETURNED")
            self.counts["guest_returns"]+=1
        self.held[s.id]=self.create(self.requested[s.id],"guest",s.id,"IN_USE")
        self.deposit_blocked.discard(s.id);s.volume=1.
        self.e._event("glass_self_service",guest=s.id,kitchen=kid,old_glass=old,new_glass=self.held[s.id])

    def collect_at_visit(self,r,target):
        """Return True when visit may complete. One glass per collection_ticks.
        Only physically adjacent tables may be collected. Observation stays a
        separate window operation at the same visit, not remote collection.
        """
        tid=target[4:];t=self.tables.get(tid)
        if not self.is_collector(r.id) or t is None or not self.table_adjacent(r.pos,t) or not t.glasses or not self.remaining(r.id):
            self.collect_progress.pop(r.id,None);return True
        remaining=self.collect_progress.get(r.id,self.cfg.collection_ticks)-1
        if remaining:
            self.collect_progress[r.id]=remaining;return False
        self.collect_progress.pop(r.id,None)
        gid=t.glasses.pop(0);self.empty[r.id].append(gid)
        self.transfer(gid,"worker",r.id,"COLLECTED");self.counts["table_collected"]+=1
        self.e._event("glass_collect",robot=r.id,table=tid,glass=gid)
        return not t.glasses or not self.remaining(r.id)

    def kitchen_step(self,r):
        e=self.e;rid=r.id;kid=e._kitchen_at(r.pos)
        assert kid is not None
        if rid not in e.busy:
            n=len(self.empty[rid])
            load=r.capacity-r.stock if self.is_delivery(rid) else 0
            if not n and not load:e._release(r);return
            e.busy[rid]=[self.cfg.unload_ticks if n else e.timing.ticks(e.timing.load_s,e.cfg.dt),n+load]
        b=e.busy[rid];b[0]-=1
        if b[0]>0:return
        if self.empty[rid]:
            gid=self.empty[rid].pop(0);self.returned[kid].append(gid)
            self.transfer(gid,"kitchen",kid,"RETURNED");self.counts["worker_unloaded"]+=1
            e._event("glass_unload",robot=rid,kitchen=kid,glass=gid)
        elif self.is_delivery(rid) and r.stock<r.capacity:
            types=tuple(self.types);counts=Counter(self.glasses[g].beverage_type for g in self.full[rid])
            # Balance stock deterministically, rotating ties; not an optimized load policy.
            i=min(range(len(types)),key=lambda j:(counts[types[j]],(j-self.load_cursor[rid])%len(types)))
            typ=types[i];self.load_cursor[rid]=(i+1)%len(types)
            gid=self.create(typ,"worker",rid,"FILLED");self.full[rid].append(gid)
            r.stock+=1;r.delivered_trip-=1;self.counts["worker_loaded"]+=1
            e._record_supply(r.pos,1);e._event("load",robot=rid,stock=r.stock,glass=gid,beverage_type=typ)
        b[1]-=1
        if b[1]>0:b[0]=self.cfg.unload_ticks if self.empty[rid] else e.timing.ticks(e.timing.load_s,e.cfg.dt)
        else:
            del e.busy[rid];r.refills+=1;e._record_supply(r.pos,0,visit=True);e._release(r)

    def worker_state(self,rid):
        return {"role":self.roles[rid],"delivery_stock":dict(Counter(self.glasses[g].beverage_type for g in self.full[rid])),
                "full_glass_ids":list(self.full[rid]),"empty_glass_ids":list(self.empty[rid]),
                "collection_capacity":self.cfg.collection_capacity,"collected_empty_glasses":len(self.empty[rid]),
                "collection_remaining":self.remaining(rid),"needs_home":self.needs_home(self.e.robots[rid]),
                "observed_guests":list(self.belief[rid].values()),"observed_tables":list(self.table_belief[rid].values())}

    def guest_state(self,sid):
        gid=self.held[sid];g=self.glasses.get(gid)
        return {"held_glass_id":gid,"holds_glass":gid is not None,"requested_beverage":self.requested[sid],
                "glass_state":g.state if g else "EMPTY_HAND","volume_ml":g.volume_ml if g else 0.}

    def glass_state(self,g):
        e=self.e
        if g.holder_type=="guest":pos=e.sites[g.holder_id].pos
        elif g.holder_type=="worker":pos=e.robots[g.holder_id].pos
        elif g.holder_type=="table":pos=self.tables[g.holder_id].cells[0]
        else:pos=e.kitchens[g.holder_id].anchor
        return {**asdict(g),"position":pos}

    def table_state(self,t):
        return {**asdict(t),"position":t.cells[0],"empty_glasses":len(t.glasses),"remaining_capacity":t.remaining_capacity}

    def snapshot(self):
        return {"glasses":[self.glass_state(g) for g in self.glasses.values()],
                "tables":[self.table_state(t) for t in self.tables.values()],
                "beverages":[asdict(b) for b in self.types.values()],
                "guests":{sid:self.guest_state(sid) for sid in self.held},
                "workers":{rid:{k:v for k,v in self.worker_state(rid).items() if not k.startswith("observed_")} for rid in self.full},
                "returned":{kid:list(ids) for kid,ids in self.returned.items()}}

    def metrics(self):
        return {"circulation_enabled":True,"beverage_types":list(self.types),"scout_count":self.cfg.scout_count,"sharing":self.cfg.sharing,
                "glass_created":len(self.glasses),"glass_deposited":self.counts["glass_deposited"],
                "table_collected":self.counts["table_collected"],"direct_exchanges":self.counts["direct_exchanges"],
                "handfree_deliveries":self.counts["handfree_deliveries"],"worker_unloaded":self.counts["worker_unloaded"],
                "guest_returns":self.counts["guest_returns"],"table_deposit_blocked":self.counts["table_deposit_blocked"],
                "observation_messages":self.counts["observation_messages"],"table_empty_glasses":sum(len(t.glasses) for t in self.tables.values()),
                "worker_empty_glasses":sum(map(len,self.empty.values())),"kitchen_returned_glasses":sum(map(len,self.returned.values())),
                "served_by_type":dict(self.by_type)}

    def check(self):
        seen=[]
        def verify(ids,holder,oid,states):
            for gid in ids:
                g=self.glasses[gid];assert (g.holder_type,g.holder_id)==(holder,oid)
                assert g.state in states and 0<=g.volume_ml<=g.capacity_ml
                if g.state=="FILLED":assert g.volume_ml==g.capacity_ml
                elif g.state!="IN_USE":assert g.volume_ml==0
                seen.append(gid)
        for sid,gid in self.held.items():
            s=self.e.sites[sid]
            if gid is None:assert s.volume==0
            else:
                verify([gid],"guest",sid,("IN_USE","EMPTY_HELD"))
                assert math.isclose(self.glasses[gid].volume_ml,s.volume*self.glasses[gid].capacity_ml,abs_tol=1e-8)
        for rid,r in self.e.robots.items():
            verify(self.full[rid],"worker",rid,("FILLED",));verify(self.empty[rid],"worker",rid,("COLLECTED",))
            assert len(self.full[rid])==r.stock and len(self.empty[rid])<=self.cfg.collection_capacity
            if not self.is_delivery(rid):assert not r.stock
        for t in self.tables.values():
            verify(t.glasses,"table",t.id,("DEPOSITED",));assert t.remaining_capacity is None or t.remaining_capacity>=0
        for kid,ids in self.returned.items():verify(ids,"kitchen",kid,("RETURNED",))
        assert len(seen)==len(set(seen))==len(self.glasses)
