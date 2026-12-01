"""Adapter between composable workers and the existing execution engines."""
from dataclasses import asdict
from pathlib import Path
import copy
from .model import WorkerModel,WorkerSpec,OPERATOR,PHYSICAL_CAPABILITIES
from .decisions import (NativeAlgorithmDecision,CompositeDecision,DecisionProposal,
                        DecisionFailure,decision_from_config,WAIT)
from .storage import WorkerStore


class WorkerRuntime:
    def __init__(self,engine,specs=None,decisions=None,directory=None):
        self.engine=engine
        self.directory=Path(directory) if directory is not None else None
        self.workers={};self.by_body={};self.pending=[]
        specs=[WorkerSpec.physical(rid,roles=(engine.circulation.roles[rid],) if engine.circulation is not None else ("delivery",)) for rid in engine.robots] if specs is None else [
            s if isinstance(s,WorkerSpec) else WorkerSpec(**s) for s in specs]
        decisions=decisions or {}
        ids={s.id for s in specs}
        bodies=[s.body_id for s in specs if s.body_id is not None]
        if len(ids)!=len(specs) or len(bodies)!=len(set(bodies)) or set(bodies)!=set(engine.robots):
            raise ValueError("unique worker IDs; exactly one actor per physical robot")
        if set(decisions)-ids:raise ValueError("decision specified for unknown worker")
        by_id={s.id:s for s in specs}
        for s in specs:
            for key in ("command_to","report_to","report_from","command_from"):
                refs=set(getattr(s,key))
                if key=="command_from":refs.discard(OPERATOR)
                if refs-ids or s.id in refs:raise ValueError(f"invalid {key} for {s.id}")
            if any(by_id[wid].body_id is None for wid in s.command_to):
                raise ValueError("destination commands require a physical recipient")
        self.native_policy=getattr(engine,"variant",engine.cfg.policy)
        resolved={}
        for s in specs:
            decision=decisions.get(s.id)
            if decision is None:
                if s.body_id is None:raise ValueError("nonphysical worker needs an explicit decision model")
                decision=NativeAlgorithmDecision(self.native_policy)
            if isinstance(decision,(dict,str)):decision=decision_from_config(decision)
            if not callable(getattr(decision,"decide",None)) or not callable(getattr(decision,"describe",None)):
                raise ValueError("invalid decision model")
            task=self._phase(decision,"task_selection")
            if isinstance(task,NativeAlgorithmDecision):
                if s.body_id is None or not {"move","serve","refill"}<=set(s.capabilities):
                    raise ValueError("native algorithm needs a fully capable physical worker")
                if task.name not in ("reference",self.native_policy):
                    raise ValueError("native algorithm must match the engine's configured policy")
            if s.body_id is not None and self.native_policy in ("token","token_swap","cbaa_adapt","acalm_adapt") and not isinstance(task,NativeAlgorithmDecision):
                raise ValueError("custom task decisions require nearest/gr/gric execution; native token/auction retain their commitment protocol")
            if s.body_id is None and isinstance(self._phase(decision,"coordination"),NativeAlgorithmDecision):
                raise ValueError("nonphysical worker cannot run native body policy")
            resolved[s.id]=decision
        if self.directory is not None:self.directory.mkdir(parents=True,exist_ok=False)
        try:
            for s in specs:
                store=WorkerStore(self.directory/f"{s.id}.sqlite3" if self.directory is not None else ":memory:")
                w=WorkerModel(s,resolved[s.id],store,spatial=engine.worker_maps.get(s.body_id))
                self.workers[s.id]=w
                if s.body_id is not None:self.by_body[s.body_id]=w
            self.finish_tick()
        except Exception:
            self.close();raise

    @staticmethod
    def _phase(decision,phase):
        return decision.for_phase(phase) if isinstance(decision,CompositeDecision) else decision

    def uses_native(self,rid):
        return isinstance(self._phase(self.by_body[rid].decision,"task_selection"),NativeAlgorithmDecision)

    def all_native(self):
        return all(self.uses_native(rid) for rid in self.by_body)

    def _observe(self,w):
        e=self.engine
        w.self_state.tick=e.tick
        if w.spec.body_id is None:return
        rid=w.spec.body_id
        raw=e.observation(rid).as_dict()
        # An unobserved site is unknown; legacy count=0 is only a prior placeholder.
        for site in raw["sites"]:
            if site["source"]=="prior":site["count"]=None
        own=raw["robot"]
        w.self_state.position=tuple(own["pos"]);w.self_state.target=own["target"]
        busy=rid in getattr(e,"busy",{})
        w.self_state.status=("loading" if own["target"]=="HOME" else "serving") if busy else (
            "moving" if own["target"] is not None else ("patrolling" if rid in getattr(e,"idle_goals",{}) else "idle"))
        if e._observing(rid) or (e.observation_tasks is not None and rid in e.observation_tasks.visit_remaining):w.self_state.status="observing"
        elif e._active_observation(own["target"]):w.self_state.status="moving_to_observe"
        w.observation.mode=e.cfg.discovery.scope if e.cfg.discovery.enabled else e.cfg.observation
        w.observation.record=raw
        w.demand.records=copy.deepcopy(list(raw["sites"]))
        w.resource.own={"stock":own["stock"],"capacity":raw["capacity"],"delivered_trip":raw["delivered_trip"]}
        if raw.get("circulation"):
            w.resource.own.update({k:v for k,v in raw["circulation"].items() if not k.startswith("observed_")})
        w.resource.peers=copy.deepcopy(list(raw["peers"]))
        w.action.update(raw,w.spec.capabilities)

    def _message(self,sender,recipient,tick,kind,payload):
        msg={"kind":kind,"sender":sender,"recipient":recipient,"tick":tick,**payload}
        if sender in self.workers:self.workers[sender].storage.message(tick,msg)
        self.workers[recipient].storage.message(tick,msg)
        return msg

    def _deliver(self,msg):
        w=self.workers[msg["recipient"]]
        if msg["kind"]=="report":
            w.communication.reports[msg["sender"]]=copy.deepcopy(msg["report"])
        else:w.communication.commands.append(copy.deepcopy(msg))

    def _send_report(self,w,recipient):
        if recipient not in self.workers or w.spec.id not in self.workers[recipient].spec.report_from:return
        report=w.context(self.engine.tick,"report").as_dict()
        # Do not recursively forward other actors' inboxes or reports.
        report.pop("reports");report.pop("commands")
        msg=self._message(w.spec.id,recipient,self.engine.tick,"report",{"report":report})
        self._deliver(msg)

    def submit_command(self,sender,recipient,destination,*,delivery_tick=None):
        if recipient not in self.workers:raise KeyError(recipient)
        target=self.workers[recipient]
        if target.spec.body_id is None:raise ValueError("commands need a physical recipient")
        if sender not in target.spec.command_from:raise ValueError("recipient does not authorize sender")
        if sender!=OPERATOR:
            if sender not in self.workers:raise ValueError("unknown sender")
            source=self.workers[sender].spec
            if "command" not in source.capabilities or recipient not in source.command_to:
                raise ValueError("sender is not authorized for recipient")
        if not isinstance(destination,str) or not destination or len(destination)>128:
            raise ValueError("invalid destination")
        tick=self.engine.tick if delivery_tick is None else delivery_tick
        msg=self._message(sender,recipient,self.engine.tick,"command",{"destination":destination,"delivery_tick":tick})
        if tick==self.engine.tick:self._deliver(msg)
        else:self.pending.append(msg)
        return copy.deepcopy(msg)

    def begin_tick(self):
        tick=self.engine.tick
        for w in self.workers.values():
            w.communication.commands=[m for m in w.communication.commands if m["delivery_tick"]==tick]
            # This version uses ideal, one-tick reports, not persistent remote truth.
            w.communication.reports.clear()
            self._observe(w)
        ready=[m for m in self.pending if m["delivery_tick"]==tick]
        self.pending=[m for m in self.pending if m["delivery_tick"]>tick]
        for m in ready:self._deliver(m)
        for w in self.workers.values():
            if w.spec.body_id is not None:
                for recipient in w.spec.report_to:self._send_report(w,recipient)
        # Fixed logical epoch: reports first, all coordination second, body decisions third.
        # Coordination commands can be delivered in this epoch; body-issued commands next tick.
        for w in self.workers.values():
            if w.spec.body_id is None or (isinstance(w.decision,CompositeDecision) and w.decision.for_phase("coordination") is not None):
                self._decide(w,"coordination")

    def _decide(self,w,phase):
        tick=self.engine.tick
        context=w.context(tick,phase)
        audit_context=context.as_dict()
        model=self._phase(w.decision,phase)
        try:
            proposal=model.decide(context) if model is not None else DecisionProposal()
            proposal=DecisionProposal.parse(proposal)
            if len(proposal.commands)>len(self.workers):raise ValueError("too many commands")
        except Exception as exc:
            w.storage.decision(tick,phase,{"context":audit_context,"accepted":False,"destination":WAIT,
                "reason":type(exc).__name__,"prompt":getattr(exc,"prompt",None),"raw_response":getattr(exc,"raw",None)})
            return WAIT
        reasons=[];target=proposal.destination
        if phase=="coordination" and target!=WAIT:
            reasons.append("coordination phase cannot move a body");target=WAIT
        elif target not in w.action.allowed:
            reasons.append("destination not in allowed actions");target=WAIT
        # Commands are independently checked; an invalid destination cannot bypass the executor.
        command_results=[]
        for cmd in proposal.commands:
            try:
                msg=self.submit_command(w.spec.id,cmd.recipient,cmd.destination,
                    delivery_tick=tick if phase=="coordination" else tick+1)
                command_results.append({"command":asdict(cmd),"accepted":True,"message":msg})
            except (KeyError,ValueError) as exc:
                command_results.append({"command":asdict(cmd),"accepted":False,"reason":str(exc)})
                reasons.append("command rejected")
        w.storage.decision(tick,phase,{"context":audit_context,"accepted":not reasons,
            "proposed_destination":proposal.destination,"destination":target,"reasons":reasons,
            "commands":command_results,"prompt":proposal.prompt,"raw_response":proposal.raw_response})
        return target

    def choose(self,rid):
        w=self.by_body[rid];self._observe(w)
        return self._decide(w,"task_selection")

    def record_native(self,rid,target):
        w=self.by_body[rid]
        # Reference policy has already run. Log actual target, not a fabricated proposal.
        w.storage.decision(self.engine.tick,"task_selection",{"native":self.native_policy,"destination":target or WAIT})

    def finish_tick(self):
        for w in self.workers.values():
            self._observe(w)
            w.storage.snapshot(self.engine.tick,w.snapshot(self.engine.tick))

    def get(self,worker_id=None):
        if worker_id is None:return [w.storage.get() for w in self.workers.values()]
        return self.workers[worker_id].storage.get()

    def decisions(self,worker_id,limit=100):return self.workers[worker_id].storage.decisions(limit)
    def close(self):
        for w in self.workers.values():w.storage.close()
        self.workers.clear();self.by_body.clear()
