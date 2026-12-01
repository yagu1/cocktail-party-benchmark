# Roadmap

- [ ] Verify clean installation, tests and Colab CPU/GPU execution.
- [ ] Stabilize public configuration, experiment manifests, versioned APIs and examples; add reproducible generated sample runs.
- [ ] Extend typed beverage stock and guest preferences without changing reference single-type profiles.
- [ ] Introduce bounded local mobile observations, independent information sharing/commitment and tests against hidden ground truth access.
- [ ] Add semantic action interfaces and explicit scan/report/query tasks; separate execution safety constraints from high-level choice.
- [ ] Integrate optional external policies and LLMs using identical observations/actions and independent contexts. Record model revision and decoding conditions, not wall-clock inference speed as an operational outcome.
- [ ] Evaluate network delay/loss, prediction, collection and further scenarios as independent extensions.

The benchmark is a prototype; planned items are not implemented merely because they appear here.

## Incremental configurable features

- [x] Configurable kitchen count, size and position across B-L/B0/B0-mobile; preserve default centered kitchen.
- [x] Administrative object status getters/setters, per-object SQLite snapshots, localhost API and Notebook 08.
- [ ] Add composable feature switches and validated presets for orders, typed stock, preparation timers and finite capacity. Preserve reference scenarios, check regressions and independent random streams.
- [ ] Add explicit kitchen selection/commitment and queueing as optional features; runtime relocation requires a separate definition of reservation and resource handling.
- [ ] Extend object-level interfaces to semantic actions and restricted worker observation access. Keep truth inaccessible to policy adapters.
- [ ] Verify Colab runtime; maintain compatibility and document remaining limitations.

See [CHALLENGE_CATALOG.md](CHALLENGE_CATALOG.md) and [OBJECT_STATUS_API.md](OBJECT_STATUS_API.md).

## Worker architecture

- [x] Composable WorkerModel with optional body, capabilities/roles/authority, local information models and per-actor SQLite.
- [x] Command, algorithm, LLM callback and task/coordination composite decisions; native adapters for seven reference methods; nonphysical coordinator and directed reports/commands.
- [ ] Extract native token/auction protocol internals into reusable actor coordination modules without breaking reference behavior.
- [ ] Expand destination interface into semantic actions, general message protocols, independent observation/acquisition decisions, dynamic role changes and network delays.
- [ ] Validate actual LLM backends and compare equivalent information/authority conditions. Mock backend tests are not model evaluations.

See [WORKER_MODEL.md](WORKER_MODEL.md).

## Notebook validation

- [x] Add executable CPU notebook audit, parameter overrides, expected rejection tests, output invariants and distinct run directories.
- [ ] Inspect CI results; fix any failures before claiming successful validation.
- [ ] Test Colab browser/Drive integration and actual GPU models separately.

## Spatial information and navigation

- [x] Separate EnvironmentMap and individual WorkerMap; local range packets, known-static/instantaneous/accumulated modes, semantic discovery and frontier waypoint actions.
- [x] Belief-only path/distance calculation and true next-step/contact rejection; preserve oracle reference behavior and reject unsupported global protocols.
- [x] Spatial getters, SQLite actor snapshots, Notebook 10 and switches in 01/06/09.
- [ ] D* Lite, Bug, RRT, direct-action and predictive navigation with the same map boundary.
- [ ] Map sharing/fusion, independent sensor channels, occlusion/noise, pose estimation and unknown bounds.
- [ ] Restricted-map token/auction/MAPF protocols and exploration-aware coordination.

See [SPATIAL_MODEL.md](SPATIAL_MODEL.md).

## Information ablation series

- [x] I0/I1: independent peer telemetry switches, code dependency audit, paired B-L runner and Notebook 11.
- [ ] I2 demand status; I3 demand location; separate from spatial knowledge.
- [ ] I4 dynamic occupancy and I5 static map; compare matched navigation assumptions.
- [ ] I6 communication; I7 commitment mechanisms with explicit N/A conditions.
- [ ] Compare conventional and LLM compensation under the same information/action budgets.

## I2 progress

- [x] Scheduled global/local demand scans, variable windows, memory/age, optional scan visits and initial-only glass randomization.
- [ ] Agent-selected sensing actions and reservation-aware observation visits.
- [ ] Independent target-location information (I3).

## Active observation

- [x] Known table/node observation targets, actual travel and dwell, native seven-policy allocation adapters.
- [x] Independent remaining-stock refill threshold and replay Notebook 13.
- [ ] Joint task utility (observation vs service), adaptive visit timing and communication; compare same action budgets.

## Glass circulation

- [x] Opt-in glass ownership, typed drinks, table/collection limits, deposit, exchange, unload and refill.
- [x] Fixed scout/collector roles and ideal none/peer/central report sharing, Notebook 14.
- [ ] Dynamic roles, optimized loading, map/communication constraints, reservation-aware circulation, washing/reuse.
