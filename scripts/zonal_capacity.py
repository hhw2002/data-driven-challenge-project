"""How much a group of REE nodes could take at the same time, shared zones counted once.

REE caps each node's margin at the margin of every zone it belongs to (binudos for
short-circuit, static and dynamic zones; see build_ree_nodes.py). Nodes in one zone
share that zonal margin, so adding up their margins counts it more than once. A
node can sit in several overlapping static zones, so a simple per-zone rescale is
not enough.

The total here is the answer to a small linear programme: give each node an amount
a_n between 0 and its own capacity (its physical margin, or what REE opens to
requests), such that for every zone the nodes of the group inside it add up to no
more than that zone's margin, and make the sum of a_n as large as possible. That
sum is the most the group could connect simultaneously.

Only the group's own nodes enter, so a zone that also covers nodes outside the group
(a zone crossing a province border) is offered entirely to the group: province totals
can add up to slightly more than the national total.
"""
import numpy as np
import pandas as pd
from scipy.optimize import linprog

CRITERIA = ("wscr", "static", "dynamic")


def max_simultaneous(nodes: pd.DataFrame, zones: pd.DataFrame, cap_col: str) -> float:
    """Largest total of cap_col the nodes could take at once, within every zone's margin.

    nodes: rows of ree_nudos_peninsula.csv (needs cap_col and zones_<criterion>).
    zones: ree_zonas_peninsula.csv (criterio, zona, margen_zonal_mw).
    """
    caps = nodes[cap_col].fillna(0).clip(lower=0).to_numpy(dtype=float)
    if len(caps) == 0 or caps.sum() == 0:
        return 0.0
    margin = {(c, z): m for c, z, m in zip(zones["criterio"], zones["zona"], zones["margen_zonal_mw"])}

    rows, limits = [], []
    for crit in CRITERIA:
        members: dict[str, list[int]] = {}
        for i, value in enumerate(nodes[f"zones_{crit}"].fillna("")):
            for zone in filter(None, str(value).split("; ")):
                members.setdefault(zone, []).append(i)
        for zone, idx in members.items():
            if len(idx) < 2 or (crit, zone) not in margin:
                continue  # a lone node's own margin already respects its zone
            row = np.zeros(len(caps))
            row[idx] = 1.0
            rows.append(row)
            limits.append(margin[(crit, zone)])

    if not rows:
        return float(caps.sum())
    res = linprog(-np.ones(len(caps)), A_ub=np.array(rows), b_ub=np.array(limits),
                  bounds=list(zip(np.zeros(len(caps)), caps)), method="highs")
    if not res.success:
        raise RuntimeError(f"zonal capacity LP failed: {res.message}")
    return float(-res.fun)
