#!/usr/bin/env python3
"""Plot k vs k-core size (planted node's k-core) for all 5 conditions."""
import os
import pandas as pd
import matplotlib.pyplot as plt

CSV_DIR = "/tmp/coreness_csvs"
OUT = "/Users/chackoge/my_venv/src/kcore_size_vs_k.png"

CONDITIONS = [
    ("p1_bsl_medians", "baseline (medians)"),
    ("p1_fit_hi",       "fit_hi"),
    ("p1_na_hi",        "na_hi"),
    ("p1_od_hi",        "od_hi"),
    ("p1_od_fit_na_hi", "od_fit_na_hi"),
]

fig, ax = plt.subplots(figsize=(8, 6))

for name, label in CONDITIONS:
    df = pd.read_csv(os.path.join(CSV_DIR, f"{name}.csv"))
    df = df[df["planted_present"] == 1].sort_values("k")
    ax.plot(df["k"], df["n_component"], marker="o", ms=4, label=label)

ax.set_xlabel("k  (planted node's coreness, per year)")
ax.set_ylabel("n_kcore  (size of k-core containing the planted node)")
ax.set_title("k-core size vs k — 5 conditions, one point per year (1983–2012)")
ax.set_yscale("log")
ax.grid(True, which="both", alpha=0.3)
ax.legend(loc="best")

plt.tight_layout()
plt.savefig(OUT, dpi=150, bbox_inches="tight")
print(f"wrote {OUT}")
