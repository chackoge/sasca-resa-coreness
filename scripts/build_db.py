#!/usr/bin/env python3
"""
Convert output/nodelist.csv and output/edgelist.csv (from a SASCA-ReS abm run)
to parquet, then build a Ladybug database with node table `nl` and rel table `el`.

Usage:
  python build_db.py --subdir <abs path to experiment dir> --db-name <name>.lbug

Output (relative to --subdir):
  nodelist.parquet
  edgelist.parquet
  <db-name>          (e.g. coreness_fit_hi.lbug)
"""
import argparse
import os
import shutil
import sys
import pandas as pd
import ladybug as lb


def csv_to_parquet(csv_path, parquet_path):
    print(f"  reading {csv_path}", flush=True)
    df = pd.read_csv(csv_path, dtype={"generator_node_string": "string"} if "nodelist" in csv_path else None)
    print(f"    {len(df):,} rows, {len(df.columns)} cols", flush=True)
    print(f"  writing {parquet_path}", flush=True)
    df.to_parquet(parquet_path, index=False)


def build_db(subdir, db_name):
    nodes_csv = os.path.join(subdir, "output", "nodelist.csv")
    edges_csv = os.path.join(subdir, "output", "edgelist.csv")
    nodes_pq  = os.path.join(subdir, "nodelist.parquet")
    edges_pq  = os.path.join(subdir, "edgelist.parquet")
    db_path   = os.path.join(subdir, db_name)

    for p in (nodes_csv, edges_csv):
        if not os.path.exists(p):
            sys.exit(f"Missing input: {p}")

    print("== CSV -> Parquet ==", flush=True)
    csv_to_parquet(nodes_csv, nodes_pq)
    csv_to_parquet(edges_csv, edges_pq)

    if os.path.exists(db_path):
        print(f"Removing existing DB at {db_path}", flush=True)
        if os.path.isdir(db_path):
            shutil.rmtree(db_path)
        else:
            os.remove(db_path)

    print(f"== Building {db_path} ==", flush=True)
    db = lb.Database(db_path)
    conn = lb.Connection(db)

    print("Creating node table Agent from parquet ...", flush=True)
    conn.execute(f"CREATE NODE TABLE Agent AS LOAD FROM '{nodes_pq}' RETURN *")

    print("Creating rel table CITES ...", flush=True)
    conn.execute("CREATE REL TABLE CITES (FROM Agent TO Agent)")

    print(f"Loading edges from {edges_pq} ...", flush=True)
    conn.execute(f"COPY CITES FROM '{edges_pq}'")

    print("Renaming tables -> nl, el ...", flush=True)
    conn.execute("ALTER TABLE Agent RENAME TO nl")
    conn.execute("ALTER TABLE CITES RENAME TO el")

    print("Tables:", flush=True)
    res = conn.execute("CALL SHOW_TABLES() RETURN *")
    while res.has_next():
        print(" ", res.get_next(), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--subdir", required=True)
    ap.add_argument("--db-name", required=True)
    args = ap.parse_args()
    build_db(args.subdir, args.db_name)


if __name__ == "__main__":
    main()
