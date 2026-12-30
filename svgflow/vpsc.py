"""Exact one-dimensional VPSC (Variable Placement with Separation Constraints) solver.

Solves the strictly convex quadratic program::

    minimize    0.5 * sum_i  w_i * (x_i - desired_i) ** 2
    subject to  x[right] - x[left] >= gap      for every separation constraint
                x[right] - x[left] == gap      for every equality constraint
                lower_i <= x_i <= upper_i      for every (optional) box bound

Algorithm
---------
The solver is a *block-structured primal active-set method*:

1. **Feasible start** - clip the desired positions into their bounds and push them
   right along the constraint graph (Bellman-Ford longest-path closure). If that
   overshoots an upper bound, restart from the least feasible solution. Positive
   cycles or unsatisfiable bounds raise :class:`VpscInfeasibleError`.
2. **Blocks** - active (tight) constraints form a forest. Each tree is a rigid
   *block* that moves as one unit; a block may additionally be *pinned* by at most
   one active bound. The optimum of a free block is the weighted average of its
   members' desired positions; a pinned block sits on its bound.
3. **Merge (line search)** - every block slides from its current position toward
   its optimum. The first constraint or bound that would become violated stops the
   step; it is added to the active set (two blocks merge, or a block gets pinned).
   Because only *different* blocks can approach each other, the active set always
   stays a forest, which keeps every sub-problem uniquely solvable.
4. **Split (optimality test)** - once all blocks sit at their optimum, the exact
   Lagrange multiplier of every active constraint is recovered by summing spring
   forces up each tree. If all inequality multipliers are non-negative the KKT
   conditions hold and the solution is the unique global optimum. Otherwise the
   most negative constraint is released (its block splits in two) and step 3 resumes.

Every iterate is feasible and the objective never increases, so the method
terminates at the exact optimum (up to floating-point tolerance). The returned
multipliers form a verifiable optimality certificate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, NamedTuple, Sequence

import numpy as np

__all__ = ["SeparationConstraint", "VpscInfeasibleError", "VpscResult", "solve_vpsc"]


class SeparationConstraint(NamedTuple):
    """Separation constraint ``x[right] - x[left] >= gap`` (``== gap`` when ``equality`` is true)."""

    left: int
    right: int
    gap: float = 0.0
    equality: bool = False


class VpscInfeasibleError(ValueError):
    """Raised when no positions satisfy all separation constraints and bounds simultaneously.

    Attributes:
        iis_constraints: Tuple of input constraint indices forming an irreducible inconsistent
            directed cycle or lower-to-upper bound chain.
        iis_lower: Variable index whose lower bound anchors an infeasible bound chain, if any.
        iis_upper: Variable index whose upper bound terminates an infeasible bound chain, if any.
    """

    def __init__(
        self,
        message: str,
        *,
        iis_constraints: Sequence[int] = (),
        iis_lower: int | None = None,
        iis_upper: int | None = None,
    ) -> None:
        super().__init__(message)
        self.iis_constraints: tuple[int, ...] = tuple(int(i) for i in iis_constraints)
        self.iis_lower: int | None = None if iis_lower is None else int(iis_lower)
        self.iis_upper: int | None = None if iis_upper is None else int(iis_upper)


@dataclass(frozen=True)
class VpscResult:
    """Optimal positions plus the KKT certificate returned by :func:`solve_vpsc`.

    Attributes:
        positions: Optimal coordinate of every variable.
        multipliers: Lagrange multiplier (spacer force) of every input constraint, in input
            order. Non-negative for inequalities at the optimum; zero for inactive constraints.
        lower_multipliers: Multiplier of every lower bound (non-negative, zero when inactive).
        upper_multipliers: Multiplier of every upper bound (non-negative, zero when inactive).
        active: Whether each input constraint is tight and part of the final active set.
        objective: ``0.5 * sum(w * (positions - desired) ** 2)`` at the optimum.
        iterations: Number of active-set iterations performed.
    """

    positions: np.ndarray
    multipliers: np.ndarray
    lower_multipliers: np.ndarray
    upper_multipliers: np.ndarray
    active: np.ndarray
    objective: float
    iterations: int


def solve_vpsc(
    desired: Sequence[float] | np.ndarray,
    weights: Sequence[float] | np.ndarray | float | None = None,
    constraints: Iterable[SeparationConstraint | Sequence[Any]] = (),
    *,
    lower: Sequence[float | None] | np.ndarray | float | None = None,
    upper: Sequence[float | None] | np.ndarray | float | None = None,
    initial: Sequence[float] | np.ndarray | None = None,
    tol: float = 1e-9,
    max_iter: int | None = None,
) -> VpscResult:
    """Solve a one-dimensional VPSC quadratic program exactly.

    Args:
        desired: Ideal position ``desired_i`` of every variable.
        weights: Positive spring stiffness ``w_i`` per variable (scalar or sequence; default 1).
        constraints: Separation constraints as :class:`SeparationConstraint` instances or
            tuples ``(left, right)``, ``(left, right, gap)`` or ``(left, right, gap, equality)``.
        lower: Optional lower bound per variable (scalar or sequence; ``None`` / ``-inf`` = unbounded).
        upper: Optional upper bound per variable (scalar or sequence; ``None`` / ``+inf`` = unbounded).
        initial: Optional feasible warm-start positions (ignored if infeasible).
        tol: Relative feasibility / optimality tolerance.
        max_iter: Iteration cap (default ``50 * (n + m) + 100``).

    Returns:
        A :class:`VpscResult` with optimal positions and the KKT multipliers.

    Raises:
        VpscInfeasibleError: If the constraints and bounds admit no feasible solution.
        ValueError: On malformed input (non-finite values, bad indices, non-positive weights).
    """
    if not (tol > 0.0 and np.isfinite(tol)):
        raise ValueError("tol must be a positive finite number")
    t0 = np.array(desired, dtype=float).reshape(-1)
    n = int(t0.size)
    if not np.all(np.isfinite(t0)):
        raise ValueError("desired positions must be finite")
    w = _vector(weights, n, 1.0, "weights")
    if np.any(~np.isfinite(w)) or np.any(w <= 0.0):
        raise ValueError("weights must be positive and finite")
    lo = _bounds(lower, n, -np.inf, "lower")
    hi = _bounds(upper, n, np.inf, "upper")
    user_m, keep, L, R, G, EQ = _parse_constraints(constraints, n)

    finite_vals = [np.abs(t0), np.abs(G)]
    for b in (lo, hi):
        fin = b[np.isfinite(b)]
        if fin.size:
            finite_vals.append(np.abs(fin))
    scale = max(1.0, max((float(v.max()) for v in finite_vals if v.size), default=1.0))
    eps = tol * scale

    bad_bounds = (lo == np.inf) | (hi == -np.inf) | (lo > hi + eps)
    if np.any(bad_bounds):
        v_bad = int(np.flatnonzero(bad_bounds)[0])
        raise VpscInfeasibleError(
            "some lower bound exceeds its upper bound",
            iis_lower=v_bad,
            iis_upper=v_bad,
        )
    # Self-constraints x_i - x_i >= gap are either trivially satisfied or infeasible.
    self_loop = L == R
    if np.any(self_loop):
        bad = (G > eps) | (EQ & (np.abs(G) > eps))
        if np.any(self_loop & bad):
            c_bad = int(keep[np.flatnonzero(self_loop & bad)[0]])
            raise VpscInfeasibleError(
                "a constraint relates a variable to itself with a nonzero gap",
                iis_constraints=(c_bad,),
            )
        keep, L, R, G, EQ = keep[~self_loop], L[~self_loop], R[~self_loop], G[~self_loop], EQ[~self_loop]

    if n == 0:
        z = np.zeros(0)
        return VpscResult(z, np.zeros(user_m), z, z, np.zeros(user_m, dtype=bool), 0.0, 0)

    x = _feasible_start(t0, lo, hi, keep, L, R, G, EQ, eps, initial)
    lam_tol = tol * max(1.0, float(w.max()) * scale)
    solver = _BlockActiveSet(t0, w, lo, hi, L, R, G, EQ, x, eps, lam_tol)
    limit = int(max_iter) if max_iter is not None else 50 * (n + int(L.size)) + 100
    iterations = solver.run(limit)

    pos = solver.P[solver.bid] + solver.off
    multipliers = np.zeros(user_m)
    active = np.zeros(user_m, dtype=bool)
    if keep.size:
        multipliers[keep] = solver.lam
        active[keep] = solver.active
    objective = 0.5 * float(np.dot(w, (pos - t0) ** 2))
    return VpscResult(pos, multipliers, solver.mu_lo, solver.mu_hi, active, objective, iterations)


# --------------------------------------------------------------------------- #
# Input normalization
# --------------------------------------------------------------------------- #


def _vector(values: Any, n: int, fill: float, name: str) -> np.ndarray:
    """Broadcast ``values`` (``None``, scalar or sequence) to a float vector of length ``n``."""
    if values is None:
        return np.full(n, fill, dtype=float)
    arr = np.array(values, dtype=float)
    if arr.ndim == 0:
        return np.full(n, float(arr), dtype=float)
    arr = arr.reshape(-1)
    if arr.size != n:
        raise ValueError(f"{name} must have length {n}, got {arr.size}")
    return arr


def _bounds(values: Any, n: int, fill: float, name: str) -> np.ndarray:
    """Normalize a bound specification where ``None`` entries mean "unbounded"."""
    if values is None or np.isscalar(values):
        arr = _vector(values, n, fill, name)
    else:
        arr = np.array([fill if v is None else float(v) for v in values], dtype=float)
        if arr.size != n:
            raise ValueError(f"{name} must have length {n}, got {arr.size}")
    if np.any(np.isnan(arr)):
        raise ValueError(f"{name} bounds must not be NaN")
    return arr


def _parse_constraints(
    constraints: Iterable[SeparationConstraint | Sequence[Any]], n: int
) -> tuple[int, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(count, keep_idx, left, right, gap, equality)`` arrays for the input constraints."""
    lefts: list[int] = []
    rights: list[int] = []
    gaps: list[float] = []
    eqs: list[bool] = []
    for item in constraints:
        if len(item) < 2 or len(item) > 4:
            raise ValueError(f"constraint must be (left, right[, gap[, equality]]), got {item!r}")
        left, right = int(item[0]), int(item[1])
        gap = float(item[2]) if len(item) > 2 else 0.0
        equality = bool(item[3]) if len(item) > 3 else False
        if not (0 <= left < n and 0 <= right < n):
            raise ValueError(f"constraint {item!r} references a variable outside [0, {n})")
        if not np.isfinite(gap):
            raise ValueError(f"constraint {item!r} has a non-finite gap")
        lefts.append(left)
        rights.append(right)
        gaps.append(gap)
        eqs.append(equality)
    m = len(lefts)
    return (
        m,
        np.arange(m, dtype=np.intp),
        np.array(lefts, dtype=np.intp),
        np.array(rights, dtype=np.intp),
        np.array(gaps, dtype=float),
        np.array(eqs, dtype=bool),
    )


# --------------------------------------------------------------------------- #
# Phase 1: feasible starting point
# --------------------------------------------------------------------------- #


def _extract_positive_cycle(
    n: int,
    src: np.ndarray,
    dst: np.ndarray,
    wgt: np.ndarray,
    arc_user: np.ndarray,
) -> tuple[int, ...]:
    """Return user constraint indices forming a positive-weight directed cycle via Bellman-Ford predecessors."""
    dist = np.zeros(n, dtype=float)
    pred_node = np.full(n, -1, dtype=np.intp)
    pred_arc = np.full(n, -1, dtype=np.intp)
    m_arcs = int(src.size)
    last_v = -1
    for _ in range(n + 1):
        last_v = -1
        for k in range(m_arcs):
            u_k = int(src[k])
            v_k = int(dst[k])
            cand = dist[u_k] + float(wgt[k])
            if cand > dist[v_k] + 1e-12:
                dist[v_k] = cand
                pred_node[v_k] = u_k
                pred_arc[v_k] = int(arc_user[k])
                last_v = v_k
        if last_v == -1:
            break
    if last_v == -1:
        return ()
    cur = last_v
    for _ in range(n):
        nxt = int(pred_node[cur])
        if nxt < 0:
            break
        cur = nxt
    cycle_arcs: list[int] = []
    seen_nodes: dict[int, int] = {}
    v = cur
    while v >= 0 and v not in seen_nodes:
        seen_nodes[v] = len(cycle_arcs)
        c_id = int(pred_arc[v])
        if c_id >= 0:
            cycle_arcs.append(c_id)
        v = int(pred_node[v])
    if v in seen_nodes:
        cycle_arcs = cycle_arcs[seen_nodes[v] :]
    cycle_arcs.reverse()
    return tuple(dict.fromkeys(cycle_arcs))


def _extract_bound_overflow_chain(
    lo: np.ndarray,
    hi: np.ndarray,
    floor: float,
    src: np.ndarray,
    dst: np.ndarray,
    wgt: np.ndarray,
    arc_user: np.ndarray,
    eps: float,
) -> tuple[tuple[int, ...], int | None, int | None]:
    """Return ``(iis_constraints, iis_lower, iis_upper)`` for an infeasible lower-to-upper bound path."""
    n = int(lo.size)
    dist = np.where(np.isfinite(lo), lo, floor).astype(float, copy=True)
    pred_node = np.full(n, -1, dtype=np.intp)
    pred_arc = np.full(n, -1, dtype=np.intp)
    m_arcs = int(src.size)
    for _ in range(n):
        changed = False
        for k in range(m_arcs):
            u_k = int(src[k])
            v_k = int(dst[k])
            cand = dist[u_k] + float(wgt[k])
            if cand > dist[v_k] + 1e-12:
                dist[v_k] = cand
                pred_node[v_k] = u_k
                pred_arc[v_k] = int(arc_user[k])
                changed = True
        if not changed:
            break
    over = np.flatnonzero(dist > hi + eps)
    if over.size == 0:
        return ((), None, None)
    w_end = int(over[int(np.argmax(dist[over] - hi[over]))])
    chain_arcs: list[int] = []
    seen_v: set[int] = set()
    v = w_end
    while pred_node[v] >= 0 and v not in seen_v:
        seen_v.add(v)
        c_id = int(pred_arc[v])
        if c_id >= 0:
            chain_arcs.append(c_id)
        v = int(pred_node[v])
    chain_arcs.reverse()
    u_start = v if np.isfinite(lo[v]) else None
    return (tuple(dict.fromkeys(chain_arcs)), u_start, w_end)


def _closure(
    x: np.ndarray,
    src: np.ndarray,
    dst: np.ndarray,
    wgt: np.ndarray,
    arc_user: np.ndarray,
    eps: float,
) -> np.ndarray:
    """Push ``x`` right until ``x[dst] >= x[src] + wgt`` holds (Bellman-Ford longest-path closure)."""
    x = x.copy()
    if src.size == 0:
        return x
    for _ in range(x.size + 1):
        new = x.copy()
        np.maximum.at(new, dst, x[src] + wgt)
        if not np.any(new > x + eps):
            return new
        x = new
    cyc = _extract_positive_cycle(int(x.size), src, dst, wgt, arc_user)
    raise VpscInfeasibleError(
        "separation constraints contain a positive-length cycle",
        iis_constraints=cyc,
    )


def _is_feasible(
    x: np.ndarray, lo: np.ndarray, hi: np.ndarray,
    L: np.ndarray, R: np.ndarray, G: np.ndarray, EQ: np.ndarray, eps: float,
) -> bool:
    """Return whether ``x`` satisfies every bound and constraint within ``eps``."""
    if np.any(x < lo - eps) or np.any(x > hi + eps):
        return False
    if L.size:
        slack = x[R] - x[L] - G
        if np.any(slack < -eps) or np.any(EQ & (slack > eps)):
            return False
    return True


def _feasible_start(
    t0: np.ndarray, lo: np.ndarray, hi: np.ndarray,
    keep: np.ndarray, L: np.ndarray, R: np.ndarray, G: np.ndarray, EQ: np.ndarray,
    eps: float, initial: Any,
) -> np.ndarray:
    """Return a feasible point (warm start, clipped-ideal closure, or least feasible solution)."""
    if initial is not None:
        x0 = np.array(initial, dtype=float).reshape(-1)
        if x0.size == t0.size and np.all(np.isfinite(x0)) and _is_feasible(x0, lo, hi, L, R, G, EQ, eps):
            return x0
    src = np.concatenate([L, R[EQ]])
    dst = np.concatenate([R, L[EQ]])
    wgt = np.concatenate([G, -G[EQ]])
    arc_user = np.concatenate([keep, keep[EQ]])
    x = _closure(np.clip(t0, lo, hi), src, dst, wgt, arc_user, eps)
    if np.all(x <= hi + eps):
        return x
    # Least feasible solution: every variable starts at its lower bound (or a floor so low that it
    # can never be the reason an upper bound is exceeded), then propagates along the constraints.
    finite = [t0, lo[np.isfinite(lo)], hi[np.isfinite(hi)]]
    floor = min(float(v.min()) for v in finite if v.size) - float(np.abs(G).sum()) - 1.0
    x = _closure(np.where(np.isfinite(lo), lo, floor), src, dst, wgt, arc_user, eps)
    if np.any(x > hi + eps):
        chain_c, u_lo, w_hi = _extract_bound_overflow_chain(lo, hi, floor, src, dst, wgt, arc_user, eps)
        raise VpscInfeasibleError(
            "separation constraints cannot fit within the given bounds",
            iis_constraints=chain_c,
            iis_lower=u_lo,
            iis_upper=w_hi,
        )
    return x


# --------------------------------------------------------------------------- #
# Phase 2: block-structured primal active-set iteration
# --------------------------------------------------------------------------- #


class _BlockActiveSet:
    """Mutable block / working-set state of the primal active-set VPSC iteration.

    Variable ``v`` lives in block ``bid[v]`` (a block id is always the index of one of its
    members) at position ``P[bid[v]] + off[v]``; storing block positions instead of variable
    positions keeps every block perfectly rigid regardless of floating-point drift.
    """

    def __init__(
        self,
        t0: np.ndarray, w: np.ndarray, lo: np.ndarray, hi: np.ndarray,
        L: np.ndarray, R: np.ndarray, G: np.ndarray, EQ: np.ndarray,
        x: np.ndarray, eps: float, lam_tol: float,
    ) -> None:
        """Initialize singleton blocks at feasible point ``x`` and pre-merge equality constraints."""
        n = int(t0.size)
        m = int(L.size)
        self.n, self.m = n, m
        self.t0, self.w, self.lo, self.hi = t0, w, lo, hi
        self.L, self.R, self.G, self.EQ = L, R, G, EQ
        self.Ll, self.Rl, self.Gl, self.EQl = L.tolist(), R.tolist(), G.tolist(), EQ.tolist()
        self.wl, self.t0l = w.tolist(), t0.tolist()
        self.eps, self.lam_tol = eps, lam_tol

        self.off = np.zeros(n)
        self.bid = np.arange(n, dtype=np.intp)
        self.P = np.array(x, dtype=float)
        self.T = t0.copy()  # target (EQP optimum) per block; singletons are unconstrained
        self.members: list[list[int]] = [[i] for i in range(n)]
        self.sum_w: list[float] = w.tolist()
        self.sum_wd: list[float] = (w * t0).tolist()
        self.pin_var: list[int] = [-1] * n
        self.pin_side: list[int] = [0] * n  # -1 lower bound, +1 upper bound

        self.active = np.zeros(m, dtype=bool)
        self.adj: list[list[int]] = [[] for _ in range(n)]
        self.lam = np.zeros(m)
        self.mu_lo = np.zeros(n)
        self.mu_hi = np.zeros(n)
        self.lo_idx = np.flatnonzero(np.isfinite(lo))
        self.hi_idx = np.flatnonzero(np.isfinite(hi))
        self._parent = [-1] * n
        self._mark = [0] * n
        self._stamp = 0

        for k in np.flatnonzero(EQ).tolist():
            if self.bid[self.Ll[k]] != self.bid[self.Rl[k]]:
                self._merge(k)
            elif abs(self.off[self.Rl[k]] - self.off[self.Ll[k]] - self.Gl[k]) > 1e3 * eps:
                raise VpscInfeasibleError("equality constraints are mutually inconsistent")

    # -- block bookkeeping -------------------------------------------------- #

    def _target(self, b: int) -> float:
        """Return the equality-constrained optimum position of block ``b``."""
        v = self.pin_var[b]
        if v >= 0:
            bound = self.lo[v] if self.pin_side[b] < 0 else self.hi[v]
            return float(bound) - float(self.off[v])
        return self.sum_wd[b] / self.sum_w[b]

    def _merge(self, k: int) -> None:
        """Activate constraint ``k`` and merge the two blocks it connects (smaller into larger)."""
        l, r, g = self.Ll[k], self.Rl[k], self.Gl[k]
        a, b = int(self.bid[l]), int(self.bid[r])
        off = self.off
        if len(self.members[a]) >= len(self.members[b]):
            keep, move, shift = a, b, float(off[l]) + g - float(off[r])
        else:
            keep, move, shift = b, a, float(off[r]) - g - float(off[l])
        moved = self.members[move]
        off[moved] += shift
        self.bid[moved] = keep
        self.members[keep].extend(moved)
        self.members[move] = []
        self.sum_wd[keep] += self.sum_wd[move] - shift * self.sum_w[move]
        self.sum_w[keep] += self.sum_w[move]
        if self.pin_var[move] >= 0:
            self.pin_var[keep], self.pin_side[keep] = self.pin_var[move], self.pin_side[move]
            self.pin_var[move] = -1
            self.P[keep] = self._target(keep)
        self.T[keep] = self._target(keep)
        self.T[move] = self.P[move]  # dead slot: zero displacement
        self.active[k] = True
        self.adj[l].append(k)
        self.adj[r].append(k)

    def _pin(self, v: int, side: int) -> None:
        """Activate the lower (``side=-1``) or upper (``side=+1``) bound of variable ``v``."""
        b = int(self.bid[v])
        self.pin_var[b], self.pin_side[b] = v, side
        p = self._target(b)
        self.P[b] = p
        self.T[b] = p

    def _unpin(self, b: int) -> None:
        """Release the active bound of block ``b``."""
        self.pin_var[b] = -1
        self.pin_side[b] = 0
        self.T[b] = self._target(b)

    def _split(self, k: int) -> None:
        """Deactivate constraint ``k`` and split its block into the two resulting subtrees."""
        l, r = self.Ll[k], self.Rl[k]
        self.active[k] = False
        self.adj[l].remove(k)
        self.adj[r].remove(k)
        b = int(self.bid[l])
        self._stamp += 1
        stamp, mark, adj, Ll, Rl = self._stamp, self._mark, self.adj, self.Ll, self.Rl
        comp = [l]
        mark[l] = stamp
        i = 0
        while i < len(comp):
            u = comp[i]
            i += 1
            for c in adj[u]:
                v = Rl[c] if Ll[c] == u else Ll[c]
                if mark[v] != stamp:
                    mark[v] = stamp
                    comp.append(v)
        other = [v for v in self.members[b] if mark[v] != stamp]
        id1 = b if mark[b] == stamp else l
        id2 = r if mark[b] == stamp else b
        pv, side = self.pin_var[b], self.pin_side[b]
        self.pin_var[b] = -1
        old_pos = float(self.P[b])
        wl, t0l, off = self.wl, self.t0l, self.off
        for bid_new, mem in ((id1, comp), (id2, other)):
            self.members[bid_new] = mem
            self.bid[mem] = bid_new
            sw = 0.0
            swd = 0.0
            for v in mem:
                sw += wl[v]
                swd += wl[v] * (t0l[v] - off[v])
            self.sum_w[bid_new] = sw
            self.sum_wd[bid_new] = swd
            self.pin_var[bid_new] = -1
            self.P[bid_new] = old_pos
        if pv >= 0:
            owner = id1 if mark[pv] == stamp else id2
            self.pin_var[owner], self.pin_side[owner] = pv, side
        self.T[id1] = self._target(id1)
        self.T[id2] = self._target(id2)

    # -- iteration ---------------------------------------------------------- #

    def _line_search(self, db: np.ndarray) -> tuple[float, str | None, int]:
        """Return ``(alpha, kind, index)`` of the first constraint/bound blocking the step ``db``."""
        eps = self.eps
        alpha, kind, idx = 1.0, None, -1
        x: np.ndarray | None = None
        if self.m:
            rate = db[self.R] - db[self.L]
            cand = np.flatnonzero(rate < -eps)
            if cand.size:
                x = self.P[self.bid] + self.off
                slack = x[self.R[cand]] - x[self.L[cand]] - self.G[cand]
                steps = np.maximum(slack, 0.0) / -rate[cand]
                j = int(np.argmin(steps))
                if steps[j] < alpha:
                    alpha, kind, idx = float(steps[j]), "c", int(cand[j])
        for vars_b, sign, bound, tag in ((self.lo_idx, -1.0, self.lo, "lo"), (self.hi_idx, 1.0, self.hi, "hi")):
            if not vars_b.size:
                continue
            rate_b = sign * db[vars_b]  # rate at which the bound slack shrinks
            cand = np.flatnonzero(rate_b > eps)
            if not cand.size:
                continue
            if x is None:
                x = self.P[self.bid] + self.off
            vi = vars_b[cand]
            slack = sign * (bound[vi] - x[vi])
            steps = np.maximum(slack, 0.0) / rate_b[cand]
            j = int(np.argmin(steps))
            if steps[j] < alpha:
                alpha, kind, idx = float(steps[j]), tag, int(vi[j])
        return alpha, kind, idx

    def _multipliers(self) -> tuple[str, int] | None:
        """Recover all KKT multipliers; return the most negative releasable one (or ``None`` if optimal)."""
        x = self.P[self.bid] + self.off
        acc = (self.w * (x - self.t0)).tolist()  # gradient, accumulated into subtree force sums
        lam = [0.0] * self.m
        mu_lo = np.zeros(self.n)
        mu_hi = np.zeros(self.n)
        Ll, Rl, EQl, adj, parent = self.Ll, self.Rl, self.EQl, self.adj, self._parent
        worst_val = -self.lam_tol
        worst: tuple[str, int] | None = None
        for b, mem in enumerate(self.members):
            if not mem:
                continue
            pv = self.pin_var[b]
            if len(mem) == 1 and pv < 0:
                continue
            root = pv if pv >= 0 else mem[0]
            parent[root] = -1
            order = [root]
            i = 0
            while i < len(order):
                u = order[i]
                i += 1
                pu = parent[u]
                for c in adj[u]:
                    if c != pu:
                        v = Rl[c] if Ll[c] == u else Ll[c]
                        parent[v] = c
                        order.append(v)
            for j in range(len(order) - 1, 0, -1):
                v = order[j]
                c = parent[v]
                s = acc[v]
                if Rl[c] == v:
                    lam_c, u = s, Ll[c]
                else:
                    lam_c, u = -s, Rl[c]
                lam[c] = lam_c
                acc[u] += s
                if not EQl[c] and lam_c < worst_val:
                    worst_val, worst = lam_c, ("c", c)
            if pv >= 0:
                total = acc[root]
                if self.pin_side[b] < 0:
                    mu = total
                    mu_lo[pv] = mu
                else:
                    mu = -total
                    mu_hi[pv] = mu
                if mu < worst_val:
                    worst_val, worst = mu, ("b", b)
        self.lam = np.array(lam, dtype=float)
        self.mu_lo, self.mu_hi = mu_lo, mu_hi
        return worst

    def run(self, max_iter: int) -> int:
        """Iterate merge / split steps until the KKT conditions hold; return the iteration count."""
        eps = self.eps
        for it in range(1, max_iter + 1):
            delta = self.T - self.P
            db = delta[self.bid]
            if float(np.max(np.abs(db))) <= eps:
                self.P = self.T.copy()
                worst = self._multipliers()
                if worst is None:
                    return it
                kind, idx = worst
                if kind == "c":
                    self._split(idx)
                else:
                    self._unpin(idx)
                continue
            alpha, kind, idx = self._line_search(db)
            if kind is None:
                self.P = self.T.copy()
                continue
            self.P += alpha * delta
            if kind == "c":
                self._merge(idx)
            else:
                self._pin(idx, -1 if kind == "lo" else 1)
        raise RuntimeError(f"VPSC did not converge within {max_iter} iterations")
