# Configurable service coordination challenges

A benchmark feature is not necessarily enabled in an experiment. Preserve simple profiles and independent switches. Phase presets are suggestions, not mandatory cumulative stages.

| ID | Challenge | Public implementation |
|---|---|---|
| C01–C06 | Recurring demand, moving guests, finite payload, dynamic assignment, path conflicts, patrol | Reference B-L/B0/B0-mobile |
| C07 | Assignment handover | Token Swap adaptation; not general transfer |
| C08 | Typed inventory and preferences | Planned |
| C09–C10 | Local observations, sharing and active information acquisition | Legacy fixed sites only; mobile extension planned |
| C11 | Explicit orders and guest/order identity | Planned |
| C12–C13 | Preparation timers, finite kitchen resources and queues | Planned |
| C14–C16 | Multi-order pickup/delivery, precedence, deadlines | Planned; finite payload already exists |
| C17 | Collection, washing, finite container circulation | Planned |
| C18 | Kitchen geometry, multiple supply depots | Implemented: static configurable rectangles, nearest reachable HOME; unlimited supply |
| C19–C20 | Heterogeneous workers and adaptive roles | Planned |
| C21 | Workload and service fairness | Individual served/distance/refill and per-kitchen supply counters; further metrics planned |
| C22–C24 | Energy, imperfect communication, failures | Planned |
| C25 | External policy/LLM | Legacy external destination demo; mobile integration planned |

Make-to-stock and make-to-order should coexist as optional profiles, not replace the current continuous beverage model. Future order IDs, preparation timers, kitchen processing capacity, collection, and role choices should be independently configurable; a zero-preparation-time, unlimited-capacity, single-item configuration must retain the reference problem.

Observe workload and fairness naturally arising from service operations. Controlled workload-skew scenarios are optional, not compulsory for cocktail parties.

## Compatibility contract

- New features default to the reference behavior; old profiles remain runnable.
- Record fully resolved geometry, feature settings, seed, policy and planner.
- Keep independent information, task, resource and execution boundaries.
- Validate dependencies and reject impossible geometry or invalid operations rather than silently changing the experiment.
