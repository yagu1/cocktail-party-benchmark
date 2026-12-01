# Cocktail Party Benchmark

A discrete-time, grid-based benchmark for continuous multi-robot service in dynamic human environments. The cocktail party is the initial scenario: guests drink, converse, move, request refills and may seek self-service; robots deliver drinks, replenish and coordinate under finite carrying capacity.

**Status:** research prototype (0.1.0.dev0). The mobile engine currently supports a single beverage and global observations; the legacy fixed-guest engine supports local and shared observations. Multiple beverage types, collection, network delay/loss and mobile-engine LLM integration are future work. No claims of real-world human behavior fidelity, collision-safety certification, optimality or original-algorithm reproduction.

## Install and run

Python 3.10+; the simulator itself uses only the standard library.

```bash
git clone https://github.com/yagu1/cocktail-party-benchmark.git
cd cocktail-party-benchmark
python -m pip install -e .
python -m unittest discover -s tests -v
python -m cocktail.mobile --seconds 30 --guests 20 --robots 3 --policies gric --planners astar --out smoke.csv --trace trace.jsonl
```

Alternatively install directly from GitHub:

```bash
python -m pip install git+https://github.com/yagu1/cocktail-party-benchmark.git
```

Pin a Git commit for reproducible experiments. The command above follows the moving default branch. A trace is supported for a single policy/planner/seed. Run `python -m cocktail.mobile --help` for valid options.

## Notebooks

[Notebook index](Notebooks/README.md). Open directly in Google Colab without a GitHub access token. CPU is sufficient for the simulator; the optional LLM demonstration needs a GPU. Notebook 04 is a CSV inspection/preparation notebook, not a multi-drink simulator.

## Profiles and methods

- B-L: fixed demand locations, external Poisson arrivals, finite payload.
- B0: fixed guests, continuous consumption and service.
- B0-mobile: explicit moving guests, conversation graph, self-refill, optional patrol/kitchen waiting.
- Policies: nearest, gr, gric, token, token_swap, cbaa_adapt, acalm_adapt.
- Planning: ordinary A* or a common space-time reservation adapter. These are adaptations, not exact reproductions of original GR/GRIC, TP/TPTS or auction algorithms.

See [architecture](docs/ARCHITECTURE.md), [information model](docs/INFORMATION_MODEL.md), [coordination](docs/COORDINATION.md), [roadmap](docs/ROADMAP.md), and [third-party notices](THIRD_PARTY_NOTICES.md).

## License and citation

Apache License 2.0. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Cite the repository and exact revision used; see [CITATION.cff](CITATION.cff). Third-party model weights are not distributed here and have their own terms.

This initial public snapshot contains source, tests, configurations and notebooks, not unpublished research results or private project history. Automated verification is configured; Colab and GPU runtime validation remain to be performed.

## Configurable kitchens and status API

See [Kitchen and object status API](docs/OBJECT_STATUS_API.md) and [challenge catalog](docs/CHALLENGE_CATALOG.md). B-L, B0 and B0-mobile accept independently positioned, sized rectangular kitchens; omit the layout for the original centered configuration. The administrative Python/localhost HTTP API provides per-kitchen, per-worker and per-guest status, validated setters and optional persistent per-object SQLite snapshots. Layout changes rebuild the scene before stepping; kitchens do not move while an experiment is active. Notebook 08 demonstrates the API. Finite kitchen capacity, preparation timers, explicit kitchen assignment and multi-type orders remain planned.

## Composable workers

[Worker Model](docs/WORKER_MODEL.md) separates physical embodiment, roles, capabilities, authority, observed demand/resources, communication and decisions. SimulationSession supports command-driven, algorithm-driven and injected LLM decisions with optional nonphysical coordinators and independent SQLite actor audits. Existing seven algorithms remain native reference adapters. See Notebook 09.

Notebook parameter execution audit: [workflow](https://github.com/yagu1/cocktail-party-benchmark/actions/workflows/notebook-audit.yml), [instructions](Notebooks/README.md). CPU audit and real Colab/GPU validation are distinguished.

## Known and unknown maps

[Spatial model](docs/SPATIAL_MODEL.md) separates EnvironmentMap from each WorkerMap. Default oracle preserves the reference implementation; known_static, local and mapping modes use local sensor data and belief-based route planning, with frontier waypoints. See Notebook 10 for side-by-side replay. Restricted-map reservation/auction protocols and SLAM are planned.

## Information ablation

[Information ablation](docs/INFORMATION_ABLATION.md) adds independent task-selection peer telemetry switches, a matched B-L experiment runner (`python -m cocktail.ablation`), and Notebook 11. I1 preserves the native coordination/trajectory protocols; it is not an unknown-map comparison.

## Demand discovery

[Demand discovery](docs/DEMAND_DISCOVERY.md) adds explicit observation jobs and initial-only glass randomization. Notebook 12 compares scopes and windows with matched seeds.

Active table observation and threshold refill: see [DEMAND_DISCOVERY.md](docs/DEMAND_DISCOVERY.md) and Notebook 13.

Opt-in B0-mobile glass circulation: [GLASS_CIRCULATION.md](docs/GLASS_CIRCULATION.md), Notebook 14. Default OFF preserves reference.
