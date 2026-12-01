"""Worker composition and detached decision context.

A Worker is an actor, not a physical body. A nonphysical actor can receive
reports and issue authorized commands through exactly the same interface.
"""
from dataclasses import dataclass, field, asdict
import copy
import re

PHYSICAL_CAPABILITIES=("move","serve","refill","report","command")
CAPABILITIES=frozenset(PHYSICAL_CAPABILITIES)
OPERATOR="operator"


def _strings(value,name):
    if not isinstance(value,(tuple,list)) or any(not isinstance(v,str) or not v for v in value):
        raise ValueError(f"{name} must be a list of nonempty strings")
    if len(set(value))!=len(value):raise ValueError(f"duplicate {name}")
    return tuple(value)


@dataclass(frozen=True)
class WorkerSpec:
    id: str
    body_id: str | None = None
    roles: tuple[str,...] = ()
    capabilities: tuple[str,...] = ()
    command_to: tuple[str,...] = ()
    command_from: tuple[str,...] = ()
    report_to: tuple[str,...] = ()
    report_from: tuple[str,...] = ()

    def __post_init__(self):
        if not isinstance(self.id,str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}",self.id) or self.id==OPERATOR:
            raise ValueError("invalid or reserved worker id")
        if self.body_id is not None and not isinstance(self.body_id,str):
            raise ValueError("body_id must be a robot ID or None")
        for name in ("roles","capabilities","command_to","command_from","report_to","report_from"):
            object.__setattr__(self,name,_strings(getattr(self,name),name))
        if not set(self.capabilities)<=CAPABILITIES:raise ValueError("unknown worker capability")
        if self.body_id is None and set(self.capabilities)&{"move","serve","refill"}:
            raise ValueError("nonphysical worker cannot move, serve or refill")
        if self.command_to and "command" not in self.capabilities:raise ValueError("command authority requires command capability")
        if self.report_to and "report" not in self.capabilities:raise ValueError("report authority requires report capability")

    @classmethod
    def physical(cls,body_id,**kwargs):
        return cls(id=kwargs.pop("id",body_id),body_id=body_id,
                   roles=kwargs.pop("roles",("delivery",)),
                   capabilities=kwargs.pop("capabilities",PHYSICAL_CAPABILITIES),**kwargs)


@dataclass
class SelfState:
    body_id: str | None
    position: tuple[int,int] | None = None
    status: str = "idle"
    target: str | None = None
    tick: int = 0


@dataclass
class DemandModel:
    # These are observed estimates, not the environment demand ledger.
    records: list[dict] = field(default_factory=list)


@dataclass
class ResourceModel:
    own: dict = field(default_factory=dict)
    peers: list[dict] = field(default_factory=list)


@dataclass
class ObservationModel:
    mode: str = "reports_only"
    record: dict = field(default_factory=dict)


@dataclass
class CommunicationModel:
    reports: dict = field(default_factory=dict)
    commands: list[dict] = field(default_factory=list)


@dataclass
class ActionModel:
    allowed: tuple[str,...] = ("WAIT",)

    def update(self,observation,capabilities):
        allowed=["WAIT"]
        if "move" in capabilities:
            threshold=observation.get("refill_threshold")
            stock=observation.get("robot",{}).get("stock",0)
            circ=observation.get("circulation")
            if (circ is not None and circ["needs_home"]) or (circ is None and threshold is not None and stock<=threshold):
                if "refill" in capabilities and observation.get("home_distance") is not None:allowed.append("HOME")
                self.allowed=tuple(allowed);return
            allowed.extend(q['id'] for q in (observation.get('spatial') or {}).get('frontiers',[]))
            allowed.extend(q['id'] for q in (observation.get('discovery') or {}).get('active_candidates',[]))
            if circ is None and threshold is None and "refill" in capabilities and observation.get("home_distance") is not None:
                allowed.append("HOME")
            if "serve" in capabilities and observation.get("robot",{}).get("stock",0)>0:
                # Only use known site records; prior/unobserved demand is not a confirmed zero.
                allowed.extend(s["id"] for s in observation.get("sites",[])
                               if s.get("source") not in ("prior","unknown") and (s.get("count") or 0)>0
                               and s["id"] in observation.get("distances",{}))
        self.allowed=tuple(dict.fromkeys(allowed))


@dataclass(frozen=True)
class DecisionContext:
    worker_id: str
    tick: int
    phase: str
    roles: tuple[str,...]
    capabilities: tuple[str,...]
    authority: dict
    self_state: dict
    demand: list[dict]
    resource: dict
    observation: dict
    reports: dict
    commands: list[dict]
    allowed_actions: tuple[str,...]

    def as_dict(self):
        return asdict(self)


@dataclass
class WorkerModel:
    spec: WorkerSpec
    decision: object
    storage: object
    self_state: SelfState = field(init=False)
    demand: DemandModel = field(default_factory=DemandModel)
    resource: ResourceModel = field(default_factory=ResourceModel)
    observation: ObservationModel = field(default_factory=ObservationModel)
    communication: CommunicationModel = field(default_factory=CommunicationModel)
    action: ActionModel = field(default_factory=ActionModel)
    spatial: object | None = None  # individual WorkerMap, never EnvironmentMap

    def __post_init__(self):
        self.self_state=SelfState(self.spec.body_id,status="idle" if self.spec.body_id else "coordinating")
        if self.spec.body_id is None:self.resource.own={"capacity":0,"stock":0}

    def context(self,tick,phase):
        # No simulator, database connection, body reference or live mutable data is passed.
        return copy.deepcopy(DecisionContext(self.spec.id,tick,phase,self.spec.roles,
            self.spec.capabilities,
            {k:getattr(self.spec,k) for k in ("command_to","command_from","report_to","report_from")},
            asdict(self.self_state),self.demand.records,asdict(self.resource),
            self.observation.record,self.communication.reports,self.communication.commands,
            self.action.allowed))

    def snapshot(self,tick):
        context=self.context(tick,"status").as_dict()
        return {"spec":asdict(self.spec),"decision":self.decision.describe(),"context":context}
