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
