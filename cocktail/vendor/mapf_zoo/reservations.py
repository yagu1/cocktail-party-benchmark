"""Excerpt from MultiRobotBattle lifelong/token_passing.py at pinned commit.
Modified file: only the two reservation helpers are extracted; their bodies
are unchanged. See LICENSE and NOTICE.md in this directory.
"""

def _cell_at(path: list, t: int):
    """Agent's cell at time ``t``: it holds the last cell once the path ends."""
    return path[t] if t < len(path) else path[-1]


def _reservations(plan: dict, ids, exclude, horizon: int):
    """Render the token (every *other* agent's committed path) as constraints.

    Returns ``(vertex, edge)`` sets in :func:`plan_path`'s format. Each other
    agent reserves its cell at every time, and — crucially for a lifelong run —
    holds its final (resting) cell for all later times up to ``horizon``, so a
    parked agent's endpoint is reserved indefinitely. Edge reservations forbid
    swapping across any move the other agent makes.
    """
    vertex = set()
    edge = set()
    for b in ids:
        if b == exclude:
            continue
        p = plan[b]
        for t in range(horizon + 1):
            vertex.add((_cell_at(p, t), t))
        # forbid swapping across b's move p[t] -> p[t+1]: the planning agent must
        # not make the reverse traversal arriving at t+1 (plan_path keys edge
        # constraints (frm, to, arrival_time), so the time is t+1, not t).
        for t in range(min(len(p) - 1, horizon)):
            edge.add((p[t + 1], p[t], t + 1))
    return frozenset(vertex), frozenset(edge)
