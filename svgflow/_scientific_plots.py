"""Pure-NumPy numerical routines for contour, KDE, histogram, and ECDF plots."""

from __future__ import annotations

import math
from typing import Literal, Sequence

import numpy as np


def auto_contour_levels(vmin: float, vmax: float, levels: int | Sequence[float]) -> list[float]:
    """Resolve ``levels`` (count or explicit sequence) into sorted distinct contour thresholds."""
    if not isinstance(levels, (int, np.integer)):
        vals = sorted({float(v) for v in levels if np.isfinite(float(v))})
        if not vals:
            raise ValueError("contour levels sequence must contain at least one finite value")
        return vals
    n = int(levels)
    if n < 1:
        raise ValueError("contour levels count must be >= 1")
    span = float(vmax) - float(vmin)
    if span <= 1e-12 * max(1.0, abs(vmin), abs(vmax)):
        return [float(vmin)]
    raw_step = span / (n + 1)
    mag = 10.0 ** math.floor(math.log10(raw_step))
    candidates = [m * mag for m in (0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 2.5, 5.0, 10.0)]
    best_levels: list[float] = []
    best_err = float("inf")
    for step in candidates:
        k0 = math.ceil((vmin + 1e-9 * step) / step)
        k1 = math.floor((vmax - 1e-9 * step) / step)
        if k1 < k0:
            continue
        cnt = k1 - k0 + 1
        err = abs(cnt - n) + (2.5 if cnt < 2 and n >= 2 else 0.0)
        if err < best_err:
            best_err = err
            best_levels = [round(k * step, 12) for k in range(k0, k1 + 1)]
    if not best_levels:
        arr = np.linspace(vmin, vmax, n + 2)[1:-1]
        best_levels = [float(v) for v in arr]
    return [0.0 if abs(v) <= 1e-12 * span else float(v) for v in best_levels]


def _clip_poly_halfspace(
    poly: list[tuple[float, float, float]],
    thresh: float,
    keep_ge: bool,
) -> list[tuple[float, float, float]]:
    """Clip a 3D ``(x, y, z)`` polygon against ``z >= thresh`` (or ``z <= thresh``)."""
    m = len(poly)
    if m == 0:
        return []
    out: list[tuple[float, float, float]] = []
    ax, ay, az = poly[-1]
    a_in = (az >= thresh) if keep_ge else (az <= thresh)
    for bx, by, bz in poly:
        b_in = (bz >= thresh) if keep_ge else (bz <= thresh)
        if a_in != b_in:
            dz = bz - az
            t = 0.5 if abs(dz) <= 1e-15 else max(0.0, min(1.0, (thresh - az) / dz))
            out.append((ax + t * (bx - ax), ay + t * (by - ay), thresh))
        if b_in:
            out.append((bx, by, bz))
        ax, ay, az = bx, by, bz
        a_in = b_in
    return out


def marching_squares_bands(
    xs: np.ndarray,
    ys: np.ndarray,
    Z: np.ndarray,
    bands: Sequence[tuple[float, float]],
) -> list[list[list[tuple[float, float]]]]:
    """Compute exact iso-band polygons ``[(x, y), ...]`` for each ``(lo, hi)`` interval.

    Interior cell runs are merged horizontally into single rectangles for compact
    SVG output, while boundary cells use a 4-triangle bilinear center fan clipped
    via Sutherland-Hodgman so saddle cells are watertight and unambiguous.
    """
    ny, nx = Z.shape
    z00 = Z[:-1, :-1]
    z10 = Z[:-1, 1:]
    z11 = Z[1:, 1:]
    z01 = Z[1:, :-1]
    valid = np.isfinite(z00) & np.isfinite(z10) & np.isfinite(z11) & np.isfinite(z01)
    c_min = np.where(valid, np.minimum(np.minimum(z00, z10), np.minimum(z11, z01)), np.inf)
    c_max = np.where(valid, np.maximum(np.maximum(z00, z10), np.maximum(z11, z01)), -np.inf)

    n_rows = ny - 1
    n_cols = nx - 1
    all_bands: list[list[list[tuple[float, float]]]] = []

    for b_idx, (lo, hi) in enumerate(bands):
        is_last = b_idx == len(bands) - 1
        eps_hi = 1e-11 * max(1.0, abs(lo), abs(hi)) if is_last else 0.0
        eff_hi = hi + eps_hi
        active = valid & (c_max >= lo) & ((c_min <= eff_hi) if is_last else (c_min < hi))
        if not np.any(active):
            all_bands.append([])
            continue
        inside = active & (c_min >= lo) & ((c_max <= eff_hi) if is_last else (c_max < hi))
        polys: list[list[tuple[float, float]]] = []

        active_rows = np.flatnonzero(np.any(active, axis=1))
        for i in active_rows:
            y0 = float(ys[i])
            y1 = float(ys[i + 1])
            row_act = active[i]
            row_ins = inside[i]
            j = 0
            while j < n_cols:
                if not row_act[j]:
                    j += 1
                    continue
                if row_ins[j]:
                    j_start = j
                    j += 1
                    while j < n_cols and row_ins[j]:
                        j += 1
                    x_s = float(xs[j_start])
                    x_e = float(xs[j])
                    polys.append([(x_s, y0), (x_e, y0), (x_e, y1), (x_s, y1)])
                    continue

                # Boundary cell: clip 4 center-fan triangles against lo <= z <= eff_hi
                x0 = float(xs[j])
                x1 = float(xs[j + 1])
                v00 = float(z00[i, j])
                v10 = float(z10[i, j])
                v11 = float(z11[i, j])
                v01 = float(z01[i, j])
                xc = 0.5 * (x0 + x1)
                yc = 0.5 * (y0 + y1)
                vc = 0.25 * (v00 + v10 + v11 + v01)
                p0 = (x0, y0, v00)
                p1 = (x1, y0, v10)
                p2 = (x1, y1, v11)
                p3 = (x0, y1, v01)
                pc = (xc, yc, vc)
                for tri in ((p0, p1, pc), (p1, p2, pc), (p2, p3, pc), (p3, p0, pc)):
                    t_min = min(tri[0][2], tri[1][2], tri[2][2])
                    t_max = max(tri[0][2], tri[1][2], tri[2][2])
                    if t_max < lo or (t_min > eff_hi if is_last else t_min >= hi):
                        continue
                    if not is_last and t_max == lo and t_min == lo and hi == lo:
                        continue
                    clipped = list(tri)
                    if t_min < lo:
                        clipped = _clip_poly_halfspace(clipped, lo, True)
                    if clipped and t_max > eff_hi:
                        clipped = _clip_poly_halfspace(clipped, eff_hi, False)
                    if len(clipped) >= 3:
                        polys.append([(pt[0], pt[1]) for pt in clipped])
                j += 1
        all_bands.append(polys)
    return all_bands


def _chain_segments(segments: list[tuple[tuple[float, float], tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Chain unordered 2D line segments into continuous open or closed polylines."""
    if not segments:
        return []

    def qkey(pt: tuple[float, float]) -> tuple[int, int]:
        """Quantize a 2D vertex coordinate to micron integer grid keys for endpoint matching."""
        return (round(pt[0] * 1e6), round(pt[1] * 1e6))

    adj: dict[tuple[int, int], list[int]] = {}
    pts_a: list[tuple[float, float]] = []
    pts_b: list[tuple[float, float]] = []
    keys_a: list[tuple[int, int]] = []
    keys_b: list[tuple[int, int]] = []

    for p, q in segments:
        ka, kb = qkey(p), qkey(q)
        if ka == kb:
            continue
        idx = len(pts_a)
        pts_a.append(p)
        pts_b.append(q)
        keys_a.append(ka)
        keys_b.append(kb)
        adj.setdefault(ka, []).append(idx)
        adj.setdefault(kb, []).append(idx)

    used = [False] * len(pts_a)
    polylines: list[list[tuple[float, float]]] = []

    def extend_from(start_key: tuple[int, int]) -> list[tuple[float, float]]:
        """Walk unused incident contour segments greedily from ``start_key`` into a polyline."""
        out: list[tuple[float, float]] = []
        cur = start_key
        while True:
            nxt_idx = -1
            for s_idx in adj.get(cur, ()):
                if not used[s_idx]:
                    nxt_idx = s_idx
                    break
            if nxt_idx < 0:
                break
            used[nxt_idx] = True
            if keys_a[nxt_idx] == cur:
                out.append(pts_b[nxt_idx])
                cur = keys_b[nxt_idx]
            else:
                out.append(pts_a[nxt_idx])
                cur = keys_a[nxt_idx]
        return out

    for s_idx in range(len(pts_a)):
        if used[s_idx]:
            continue
        used[s_idx] = True
        ka, kb = keys_a[s_idx], keys_b[s_idx]
        fwd = extend_from(kb)
        bwd = extend_from(ka)
        chain = list(reversed(bwd)) + [pts_a[s_idx], pts_b[s_idx]] + fwd
        polylines.append(chain)
    return polylines


def marching_squares_lines(
    xs: np.ndarray,
    ys: np.ndarray,
    Z: np.ndarray,
    levels: Sequence[float],
) -> list[list[list[tuple[float, float]]]]:
    """Extract chained iso-contour polylines ``[(x, y), ...]`` for each level in ``levels``.

    Uses the same 4-triangle bilinear center triangulation on saddle/boundary
    cells as :func:`marching_squares_bands` so overlaid contour lines sit
    identically along filled iso-band boundaries.
    """
    z00 = Z[:-1, :-1]
    z10 = Z[:-1, 1:]
    z11 = Z[1:, 1:]
    z01 = Z[1:, :-1]
    valid = np.isfinite(z00) & np.isfinite(z10) & np.isfinite(z11) & np.isfinite(z01)
    c_min = np.where(valid, np.minimum(np.minimum(z00, z10), np.minimum(z11, z01)), np.inf)
    c_max = np.where(valid, np.maximum(np.maximum(z00, z10), np.maximum(z11, z01)), -np.inf)

    out_per_level: list[list[list[tuple[float, float]]]] = []
    for lvl in levels:
        fl = float(lvl)
        # Perturb exact vertex hits infinitesimally so level curves never split across edges twice.
        eps = 1e-12 * max(1.0, abs(fl))
        mask = valid & (c_min <= fl + eps) & (c_max >= fl - eps)
        rc = np.argwhere(mask)
        if rc.size == 0:
            out_per_level.append([])
            continue

        segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
        for i, j in rc:
            ii, jj = int(i), int(j)
            x0, x1 = float(xs[jj]), float(xs[jj + 1])
            y0, y1 = float(ys[ii]), float(ys[ii + 1])
            v00 = float(z00[ii, jj])
            v10 = float(z10[ii, jj])
            v11 = float(z11[ii, jj])
            v01 = float(z01[ii, jj])
            vc = 0.25 * (v00 + v10 + v11 + v01)
            # Nudge exact-equality vertices by +eps for clean 2-edge triangle crossings
            if v00 == fl:
                v00 += eps
            if v10 == fl:
                v10 += eps
            if v11 == fl:
                v11 += eps
            if v01 == fl:
                v01 += eps
            if vc == fl:
                vc += eps
            p0 = (x0, y0, v00)
            p1 = (x1, y0, v10)
            p2 = (x1, y1, v11)
            p3 = (x0, y1, v01)
            pc = (0.5 * (x0 + x1), 0.5 * (y0 + y1), vc)
            for a, b, c in ((p0, p1, pc), (p1, p2, pc), (p2, p3, pc), (p3, p0, pc)):
                crossings: list[tuple[float, float]] = []
                for u, v in ((a, b), (b, c), (c, a)):
                    if (u[2] < fl) != (v[2] < fl):
                        t = (fl - u[2]) / (v[2] - u[2])
                        crossings.append((u[0] + t * (v[0] - u[0]), u[1] + t * (v[1] - u[1])))
                if len(crossings) == 2:
                    segs.append((crossings[0], crossings[1]))

        out_per_level.append(_chain_segments(segs))
    return out_per_level


def gaussian_kde_1d(
    samples: Sequence[float] | np.ndarray,
    *,
    bandwidth: Literal["scott", "silverman"] | float = "scott",
    cut: float = 0.0,
    grid_size: int = 128,
    eval_grid: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, float]:
    """Evaluate a 1D Gaussian kernel density estimate in pure NumPy.

    Returns ``(grid, density, bw)``. For large arrays (``n > 4000``), uses fast
    fine-grid linear binning + Gaussian convolution so runtime stays ``O(n)``.
    """
    arr = np.asarray(samples, dtype=float).ravel()
    arr = arr[np.isfinite(arr)]
    n = arr.size
    if n == 0:
        raise ValueError("KDE sample array must contain at least one finite value")

    lo_s, hi_s = float(np.min(arr)), float(np.max(arr))
    std = float(np.std(arr, ddof=1)) if n > 1 else 0.0
    iqr = float(np.subtract(*np.percentile(arr, [75, 25]))) if n > 1 else 0.0
    if std > 0.0 and iqr > 0.0:
        sigma = min(std, iqr / 1.349)
    elif std > 0.0:
        sigma = std
    else:
        sigma = max(abs(lo_s) * 0.05, 0.1)

    if isinstance(bandwidth, str):
        bw_mode = bandwidth.strip().lower()
        if bw_mode == "scott":
            bw = 1.06 * sigma * (n ** (-0.2))
        elif bw_mode == "silverman":
            bw = 0.9 * sigma * (n ** (-0.2))
        else:
            raise ValueError(f"invalid bandwidth {bandwidth!r}; choose 'scott', 'silverman' or a positive number")
    else:
        bw = float(bandwidth)
        if bw <= 0 or not math.isfinite(bw):
            raise ValueError("numeric KDE bandwidth must be positive and finite")
    bw = max(bw, 1e-12 * max(1.0, abs(lo_s), abs(hi_s)))

    if eval_grid is not None:
        grid = np.asarray(eval_grid, dtype=float)
    else:
        g_lo = lo_s - float(cut) * bw
        g_hi = hi_s + float(cut) * bw
        if g_hi - g_lo <= 1e-12:
            g_lo -= bw
            g_hi += bw
        grid = np.linspace(g_lo, g_hi, max(16, int(grid_size)))

    inv_norm = 1.0 / (bw * math.sqrt(2.0 * math.pi))
    if n <= 4000:
        u = (grid[:, None] - arr[None, :]) / bw
        density = np.mean(np.exp(-0.5 * u * u), axis=1) * inv_norm
    else:
        g0, g1 = min(float(grid[0]), lo_s) - 3.5 * bw, max(float(grid[-1]), hi_s) + 3.5 * bw
        m_bins = 512
        edges = np.linspace(g0, g1, m_bins + 1)
        centers = 0.5 * (edges[:-1] + edges[1:])
        counts, _ = np.histogram(arr, bins=edges)
        weights = counts.astype(float) / float(n)
        u = (grid[:, None] - centers[None, :]) / bw
        density = (np.exp(-0.5 * u * u) @ weights) * inv_norm

    return grid, density, bw
