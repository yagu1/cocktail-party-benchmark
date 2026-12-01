# Google Colab / Jupyter

No GitHub token is needed. Open a notebook below, run its setup cell, then follow the cells in order. Use CPU for simulator notebooks and GPU for the optional LLM demo. The default revision follows main; set REVISION to a Git commit for repeatable experiments. The actual revision and settings are recorded in a timestamped output directory. Optional Drive export is available at the end of each notebook.

- [00_Setup.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/00_Setup.ipynb) — setup and smoke test
- [01_Interactive_Simulation.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/01_Interactive_Simulation.ipynb) — mobile replay and observations (global)
- [02_Baseline_Comparison.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/02_Baseline_Comparison.ipynb) — seven policies and repeat seeds
- [03_Scale_Density.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/03_Scale_Density.ipynb) — small size/density screening
- [04_Multiple_Drinks.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/04_Multiple_Drinks.ipynb) — CSV inspection only; multiple beverages not implemented
- [05_Information_Sharing.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/05_Information_Sharing.ipynb) — legacy fixed-guest observation comparison
- [06_LLM_Integration.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/06_LLM_Integration.ipynb) — Qwen/Llama/Gemma inference and optional legacy policy demo
- [07_Result_Analysis.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/07_Result_Analysis.ipynb) — descriptive analysis

Gated LLMs may require accepting their terms and HF_TOKEN; this is unrelated to GitHub authentication. Models are not bundled. Colab and GPU execution have not yet been verified. The mobile engine currently has no external LLM interface; the optional external-policy loop uses the legacy engine.

- [08_Object_Status.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/08_Object_Status.ipynb) — configure B-L/B0/B0-mobile kitchen layouts; inspect per-object getters, setters and SQLite. 01/02 also accept optional kitchen layout JSON.

- [09_Worker_Decisions.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/09_Worker_Decisions.ipynb) — same WorkerModel with native/algorithm/command/mock-LLM decision configurations, nonphysical coordinator, independent actor audit. Notebook 06 contains an optional actual GPU LLM adapter.

## Parameter audit

Notebook cells are exercised by the [Notebook parameter audit](https://github.com/yagu1/cocktail-party-benchmark/actions/workflows/notebook-audit.yml), with default and changed parameter sets, invalid settings, output assertions, reruns and plots. Run locally: `python -m pip install -e '.[notebooks]' ipython matplotlib-inline` then `python scripts/audit_notebooks.py`. It uses real CPU simulator code; Notebook 06 uses a deterministic mock backend only. Colab browser widgets, Drive mounting, actual GPU and gated weights remain separate validation tasks.

Each experimental execution creates a fresh timestamped output directory. Set forms before executing the run cell; re-run the configuration cell before changing conditions. For 08, re-run configuration to start a fresh session. Mobile requires astar or upstream_st_astar; custom worker decisions cannot use native token/auction commitment protocols. The analysis notebook preserves recorded condition fingerprints and warns when older CSVs lack them. Notebook 04 remains an import-only placeholder for typed inventory.

- [10_Spatial_Information.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/10_Spatial_Information.ipynb) — replay Environment truth and individual WorkerMap side by side; oracle/known_static/local/mapping modes, sensing radius and frontier exploration. 01, 06 (optional mobile LLM demo) and 09 also expose map switches. Non-oracle requires local observation, nearest/gr/gric and legacy/astar (mobile astar only); mobile idle mode must be legacy/stationary.

- [11_Information_Ablation.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/11_Information_Ablation.ipynb) — I0/I1 paired experiment for seven policies, independent position/stock/intent visibility, local peer radius, exogenous B-L arrival and negative-control checks. Default map and demand are global.

- [12_Demand_Discovery.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/12_Demand_Discovery.ipynb) — explicit global/local scans, observation windows, optional exploration and initial-only glass randomization.

- [13_Active_Observation.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/13_Active_Observation.ipynb) — actual observation task trajectories and refill threshold; Notebook 12 compares C2 active visits with passive and idle-only conditions.

- [14_Glass_Circulation.ipynb](https://colab.research.google.com/github/yagu1/cocktail-party-benchmark/blob/main/Notebooks/14_Glass_Circulation.ipynb) — typed glasses, ownership, table limits, scout/collector, sharing and replay.
