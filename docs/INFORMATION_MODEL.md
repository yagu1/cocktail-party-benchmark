# Information model

Distinguish ground truth, worker observations, timestamped estimates, shared observations, intent, assignment commitment and trajectory reservation. A static fact can be unknown, a dynamic record can be known at its observation time, and a shared record can be stale. Knowledge distribution is distinct from decision authority.

The legacy Engine offers global, local and local_sync. Fixed guest coordinates and geometry are known; an unobserved demand record uses source=prior and must not be interpreted as confirmed zero. Current mobile/normalized engines use global observation and exact occupancy for movement. The mobile visualization shows actual observations, not a simulated local perception system.

Future interfaces should enforce worker-specific access, timestamp/source and expiry, optional central broker or peer sharing, separate intent and commitment, and explicit acquisition/report/query actions. Central broker does not imply centralized decision-making. Logical time must not advance during inference. Model weights may be shared while each worker has separate context. Keep deterministic execution constraints separate from LLM-generated proposals.

The administrative status store (status.py) contains true object state; each kitchen, worker and guest/demand site has an independent SQLite database when enabled. It is not a worker observation repository. Per-object getters return copies; setters validate initial conditions or metadata and preserve accounting. Worker observation DB and policy information boundaries remain unchanged.

WorkerModel stores detached, actor-local observation records, demand estimates, own/observed resources and explicitly received reports/commands. A nonphysical coordinator has no implicit access to ground truth. The separate per-actor SQLite audit records contexts, decisions and messages; do not pass administrative state/SQLite to a policy. See WORKER_MODEL.md for authority and epoch semantics.

Spatial knowledge is now an explicit configuration axis: oracle, known_static, local, mapping. In non-oracle modes, unseen object IDs/positions are absent; retained semantic observations are timestamped. Static and dynamic occupancy are separated. Local maps and their derived path distances are passed to decision models, while true-map diagnostics remain administrative. This is joint ideal local sensing, not yet independent sensing channels, map fusion or SLAM. See [SPATIAL_MODEL.md](SPATIAL_MODEL.md).

## Independent peer telemetry (I1)

`InformationConfig` controls peer position, stock and intent independently (`reference/local/hidden`), with explicit unknown-field metadata. I1 is scoped to task selection in oracle/global-demand conditions; it does not remove physical occupancy, shared commitment or explicit coordinator reports. See [INFORMATION_ABLATION.md](INFORMATION_ABLATION.md).

I2 distinguishes known target positions from unknown demand; explicit scans update worker memory. See [DEMAND_DISCOVERY.md](DEMAND_DISCOVERY.md).
