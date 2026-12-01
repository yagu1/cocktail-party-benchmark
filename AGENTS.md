# Contributor instructions

Keep this public repository free of private manuscripts, personal information, unpublished experiment data, credentials and unrelated project history. Preserve the Apache-2.0 license and third-party notices. Verify permission before importing any new external implementation.

Maintain reference profiles, distinguish original algorithms from adaptations, and keep observation, decision and execution separate. Tests must capture resource constraints, observation boundaries and reproducibility. Do not invent results or claim tests passed without running them. Record exact revisions and settings; distinguish smoke tests and scientific comparisons. Notebook cells call package code rather than duplicate simulator logic. Update docs/ROADMAP.md as implementation changes.

New scenario features must be opt-in and preserve B-L/B0/B0-mobile defaults. Use KitchenSpec/Config and SimulationSession rather than mutating geometry in active runs. Administrative per-object SQLite is truth, not policy input. Preserve accounting and validate setters; keep old profile trajectories and events regression-tested. See docs/OBJECT_STATUS_API.md and docs/CHALLENGE_CATALOG.md.

WorkerModel is a composition, not a subclass of physical Robot. Keep capability, role, authority, observed knowledge and decision mechanism independent. Preserve native reference protocols; new callbacks receive detached actor-local contexts only. Do not provide ground truth to coordinator/LLM by default. Distinguish mock backend tests from actual inference and audit all rejected proposals. See docs/WORKER_MODEL.md.

Never use EnvironmentMap or true Grid to compute a restricted worker's path, reachability, distances or target location. Use WorkerMap and scoped packets; truth is only the physical execution gate. Preserve oracle regression behavior. Unsupported protocols must fail explicitly. See docs/SPATIAL_MODEL.md.

Information ablation must preserve a matched I0 and distinguish task telemetry from commitment/protocol and execution information. Mask unknown fields as null with known_fields; do not silently substitute an algorithm or conflate missing data with zero. See docs/INFORMATION_ABLATION.md.

InitialGlassConfig applies only at initialization; always restore full glasses after delivery or self-refill. I2 must not read hidden demand outside explicit observation or contact. See docs/DEMAND_DISCOVERY.md.

In circulation mode never update scalar stock/volume without matching glass ownership/volume ledger changes. New supply always full; initial randomization only. Keep observed resource data separate from true ledger. See docs/GLASS_CIRCULATION.md.
