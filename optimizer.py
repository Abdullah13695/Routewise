"""
Multi-destination route optimisation (Module 3).

Algorithms (from the proposal):
  * Nearest Neighbor : builds a first visiting order greedily.
  * 2-opt            : improves an order by reversing segments while that lowers the cost.
  * Exact search     : for small trips (<= EXACT_LIMIT free stops) every order is tested,
                       so the app can tell the user the true best order for the data.

Cost matrices come from road-network data (OSRM): node 0 is the starting point and
nodes 1..n are the stops.  The matrix holds either distance or duration, depending on the
objective chosen by the user.  Stops marked "fixed" keep their position in the order.

Nearest Neighbor and 2-opt are heuristics and do not guarantee the optimum; the exact
search is used when the number of free stops is small enough.
"""
from itertools import permutations

EXACT_LIMIT = 8


def order_cost(order, matrix, return_to_start=False):
    """Cost of: start -> order[0] -> order[1] ... (-> start)."""
    if not order:
        return 0.0
    total = matrix[0][order[0]]
    for a, b in zip(order, order[1:]):
        total += matrix[a][b]
    if return_to_start:
        total += matrix[order[-1]][0]
    return total


def _split_fixed(original_order, fixed):
    """Return (slots, free_items). slots[pos] is a stop index if pinned, else None."""
    slots = [s if s in fixed else None for s in original_order]
    free = [s for s in original_order if s not in fixed]
    return slots, free


def _fill(slots, free_order):
    it = iter(free_order)
    return [s if s is not None else next(it) for s in slots]


def nearest_neighbor(matrix, original_order, fixed=frozenset()):
    slots, free = _split_fixed(original_order, fixed)
    remaining = list(free)
    result = []
    current = 0
    for slot in slots:
        if slot is not None:
            result.append(slot)
            current = slot
        else:
            nxt = min(remaining, key=lambda x: (matrix[current][x], x))
            remaining.remove(nxt)
            result.append(nxt)
            current = nxt
    return result


def two_opt(matrix, order, original_order, fixed=frozenset(), return_to_start=False):
    slots, _ = _split_fixed(original_order, fixed)
    free_positions = [i for i, s in enumerate(slots) if s is None]
    free = [order[i] for i in free_positions]
    best = list(order)
    best_cost = order_cost(best, matrix, return_to_start)
    improved = True
    while improved:
        improved = False
        for i in range(len(free) - 1):
            for j in range(i + 1, len(free)):
                candidate_free = free[:i] + free[i:j + 1][::-1] + free[j + 1:]
                candidate = _fill(slots, candidate_free)
                cost = order_cost(candidate, matrix, return_to_start)
                if cost < best_cost - 1e-9:
                    best, best_cost, free = candidate, cost, candidate_free
                    improved = True
    return best


def exact_best(matrix, original_order, fixed=frozenset(), return_to_start=False):
    slots, free = _split_fixed(original_order, fixed)
    if len(free) > EXACT_LIMIT:
        return None
    best, best_cost = None, float("inf")
    for perm in permutations(free):
        candidate = _fill(slots, perm)
        cost = order_cost(candidate, matrix, return_to_start)
        if cost < best_cost - 1e-9:
            best, best_cost = candidate, cost
    return best if best is not None else list(original_order)


def optimize(matrix, original_order, fixed=frozenset(), return_to_start=False):
    """
    Run the algorithms and return the best order found.

    matrix         : (n+1) x (n+1) cost matrix, node 0 = start
    original_order : list of stop indices (1..n) in the order the user entered them
    fixed          : set of stop indices that must keep their current position
    """
    fixed = frozenset(fixed)
    nn = nearest_neighbor(matrix, original_order, fixed)
    improved = two_opt(matrix, nn, original_order, fixed, return_to_start)
    exact = exact_best(matrix, original_order, fixed, return_to_start)

    candidates = [("nearest_neighbor", nn), ("two_opt", improved)]
    if exact is not None:
        candidates.append(("exact", exact))
    # the user's own order is also a candidate: never return something worse
    candidates.append(("original", list(original_order)))

    method, best = min(candidates, key=lambda c: (order_cost(c[1], matrix, return_to_start),
                                                    # prefer simpler method on ties
                                                    ["original", "nearest_neighbor", "two_opt", "exact"].index(c[0])))
    return {
        "order": best,
        "method": method,
        "cost": order_cost(best, matrix, return_to_start),
        "original_cost": order_cost(list(original_order), matrix, return_to_start),
        "nearest_neighbor_cost": order_cost(nn, matrix, return_to_start),
        "two_opt_cost": order_cost(improved, matrix, return_to_start),
        "exact_cost": order_cost(exact, matrix, return_to_start) if exact is not None else None,
        "exact_used": exact is not None,
    }
