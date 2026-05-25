#!/usr/bin/env python3
"""
Same as planted_kcore_by_year.py but uses Ladybug's native
WEAKLY_CONNECTED_COMPONENTS instead of a Python BFS to extract the planted
node's component.

Per year y:
  1. Project subgraph filtered by n.year <= y; run K_CORE_DECOMPOSITION
  2. Find planted node's k -> kcore_ids = {n : coreness >= k}
  3. Project a sub-subgraph filtered by n.year <= y AND n.node_id IN [<ids>]
  4. CALL WEAKLY_CONNECTED_COMPONENTS, keep nodes with the same component_id
     as the planted node
  5. Count by type for both the full k-core and the planted-component slice

NB: the kcore_ids list is inlined as a Cypher literal into the projection
filter (Ladybug/Kuzu projection filters don't support parameter binding).
For ~16k IDs this is ~200KB of query text -- expected to parse fine but
emit a sanity check.
"""
import os
import sys
import csv
import argparse
import time
from collections import Counter
import statistics

import ladybug as lb


NODE_TABLE = "nl"
REL_TABLE = "el"


def rows(res):
    while res.has_next():
        yield res.get_next()


def find_planted_node(conn, node_table):
    q = (f"MATCH (n:{node_table}) WHERE n.planted_nodes_line_number <> -1 "
         f"RETURN n.node_id;")
    hits = [r[0] for r in rows(conn.execute(q))]
    if not hits:
        sys.exit("No planted node found.")
    if len(hits) > 1:
        sys.exit(f"Found {len(hits)} planted nodes; pass --planted-node-id.")
    return hits[0]


def get_year_range(conn, node_table):
    q = f"MATCH (n:{node_table}) RETURN min(n.year), max(n.year);"
    for r in rows(conn.execute(q)):
        return int(r[0]), int(r[1])
    sys.exit("Could not determine year range.")


def get_distinct_types(conn, node_table):
    q = f"MATCH (n:{node_table}) RETURN DISTINCT n.type ORDER BY n.type;"
    return [r[0] for r in rows(conn.execute(q))]


def safe_drop(conn, name):
    try:
        conn.execute(f"CALL drop_projected_graph('{name}');")
    except Exception:
        pass


def project_year_graph(conn, name, node_table, rel_table, year):
    safe_drop(conn, name)
    conn.execute(
        f"CALL project_graph("
        f"'{name}', {{'{node_table}': 'n.year <= {year}'}}, ['{rel_table}']);"
    )


def project_subgraph_with_ids(conn, name, node_table, rel_table, year, ids):
    """Project a subgraph restricted to (year<=y AND node_id IN ids)."""
    safe_drop(conn, name)
    # inline ids as Cypher list literal
    id_lit = "[" + ",".join(str(i) for i in ids) + "]"
    filt = f"n.year <= {year} AND n.node_id IN {id_lit}"
    q = (f"CALL project_graph("
         f"'{name}', {{'{node_table}': '{filt}'}}, ['{rel_table}']);")
    conn.execute(q)


def run_kcore(conn, projected_name):
    q = (f"CALL k_core_decomposition('{projected_name}') "
         f"RETURN node.node_id AS id, k_degree;")
    return {row[0]: row[1] for row in rows(conn.execute(q))}


def run_wcc(conn, projected_name):
    """Return {node_id: component_id}."""
    q = (f"CALL weakly_connected_components('{projected_name}') "
         f"RETURN node.node_id AS id, group_id;")
    return {row[0]: row[1] for row in rows(conn.execute(q))}


def fetch_all_types_and_indeg(conn, node_table):
    """One-shot: load ({node_id: type}, {node_id: in_degree})."""
    q = f"MATCH (n:{node_table}) RETURN n.node_id, n.type, n.in_degree;"
    types, indeg = {}, {}
    for r in rows(conn.execute(q)):
        types[r[0]] = r[1]
        indeg[r[0]] = r[2]
    return types, indeg


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--node-table", default=NODE_TABLE)
    p.add_argument("--rel-table", default=REL_TABLE)
    p.add_argument("--planted-node-id", default=None)
    p.add_argument("--year-min", type=int, default=1982)
    p.add_argument("--year-max", type=int, default=None)
    p.add_argument("--year-only", type=int, default=None,
                   help="Run only this single year (for smoke testing).")
    args = p.parse_args()

    if not os.path.exists(args.db):
        sys.exit(f"Database not found: {args.db}")
    os.makedirs(os.path.dirname(os.path.abspath(args.output)) or ".", exist_ok=True)

    print(f"Database:   {args.db}", flush=True)
    print(f"Output CSV: {args.output}", flush=True)

    db = lb.Database(args.db)
    conn = lb.Connection(db)

    print("Loading algo extension...", flush=True)
    try: conn.execute("INSTALL algo;")
    except Exception: pass
    conn.execute("LOAD algo;")

    if args.planted_node_id is not None:
        try: planted_id = int(args.planted_node_id)
        except ValueError: planted_id = args.planted_node_id
    else:
        planted_id = find_planted_node(conn, args.node_table)
    print(f"Planted node_id: {planted_id}", flush=True)

    y_min_db, y_max_db = get_year_range(conn, args.node_table)
    if args.year_only is not None:
        years = [args.year_only]
    else:
        ymin = args.year_min
        ymax = args.year_max if args.year_max is not None else y_max_db
        years = list(range(ymin, ymax + 1))
    print(f"Years: {years[0]}..{years[-1]} (db range {y_min_db}..{y_max_db})", flush=True)

    all_types = get_distinct_types(conn, args.node_table)
    print(f"Node types: {all_types}", flush=True)
    print("Caching all node types...", flush=True)
    import time as _t; _tc=_t.time()
    types_cache, indeg_cache = fetch_all_types_and_indeg(conn, args.node_table)
    print(f"  cached types+in_degree for {len(types_cache):,} nodes in {_t.time()-_tc:.1f}s", flush=True)

    summary_rows = []

    for y in years:
        t0 = time.time()
        full_g = f"sub_y{y}"
        kcore_g = f"kcore_y{y}"
        print(f"\n=== Year <= {y} ===", flush=True)

        project_year_graph(conn, full_g, args.node_table, args.rel_table, y)
        t1 = time.time()
        coreness = run_kcore(conn, full_g)
        t2 = time.time()
        print(f"  project+kcore: {t2-t0:.1f}s  ({len(coreness)} nodes)", flush=True)

        row = {"year": y, "k": "", "planted_present": 0,
               "n_total": 0, "n_component": 0,
               "sum_in_degree_component": "", "median_in_degree_component": ""}
        for t in all_types:
            row[f"n_{t}"] = 0; row[f"prop_{t}"] = ""
            row[f"n_{t}_component"] = 0; row[f"prop_{t}_component"] = ""

        k = coreness.get(planted_id)
        if k is None:
            print(f"  Planted node {planted_id} not present -- skipping.", flush=True)
            summary_rows.append(row); continue

        kcore_ids = [nid for nid, kd in coreness.items() if kd >= k]
        n_total = len(kcore_ids)
        print(f"  k={k}, full k-core size = {n_total}", flush=True)

        types_full = {nid: types_cache.get(nid) for nid in kcore_ids}
        type_counts_full = Counter(types_full.values())

        t3 = time.time()
        project_subgraph_with_ids(conn, kcore_g, args.node_table,
                                  args.rel_table, y, kcore_ids)
        t4 = time.time()
        comp_map = run_wcc(conn, kcore_g)
        t5 = time.time()
        print(f"  sub-project: {t4-t3:.1f}s  wcc: {t5-t4:.1f}s", flush=True)

        planted_comp = comp_map.get(planted_id)
        if planted_comp is None:
            print(f"  WARNING: planted node not in WCC result.", flush=True)
            comp_ids = {planted_id}
        else:
            comp_ids = {nid for nid, cid in comp_map.items() if cid == planted_comp}
        n_component = len(comp_ids)
        print(f"  planted component size = {n_component} "
              f"({n_component}/{n_total} = {n_component/n_total:.3f})", flush=True)

        types_comp = {nid: types_full.get(nid) for nid in comp_ids
                      if nid in types_full}
        type_counts_comp = Counter(types_comp.values())
        indeg_comp = [indeg_cache[nid] for nid in comp_ids if nid in indeg_cache]
        sum_indeg_comp = sum(indeg_comp) if indeg_comp else 0
        median_indeg_comp = statistics.median(indeg_comp) if indeg_comp else ""

        row.update({"k": k, "planted_present": 1,
                    "n_total": n_total, "n_component": n_component,
                    "sum_in_degree_component": sum_indeg_comp,
                    "median_in_degree_component": median_indeg_comp})
        for t in all_types:
            c = type_counts_full.get(t, 0)
            row[f"n_{t}"] = c
            row[f"prop_{t}"] = (c / n_total) if n_total else ""
            cc = type_counts_comp.get(t, 0)
            row[f"n_{t}_component"] = cc
            row[f"prop_{t}_component"] = (cc / n_component) if n_component else ""
        summary_rows.append(row)

        safe_drop(conn, full_g); safe_drop(conn, kcore_g)
        print(f"  year total: {time.time()-t0:.1f}s", flush=True)

    header = ["year", "k", "planted_present", "n_total", "n_component", "sum_in_degree_component", "median_in_degree_component"]
    for t in all_types:
        header.append(f"n_{t}"); header.append(f"prop_{t}")
        header.append(f"n_{t}_component"); header.append(f"prop_{t}_component")

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in summary_rows:
            w.writerow([r.get(c, "") for c in header])
    print(f"\nWrote {len(summary_rows)} rows to {args.output}", flush=True)


if __name__ == "__main__":
    main()
