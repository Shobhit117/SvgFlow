"""Legacy heuristic elbow-router code, kept for reference only (commented out, never imported).

Until VPSC became the only router, ``Flow`` placed elbow endpoints with heuristic slot spreading,
clamped them with Voronoi-style intervals (``_portTransverseRange``), straightened opposing faces
with weighted-target rules (``_tryStraightenOpposingPorts``), and routed edges one by one with no
corridor nudging. ``FlowStyle(router="heuristic")`` selected that path; it was removed after the
fresh-diagram comparison showed VPSC was never worse and usually better (see
``docs/flow-layout-optimization.md``).

To restore the heuristic router: uncomment these methods back into ``class Flow`` in ``flow.py``,
re-add the ``router`` parameter to ``FlowStyle.__init__`` (``self.router = router``) and ``import os``,
and have ``Flow._chooseElbowPorts`` call ``self._tryStraightenOpposingPorts`` again where it now
calls ``_flow_vpsc.straight_chord``.
"""


# ==================================================================================================
# Flow._elbowRouter: Router switch: FlowStyle(router=...) / SVGFLOW_FLOW_ROUTER env var (removed; VPSC is now the only router).
# ==================================================================================================
#     def _elbowRouter(self) -> str:
#         """Return the active elbow router (``"heuristic"`` or ``"vpsc"``)."""
#         mode = getattr(self.style, "router", None)
#         if mode is None:
#             mode = os.environ.get("SVGFLOW_FLOW_ROUTER", "heuristic").strip().lower() or "heuristic"
#         return "vpsc" if mode == "vpsc" else "heuristic"

# ==================================================================================================
# Flow._routeElbowRecords: Pass 1 dispatcher. The non-VPSC branch below is the original sequential heuristic routing loop.
# ==================================================================================================
#     def _routeElbowRecords(self) -> None:
#         """Pass 1: (re)route every elbow record polyline with the active router."""
#         if self._elbowRouter() == "vpsc":
#             _flow_vpsc.route_all_elbows(self)
#             return
#         slot_map = self._computePortSlots()
#         # Route polylines in sequential order (preserving shared-face port spreading and channel offsets).
#         running_segs: list[tuple[Point, Point]] = list(self._static_edge_segs)
#         for cur_rec in self._elbow_records:
#             r_idx = int(cur_rec["idx"])
#             new_fs = slot_map.get((r_idx, "from"), (0, 1))
#             new_ts = slot_map.get((r_idx, "to"), (0, 1))
#             need_reroute = (not cur_rec["points"]) or (
#                 cur_rec["auto_ports"] and (new_fs != cur_rec["from_slot"] or new_ts != cur_rec["to_slot"])
#             )
#             cur_rec["from_slot"] = new_fs
#             cur_rec["to_slot"] = new_ts
#             if need_reroute:
#                 pts_r = self._computeElbowPoints(cur_rec, new_fs, new_ts, running_segs)
#                 cur_rec["points"][:] = pts_r
#                 cur_rec["segments"] = list(zip(pts_r[:-1], pts_r[1:])) if len(pts_r) >= 2 else []
#             running_segs.extend(cur_rec["segments"])

# ==================================================================================================
# Flow._portTransverseRange: Voronoi slot interval: wall range clamped half-way to neighbouring heuristic slots.
# ==================================================================================================
#     def _portTransverseRange(
#         self,
#         node_id: str,
#         port: str,
#         slot_idx: int,
#         slot_count: int,
#     ) -> tuple[float, float]:
#         """Return non-colliding transverse interval ``[lo, hi]`` for ``(node_id, port, slot_idx)``."""
#         ax = 1 if port in ("E", "W") else 0
#         t_cur = float(self._portPointWithSlot(node_id, port, slot_idx, slot_count)[ax])
#         lo, hi = self._portWallRange(node_id, port, slot_count, t_cur)
#         if lo == hi:
#             return (lo, hi)
#         min_sep = 10.5
#         if slot_count > 1:
#             if slot_idx > 0:
#                 t_prev = float(self._portPointWithSlot(node_id, port, slot_idx - 1, slot_count)[ax])
#                 vor_lo = 0.5 * (t_prev + t_cur) + 0.5 * min_sep
#                 lo = max(lo, min(t_cur, vor_lo))
#             if slot_idx < slot_count - 1:
#                 t_next = float(self._portPointWithSlot(node_id, port, slot_idx + 1, slot_count)[ax])
#                 vor_hi = 0.5 * (t_cur + t_next) - 0.5 * min_sep
#                 hi = min(hi, max(t_cur, vor_hi))
#         return (lo, hi)

# ==================================================================================================
# Flow._tryStraightenOpposingPorts: Heuristic opposing-face straightening (replaced by shared VPSC variables + straight_chord).
# ==================================================================================================
#     def _tryStraightenOpposingPorts(
#         self,
#         node1: str,
#         fp: str,
#         from_slot: tuple[int, int],
#         node2: str,
#         tp: str,
#         to_slot: tuple[int, int],
#         stub: Number,
#         prior_segs: Sequence[tuple[Point, Point]],
#     ) -> list[Point] | None:
#         """Return a straight 2-point arrow ``[q1, q2]`` if opposing faces overlap cleanly in Voronoi transverse intervals."""
#         p1 = self._portPointWithSlot(node1, fp, *from_slot)
#         p2 = self._portPointWithSlot(node2, tp, *to_slot)
#         d1, d2 = self._PORT_DIRS[fp], self._PORT_DIRS[tp]
#         is_horiz_opp = fp in ("E", "W") and d1[0] == -d2[0] and (float(p2[0]) - float(p1[0])) * d1[0] > 4.0
#         is_vert_opp = fp in ("N", "S") and d1[1] == -d2[1] and (float(p2[1]) - float(p1[1])) * d1[1] > 4.0
#         if not (is_horiz_opp or is_vert_opp):
#             return None
#         ax = 1 if is_horiz_opp else 0
#         t1, t2 = float(p1[ax]), float(p2[ax])
#         c1 = float(self.nodes[node1]["y" if ax == 1 else "x"])
#         c2 = float(self.nodes[node2]["y" if ax == 1 else "x"])
#         span1 = float(self.nodes[node1]["h" if ax == 1 else "w"])
#         span2 = float(self.nodes[node2]["h" if ax == 1 else "w"])
#         should_align = (from_slot[1] > 1 or to_slot[1] > 1) or (abs(c1 - c2) <= 0.45 * max(span1, span2))
#         if not should_align:
#             return None
#         lo1, hi1 = self._portTransverseRange(node1, fp, *from_slot)
#         lo2, hi2 = self._portTransverseRange(node2, tp, *to_slot)
#         ov_lo, ov_hi = max(lo1, lo2), min(hi1, hi2)
#         if ov_lo > ov_hi + 1e-6:
#             return None
#         span_iv1 = max(0.0, hi1 - lo1)
#         span_iv2 = max(0.0, hi2 - lo2)
#         if from_slot[1] > 1 and to_slot[1] == 1 and span_iv2 <= span_iv1 + 1e-6:
#             target_t = t2
#         elif to_slot[1] > 1 and from_slot[1] == 1 and span_iv1 <= span_iv2 + 1e-6:
#             target_t = t1
#         else:
#             r1 = max(3.5, 0.5 * span_iv1)
#             r2 = max(3.5, 0.5 * span_iv2)
#             w1 = (2.0 if (from_slot[1] == 1 and to_slot[1] > 1) else 1.0) / (r1 * r1)
#             w2 = (2.0 if (to_slot[1] == 1 and from_slot[1] > 1) else 1.0) / (r2 * r2)
#             target_t = (w1 * t1 + w2 * t2) / (w1 + w2)
#         t_star = min(max(target_t, ov_lo), min(ov_hi, max(ov_lo, ov_hi)))
#         q1 = self._portPointAtTransverse(node1, fp, t_star)
#         q2 = self._portPointAtTransverse(node2, tp, t_star)
#         fwd = (float(q2[0]) - float(q1[0])) * d1[0] if is_horiz_opp else (float(q2[1]) - float(q1[1])) * d1[1]
#         clearance = max(8.0, 0.45 * max(8.0, float(stub)))
#         if fwd > 4.0 and not self._routeHitsObstacles([q1, q2], node1, node2, clearance, prior_segs):
#             return [q1, q2]
#         return None

# ==================================================================================================
# Flow._computeElbowPoints: Original per-edge router entry point (tried heuristic straightening before Hanan routing).
# ==================================================================================================
#     def _computeElbowPoints(
#         self,
#         rec: dict[str, Any],
#         from_slot: tuple[int, int],
#         to_slot: tuple[int, int],
#         prior_segs: Sequence[tuple[Point, Point]],
#     ) -> list[Point]:
#         """Compute routed orthogonal polyline points for ``rec``."""
#         node1, node2 = rec["node1"], rec["node2"]
#         fp, tp = rec["from_port"], rec["to_port"]
#         p = rec["params"]
#         waypoints = p["waypoints"]
#         if waypoints:
#             return self._simplifyPath([self.getPort(node1, fp), *waypoints, self.getPort(node2, tp)])
#         straight = self._tryStraightenOpposingPorts(node1, fp, from_slot, node2, tp, to_slot, p["stub"], prior_segs)
#         if straight is not None:
#             return straight
#         p1 = self._portPointWithSlot(node1, fp, *from_slot)
#         p2 = self._portPointWithSlot(node2, tp, *to_slot)
#         return self._routeWithObstacles(node1, p1, fp, node2, p2, tp, p["stub"], prior_segs)
