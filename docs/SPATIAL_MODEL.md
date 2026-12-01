# Spatial information boundary

The simulator owns EnvironmentMap and the true execution Grid. Each embodied worker has a separate WorkerMap when spatial information is restricted. The map is composed into WorkerModel; detached copies appear in Observation.spatial, decision contexts and per-actor SQLite snapshots. A nonphysical coordinator has no implicit map; it can receive explicitly authorized worker reports.

## Modes

| map_mode | Static geometry | Dynamic occupancy | Semantic targets | Memory |
|---|---|---|---|---|
| oracle (default) | Original true map | Original true occupancy for planning | Original profile assumptions | Original behavior |
| known_static | Complete static prior | Current local sensor only | Locally discovered kitchen counters / sites | Accumulated |
| local | Current local sensor only | Current local sensor only | Current sensor only | None |
| mapping | Initially unknown, accumulated local sensing | Current local sensor only | Discovered / last seen | Accumulated static and semantic records |

Non-oracle modes require Config.observation="local", Config.speed=1 and map_radius>=1 (integer cells). map_radius controls this idealized joint spatial/semantic/demand sensor, not the older legacy demand-only radius. Sensor uses Manhattan range without occlusion or noise. Rectangular bounds, exact self position, static/dynamic classification and identifiable visible objects are known. Current count and visible peer stock/intent are idealized observable data. No SLAM, localization noise, collaborative map fusion or prediction yet. Static priors in known_static contain geometry only; kitchen/service identities are sensed. Unknown cells are not traversable; a cell with a known free static state can still have dynamic occupancy.

## Separation of concerns

```text
EnvironmentMap (truth)
    -> SensorPacket (visible cells, visible dynamic objects,
                     visible sites, visible service counters)
    -> WorkerMap (per body, no reference to EnvironmentMap)
    -> Observation / Spatial / Demand / Action candidates
    -> DecisionModel (native/algorithm/command/LLM)
    -> Local navigation on WorkerMap.grid()
    -> true execution gate: accept or reject proposed next cell
```

Planning and route distances are calculated from each individual map, including return distances to observed kitchen ports. No global target list is copied into the non-oracle observation. Unseen demand sites do not appear as zero-demand records. Last-seen semantic records carry timestamps; if the previously observed site cell is sensed again and that site is absent, the record is removed. Dynamic occupancy is not accumulated as static obstacles. No automatic global intent broadcasts in the restricted mode. The environment's own human behavior, initialization and administrative metrics can still use ground truth; policies do not receive those structures.

Frontiers are reachable known-static-free cells adjoining unobserved cells; IDs are `WP:x:y`. Native nearest/GR/GRIC adapters can use a frontier when they have no useful known service/refill destination. Custom decisions can select these IDs without stock, provided they have movement capability. The worker navigates to a frontier, observes more of the world, then replans. HOME only targets discovered reachable refill counters. Moving guest goals use last-seen coordinates, not the guest's hidden current location. A worker at an unavailable contact receives a rejection; it cannot be redirected by hidden truth. Hidden request fulfillment does not silently cancel a mobile worker's intent. The true execution grid checks only the next attempted cell and actual service contact, never supplies an alternative path. Runtime safety checks are discrete grid abstractions, not certified DAA.

This is a conservative initial navigation baseline (BFS for legacy, A* on the belief map for normalized/mobile). It is not D* Lite, RRT, SLAM, VLA or a proof of eventual exploration. Memoryless workers may revisit cells or get stuck; unknown or stale information can prevent completion. Native reference token/auction commitments and global Space-Time A* are intentionally rejected in non-oracle mode, since their current implementations access a global map/ownership state. Native oracle patrol/perimeter/kitchen idle routing is also rejected; use legacy/stationary idle mode and frontier decisions. These constraints avoid silently leaking information.

## Python

```python
from cocktail.model import Config
from cocktail.session import SimulationSession
from cocktail.workers import AlgorithmDecision

cfg = Config(profile="b0", robots=3, guests=20, capacity=3,
             dt=.5, steps=120, observation="local",
             map_mode="mapping", map_radius=3)
with SimulationSession(cfg, profile="b0_mobile", planner="astar",
                       policy="nearest",
                       status_dir="runs/spatial") as sim:
    before = sim.get_worker_map("R001")
    sim.step(120)
    after = sim.get_worker_map("R001")
    print(before["known_fraction"], after["known_fraction"])
    # Administrative only:
    truth = sim.get_environment_map()
```

`get_worker_map` accepts actor ID, not necessarily body ID. Nonphysical actor returns reports_only, not truth. `get_environment_map` is administrative. For oracle mode get_worker_map returns an administrative full spatial view; legacy demand observation can still be restricted as before. The original oracle observation schema and reference behavior are retained.

HTTP administration: GET /map/environment, GET /workers/{id}/map. These are operator diagnostics, not worker-facing authorization endpoints. For an actual policy, consume only its detached DecisionContext. The code does not sandbox arbitrary Python callbacks.

Mobile CLI:

```bash
python -m cocktail.mobile --seconds 60 --guests 12 --robots 3 \
  --map-mode mapping --map-radius 3 --idle-mode stationary \
  --planners astar --policies nearest --out spatial.csv
```

Notebook 10 replays the true map and a selected worker map side by side. Notebook 01 also has the spatial switch; Notebook 09 and the optional mobile LLM demo in 06 support non-oracle contexts. Per-actor SQLite stores belief snapshots and decision contexts when using SimulationSession. Raw engine maps are in-memory; existing administrative truth status SQLite remains separate. Metrics report map_mode, radius, mean known/observed fractions in non-oracle cases. The known fraction in known_static includes the prior; observed fraction counts actual sensing.

## Follow-up

- Per-worker map/observation settings and independent sensing/semantic radii.
- Occlusion, noise, unknown boundaries, pose estimation/SLAM.
- Explicit map-sharing messages and fusion, confidence, freshness policies.
- D* Lite, Bug, local RRT, direct action generation and predictive world models using the same WorkerMap interface.
- Dedicated frontier assignment, exploration utility, map-aware task selection and replanning triggers.
- Restricted MAPF/token/auction variants, no hidden global occupancy/ownership.

The independent I1 peer telemetry experiment is currently restricted to oracle/global-demand conditions. It cannot yet be combined with the joint non-oracle sensing modes; see [INFORMATION_ABLATION.md](INFORMATION_ABLATION.md).
