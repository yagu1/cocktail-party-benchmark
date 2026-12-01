"""Interchangeable decision implementations; no environment mutation."""
from dataclasses import dataclass
from typing import Protocol, Callable
import json
from .model import DecisionContext

WAIT="WAIT"
HOME="HOME"


@dataclass(frozen=True)
class Command:
    recipient: str
    destination: str

    def __post_init__(self):
        if not isinstance(self.recipient,str) or not self.recipient or not isinstance(self.destination,str) or not self.destination:
            raise ValueError("command requires a recipient and destination")


@dataclass(frozen=True)
class DecisionProposal:
    destination: str = WAIT
    commands: tuple[Command,...] = ()
    raw_response: str | None = None
    prompt: str | None = None

    def __post_init__(self):
        if not isinstance(self.destination,str) or not self.destination:raise ValueError("destination must be a string")
        if not isinstance(self.commands,(tuple,list)) or any(not isinstance(c,Command) for c in self.commands):
            raise ValueError("commands must contain Command objects")
        object.__setattr__(self,"commands",tuple(self.commands))

    @classmethod
    def parse(cls,value):
        if isinstance(value,cls):return value
        if isinstance(value,str):return cls(destination=value)
        if not isinstance(value,dict) or set(value)-{"destination","commands"}:
            raise ValueError("expected destination/commands proposal")
        commands=value.get("commands",[])
        if not isinstance(commands,list):raise ValueError("commands must be a list")
        return cls(value.get("destination",WAIT),tuple(Command(**c) for c in commands))


class DecisionModel(Protocol):
    def decide(self,context:DecisionContext)->DecisionProposal: ...
    def describe(self)->dict: ...


class NativeAlgorithmDecision:
    """Explicit adapter marker for the engine's existing verified algorithm.

    Token/auction protocols are not pure destination selectors. They retain
    their native implementation, including reservations and handovers.
    """
    def __init__(self,name="reference"):self.name=name
    def decide(self,context):
        raise RuntimeError("native algorithm must be delegated by the engine adapter")
    def describe(self):return {"type":"native","name":self.name}


class CommandDecision:
    def decide(self,context):
        if not context.commands:return DecisionProposal()
        # The runtime has checked sender authority and logical delivery time.
        return DecisionProposal(context.commands[-1]["destination"])
    def describe(self):return {"type":"command"}


def _nearest(context):
    if HOME in context.allowed_actions and (context.resource["own"].get("needs_home") or context.resource["own"].get("stock",0)<=(context.observation.get("refill_threshold") or 0)):
        return DecisionProposal(HOME)
    ds=context.observation.get("distances",{})
    visits=[q for q in (context.observation.get("discovery") or {}).get("active_candidates",[]) if q["id"] in context.allowed_actions]
    if visits:return DecisionProposal(min(visits,key=lambda q:(q["distance"],q["id"]))["id"])
    targets=[a for a in context.allowed_actions if a in ds and not a.startswith("OBS:")]
    if targets:return DecisionProposal(min(targets,key=lambda a:(ds[a],a)))
    frontiers=[q for q in (context.observation.get("spatial") or {}).get("frontiers",[]) if q["id"] in context.allowed_actions]
    return DecisionProposal(frontiers[0]["id"] if frontiers else WAIT)


def _greedy_coordinator(context):
    commands=[];claimed=set()
    # This reference controller only sees explicitly received reports.
    for wid in sorted(context.authority["command_to"]):
        report=context.reports.get(wid)
        if report is None:continue
        state=report["self_state"]
        if state.get("target") is not None or state.get("status") not in ("idle","patrolling"):continue
        actions=report["allowed_actions"]
        ds=report["observation"].get("distances",{})
        stock=report["resource"]["own"].get("stock",0)
        candidates=[a for a in actions if a not in (HOME,WAIT) and a not in claimed and a in ds]
        frontiers=[q for q in (report["observation"].get("spatial") or {}).get("frontiers",[]) if q["id"] in actions and q["id"] not in claimed]
        target=HOME if stock<=(report["observation"].get("refill_threshold") or 0) and HOME in actions else (min(candidates,key=lambda a:(ds[a],a)) if candidates else (frontiers[0]["id"] if frontiers else WAIT))
        if target not in (HOME,WAIT):claimed.add(target)
        commands.append(Command(wid,target))
    return DecisionProposal(commands=tuple(commands))


class AlgorithmDecision:
    def __init__(self,name="nearest",algorithm:Callable | None=None):
        if algorithm is None and name not in ("nearest","greedy_coordinator"):
            raise ValueError("unknown algorithm; provide an explicit callable")
        if algorithm is not None and not callable(algorithm):raise ValueError("algorithm must be callable")
        self.name=name
        self.algorithm=algorithm if algorithm is not None else {"nearest":_nearest,"greedy_coordinator":_greedy_coordinator}[name]
    def decide(self,context):return DecisionProposal.parse(self.algorithm(context))
    def describe(self):return {"type":"algorithm","name":self.name}


class DecisionFailure(ValueError):
    def __init__(self,message,prompt=None,raw=None):
        super().__init__(message);self.prompt=prompt;self.raw=raw


class LLMDecision:
    """Inject a backend(prompt: str) -> JSON string, e.g. a shared local model.

    Each call contains only one actor's context. Backends are trusted Python
    adapters, not a security sandbox. Backend credentials must stay outside it.
    """
    def __init__(self,backend:Callable[[str],str],model_id="custom"):
        if not callable(backend):raise ValueError("backend must be callable")
        self.backend=backend;self.model_id=model_id
    def describe(self):return {"type":"llm","model_id":self.model_id}
    def decide(self,context):
        prompt=("You are one worker in a service simulation. Use only the supplied context. "
                "Return a JSON object with destination (one allowed_actions value) and commands "
                "(a list of {recipient,destination} for authorized workers). Use WAIT if uncertain. "
                "No other keys or prose.\n"+json.dumps(context.as_dict(),allow_nan=False))
        raw=None
        try:
            raw=self.backend(prompt)
            if not isinstance(raw,str) or len(raw)>65536:raise ValueError("expected bounded JSON string")
            value=json.loads(raw)
            if not isinstance(value,dict):raise ValueError("JSON object required")
            p=DecisionProposal.parse(value)
            return DecisionProposal(p.destination,p.commands,raw,prompt)
        except Exception as exc:
            # Avoid storing arbitrary backend exception text that might contain secrets.
            raise DecisionFailure(type(exc).__name__,prompt,raw[:65536] if isinstance(raw,str) else None) from exc


class CompositeDecision:
    """Task and coordination decisions may use different implementations."""
    def __init__(self,models):
        if not isinstance(models,dict) or not models or set(models)-{"task_selection","coordination"}:
            raise ValueError("supported slots: task_selection, coordination")
        self.models=dict(models)
        if any(isinstance(m,NativeAlgorithmDecision) for k,m in self.models.items() if k!="task_selection"):
            raise ValueError("native algorithm only supports task_selection")
        for m in self.models.values():
            if not callable(getattr(m,"decide",None)) or not callable(getattr(m,"describe",None)):
                raise ValueError("invalid decision model")
    def for_phase(self,phase):return self.models.get(phase)
    def decide(self,context):
        m=self.for_phase(context.phase)
        return m.decide(context) if m is not None else DecisionProposal()
    def describe(self):return {"type":"composite","models":{k:m.describe() for k,m in self.models.items()}}


def decision_from_config(config):
    """JSON-safe built-ins for the administrative API. No executable strings."""
    if isinstance(config,str):config={"type":config}
    if not isinstance(config,dict):raise ValueError("decision configuration must be an object")
    kind=config.get("type")
    if kind=="native" and set(config)<={"type","name"}:return NativeAlgorithmDecision(config.get("name","reference"))
    if kind=="command" and set(config)=={"type"}:return CommandDecision()
    if kind=="algorithm" and set(config)<={"type","name"}:return AlgorithmDecision(config.get("name","nearest"))
    if kind=="composite" and set(config)=={"type","models"} and isinstance(config["models"],dict):
        return CompositeDecision({k:decision_from_config(v) for k,v in config["models"].items()})
    raise ValueError("unsupported decision config; LLM backends require Python injection")
