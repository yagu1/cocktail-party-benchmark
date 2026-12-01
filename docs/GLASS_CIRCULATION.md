# Glass circulation and functional cooperation (experimental)

Opt-in `Config.circulation.enabled=True` for B0-mobile with oracle geometry, active local discovery and A*; all seven existing adapted methods retain service/observation selection and native token/auction mechanisms. Other profiles/planners reject this option. The default OFF preserves the previous benchmark.

## Physical model

- BeverageType: ID, label, glass_type, capacity_ml, consumption_factor. Guest preference fixed per guest (round-robin assignment); kitchen loads balanced type mix with deterministic tie rotation. No optimized type selection or finite kitchen inventory.
- Glass: unique ID, type, content type, volume, state, holder type/id, last updated tick. Position is derived from holder. Guest holds one glass or none. Initial fill only can be randomized; every delivery/self-service is a newly full glass. Empty preserves previous beverage type. No glass reuse/washing yet.
- Table: known footprint, individual table ID, per-table capacity (None unlimited; same configured capacity for all tables), deposited glass IDs. Full tables reject deposit; guests retain empties and may seek another known table. Deposits only adjacent; successful deposit leaves prior conversation. Humans may also go to kitchen with or without empty glass.
- Worker: full and empty inventory separate; direct service is an atomic exchange if guest holds empty, otherwise delivery; type must match, exchange requires free collection capacity. Physical rejection is recorded if belief is stale. No remote collection. Observation visits use adjacent table cells; collect sequentially with collection_ticks per item, then complete observation/report. Collection tray full or delivery stock <= refill threshold triggers kitchen return at next free decision. Kitchen unloads first, then loads full inventory for delivery-capable roles; independent unload time. No early refill for otherwise stocked delivery worker. A scout has zero full inventory.
- Unlimited new supply; all returned IDs remain in kitchen ledger, no hidden disposal. Every glass has exactly one holder. Stock and normalized volume mirror ledger and are checked after each phase.

## Information and roles

`scout_count=0`: all hybrid. Positive value: first N workers fixed scout/collector (no delivery), remaining delivery (no table visits but direct exchange still collects). All have physical ability but the fixed role policy gates tasks. No dynamic reassignment yet. `sharing=none/peer/central` controls ideal instantaneous reports on actual observation/contact; central is a relay and memory broker, not decision authority. Per-worker demand memory records timestamp/source and observed beverage/held-glass/exchange fields; no hidden demand data in decisions. Geometry and guest coordinates remain oracle (I2); peers still use existing telemetry. No delay/loss, no independent query, no role learning. Collection is combined with observation at table contact; separate dwell and collection time. `collection_enabled=False` disables table deposits and table pickup only; direct exchange remains mandatory physical behavior. Scope is active local observation, not memoryless/global benchmark. 

## Configuration

```python
from cocktail.model import Config
from cocktail.discovery import DiscoveryConfig, InitialGlassConfig
from cocktail.circulation import CirculationConfig, BeverageType
from cocktail.session import SimulationSession
cfg=Config(profile="b0",robots=3,guests=20,capacity=5,observation="global",dt=.5,steps=240,
           refill_threshold=2,initial_glass=InitialGlassConfig("uniform"),
           discovery=DiscoveryConfig(scope="local",window=7,active_visits=True),
           circulation=CirculationConfig(enabled=True,beverages=(BeverageType("water","Water"),BeverageType("tea","Tea")),
               table_capacity=8,collection_capacity=5,sharing="peer",scout_count=1))
with SimulationSession(cfg,profile="b0_mobile",planner="astar",policy="gric",status_dir="runs/glasses") as sim:
    sim.step(240)
    print(sim.get_status("glass"))
    print(sim.get_status("table"))
    print(sim.get_status("guest","G001"))
```

StatusRegistry creates per-object SQLite for new Glass IDs at creation/sync and table/beverage objects, alongside existing guest/worker/kitchen stores. Metadata/label writes only for these new entities; physical setters for stock/volume are disabled in circulation mode to protect ledger invariants. Configure via reset. Administrative truth is distinct from Worker context. SQLite files retain latest snapshots, not full history; many created glasses can incur storage overhead.

Notebook 14 replay and optional fixed-role/sharing comparison; CLI `python -m cocktail.circulation_experiment --out runs/circ`. The matrix saves raw trials, matched initial fill hashes and task event records. It is a pilot, not a fully crossed beverage/role/collection-capacity study. Direct exchange and deposit constraints change the physical problem, so compare matched circulation configurations rather than treating legacy scores as same-condition performance.

Future: per-table heterogeneous limits, separate container catalogs, demand-changing preference, optimized loading, direct handover between workers, dynamic role allocation, independent resource/role switches, restricted map, reservation-aware collection and finite washing/reuse.
