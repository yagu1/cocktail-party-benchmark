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
