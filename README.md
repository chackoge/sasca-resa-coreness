# sasca-resa-coreness

K-core decomposition pipeline for SASCA-ReS-A citing-kinetics simulations.

Operates on the per-experiment `output/nodelist.csv` and `output/edgelist.csv`
produced by the `abm` simulator, builds a [Ladybug](https://ladybug-tools.io)
(Kuzu fork) graph DB, and reports:

- per-node coreness (`scripts/compute_kcore.py` → `nodelist_kcore.csv`)
- per-year maximum k such that the planted node belongs to the k-core, with
  type breakdown and in-degree statistics for the planted node's k-core
  (`scripts/planted_kcore_by_year.py` / `_wcc.py` → `planted_kcore_by_year.csv`)

## Layout

```
scripts/
  build_db.py                  # CSV -> parquet -> .lbug
  compute_kcore.py             # whole-graph k-core decomposition
  planted_kcore_by_year.py     # per-year planted-component k-core (BFS)
  planted_kcore_by_year_wcc.py # same, native Ladybug WEAKLY_CONNECTED_COMPONENTS

sbatch_templates/
  analyze.sbatch               # build DB + run both analyses
  rerun_planted.sbatch         # rerun planted step only

plots/
  plot_kcore_size.py           # k vs n_kcore, one line per condition
```

## Two planted-k-core variants

Both produce identical results; choose by run size.

| Script | Component extraction | Best for |
|---|---|---|
| `planted_kcore_by_year.py` (v1) | Python BFS over fetched edges | smaller k-cores (≤ ~30k nodes) |
| `planted_kcore_by_year_wcc.py` (v2) | native `WEAKLY_CONNECTED_COMPONENTS` + pre-cached `nl` properties | ~10× faster, but high memory for very large k-cores (>~100k) |

v2 ran out of memory at 64GB on a condition where k-cores exceeded 100k nodes;
v1 completed comfortably. Use v1 for consistency across conditions.

## Cluster setup (UIUC Campus Cluster)

```bash
module load python/3.13.2
python -m venv coreness_venv
source coreness_venv/bin/activate
pip install ladybug pandas pyarrow
```

Note: `module load python/3.13.2` must be repeated in every shell / sbatch job
that uses the venv, because the venv's python links against the module's
`libpython3.13.so.1.0`.

## Output schema

`planted_kcore_by_year.csv` columns:

```
year, k, planted_present, n_total, n_component,
n_<type>, prop_<type>,                                # per node type, in full k-core
n_<type>_component, prop_<type>_component,            # per node type, in planted component
sum_in_degree_component, median_in_degree_component
```

By construction `n_component <= n_total`. Empirically these are equal in every
year of every run we've observed (the planted node's k-core is one connected
component).

## License

No license set yet.
