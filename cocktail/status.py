"""Administrative, per-object SQLite status snapshots.

Live engine objects remain authoritative. This store is not a worker observation
database and must never be passed to a decision policy.
"""
from dataclasses import asdict
from pathlib import Path
import json
import math
import sqlite3

KINDS=("kitchen","worker","guest","table","glass","beverage")


class StatusRegistry:
    def __init__(self, engine, directory=None):
        self.engine=engine
        self.directory=Path(directory) if directory is not None else None
        self.connections={}
        self.annotations={}
        if self.directory is not None:
            self.directory.mkdir(parents=True,exist_ok=True)
            if any(self.directory.iterdir()):
                raise ValueError("status directory must be empty")
        try:
            self.sync()
        except Exception:
            self.close()
            raise

    def _ensure(self,key):
        if key in self.connections:return
        kind,oid=key
        path=str(self.directory/f'{kind}_{oid}.sqlite3') if self.directory is not None else ':memory:'
        conn=sqlite3.connect(path,check_same_thread=False)
        self.connections[key]=conn;self.annotations[key]={'label':oid,'metadata':{}}
        conn.execute('CREATE TABLE status (id TEXT PRIMARY KEY, kind TEXT NOT NULL, tick INTEGER NOT NULL, payload TEXT NOT NULL)')
        conn.execute('CREATE TABLE changes (seq INTEGER PRIMARY KEY AUTOINCREMENT, tick INTEGER NOT NULL, patch TEXT NOT NULL)')

    def _objects(self):
        e=self.engine
        kitchens={x["id"]:x for x in e.kitchen_statuses()}
        for kid,k in kitchens.items():
            ports=set(map(tuple,k["robot_access"]))
            public=set(map(tuple,k["guest_access"]))
            k["robots_at_counter"]=[r.id for r in e.robots.values() if r.pos in ports]
            k["guests_at_counter"]=[s.id for s in e.sites.values() if e.cfg.profile=="b0" and s.pos in public]
        workers={}
        for rid,r in e.robots.items():
            busy=rid in getattr(e,"busy",{})
            if e._observing(rid) or (e.observation_tasks is not None and rid in e.observation_tasks.visit_remaining): status="observing"
            elif e._active_observation(r.target):status="moving_to_observe"
            elif busy: status="loading" if r.target=="HOME" else "serving"
            elif r.target is not None: status="at_destination" if r.pos in e.goals.get(r.target,()) else "moving"
            elif rid in getattr(e,"idle_goals",{}): status="patrolling"
            else: status="idle"
            workers[rid]=dict(asdict(r),position=r.pos,status=status,
                              busy=busy,remaining_operation_ticks=getattr(e,"busy",{}).get(rid,[0])[0],
                              reserved_path=getattr(e,"paths",{}).get(rid,[]))
        guests={}
        for gid,s in e.sites.items():
            mobile=getattr(e,"people",{}).get(gid)
            row={"id":gid,"position":s.pos,"pos":s.pos,
                 "object_type":"demand_site" if e.cfg.profile=="bl" else "guest",
                 "status":"waiting" if s.queue else ("idle" if e.cfg.profile=="bl" else "drinking"),
                 "volume":s.volume if e.cfg.profile=="b0" else None,
                 "rate":s.rate if e.cfg.profile=="bl" else None,
                 "pending":len(s.queue),"requests":list(s.queue)}
            if mobile is not None:
                row.update(asdict(mobile));row["status"]=mobile.drink
            guests[gid]=row
        result={"kitchen":kitchens,"worker":workers,"guest":guests}
        if e.circulation is not None:
            c=e.circulation
            for rid,row in workers.items():row.update({k:v for k,v in c.worker_state(rid).items() if not k.startswith("observed_")})
            for gid,row in guests.items():row.update(c.guest_state(gid))
            for kid,row in kitchens.items():row["returned_glass_ids"]=list(c.returned[kid]);row["returned_glasses"]=len(c.returned[kid])
            result.update(table={t.id:c.table_state(t) for t in c.tables.values()},glass={g.id:c.glass_state(g) for g in c.glasses.values()},beverage={b.id:asdict(b) for b in c.types.values()})
        return result

    def sync(self):
        for kind,rows in self._objects().items():
            for oid,payload in rows.items():
                key=(kind,oid)
                self._ensure(key)
                payload={**payload,**self.annotations[key],"kind":kind,"tick":self.engine.tick}
                conn=self.connections[key]
                with conn:
                    conn.execute("INSERT OR REPLACE INTO status VALUES (?,?,?,?)",
                                 (oid,kind,self.engine.tick,json.dumps(payload,allow_nan=False)))

    def get(self,kind,object_id=None):
        if kind not in KINDS: raise KeyError(kind)
        if object_id is None:
            return [self.get(kind,oid) for k,oid in self.connections if k==kind]
        conn=self.connections[(kind,object_id)]
        return json.loads(conn.execute("SELECT payload FROM status WHERE id=?",(object_id,)).fetchone()[0])

    def set(self,kind,object_id,patch):
        """Validated administrative mutation, never arbitrary database overwrite."""
        key=(kind,object_id)
        if key not in self.connections: raise KeyError(key)
        if not isinstance(patch,dict) or not patch: raise ValueError("nonempty object patch required")
        allowed={"label","metadata"} | ({"stock"} if kind=="worker" else
                 ({"volume","rate"} if kind=="guest" else set()))
        unknown=set(patch)-allowed
        if unknown: raise ValueError(f"read-only or unknown fields: {sorted(unknown)}; use layout configuration for kitchen geometry")
        if "label" in patch and (not isinstance(patch["label"],str) or len(patch["label"])>256):
            raise ValueError("label must be a string of at most 256 characters")
        if "metadata" in patch and not isinstance(patch["metadata"],dict):
            raise ValueError("metadata must be an object")
        serialized=json.dumps(patch,allow_nan=False)
        e=self.engine
        state_fields=set(patch)-{"label","metadata"}
        if state_fields and e.circulation is not None:raise ValueError("circulation physical state is ledger-managed; use initial config")
        if state_fields and e.tick!=0: raise ValueError("physical initial-condition setters require tick 0")
        if "stock" in patch:
            r=e.robots[object_id];v=patch["stock"]
            if type(v) is not int or not 0<=v<=r.capacity or r.target is not None:
                raise ValueError("stock must be an integer within idle worker capacity")
        if "volume" in patch:
            s=e.sites[object_id];v=patch["volume"]
            if e.cfg.profile!="b0" or type(v) not in (float,int) or not math.isfinite(v) or not 0<v<=1 or s.queue:
                raise ValueError("volume requires an unqueued B0 guest and 0 < volume <= 1")
        if "rate" in patch:
            v=patch["rate"]
            if e.cfg.profile!="bl" or type(v) not in (float,int) or not math.isfinite(v) or v<0:
                raise ValueError("rate requires a B-L demand site and finite nonnegative value")
        if "stock" in patch:
            r.stock=patch["stock"];r.delivered_trip=r.capacity-r.stock
        if "volume" in patch: e.sites[object_id].volume=float(patch["volume"])
        if "rate" in patch: e.sites[object_id].rate=float(patch["rate"])
        for field in ("label","metadata"):
            if field in patch: self.annotations[key][field]=json.loads(json.dumps(patch[field]))
        if state_fields:
            e._sense();e.check()
        with self.connections[key] as conn:
            conn.execute("INSERT INTO changes(tick,patch) VALUES (?,?)",(e.tick,serialized))
        self.sync()
        return self.get(kind,object_id)

    def close(self):
        for conn in self.connections.values():conn.close()
        self.connections.clear()
