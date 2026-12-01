"""Independent task-selection information channels.

I1 only: peer telemetry is filtered independently of physical occupancy,
task commitment and auction protocol state. A masked value is unknown,
not a zero inventory or a confirmed absence of intent.
"""
from dataclasses import dataclass,replace,asdict

VISIBILITY=("reference","local","hidden")
FIELDS=("pos","stock","target")


@dataclass(frozen=True)
class InformationConfig:
    peer_position: str = "reference"
    peer_stock: str = "reference"
    peer_intent: str = "reference"
    peer_radius: int = 4

    def __post_init__(self):
        for name in ("peer_position","peer_stock","peer_intent"):
            if getattr(self,name) not in VISIBILITY:raise ValueError(f"{name} must be reference/local/hidden")
        if type(self.peer_radius) is not int or self.peer_radius<0:
            raise ValueError("peer_radius must be a nonnegative integer")

    @property
    def restricted(self):
        return any(getattr(self,n)!="reference" for n in ("peer_position","peer_stock","peer_intent"))

    def to_dict(self):return asdict(self)


# Immutable named conditions. Each ablation is relative to I0, not cumulative.
I1_PRESETS={
    "I0":InformationConfig(),
    "I1-position":InformationConfig(peer_position="hidden"),
    "I1-stock":InformationConfig(peer_stock="hidden"),
    "I1-intent":InformationConfig(peer_intent="hidden"),
    "I1-stock-intent":InformationConfig(peer_stock="hidden",peer_intent="hidden"),
    "I1-local":InformationConfig(peer_position="local",peer_stock="local",peer_intent="local"),
}


def mask_peers(peers,self_peer,config):
    """Filter the reference observation; never add a record not already visible."""
    if not config.restricted:return tuple(peers)
    result=[]
    modes=dict(pos=config.peer_position,stock=config.peer_stock,target=config.peer_intent)
    for p in peers:
        if p.id==self_peer.id:
            result.append(p)
            continue
        within=(p.pos is not None and
                abs(p.pos[0]-self_peer.pos[0])+abs(p.pos[1]-self_peer.pos[1])<=config.peer_radius)
        known=tuple(f for f in FIELDS if modes[f]=="reference" or (modes[f]=="local" and within))
        result.append(replace(p,**{f:None for f in FIELDS if f not in known},known_fields=known))
    return tuple(result)


def earmarked_units(peers,self_id,site_id):
    """Conservative known contribution, not an assertion that unknown stock is zero."""
    return sum(p.stock for p in peers if p.id!=self_id and p.target==site_id and p.stock is not None)
