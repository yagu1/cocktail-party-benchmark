# Coordination methods

- Nearest: nearest available demand.
- GR/GRIC: independent adaptations of S. Liemhetcharat et al., "Multi-Robot Item Delivery and Foraging: Two Sides of a Coin," Robotics 4(3), 2015, DOI 10.3390/robotics4030365. Score capacity treatment differs; compare under matched information and execution.
- Token/Token Swap: site ownership and optional handover inspired by H. Ma et al., "Lifelong Multi-Agent Path Finding for Online Pickup and Delivery Tasks," 2017, arXiv:1705.10868. The adapted system does not reproduce the full recursive task swap or inherit well-formed MAPD guarantees.
- CBAA-adapt and ACALM-adapt: synchronous message-based auction adaptations, not exact reproductions. See Choi et al., DOI 10.1109/TRO.2009.2022423 and Rodriguez et al., DOI 10.1109/MRS66243.2025.11357252. The adapter has a bounded number of rounds and can fail to converge; report that outcome.
- A* and the common space-time A* adapter are separate from allocation. See THIRD_PARTY_NOTICES.md.

Comparison must distinguish utility, information, communication, commitment, planner, physical capacity, and demand. Do not claim one method is better from an unmatched single-seed comparison.

## Information ablation

See [INFORMATION_ABLATION.md](INFORMATION_ABLATION.md) for the code-level dependency matrix and I0/I1 experiment. Peer telemetry is distinct from token ownership, auction messages and trajectory reservations.
