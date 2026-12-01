# Kitchen layout and object status API

## Layout

`Config.kitchens` is an optional nonempty list/tuple of `KitchenSpec(id, x, y, width, height)` objects or equivalent JSON dictionaries. Coordinates are integer grid cells, top-left origin, x right and y down. Kitchen count is the list length. `None` preserves the original centered kitchen with `kitchen_width` and `kitchen_height`. Explicit layouts override those legacy size fields. IDs start with K and must be unique. Footprints must fit, must not overlap kitchens/tables, and must have reachable access. Existing guest layout is generated from the seed and the resulting geometry; changing geometry rebuilds the initial scene.

All B-L, B0 and B0-mobile engines accept the layout. HOME remains a common destination alias for any accessible refill counter. Paths choose a reachable counter; no explicit per-worker kitchen choice, production queue, supply limits or moving kitchen during an active run are implemented. Shared counter cells are attributed to the first configured kitchen. In B0-mobile a multi-cell kitchen normally reserves the south side for guests and other sides for workers; explicit wall-adjacent layouts can choose another public side. A one-cell kitchen shares access. Each kitchen's robot units, guest units, robot refill visits and guest refills are counted.

```python
from cocktail.model import Config, KitchenSpec
from cocktail.session import SimulationSession

cfg = Config(profile="b0", guests=8, robots=2, capacity=3,
             dt=.5, steps=120, observation="global",
             kitchens=[KitchenSpec("K001", 1, 1, 2, 2),
                       KitchenSpec("K002", 17, 17, 2, 2)])
with SimulationSession(cfg, profile="b0_mobile", planner="astar",
                       status_dir="runs/status") as sim:
    sim.set_kitchen("K001", x=2, y=1, width=2, height=2)
    sim.set_status("worker", "R001", {"stock": 0})
    sim.set_status("kitchen", "K001", {"metadata": {"role": "bar"}})
    sim.step(20)
    print(sim.get_status("kitchen"))
    print(sim.get_status("worker", "R001"))
    print(sim.get_status("guest", "G001"))
```

Use profile bl for B-L (guest IDs S001... represent demand sites), b0 for fixed guests, b0_mobile for moving guests. Planner legacy runs the original Engine; astar or upstream_st_astar run normalized profiles (mobile requires one of these, global observation). For geometry updates use set_kitchens or set_kitchen before stepping; reset starts a new experiment even after stepping. Geometry rebuilds the scene and clears initial-condition edits/annotations, so set layout first.

## Status and SQLite

Each registered object has its own SQLite database, in memory by default or on disk when status_dir is supplied. A session creates a unique run subdirectory. Raw Engine subclasses can opt in via enable_status(directory) or lazily using get_status/set_status. The live simulator is authoritative; the SQLite layer is a synchronized administrative snapshot (latest completed tick, not a full event history). The status table has id, kind, tick, payload (JSON); changes stores validated explicit patches with tick. Files are closed on session close. In-memory stores avoid disk overhead; opt in to durable storage when needed. Do not modify SQLite externally or treat it as a restore/checkpoint mechanism. Individual worker observation SQLite stores remain distinct; the status API exposes truth, including information the worker may not know.

| Object | Status |
|---|---|
| Kitchen | id, position, size, footprint, worker/guest counters, occupancy, unlimited-inventory marker, cumulative refill units/visits |
| Worker | id, position, stock/capacity, target/intent, idle/moving/loading/serving status, operation ticks, reserved path, served/refill/distance |
| Guest | id, position, volume or exogenous demand rate, pending requests, status; mobile conversation/drinking/motion fields |

Getter returns detached JSON data. Setter validates metadata/label at any tick, worker stock at tick 0 (updates delivered_trip consistently), B0 volume at tick 0 (0 < volume <= 1, no pending demand), B-L nonnegative rate at tick 0. Position, occupancy, request IDs, accounting and paths are engine-owned; kitchen geometry uses layout setter. Arbitrary status/position changes during simulation are intentionally disallowed.

## Local HTTP

```bash
python -m cocktail serve --config configs/two_kitchens_b0.json --engine-profile b0_mobile --planner astar --status-dir runs/status --port 8765
curl http://127.0.0.1:8765/objects
curl http://127.0.0.1:8765/objects/kitchen/K001
curl -X PATCH http://127.0.0.1:8765/objects/kitchen/K001 -H 'Content-Type: application/json' -d '{"x":2,"y":1}'
curl -X PATCH http://127.0.0.1:8765/objects/worker/R001 -H 'Content-Type: application/json' -d '{"stock":0}'
curl -X POST http://127.0.0.1:8765/step -H 'Content-Type: application/json' -d '{"n":20}'
```

GET /objects/{kind} or /objects/{kind}/{id}; kinds kitchen, worker, guest. PATCH /objects/{kind}/{id} updates allowed fields; kitchen geometry fields route to set_kitchen. PATCH /kitchens with {"kitchens":[...]} changes the full layout before step 1. POST /reset accepts Config fields and starts a new run. Legacy /state, /grid, /metrics, /events, /observations/{worker}, /step remain. HTTP is localhost-only and has no authentication; it is not an agent authorization boundary. Do not expose it publicly or hand administrative endpoints to LLMs. External action proposals remain supported only by the legacy external policy.

## CLI

The mobile, normalized, recent and connected commands accept repeated `--kitchen ID X Y WIDTH HEIGHT`. Example:

```bash
python -m cocktail.mobile --seconds 30 --guests 8 --robots 2 --planners astar --policies gric --kitchen K001 1 1 2 2 --kitchen K002 17 17 2 2 --out result.csv --status-dir runs/mobile
```

For legacy CLI use Config JSON and `python -m cocktail run --config configs/two_kitchens_bl.json --out runs/bl --status-dir runs/bl_status`. The status directory must be empty for raw CLI runs. Mobile trace/status-dir requires a single policy/planner/seed. Metrics include the resolved kitchen_count and kitchen_layout; original kitchen_width/height fields are legacy defaults when explicit layouts exist. Notebook 08 supports the three profiles and database inspection; 01/02 accept a layout JSON.

## Logical worker actors

The existing worker object status endpoint is the physical body status. New `SimulationSession.get_worker_models` and `GET /workers` expose all actors, including nonphysical coordinators, through a separate per-actor SQLite audit store. See [WORKER_MODEL.md](WORKER_MODEL.md) for the configuration, command and decision APIs.

Circulation adds `table`, `glass`, `beverage` kinds with individual SQLite snapshots, including newly created glasses. The physical ledger is read-only to administrative setters (label/metadata remain writable); configure initial state via Config. See [GLASS_CIRCULATION.md](GLASS_CIRCULATION.md).
