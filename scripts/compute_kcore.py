#!/usr/bin/env python3
"""
Compute k-core decomposition for all nodes in a Ladybug database using the
native `algo` extension; export nodelist_kcore.csv (all `nl` columns + coreness).

Pass --db and --output explicitly (no hardcoded defaults).
"""
import os
import sys
import csv
import argparse

import ladybug as lb


NODE_TABLE = "nl"
REL_TABLE = "el"
PROJECTED_GRAPH = "kcore_graph"


def rows(res):
    while res.has_next():
        yield res.get_next()


def get_node_columns_and_pk(conn, node_table):
    cols, pk = [], None
    for row in rows(conn.execute(f"CALL table_info('{node_table}') RETURN *;")):
        col_name = row[1]
        is_pk = row[-1]
        cols.append(col_name)
        if pk is None and (is_pk is True or is_pk == 1 or is_pk == "True"):
            pk = col_name
    if pk is None and cols:
        pk = cols[0]
    return cols, pk


def ensure_algo(conn):
    try:
        conn.execute("INSTALL algo;")
    except Exception as e:
        print(f"  (INSTALL algo note: {e})")
    conn.execute("LOAD algo;")


def project_graph(conn, name, node_table, rel_table):
    conn.execute(f"CALL project_graph('{name}', ['{node_table}'], ['{rel_table}']);")


def run_kcore(conn, projected_name, pk_col):
    q = (f"CALL k_core_decomposition('{projected_name}') "
         f"RETURN node.{pk_col} AS id, k_degree;")
    return {row[0]: row[1] for row in rows(conn.execute(q))}


def fetch_nodes(conn, node_table, columns):
    col_expr = ", ".join(f"n.{c}" for c in columns)
    return [tuple(r) for r in rows(conn.execute(
        f"MATCH (n:{node_table}) RETURN {col_expr};"))]


def write_csv(path, header, data_rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(data_rows)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--node-table", default=NODE_TABLE)
    p.add_argument("--rel-table", default=REL_TABLE)
    p.add_argument("--graph-name", default=PROJECTED_GRAPH)
    args = p.parse_args()

    if not os.path.exists(args.db):
        sys.exit(f"Database path not found: {args.db}")
    os.makedirs(os.path.dirname(os.path.abspath(args.output)) or ".", exist_ok=True)

    print(f"Database:    {args.db}", flush=True)
    print(f"Output CSV:  {args.output}", flush=True)

    db = lb.Database(args.db)
    conn = lb.Connection(db)

    print("Loading algo extension...", flush=True)
    ensure_algo(conn)

    print("Inspecting node table schema...", flush=True)
    columns, pk = get_node_columns_and_pk(conn, args.node_table)
    if not columns:
        sys.exit(f"Could not read columns from node table '{args.node_table}'.")
    print(f"  Columns: {columns}", flush=True)
    print(f"  Primary key: {pk}", flush=True)

    print(f"Projecting graph '{args.graph_name}'...", flush=True)
    project_graph(conn, args.graph_name, args.node_table, args.rel_table)

    print("Running k_core_decomposition...", flush=True)
    coreness = run_kcore(conn, args.graph_name, pk)
    if coreness:
        print(f"  Got coreness for {len(coreness)} nodes "
              f"(max k_degree = {max(coreness.values())})", flush=True)
    else:
        print("  WARNING: k_core_decomposition returned no rows.", flush=True)

    print("Fetching node rows...", flush=True)
    node_rows = fetch_nodes(conn, args.node_table, columns)
    print(f"  {len(node_rows)} nodes in '{args.node_table}'", flush=True)

    pk_idx = columns.index(pk)
    out_rows = []
    missing = 0
    for r in node_rows:
        nid = r[pk_idx]
        if nid in coreness:
            out_rows.append(list(r) + [coreness[nid]])
        else:
            out_rows.append(list(r) + [""])
            missing += 1

    write_csv(args.output, list(columns) + ["coreness"], out_rows)
    print(f"Wrote {len(out_rows)} rows to {args.output}", flush=True)
    if missing:
        print(f"  Note: {missing} nodes had no k_degree returned.", flush=True)


if __name__ == "__main__":
    main()
