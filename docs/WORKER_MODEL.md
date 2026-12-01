# Composable Worker Model

A Worker is a decision actor. A physical Robot is an optional embodiment, not a subclass of Worker. One actor controls each existing physical robot; additional nonphysical coordinators are allowed. Worker ID and physical body ID may differ. All actors share the same composed state and interfaces.

```text
Environment (true demand, resources, geometry, clock, execution)
       | scoped observation / authorized messages / action validation
WorkerModel
  has SelfState, DemandModel, ResourceModel, ObservationModel
  has CommunicationModel, ActionModel, WorkerStore
  has WorkerSpec (capability, role, authority)
  has DecisionModel (Command / Algorithm / LLM / Composite / native adapter)
```

The environment owns actual demand, inventory and physical transitions. Worker DemandModel contains observed estimates, ResourceModel contains own resources and observed peer states, and CommunicationModel contains received reports and commands. These are not aliases of the administrative StatusRegistry. Unknown legacy records (`source=prior`) expose null observed count, not confirmed zero; the prior estimate remains visible. Existing observation and routing assumptions (including exact occupancy for motion) remain unchanged. Python callbacks are trusted code, not a security sandbox.

## Actor configuration

```python
from cocktail.model import Config
from cocktail.session import SimulationSession
from cocktail.workers import WorkerSpec, CommandDecision, AlgorithmDecision

specs = [
    WorkerSpec.physical("R001", command_from=("C001",), report_to=("C001",)),
    WorkerSpec.physical("R002", command_from=("C001",), report_to=("C001",)),
    WorkerSpec("C001", roles=("coordinator",), capabilities=("command",),
               command_to=("R001","R002"), report_from=("R001","R002")),
]
decisions = {"R001": CommandDecision(), "R002": CommandDecision(),
             "C001": AlgorithmDecision("greedy_coordinator")}
cfg = Config(profile="b0", robots=2, guests=8, capacity=3, steps=120,
             dt=.5, drink_time=10, observation="global")
with SimulationSession(cfg, profile="b0_mobile", planner="astar",
                       worker_specs=specs, worker_decisions=decisions,
                       status_dir="runs/actors") as sim:
    print(sim.step(120))
    print(sim.get_worker_models("C001"))
    print(sim.get_worker_decisions("R001"))
```

No explicit specs/decisions: one physical worker per robot with NativeAlgorithmDecision delegating to the configured original algorithm. All seven reference policies retain their existing semantics (including token ownership and auction consensus). Raw Engine/CLI runs remain reference paths unless configure_workers() is explicitly called. The new pure custom decision paths (including command and LLM) use legacy Engine or normalized nearest/gr/gric execution; they cannot replace the native token/auction task selector because doing so would silently bypass its commitment protocol. Native remains a compatibility adapter, not yet a full extraction of existing policy internals into pure DecisionContext functions.

## DecisionModel

The common interface is decide(context) -> DecisionProposal plus describe(). Context is a detached snapshot of actor-local information. Proposals contain a destination and optional authorized commands, not direct mutations. Task selection executes only for an idle physical body. Coordination runs once per tick for nonphysical actors, and for physical actors with an explicit CompositeDecision coordination slot.

- CommandDecision: selects the last authorized command for that tick; no command means WAIT.
- AlgorithmDecision: built-in nearest/greedy_coordinator, or injected callable taking a DecisionContext.
- LLMDecision: injected backend(prompt: str) -> JSON string. No model framework dependency in core. Share model weights while passing separate actor contexts. Strict JSON proposal validation; exceptions/malformed output/invalid action fall back to WAIT and are audited. Backend inference completes synchronously before the clock advances. Configure backend timeouts externally.
- CompositeDecision: independent task_selection and coordination slots. Further recognition/acquisition/negotiation interfaces are planned, not implemented as arbitrary slots.
- NativeAlgorithmDecision: compatibility delegate described above.

```python
from cocktail.workers import LLMDecision, CompositeDecision, AlgorithmDecision
# backend is a caller-provided stateless callable; it may wrap a local HF model.
decision = LLMDecision(backend, model_id="my-local-model")
hybrid = CompositeDecision({"task_selection": AlgorithmDecision("nearest"),
                           "coordination": decision})
```

Destination actions currently are WAIT, HOME, or a known reachable site ID with pending observed demand and stock. Capabilities restrict permitted actions. The engine still validates route, stock, occupancy and reservations. Custom WAIT does not trigger automatic idle patrol; native policies retain the configured idle behavior. General semantic actions, role changes in-flight, movement/charging/collection skills and general message negotiation are future extensions.

## Epoch and communication

At a logical tick: refresh actor observations; deliver queued commands for this tick; send configured physical worker reports; execute coordination decisions; execute physical task selection in the existing engine order; validate/execute and advance the clock. Reports are explicitly addressed with matching report_to/report_from permissions. Commands require matching command_to/command_from authority (operator is explicitly allowed by recipient). Coordination commands arrive in the current epoch; physical task-selection commands arrive the next tick. Commands expire after their delivery tick; a busy actor does not preempt its operation. Ideal synchronous reports, not a general network simulation. Nonphysical actors have no direct observation and never automatically receive global truth, even under global physical observation. Their knowledge consists of permitted reports. A physically embodied worker can coordinate through a CompositeDecision.

## State and APIs

WorkerStore has its own SQLite connection per actor (including nonphysical), separate from the truth status and legacy observation databases. Tables: snapshot, decisions, messages. Optional on-disk files are created inside the status run directory, worker_models_<id>/<worker_id>.sqlite3. Worker snapshots contain model spec, decision type and actor context; decision and message histories are stored independently. Native delegation logs actual target; custom decisions log context, proposed/accepted action, command outcomes and LLM prompt/output. This is an audit store, not a resume/checkpoint mechanism.

Python: configure_workers(specs,decisions) at tick 0; get_worker_models(id=None), get_worker_decisions(id,limit=100), submit_command(id,destination), step(n). Configuration is preserved across reset; incompatible body counts or references are rejected. Reconfigure at tick 0 to change composition. Callbacks and backend lifecycle are caller-owned. Operator commands must be authorized via command_from=("operator",). Existing get_status("worker") describes physical bodies; get_worker_models describes all actors. The distinction is intentional.

Local HTTP (administrative, unauthenticated, not a policy sandbox):
- GET /workers and /workers/{id}; GET /workers/{id}/decisions.
- POST /workers/configure with {"workers":[...], "decisions":{"R001":{"type":"command"},"C001":{"type":"algorithm","name":"greedy_coordinator"}}} before stepping. JSON supports native, command, algorithm (built-ins) and composite, not arbitrary code or model backends.
- POST /workers/{id}/command with {"destination":"HOME"} (operator only, subject to configured authority).

See Notebook 09 for a CPU example and Notebook 06 for optional real LLM inference. The supplied backend in the CPU mock example is not an LLM result.

## Spatial composition

In non-oracle modes each embodied WorkerModel has its own WorkerMap. The detached map snapshot appears in context.observation.spatial; reachable frontier waypoints (WP:x:y) are permitted movement actions, alongside observed service destinations and discovered HOME. No hidden object position or true path cost is injected. Coordinator reports contain only the sending worker's own information, not a shared truth map. See [SPATIAL_MODEL.md](SPATIAL_MODEL.md) for modes and limits.

Circulation adds scoped observed guest/table resource records, typed own stock and collection occupancy to the Worker context; fixed role gating is configured in CirculationConfig. See [GLASS_CIRCULATION.md](GLASS_CIRCULATION.md).
