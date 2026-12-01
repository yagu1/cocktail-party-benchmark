# Information model

Distinguish ground truth, worker observations, timestamped estimates, shared observations, intent, assignment commitment and trajectory reservation. A static fact can be unknown, a dynamic record can be known at its observation time, and a shared record can be stale. Knowledge distribution is distinct from decision authority.

The legacy Engine offers global, local and local_sync. Fixed guest coordinates and geometry are known; an unobserved demand record uses source=prior and must not be interpreted as confirmed zero. Current mobile/normalized engines use global observation and exact occupancy for movement. The mobile visualization shows actual observations, not a simulated local perception system.

Future interfaces should enforce worker-specific access, timestamp/source and expiry, optional central broker or peer sharing, separate intent and commitment, and explicit acquisition/report/query actions. Central broker does not imply centralized decision-making. Logical time must not advance during inference. Model weights may be shared while each worker has separate context. Keep deterministic execution constraints separate from LLM-generated proposals.
