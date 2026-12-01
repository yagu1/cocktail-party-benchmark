"""Spatial information boundary: environment sensing, per-worker belief and planning.

The environment owns geometry. A WorkerMap receives immutable sensor packets,
never a Grid or an engine reference. Unknown cells are not treated as free.
Known bounds and exact self-localization are explicit simplifying assumptions.
"""
from dataclasses import dataclass, asdict
from .model import Grid, SiteView, Peer, Observation

MAP_MODES=("oracle","known_static","local","mapping")
WP_PREFIX="WP:"


def waypoint(pos):
    return f"WP:{pos[0]}:{pos[1]}"


def parse_waypoint(value):
    if not isinstance(value,str) or not value.startswith(WP_PREFIX):return None
    try:
        _,x,y=value.split(":")
        p=(int(x),int(y))
        return p if waypoint(p)==value else None
    except ValueError:return None


def neighbors(p,w,h):
    x,y=p
    return tuple((a,b) for a,b in ((x+1,y),(x,y+1),(x-1,y),(x,y-1))
                 if 0<=a<w and 0<=b<h)


@dataclass(frozen=True)
class SensorPacket:
    tick: int
    position: tuple
    cells: tuple        # (position, static_blocked)
    dynamic: tuple      # (id, position, kind)
    sites: tuple        # SiteView, only currently sensed sites
    peers: tuple        # Peer, only currently sensed peers
    ports: tuple        # (kitchen ID, visible counter position)


@dataclass(frozen=True)
class EnvironmentMap:
    width: int
    height: int
    static_blocked: frozenset

    def sense(self,engine,rid,radius):
        """Ideal Manhattan range sensor (no occlusion/no noise)."""
        r=engine.robots[rid]
        x,y=r.pos
        visible={(a,b) for a in range(max(0,x-radius),min(self.width,x+radius+1))
                       for b in range(max(0,y-radius),min(self.height,y+radius+1))
                       if abs(a-x)+abs(b-y)<=radius}
        return self._packet(engine,rid,visible)

    def oracle(self,engine,rid):
        return self._packet(engine,rid,{(x,y) for x in range(self.width) for y in range(self.height)})

    def _packet(self,e,rid,visible):
        c=e.cfg
        sites=tuple(SiteView(s.id,s.pos,len(s.queue),e.tick,rid,float(len(s.queue)),
                             c.lambda_est if c.profile=="bl" else 0.)
                    for s in e.sites.values() if s.pos in visible)
        peers=tuple(e._peer(r) for r in e.robots.values() if r.pos in visible)
        dynamic=tuple((s.id,s.pos,"guest") for s in e.sites.values()
                      if c.profile=="b0" and s.pos in visible)
        dynamic+=tuple((p.id,p.pos,"worker") for p in peers if p.id!=rid)
        ports=tuple((kid,p) for kid,ps in e.robot_ports.items() for p in ps if p in visible)
        return SensorPacket(e.tick,e.robots[rid].pos,
                            tuple((p,p in self.static_blocked) for p in sorted(visible)),
                            dynamic,sites,peers,ports)

    def snapshot(self,e):
        return {"width":self.width,"height":self.height,
                "static_blocked":sorted(self.static_blocked),
                "dynamic":[{"id":s.id,"pos":s.pos,"kind":"guest"} for s in e.sites.values() if e.cfg.profile=="b0"]
                          +[{"id":r.id,"pos":r.pos,"kind":"worker"} for r in e.robots.values()],
                "kitchen_ports":{kid:list(ps) for kid,ps in e.robot_ports.items()},
                "sites":[{"id":s.id,"pos":s.pos,"count":len(s.queue)} for s in e.sites.values()]}


class WorkerMap:
    """Individual static, dynamic and semantic layers. No shared mutable map."""
    def __init__(self,width,height,mode="mapping",static_prior=()):
        if mode not in MAP_MODES:raise ValueError("unknown map mode")
        self.width=width;self.height=height;self.mode=mode
        self.static={}  # pos -> (blocked, last observed tick or None for prior)
        if mode=="known_static":
            blocked=set(static_prior)
            self.static={(x,y):((x,y) in blocked,None) for x in range(width) for y in range(height)}
        self.observed=set()
        self.visible=set()
        self.dynamic={}
        self.sites={}
        self.peers=()
        self.ports={}
        self.tick=0
        self.position=None

    def ingest(self,packet):
        self.tick=packet.tick;self.position=packet.position
        self.visible={p for p,_ in packet.cells}
        if self.mode=="local":
            self.static.clear();self.observed.clear();self.sites.clear();self.ports.clear()
        for p,b in packet.cells:self.static[p]=(b,packet.tick)
        self.observed.update(self.visible)
        # Dynamic occupancy is current sensor data, never permanent static obstacles.
        self.dynamic={oid:{"id":oid,"pos":p,"kind":k,"observed_tick":packet.tick}
                      for oid,p,k in packet.dynamic}
        seen={s.id:s for s in packet.sites}
        # A previously seen guest at a now-observed empty location is lost.
        # Do not use the true new position; retain only last observed records elsewhere.
        for oid,s in list(self.sites.items()):
            if s.pos in self.visible and oid not in seen:del self.sites[oid]
        self.sites.update(seen)
        self.peers=packet.peers
        for kid,p in packet.ports:self.ports.setdefault(kid,set()).add(p)

    def grid(self,include_dynamic=True):
        free={p for p,(b,t) in self.static.items() if not b}
        blocked={(x,y) for x in range(self.width) for y in range(self.height)}-free
        if include_dynamic:blocked.update(d["pos"] for d in self.dynamic.values())
        blocked.discard(self.position)
        return Grid(self.width,self.height,blocked)

    def goals(self,profile):
        g=self.grid()
        result={sid:(tuple(g.neighbors(s.pos)) if profile=="b0" else
                     ((s.pos,) if s.pos not in g.blocked else ()))
                for sid,s in self.sites.items()}
        result["HOME"]=tuple(sorted({p for ps in self.ports.values() for p in ps if p not in g.blocked}))
        return result

    def frontiers(self,dist=None):
        """Reachable known-free cells adjoining unobserved cells."""
        if dist is None:dist=self.grid().paths(self.position)[0]
        rows=[{"id":waypoint(p),"pos":p,"distance":d}
              for p,d in dist.items() if d>0 and any(q not in self.observed for q in neighbors(p,self.width,self.height))]
        return sorted(rows,key=lambda x:(x["distance"],x["pos"]))

    def target_goals(self,target,profile):
        p=parse_waypoint(target)
        if p is not None:
            return (p,) if p in self.static and not self.static[p][0] and p not in self.grid().blocked else ()
        return self.goals(profile).get(target,())

    def snapshot(self,dist=None):
        return {"mode":self.mode,"tick":self.tick,"width":self.width,"height":self.height,
                "position":self.position,"visible":sorted(self.visible),
                "observed":sorted(self.observed),
                "static":[{"pos":p,"blocked":b,"observed_tick":t} for p,(b,t) in sorted(self.static.items())],
                "dynamic":list(self.dynamic.values()),
                "sites":[asdict(s) for s in self.sites.values()],
                "kitchen_ports":{kid:sorted(ps) for kid,ps in self.ports.items()},
                "frontiers":self.frontiers(dist),
                "known_fraction":len(self.static)/(self.width*self.height),
                "observed_fraction":len(self.observed)/(self.width*self.height)}

    def observation(self,r,profile,tick,rate,dt,speed):
        g=self.grid()
        dist=g.paths(r.pos)[0]
        goals=self.goals(profile)
        ds={k:min(dist[p] for p in ps if p in dist) for k,ps in goals.items() if any(p in dist for p in ps)}
        home_map={}
        for p in goals["HOME"]:
            for q,v in g.paths(p)[0].items():home_map[q]=min(v,home_map.get(q,v))
        hd={k:min(home_map[p] for p in ps if p in home_map) for k,ps in goals.items() if any(p in home_map for p in ps)}
        views=tuple(SiteView(s.id,s.pos,s.count,s.observed_tick,s.source,
                         s.count+(max(0,tick-s.observed_tick)*rate*dt if profile=="bl" else 0.),
                         rate if profile=="bl" else 0.) for s in self.sites.values())
        return Observation(tick,Peer(r.id,r.pos,r.stock,r.target),r.capacity,r.delivered_trip,r.last_site,
                           views,self.peers,{k:v for k,v in ds.items() if k!="HOME"},hd,ds.get("HOME"),
                           speed,profile,self.snapshot(dist))
