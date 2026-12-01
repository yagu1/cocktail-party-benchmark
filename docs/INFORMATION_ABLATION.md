# Information ablation: reference and I1

The scientific goal is to identify required information/functions before adding compensation (including LLMs). This first step removes only the general peer telemetry available to task selection. Keep the existing seven adapted algorithms and their execution/planning/commitment protocols intact.

## Code dependency audit (current adapted implementations, not claims about original papers)

| Information or mechanism | Nearest | GR | GRIC | Token | Token Swap | CBAA-adapt | ACALM-adapt |
|---|---|---|---|---|---|---|---|
| Demand location, count and own cost | yes | yes | yes | yes | yes | yes | yes |
| Rate estimate / forecast | no | yes | yes | no | no | no | no |
| Return distance | no | yes | yes | no | no | no | no |
| General peer telemetry: position | no | no | no | no | no | no | no |
| General peer telemetry: stock | no | yes | yes | no | no | no | no |
| General peer telemetry: intent | no | yes | yes | no | no | yes | yes |
| Shared task ownership | no | no | no | yes | yes | auction | auction |
| Owner cost / replacement trajectory | no | no | no | no | yes | no | no |
| Bid/consensus messages | no | no | no | no | no | yes | yes |

All methods still use own stock. A* uses execution geometry and true occupancy as before; Space-Time A* additionally uses shared path reservations. In the current Token Swap adaptation, owner distance/busy state or reserved trajectories are accessed via the *protocol* rather than the general peer list. Auction eligibility and bid construction still run in the synchronous adapter. I1 does not hide those channels or turn these methods into decentralized unknown-map algorithms.

## Conditions

| Case | Peer position | Peer stock | Peer intent |
|---|---|---|---|
| I0 | reference | reference | reference |
| I1-position | hidden | reference | reference |
| I1-stock | reference | hidden | reference |
| I1-intent | reference | reference | hidden |
| I1-stock-intent | reference | hidden | hidden |
| I1-local | local | local | local |

Fields are independent. Reference means original observation visibility (global in this controlled experiment). Local uses current Manhattan distance <= peer_radius; peer roster IDs remain visible. Hidden fields have null plus known_fields metadata (pos, stock, target), distinct from observed zero stock or known no target. Self is always unchanged. GR/GRIC use only known earmarked contributions, a lower-bound subtraction when peer stock/intent is missing; no imputation, estimation or new exploration is added. Auction removes only tasks with known active intent from its candidate set. There is no claim that a worker cannot infer hidden telemetry from other channels; it is a scoped input ablation.

Use InformationConfig from cocktail.information or Config.information (JSON dictionary). Example:

```python
from cocktail.model import Config
from cocktail.information import InformationConfig
from cocktail.session import SimulationSession
cfg=Config(profile="bl", observation="global", dt=.5, steps=240,
           information=InformationConfig(peer_stock="hidden",peer_intent="reference"))
with SimulationSession(cfg,profile="bl",planner="astar",policy="gric") as sim:
    print(sim.engine.observation("R001").as_dict())
    sim.step(240)
```

Nondefault I1 requires oracle map/global demand observation; the existing joint local spatial/demand/peer sensing mode cannot be combined with I1 yet. The independent controls apply at the task-observation boundary; operator APIs, physical planner and protocol state are deliberately unchanged. Explicit coordinator reports are a separate channel, not masked by I1; the experiment runner uses native methods without additional coordinators.

## Matched experiments

Start with B-L, which has exogenous request arrivals. Run the same seed, geometry, demand rate, capacity, timing and planner in every I0/I1 case. Separate planners when analyzing. Then B0 / B0-mobile are supported for exploratory follow-up, but their consumption/service feedback means the arrival history may change and must not be forced equal.

```bash
python -m cocktail.ablation --profile bl --seconds 120 --robots 3 --capacity 3 \
  --seed-count 3 --planners astar --out runs/i1
```

Notebook 11 provides the same runner. Outputs: manifest.json (complete expected trials), trials.csv (including failures, no failed-as-zero), observation_samples.jsonl, paired.csv, audit.json, failures.csv if needed. Pair by profile/policy/planner/seed against I0 within one matrix. Keep absolute served/pending/backlog/travel metrics and paired differences; served_retention is undefined when baseline served=0. For mobile use total fulfillment separately from robot-served.

Additional metrics count post-step active service-target assignments: duplicate_target_robot_ticks (sum of excess workers per target), contended_site_ticks (number of targets with >1 assigned worker), active_target_robot_ticks, unassigned_robot_ticks (not the same as physical idle time). Multiple workers at one B-L site can be legitimate. These are not counts of duplicate deliveries or proof of waste.

Audit checks B-L request sequence SHA256 equality across matched methods/conditions, plus exact event and final robot/site state digest equality for negative controls. Predictions: Nearest/Token/Token Swap unchanged under all I1 cases; GR/GRIC unchanged under position-only; auctions unchanged under position-only and stock-only. These are code-dependency checks, not assumptions of universal algorithm superiority. No significance claim from the small CI pilot.

## Future sequence (not implemented here)

- I2: demand status visibility independently of demand location, memory and prediction.
- I3: discovery of service locations, independent of static geometry.
- I4: dynamic occupancy visibility and local execution planning.
- I5: static-map priors, unknown map and navigation adaptation.
- I6: communication delay/loss and stale reports.
- I7: commitment/auction/reservation availability; classify incompatible conditions N/A instead of silently substituting a different algorithm.
- Compensation: compare identical information and action budgets, conventional vs LLM components.

Do not combine information removal with algorithm substitution until the isolated effects are established.

## I2 implementation

See [DEMAND_DISCOVERY.md](DEMAND_DISCOVERY.md) for explicit observation jobs and independently controlled discovery windows. I3 remains future work.
