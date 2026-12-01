"""Public administrative facade shared by B-L, B0 and B0-mobile."""
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from .model import Config
from .engine import Engine
from .normalized import Normalized
from .recent import AuctionNormalized
from .connected import Reserved, ReservedAuction, POLICIES
from .mobile import Mobile, MobileAuction, MobileReserved, MobileReservedAuction, HumanConfig


class SimulationSession:
    def __init__(self,cfg=None,*,profile=None,planner="legacy",policy=None,
                 human=None,idle_mode="legacy",patrol_period_s=2.,status_dir=None,
                 worker_specs=None,worker_decisions=None):
        self.cfg=cfg or Config()
        self.profile=profile or self.cfg.profile
        self.planner=planner
        self.policy=policy or self.cfg.policy
        self.human=human if isinstance(human,HumanConfig) else HumanConfig(**(human or {}))
        self.idle_mode=idle_mode
        self.patrol_period_s=patrol_period_s
        self.status_root=Path(status_dir) if status_dir is not None else None
        self.worker_specs=worker_specs
        self.worker_decisions=worker_decisions
        self.engine=self._new_engine(self.cfg)
        self.cfg=self.engine.cfg if self.planner=="legacy" else self.cfg

    def _new_engine(self,cfg):
        if self.profile not in ("bl","b0","b0_mobile"):raise ValueError("profile must be bl, b0 or b0_mobile")
        cfg=replace(cfg,profile="b0" if self.profile=="b0_mobile" else self.profile)
        if self.planner=="legacy":
            if self.profile=="b0_mobile":raise ValueError("b0_mobile requires astar or upstream_st_astar")
            e=Engine(replace(cfg,policy=self.policy))
        else:
            if self.planner not in ("astar","upstream_st_astar") or self.policy not in POLICIES:
                raise ValueError("unknown planner or normalized policy")
            if cfg.map_mode=="oracle" and cfg.observation!="global":raise ValueError("normalized oracle engine requires global observation")
            if cfg.map_mode!="oracle" and (self.planner!="astar" or self.policy not in ("nearest","gr","gric")):
                raise ValueError("non-oracle maps require astar and nearest/gr/gric")
            auction=self.policy.endswith("_adapt")
            reserved=self.planner=="upstream_st_astar"
            if self.profile=="b0_mobile":
                cls=(MobileReservedAuction if auction else MobileReserved) if reserved else (MobileAuction if auction else Mobile)
                e=cls(cfg,self.policy,human=self.human,idle_mode=self.idle_mode,patrol_period_s=self.patrol_period_s)
            else:
                cls=(ReservedAuction if auction else Reserved) if reserved else (AuctionNormalized if auction else Normalized)
                e=cls(cfg,self.policy)
        try:
            directory=self.status_root/f"run_{uuid4().hex}" if self.status_root is not None else None
            e.enable_status(directory)
            e.configure_workers(self.worker_specs,self.worker_decisions)
        except Exception:
            e.close();raise
        return e

    def get_status(self,kind,object_id=None):
        return self.engine.get_status(kind,object_id)

    def set_status(self,kind,object_id,patch):
        return self.engine.set_status(kind,object_id,patch)

    def get_kitchens(self):
        return self.get_status("kitchen")

    def configure_workers(self,specs=None,decisions=None):
        """Replace worker composition before stepping; retain it across resets."""
        runtime=self.engine.configure_workers(specs,decisions)
        self.worker_specs=specs;self.worker_decisions=decisions
        return runtime.get()

    def get_worker_models(self,worker_id=None):
        self.engine.worker_runtime.finish_tick()
        return self.engine.worker_runtime.get(worker_id)

    def metrics(self):
        result=self.engine.metrics()
        if not self.engine.worker_runtime.all_native() or any(w.spec.body_id is None for w in self.engine.worker_runtime.workers.values()):
            result["decision_control"]="worker_models"
            result["worker_configuration"]=[{"spec":w.snapshot(self.engine.tick)["spec"],"decision":w.decision.describe()}
                                             for w in self.engine.worker_runtime.workers.values()]
        return result

    def get_environment_map(self):
        """Administrative ground truth, not decision input."""
        return self.engine.get_environment_map()

    def get_worker_map(self,worker_id):
        worker=self.engine.worker_runtime.workers[worker_id]
        if worker.spec.body_id is None:
            return {"mode":"reports_only","worker_id":worker_id,"map":None}
        return self.engine.get_worker_map(worker.spec.body_id)

    def get_worker_decisions(self,worker_id,limit=100):
        return self.engine.worker_runtime.decisions(worker_id,limit)

    def submit_command(self,worker_id,destination):
        """Administrative operator command; recipient must explicitly allow operator."""
        from .workers.model import OPERATOR
        return self.engine.worker_runtime.submit_command(OPERATOR,worker_id,destination)

    def reset(self,**config_patch):
        """Start a new run; retain prior on-disk databases in their run directories."""
        cfg=replace(self.cfg,**config_patch)
        old_profile,old_policy=self.profile,self.policy
        if "profile" in config_patch and self.profile!="b0_mobile":self.profile=cfg.profile
        if "policy" in config_patch:self.policy=cfg.policy
        try:
            new=self._new_engine(cfg)
        except Exception:
            self.profile,self.policy=old_profile,old_policy
            raise
        old=self.engine;self.engine=new;self.cfg=cfg;old.close()
        return self.metrics()

    def set_kitchens(self,kitchens):
        """Relocate/resize/add/remove kitchens before the first logical step."""
        if self.engine.tick!=0:raise ValueError("kitchen layout is fixed within a run; use reset to start a new run")
        self.reset(kitchens=kitchens)
        return self.get_kitchens()

    def set_kitchen(self,kitchen_id,**geometry):
        if not geometry or set(geometry)-{"x","y","width","height"}:
            raise ValueError("set x, y, width and/or height")
        specs=list(self.engine.cfg.kitchen_specs)
        index=next((i for i,k in enumerate(specs) if k.id==kitchen_id),None)
        if index is None:raise KeyError(kitchen_id)
        specs[index]=replace(specs[index],**geometry)
        self.set_kitchens(specs)
        return self.get_status("kitchen",kitchen_id)

    def step(self,n=1,actions=None):
        if type(n) is not int or not 1<=n<=10000:raise ValueError("n must be 1..10000")
        if actions is not None and (self.planner!="legacy" or self.policy!="external" or n!=1 or not self.engine.worker_runtime.all_native()):
            raise ValueError("external actions require legacy external policy and n=1")
        for _ in range(min(n,self.engine.cfg.steps-self.engine.tick)):
            self.engine.step(actions)
        return self.metrics()

    def close(self):
        self.engine.close()

    def __enter__(self): return self
    def __exit__(self,*exc): self.close()
