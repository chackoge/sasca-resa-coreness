#!/usr/bin/env python3
"""
For each year y in [year_min..year_max], build the cumulative subgraph of nodes
with year <= y, run k-core decomposition, find the max k such that the planted
node belongs to the k-core, then restrict to the (undirected) connected
component of the k-core that contains the planted node.

Output columns:
  year, k, planted_present,
  n_total, n_<type>, prop_<type>          -- full maximal k-core
  n_component, n_<type>_component, prop_<type>_component  -- planted node's
                                                              connected component
"""
import os
import sys
import csv
import argparse
from collections import Counter, deque
import statistics

import ladybug as lb


NODE_TABLE = "nl"
REL_TABLE = "el"


def rows(res):
    while res.has_next():
        yield res.get_next()


def find_planted_node(conn, node_table):
    q = (f"MATCH (n:{node_table}) "
         f"WHERE n.planted_nodes_line_number <> -1 "
         f"RETURN n.node_id, n.planted_nodes_line_number;")
    hits = [(r[0], r[1]) for r in rows(conn.execute(q))]
    if not hits:
        sys.exit("No planted node found.")
    if len(hits) > 1:
        sample = ", ".join(str(h[0]) for h in hits[:5])
        sys.exit(f"Found {len(hits)} planted nodes (e.g. {sample}). "
                 f"Pass --planted-node-id to disambiguate.")
    return hits[0][0]


def get_year_range(conn, node_table):
    q = f"MATCH (n:{node_table}) RETURN min(n.year), max(n.year);"
    for r in rows(conn.execute(q)):
        return int(r[0]), int(r[1])
    sys.exit("Could not determine year range.")


def get_distinct_types(conn, node_table):
    q = f"MATCH (n:{node_table}) RETURN DISTINCT n.type ORDER BY n.type;"
    return [r[0] for r in rows(conn.execute(q))]


def project_year_graph(conn, name, node_table, rel_table, year):
    try:
        conn.execute(f"CALL drop_projected_graph('{name}');")
    except Exception:
        pass
    q = (f"CALL project_graph("
         f"'{name}', "
         f"{{'{node_table}': 'n.year <= {year}'}}, "
         f"['{rel_table}']"
         f");")
    conn.execute(q)


def run_kcore(conn, projected_name):
    q = (f"CALL k_core_decomposition('{projected_name}') "
         f"RETURN node.node_id AS id, k_degree;")
    return {row[0]: row[1] for row in rows(conn.execute(q))}


def fetch_types_and_indeg_for_ids(conn, node_table, ids):
    """Return ({nid: type}, {nid: in_degree}) for the given ids."""
    if not ids:
        return {}, {}
    q = (f"UNWIND $ids AS x "
         f"MATCH (n:{node_table} {{node_id: x}}) "
         f"RETURN n.node_id, n.type, n.in_degree;")
    types, indeg = {}, {}
    res = conn.execute(q, {"ids": list(ids)})
    for r in rows(res):
        types[r[0]] = r[1]
        indeg[r[0]] = r[2]
    return types, indeg


def fetch_induced_edges(conn, rel_table, node_table, ids, year):
    """Fetch all edges (a->b) where both a and b are in ids AND year <= year.
    Returns list of (source_id, target_id) tuples."""
    if not ids:
        return []
    q = (f"MATCH (a:{node_table})-[:{rel_table}]->(b:{node_table}) "
         f"WHERE a.node_id IN $ids AND b.node_id IN $ids "
         f"  AND a.year <= {year} AND b.year <= {year} "
         f"RETURN a.node_id, b.node_id;")
    res = conn.execute(q, {"ids": list(ids)})
    return [(r[0], r[1]) for r in rows(res)]


def component_containing(start, edges, node_set):
    """Undirected BFS from `start` over `edges` restricted to `node_set`."""
    adj = {nid: [] for nid in node_set}
    for a, b in edges:
        if a in adj and b in adj:
            adj[a].append(b)
            adj[b].append(a)
    seen = {start}
    q = deque([start])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v not in seen:
                seen.add(v)
                q.append(v)
    return seen


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--node-table", default=NODE_TABLE)
    p.add_argument("--rel-table", default=REL_TABLE)
    p.add_argument("--planted-node-id", default=None)
    p.add_argument("--year-min", type=int, default=1982)
    p.add_argument("--year-max", type=int, default=None)
    args = p.parse_args()

    if not os.path.exists(args.db):
        sys.exit(f"Database not found: {args.db}")
    os.makedirs(os.path.dirname(os.path.abspath(args.output)) or ".", exist_ok=True)

    print(f"Database:   {args.db}", flush=True)
    print(f"Output CSV: {args.output}", flush=True)

    db = lb.Database(args.db)
    conn = lb.Connection(db)

    print("Loading algo extension...", flush=True)
    try:
        conn.execute("INSTALL algo;")
    except Exception:
        pass
    conn.execute("LOAD algo;")

    if args.planted_node_id is not None:
        try:
            planted_id = int(args.planted_node_id)
        except ValueError:
            planted_id = args.planted_node_id
        print(f"Planted node_id (from --planted-node-id): {planted_id}", flush=True)
    else:
        planted_id = find_planted_node(conn, args.node_table)
        print(f"Planted node_id (auto-detected): {planted_id}", flush=True)

    y_min_db, y_max_db = get_year_range(conn, args.node_table)
    year_min = args.year_min
    year_max = args.year_max if args.year_max is not None else y_max_db
    if year_min < y_min_db:
        print(f"Note: requested year_min={year_min} is before db min {y_min_db}.", flush=True)
    print(f"Year range: {year_min}..{year_max} (db range {y_min_db}..{y_max_db})", flush=True)

    all_types = get_distinct_types(conn, args.node_table)
    print(f"Node types: {all_types}", flush=True)

    summary_rows = []

    for y in range(year_min, year_max + 1):
        graph_name = f"sub_y{y}"
        print(f"\n=== Year <= {y} ===", flush=True)
        try:
            project_year_graph(conn, graph_name, args.node_table, args.rel_table, y)
        except Exception as e:
            print(f"  project_graph failed: {e}", flush=True)
            continue

        coreness = run_kcore(conn, graph_name)
        n_in_snapshot = len(coreness)
        print(f"  Nodes in snapshot: {n_in_snapshot}", flush=True)

        k = coreness.get(planted_id)
        row = {"year": y, "k": "", "planted_present": 0,
               "n_total": 0, "n_component": 0,
               "sum_in_degree_component": "", "median_in_degree_component": ""}
        for t in all_types:
            row[f"n_{t}"] = 0; row[f"prop_{t}"] = ""
            row[f"n_{t}_component"] = 0; row[f"prop_{t}_component"] = ""
        if k is None:
            print(f"  Planted node {planted_id} not present yet -- skipping.", flush=True)
            summary_rows.append(row)
            continue

        # Maximal k-core: all nodes with coreness >= k
        kcore_ids = [nid for nid, kd in coreness.items() if kd >= k]
        n_total = len(kcore_ids)
        print(f"  Planted node's k = {k}, full k-core size = {n_total}", flush=True)

        # Types for the full k-core
        types_by_id_full, indeg_by_id = fetch_types_and_indeg_for_ids(conn, args.node_table, kcore_ids)
        type_counts_full = Counter(types_by_id_full.values())

        # Restrict to the connected component containing the planted node.
        # Fetch edges induced by kcore_ids (both endpoints in set, both year <= y),
        # then undirected BFS.
        edges = fetch_induced_edges(conn, args.rel_table, args.node_table,
                                    kcore_ids, y)
        comp_ids = component_containing(planted_id, edges, set(kcore_ids))
        n_component = len(comp_ids)
        print(f"  Planted component size = {n_component} "
              f"({n_component}/{n_total} = {n_component/n_total:.3f})", flush=True)

        types_by_id_comp = {nid: types_by_id_full.get(nid)
                            for nid in comp_ids if nid in types_by_id_full}
        type_counts_comp = Counter(types_by_id_comp.values())
        indeg_comp = [indeg_by_id[nid] for nid in comp_ids if nid in indeg_by_id]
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

        bd_full = ", ".join(f"{t}={type_counts_full.get(t, 0)}" for t in all_types)
        bd_comp = ", ".join(f"{t}={type_counts_comp.get(t, 0)}" for t in all_types)
        print(f"  Full k-core breakdown: {bd_full}", flush=True)
        print(f"  Component  breakdown: {bd_comp}", flush=True)

    header = ["year", "k", "planted_present", "n_total", "n_component", "sum_in_degree_component", "median_in_degree_component"]
    for t in all_types:
        header.append(f"n_{t}")
        header.append(f"prop_{t}")
        header.append(f"n_{t}_component")
        header.append(f"prop_{t}_component")

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in summary_rows:
            w.writerow([r.get(c, "") for c in header])

    print(f"\nWrote {len(summary_rows)} rows to {args.output}", flush=True)


if __name__ == "__main__":
    main()
