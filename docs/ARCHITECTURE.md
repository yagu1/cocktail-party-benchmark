# Architecture

The authoritative state is a Python discrete grid with logical time. The simulator owns guest and robot state, demand, inventory and occupancy. Observation and memory feed policies; policies select destinations; the common execution layer validates and carries out actions.

| Component | Responsibility |
|---|---|
| model.py | Config, grid, state and observation types |
| engine.py, memory.py | Legacy fixed-guest or fixed-site engine, observation, SQLite memory |
| normalized.py | Physical-time pilot, common A*, service/loading duration |
| mobile.py | Moving guests, conversation, drinking, self-service, idle modes |
| connected.py, mapf_backend.py | Shared time-space reservations and common execution |
| policies.py, recent.py, auction.py | Baseline destination selection and auction adaptations |
| server.py, cli.py | Legacy local HTTP interface and command line |

Reference normalization: 0.5 m/cell, 0.5 s/tick, 1 m/s robot speed, assumed transfer 3 s/cup and load 2 s/cup. Legacy engine timing differs; do not pool profiles. Parameters describe a model, not a measured human-behavior fit.

The public snapshot uses a destination interface, not a complete semantic action protocol. Keep simulation logic in the package; notebooks orchestrate and visualise. Planned extensions: explicit service/collect/load/scan/report/query operations, typed stock, a unified observation adapter and external decisions for mobile profiles.

## Configurable geometry and object status

KitchenSpec defines independent rectangular footprints. Config.kitchens=None keeps the original single central kitchen. SimulationSession exposes the same object status and layout interface for B-L/B0/B0-mobile. The live engine remains authoritative; StatusRegistry synchronizes each kitchen/worker/guest to its own SQLite snapshot at completed ticks, with audited setters. Disk persistence is opt-in; the operator truth layer is separate from agent-specific observations. See OBJECT_STATUS_API.md.

## Worker composition

The new `cocktail/workers/` package implements a common actor model with optional physical embodiment and composed demand/resource/observation/communication/action models, roles/capability/authority, independent storage and interchangeable DecisionModel. A coordinator is an actor, not a special global-truth reader. The existing execution engines are adapters; native policies retain their protocols, while custom proposals use a validated destination interface. See [WORKER_MODEL.md](WORKER_MODEL.md).

## Spatial information boundary

`spatial.py` defines EnvironmentMap, SensorPacket and individual WorkerMap. In non-oracle modes, all robot planning, observed destinations and distances are computed from the individual belief map; the true Grid is an execution rejection gate. WorkerModel composes the belief map, not the environment. Oracle mode retains the reference behavior. See [SPATIAL_MODEL.md](SPATIAL_MODEL.md).
