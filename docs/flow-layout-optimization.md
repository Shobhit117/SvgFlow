# Mathematical Optimization Formulations for `Flow` Layout & Orthogonal Routing

This document provides the mathematical background, exact optimization formulations, algorithms, and annotated literature references for replacing sequential heuristics in `svgflow.Flow` ([flow.py](../svgflow/flow.py) and [\_flow\_layouts.py](../svgflow/_flow_layouts.py)) with constraint-based optimization.

---

## 1. Problem Diagnosis: Soft Penalty Sums vs. Constrained Optimization

Currently, `Flow` resolves layout and orthogonal routing as a **four-stage sequential greedy pipeline**:

1. **Node placement** (`addNode`, `addRow`, `addColumn`, `addGrid`, `addDag`, `addSwimlanes`) fixes node centers $(x_v, y_v)$ and bounding shapes $B_v$ before multi-edge routing runs.
2. **Port selection** (`_chooseElbowPorts`) chooses $(p_e^{\text{src}}, p_e^{\text{dst}}) \in \{\text{N, S, E, W}\}^2$ one edge at a time by minimizing a weighted penalty sum:
   $$J_{\text{port}}(e) = 10^6\,\mathbb{I}_{\text{node}} + 800\,\mathbb{I}_{\text{trunk}} + 180\,N_{\text{cross}} + 55\,N_{\text{shared}} + 45\,N_{\text{bends}} + 0.35\,L_{\text{path}} + 22\,\operatorname{rank} + 650\,\mathbb{I}_{\text{tight}}$$
3. **Sequential Hanan routing** (`_computePortSlots` + `_routeWithObstacles`) routes polylines one edge at a time over a dynamic Hanan grid via Dijkstra's algorithm against already-frozen prior segments.
4. **Post-hoc label placement** (`_selectBestElbowLabel`) searches candidate positions around each already-frozen polyline by minimizing another soft penalty sum ($9000$ for label-label overlap, $2600$ for label-node overlap, $650$ for label-arrow intersection).

### Why Soft Penalties Exhibit "Whack-a-Mole" Edge Cases

In mathematical optimization, combining **hard validity invariants** $g_i(z) \le 0$ and **soft aesthetic goals** $f(z)$ into an unconstrained penalty function
$$\min_{z} \; f(z) + \sum_{i} \mu_i \max\bigl(0,\, g_i(z)\bigr)$$
has three fundamental failure modes:

1. **Finite-weight crossover**: For any finite penalty weight $\mu_i < \infty$, there exists a geometric configuration where an aesthetic gain $\Delta f$ outvotes a validity violation (e.g., accepting a narrow occupied gap to avoid two crossings when $2 \times 180 > \mu_{\text{tight}}$).
2. **Sequential myopic commits**: Solving $\min_{z_k} J_k(z_k \mid z_1^*, \dots, z_{k-1}^*)$ greedily for $k = 1, \dots, m$ depends on declaration order and cannot anticipate slot crowding or corridor congestion created by edges $k+1 \dots m$.
3. **Missing feedback from routing to node spacing**: If fixed node positions leave a $50\text{ px}$ corridor that must carry three parallel trunks and two $90\text{ px}$ labels, the feasible set $\mathcal{F} = \{z : g(z) \le 0\}$ is **empty** unless either (a) edges detour outside the corridor or (b) node coordinates themselves relax to widen the corridor.

Constrained layout engines separate the problem cleanly into **hard geometric constraints** ($z \in \mathcal{F}$, never violated) and a **convex or linear aesthetic objective** $\min_{z \in \mathcal{F}} f(z)$ solved **globally across all nodes, ports, segments, and labels**.

---

## 2. Paradigm A: Quadratic Programming & VPSC (`libavoid` / WebCola)

**Variable Placement with Separation Constraints (VPSC)**, introduced by Dwyer, Marriott, and Stuckey (2006) and paired with visibility-graph routing in `libavoid` by Wybrow, Marriott, and Stuckey (2010), solves 1D coordinate adjustment problems with **hard linear separation inequalities** and a **strictly convex quadratic objective**.

### 2.1 Canonical 1D VPSC Quadratic Program

Given $n$ movable geometric objects along one axis (e.g., port attachment coordinates along a node face, parallel vertical segments across a horizontal corridor, or column centers in `addGrid`):

- **Decision variables**: $t = (t_1, \dots, t_n)^\top \in \mathbb{R}^n$
- **Ideal (desired) positions**: $t^0 = (t_1^0, \dots, t_n^0)^\top \in \mathbb{R}^n$
- **Stiffness weights**: $w = (w_1, \dots, w_n)^\top \in \mathbb{R}_{>0}^n$
- **Separation constraints**: directed constraint graph $G_C = (\{1,\dots,n\}, C)$ where each $(u, v, d_{uv}) \in C$ requires object $v$ to sit at least $d_{uv}\text{ px}$ after object $u$
- **Box bounds**: $\ell_i \le t_i \le u_i$ (encoded cleanly by introducing one fixed anchor variable $t_0 \equiv 0$ with $w_0 = \infty$, $(0, i, \ell_i) \in C$, and $(i, 0, -u_i) \in C$)

The VPSC optimization problem is:

$$\begin{aligned}
\min_{t \in \mathbb{R}^n} \quad & \frac{1}{2} \sum_{i=1}^{n} w_i \,\bigl(t_i - t_i^0\bigr)^2 \\
\text{subject to} \quad & t_v - t_u \ge d_{uv} && \forall (u, v, d_{uv}) \in C \\
& \ell_i \le t_i \le u_i && \forall i \in \{1, \dots, n\}
\end{aligned}$$

Because the objective Hessian $H = \operatorname{diag}(w_1, \dots, w_n) \succ 0$ is strictly positive definite and the feasible region is a closed polyhedron, **a unique global optimum $t^*$ exists whenever the constraints are feasible** (i.e., whenever $G_C$ contains no positive-length directed cycle).

### 2.2 KKT Optimality Conditions & Active-Set Block Structure

Forming the Lagrangian with dual multipliers $\lambda_{uv} \ge 0$ for each constraint $c = (u, v, d_{uv}) \in C$:

$$\mathcal{L}(t, \lambda) = \frac{1}{2}\sum_{i=1}^{n} w_i\bigl(t_i - t_i^0\bigr)^2 - \sum_{(u,v,d_{uv}) \in C} \lambda_{uv}\bigl(t_v - t_u - d_{uv}\bigr)$$

The Karush–Kuhn–Tucker (KKT) conditions are both necessary and sufficient for global optimality:

1. **Primal feasibility**: $t_v - t_u - d_{uv} \ge 0$ for all $(u, v, d_{uv}) \in C$.
2. **Dual feasibility**: $\lambda_{uv} \ge 0$ for all $(u, v, d_{uv}) \in C$.
3. **Complementary slackness**: $\lambda_{uv}\bigl(t_v - t_u - d_{uv}\bigr) = 0$.
4. **Stationarity**:
   $$\frac{\partial \mathcal{L}}{\partial t_i} = w_i\bigl(t_i - t_i^0\bigr) + \sum_{(i, v) \in C} \lambda_{iv} - \sum_{(u, i) \in C} \lambda_{ui} = 0 \quad \forall i$$

**Key algebraic insight (Block Contraction)**:
Whenever a subset of constraints forms a connected tree $B$ of **tight (active)** equalities $t_v - t_u = d_{uv}$, every variable $i \in B$ has a rigid offset $\delta_i$ from the block's reference position $T_B$:
$$t_i = T_B + \delta_i \qquad (\delta_{\text{root}(B)} = 0, \;\; \delta_v = \delta_u + d_{uv})$$

Summing the stationarity condition across all $i \in B$ cancels all internal multipliers $\lambda_{uv}$ ($u, v \in B$) and yields a closed-form weighted barycenter for the entire block:

$$T_B^* = \frac{\sum_{i \in B} w_i \bigl(t_i^0 - \delta_i\bigr)}{\sum_{i \in B} w_i}$$

If $B$ contains the fixed anchor $t_0 \equiv 0$, then $T_B^* = -\delta_0$ is pinned directly by the box boundary! Once $T_B^*$ is known, the internal dual multipliers $\lambda_c$ on the active spanning tree of $B$ are recovered in $O(|B|)$ time by bottom-up tree accumulation from the leaves:
$$\lambda_{(p(i), i)} = w_i\bigl(t_i - t_i^0\bigr) + \sum_{(i, \text{child}) \in T_B} \lambda_{(i, \text{child})}$$
If every active tree edge has $\lambda_c \ge 0$ and every inactive constraint satisfies $t_v - t_u \ge d_{uv}$, **KKT optimality is proven**. If some active tree edge has $\lambda_c < 0$, splitting block $B$ across the most-negative $\lambda_c$ strictly decreases the objective.

### 2.3 The Solver in `svgflow.vpsc` (Plain-English Algorithm & Usage)

The exact solver lives in [vpsc.py](../svgflow/vpsc.py) and now powers `Flow`'s default elbow-routing
port placement, opposing-face straightening, and shared-corridor nudging via [\_flow\_vpsc.py](../svgflow/_flow_vpsc.py)
(with the previous heuristic router preserved as comments in [\_flow\_legacy\_router.py](../svgflow/_flow_legacy_router.py)).
It is a *block-structured primal active-set method*, which is the textbook-correct form of the VPSC idea:

```text
1. Feasible start: clip every item into its bounds, then push items right along the
   constraints until every gap holds (Bellman-Ford). Report infeasibility if impossible.
2. Repeat:
   a) MERGE (line search): slide every block from where it is toward its own optimum
      (weighted average of its members, or its bound if pinned). Stop at the first gap
      or bound that would be violated, and snap those two blocks together (or pin the
      block to that bound). Every intermediate position stays feasible.
   b) SPLIT (optimality test): when every block has reached its optimum, measure the force
      in every snapped spacer. If all spacers are compressed (force >= 0): done - this is
      the exact global optimum. Otherwise unsnap the spacer with the most negative force
      (tension) and go back to (a).
```

Unlike the simplified "merge first, split later" loop, every iterate is feasible and the objective never
increases, so the method provably terminates at the unique optimum. The returned multipliers are the spacer
forces and form a checkable KKT certificate: the test suite verifies them on hundreds of random problems,
and an independent SciPy cross-check agrees to within 6e-6 px.

```python
from svgflow.vpsc import SeparationConstraint, solve_vpsc

# Three arrows leaving a tall hub, each wanting the center of its target tier box.
res = solve_vpsc(
    desired=[58.0, 115.0, 172.0],                 # t0: ideal y of each arrow
    weights=[70.0, 70.0, 70.0],                   # w: stiff springs (small target boxes)
    constraints=[(0, 1, 10.5), SeparationConstraint(1, 2, 10.5)],  # d: min slot spacing
    lower=[52.5, 52.5, 52.5],                     # corner-safe flat-wall bounds
    upper=[65.5, 177.5, 177.5],
)
print(res.positions)    # optimal coordinates
print(res.multipliers)  # spacer forces (0 = inactive, > 0 = compressed)
```

Measured cost: about 0.3 ms for 10 variables, 1.6 ms for 40 variables / 80 constraints, and 5 ms for
120 variables / 260 constraints, which covers typical `Flow` diagrams. Larger problems (1000 variables)
take about 0.2 s; a Dwyer-style greedy warm start could reduce that later if needed.

### 2.4 Mapping VPSC onto `svgflow.Flow`

1. **Coupled Port Slotting & Opposing-Face Straightening**:
   - Let every endpoint $(e, \text{side})$ on a face $(v, p)$ have transverse coordinate $t_{e,\text{side}}$ bounded by the corner-safe flat wall $[c_v - h_{\text{flat}},\, c_v + h_{\text{flat}}]$, where $h_{\text{flat}} = \max(0,\, \tfrac{1}{2}\text{span} - \max(r_x + 3.5,\, 5.5))$.
   - Within each face $(v, p)$ with topologically sorted endpoints $e_1, \dots, e_k$, impose hard slot separations $t_{e_{j+1}} - t_{e_j} \ge 10.5$.
   - For opposing-face edges (`E` $\leftrightarrow$ `W` or `S` $\leftrightarrow$ `N`) with overlapping flat walls and clear line-of-sight, add a coupling penalty $\frac{1}{2} w_{\text{straight}}(t_{e,\text{src}} - t_{e,\text{dst}})^2$ (or merge them when feasible) while pulling each single-slot endpoint toward its node center $c_v$ with weight $w_v \propto 1 / h_{\text{flat},v}^2$.
2. **`libavoid`-Style Shared-Corridor Segment Nudging**:
   - Route topological paths on the Hanan grid first (ignoring fine sub-channel offsets), then group all vertical segments occupying the same horizontal corridor $[x_{\min}, x_{\max}]$ between obstacle walls.
   - Sort parallel segments consistently to avoid unnecessary crossings (via `libavoid`'s topological sweep order) and solve a 1D VPSC problem with hard wall bounds $x_{\min} + d_{\text{clear}} \le x_s \le x_{\max} - d_{\text{clear}}$ and inter-segment / inline-label gaps $x_{s_{j+1}} - x_{s_j} \ge d_{\text{sep}}$.
3. **Two-Pass Corridor Breathing in Declarative Layouts (`addRow`, `addGrid`, `addDag`)**:
   - If a corridor's VPSC problem is infeasible ($\sum d_{\text{sep}} > x_{\max} - x_{\min}$), compute the exact deficit $\Delta_c > 0$ and run a 1D VPSC pass over column/row node coordinates with $X_{\text{col}(r)} - X_{\text{col}(l)} \ge W_{\text{nodes}} + D_{\text{corridor}}$, expanding *only* the congested corridor by $\Delta_c\text{ px}$!

---

## 3. Paradigm B: Topology–Shape–Metrics (TSM) & Network Flow

The **Topology–Shape–Metrics** pipeline (Tamassia, 1987; Klau & Mutzel, 1999; Eiglsperger et al., 2004) computes orthogonal drawings with **provably minimum bends** on planarized graphs using **minimum-cost network flow**—requiring only combinatorial graph algorithms rather than an integer programming solver.

### 3.1 Phase 1 — Topology (Planarization)

Given a non-planar graph $G = (V, E)$:
1. Extract a maximal planar subgraph $G_0 = (V, E_0)$ ($E_0 \subseteq E$).
2. Embed $G_0$ combinatorially (fixing the cyclic clockwise order of edges around each vertex and identifying the set of faces $F$, including the unbounded exterior face $f_{\text{ext}}$).
3. Re-insert each remaining edge $e = (u, v) \in E \setminus E_0$ one at a time by finding a shortest path in the **geometric dual graph** $G_0^*$ (where crossing an existing edge splits it at a degree-4 dummy crossing vertex $v_\times$).

### 3.2 Phase 2 — Shape (Tamassia's Min-Cost Flow Bend Minimization)

Once a planar graph $G = (V, E)$ has a fixed planar embedding with face set $F$, an **orthogonal representation** $H$ is completely determined up to continuous stretching by two integer quantities:

- **Vertex-face angles**: For every incidence $(v, f)$ of vertex $v$ on face $f$, let $\alpha_{v,f} \in \{1, 2, 3, 4\}$ count the interior angle at $v$ inside $f$ in units of $90^\circ$ ($1 \equiv 90^\circ$, $2 \equiv 180^\circ$, $3 \equiv 270^\circ$, $4 \equiv 360^\circ$).
- **Edge bend counts**: For every edge $e \in E$ separating left face $f$ from right face $g$, let:
  - $b_{f,g}^{(e)} \in \mathbb{Z}_{\ge 0}$ count the $90^\circ$ bends along $e$ that are convex ($90^\circ$ interior, $270^\circ$ exterior) toward face $f$ (and reflex toward $g$),
  - $b_{g,f}^{(e)} \in \mathbb{Z}_{\ge 0}$ count the $90^\circ$ bends along $e$ convex toward face $g$.

By the rectilinear Gauss–Bonnet / polygon exterior-angle theorem, $\alpha$ and $b$ define a valid orthogonal shape **if and only if**:

1. **Angle sum around every vertex $v \in V$ equals $360^\circ$ ($4 \times 90^\circ$)**:
   $$\sum_{f \text{ inc } v} \alpha_{v,f} = 4 \qquad \forall v \in V$$
2. **Net $90^\circ$ right turns around every face boundary equal $+4$ for interior faces and $-4$ for the exterior face $f_{\text{ext}}$**:
   $$\sum_{(v, f)} \bigl(2 - \alpha_{v,f}\bigr) + \sum_{e \in \partial f} \bigl(b_{g,f}^{(e)} - b_{f,g}^{(e)}\bigr) = \begin{cases} +4 & \text{if } f \neq f_{\text{ext}} \\ -4 & \text{if } f = f_{\text{ext}} \end{cases}$$

**Network-Flow Reformulation**:
Substitute $x_{v,f} = \alpha_{v,f} - 1 \ge 0$ (so $\alpha_{v,f} \ge 1$, ensuring at least $90^\circ$ between distinct edges at a point vertex). Construct a flow network $\mathcal{N} = (V \cup F, \mathcal{A})$:
- **Supplies / demands**:
  - Every vertex $v \in V$ has supply $s(v) = 4 - \deg(v)$.
  - Every face $f \in F$ has demand $d(f) = \deg(f) - 4$ for interior faces and $d(f_{\text{ext}}) = \deg(f_{\text{ext}}) + 4$ for the exterior face (Euler's formula $V - E + F = 2$ guarantees $\sum_{v \in V} s(v) = \sum_{f \in F} d(f)$!).
- **Arcs**:
  - Vertex-to-face arcs $(v \to f)$ with lower bound $0$, capacity $3$, and **cost $0$** (flow $= x_{v,f}$).
  - Face-to-face arcs $(f \to g)_e$ and $(g \to f)_e$ across each shared edge $e$ with lower bound $0$, capacity $\infty$, and **cost $+1$** (flow $= b_{f,g}^{(e)}$ and $b_{g,f}^{(e)}$).

Because all capacities and supplies are integers, **any polynomial-time min-cost flow algorithm** (e.g., successive shortest augmenting paths with Johnson potentials in $O(|V|^2 \log |V|)$) returns an integral flow minimizing:
$$\min \sum_{e \in E} \bigl(b_{f,g}^{(e)} + b_{g,f}^{(e)}\bigr) = \text{exact total number of edge bends!}$$

> **High-degree nodes ($\deg(v) > 4$) — The Kandinsky / Box-Vertex Extension (Fößmeier & Kaufmann, 1996)**:
> Real `Flow` nodes are boxes with multiple port slots per side rather than degree-$\le 4$ grid points. The Kandinsky model replaces each high-degree vertex $v$ with a cycle of four corner nodes (N, E, S, W faces) plus $0^\circ$ slot-separation bends controlled by face-capacity arcs, extending Tamassia's min-cost flow to arbitrary multi-slot boxes.

### 3.3 Phase 3 — Metrics (LP / Dual Flow Compaction)

Once the orthogonal shape $H$ fixes whether every segment is horizontal or vertical (and which direction each segment points), coordinate assignment decouples into Horizontal ($X$) and Vertical ($Y$) compaction (or couples them via **Klau & Mutzel's 2D shape-graph ILP** when complete topological visibility graphs aren't fixed):

Let $\mathcal{S}_V$ be the set of maximal vertical segments (including left/right node walls and vertical edge trunks) and $\mathcal{S}_H$ be the set of maximal horizontal segments. Construct horizontal separation arcs $(s_1 \to s_2) \in A_X$ whenever $s_1$ must lie at least $\delta_{s_1, s_2}$ to the left of $s_2$ (e.g., $x_{\text{right}(v)} - x_{\text{left}(v)} = w_v$ for fixed-width node $v$, or $x_{s_2} - x_{s_1} \ge \delta_{\text{chan}}$ for visible neighbors):

$$\begin{aligned}
\min_{x} \quad & \sum_{h = (s_L, s_R) \in \mathcal{S}_H} c_h \,\bigl(x_{s_R} - x_{s_L}\bigr) \\
\text{subject to} \quad & x_{s_2} - x_{s_1} \ge \delta_{s_1, s_2} \qquad \forall (s_1, s_2) \in A_X
\end{aligned}$$

Taking the LP dual of this difference-constraint program yields **another pure min-cost network flow problem** over $A_X$! Thus both bend minimization and 1D wirelength compaction are solvable exactly in pure Python via min-cost network flow.

### 3.4 Port-Constrained Layered Layout (Schulze / ELK `Layered`)

For hierarchical directed diagrams (`Flow.addDag` and `Flow.addSwimlanes`), **ELK Layered** (Schulze, Spönemann & von Hanxleden, 2014) formalizes a 5-level port constraint hierarchy within Sugiyama's framework:

$$\texttt{FREE} \;\prec\; \texttt{FIXED\_SIDE} \;\prec\; \texttt{FIXED\_ORDER} \;\prec\; \texttt{FIXED\_RATIO} \;\prec\; \texttt{FIXED\_POS}$$

Key ideas directly applicable to `svgflow._flow_layouts`:
1. **North/South port dummy nodes**: In a left-to-right (`LR`) layered graph, edges attached to `N` or `S` ports are represented by dedicated dummy nodes placed in the *same* rank above/below their parent node so vertical port stems never collide with horizontal rank edges during crossing minimization.
2. **First-class label dummy nodes**: Long inter-rank edge labels are inserted as explicit dummy nodes of width $W_{\text{label}}$ and height $H_{\text{label}}$ *before* Brandes–Köpf coordinate assignment (Brandes & Köpf, 2001), guaranteeing collision-free label space without post-hoc squeezing.

---

## 4. Paradigm C: Hybrid Path-Based MILP + Continuous VPSC Refinement

With 1D VPSC ([vpsc.py](../svgflow/vpsc.py) and [\_flow\_vpsc.py](../svgflow/_flow_vpsc.py)) already handling continuous port attachment, opposing-face straightening, and parallel corridor nudging—and with [flow\_validator.py](../svgflow/flow_validator.py) providing a solver-agnostic geometric validator and aesthetic scoreboard—the remaining gap in `Flow` is **myopic discrete decision-making**:

- Sequential port-side selection (`N`, `S`, `E`, `W`),
- Discrete obstacle-detour topology (e.g., routing North vs. South around a blocker to leave corridor room for later edges),
- Joint selection of edge routes and **non-overlapping 2D label anchors** (so an edge can choose a slightly longer detour *specifically because* that corridor has collision-free space for its label).

An optional **Mixed-Integer Linear Programming (MILP)** backend (`pip install "svgflow[optimize]"`, backed by SciPy's bundled **HiGHS** solver via `scipy.optimize.milp`) can solve these discrete global choices simultaneously while keeping core `svgflow` NumPy-only.

### 4.1 Why Hybrid Path-Based MILP Beats Arc-Based Multi-Commodity Flow

A textbook multi-commodity Hanan-grid MILP assigns a binary variable $f_{e,a} \in \{0, 1\}$ to every edge $e \in E$ and every directed state arc $a \in \mathcal{A}_H$, plus per-vertex crossing indicators $\chi_{e_1,e_2,g}$ at every grid junction $g \in \mathcal{V}_H$ and Big-$M$ continuous track-ordering inequalities:

$$\tau_{e_1, c} + \delta_{\text{sep}} \le \tau_{e_2, c} + M_c\bigl(3 - u_{e_1,c} - u_{e_2,c} - \pi_{e_1,e_2,c}\bigr)$$

While mathematically exact, the full arc-based formulation has three severe practical drawbacks:

1. **Combinatorial size blowup**: A diagram with $50$ nodes, $75$ edges, and $100 \times 100$ Hanan grid lines has $10{,}000$ grid vertices and $\sim 39{,}600$ directed movement arcs *before* turn-state splitting—yielding $\sim 2.97 \times 10^6$ binary flow variables and $\binom{75}{2} \times 10^4 \approx 2.7 \times 10^7$ potential vertex-crossing pairs.
2. **Weak LP relaxations**: Fractional multi-commodity split flows ($f_{e,a} = 0.5$ around both sides of an obstacle) combined with Big-$M$ corridor and 2D label constraints produce poor LP lower bounds and deep branch-and-bound trees.
3. **Redundant work**: Continuous track nudging and port spacing inside a chosen corridor are *convex* problems that `svgflow.vpsc` already solves to machine precision in $< 2\text{ ms}$.

| Property ($|V|=50,\; |E|=75$) | Arc-Based Multi-Commodity + Big-$M$ MILP | Hybrid Path-Based MILP + VPSC |
| :--- | :--- | :--- |
| **Primary route binaries** | $O(|E| \cdot |\mathcal{A}_H|) \sim 10^5\text{–}3\times 10^6$ | $O(|E| \cdot K) \approx 600\text{–}1{,}125$ ($K = 8\text{–}15$) |
| **Flow-conservation & turn rows** | $O(|E| \cdot |\mathcal{V}_H|) \sim 10^5\text{–}10^6$ | **$0$** (baked into valid candidate paths) |
| **Big-$M$ continuous constraints** | Many (corridor tracks + 2D label boxes) | **$0$** (delegated to 1D VPSC + discrete label anchors) |
| **LP relaxation tightness** | Weak (fractional split flows + Big-$M$) | **Strong** (resource capacities + conflict cliques) |

### 4.2 Hybrid Two-Stage Architecture

The hybrid solver cleanly separates **discrete combinatorial topology** (HiGHS MILP) from **continuous coordinate refinement** (1D VPSC):

```text
        Fixed Node Geometry & Exact Font/KaTeX Metrics
                              |
      1. Diverse Topological Candidate Route & Label Pool
                              |
      2. Sparse HiGHS Master MILP (Ports + Paths + Labels)
                              |
      3. 1D VPSC Continuous Refinement (svgflow.vpsc)
                              |
      4. Independent Geometric Validator (flow_validator.py)
                              |
                        SVG Rendering
```

Both `solver="fast"` (default VPSC pipeline) and `solver="milp"` share the exact same geometric primitives, `svgflow.vpsc` refinement pass, and `svgflow.flow_validator` audit scoreboard.

### 4.3 Candidate Generation & Linked Discrete Label Anchors

#### Diverse Topological Route Pool $P_e$
For each elbow edge $e = (u, v) \in E$, we generate a compact, **topologically diverse** candidate set $P_e$ ($|P_e| = K \approx 8\text{–}12$) using `Flow`'s existing Hanan-grid obstacle router:

1. **Valid port pairs**: Restrict $(s^{\text{src}}, s^{\text{dst}}) \in \{\text{N, S, E, W}\}^2$ to explicitly pinned ports (when `from_port` or `to_port` is user-specified) or top non-reversing port combinations.
2. **Opposing-face straight chords**: When opposing faces (`E` $\leftrightarrow$ `W` or `S` $\leftrightarrow$ `N`) share an unobstructed flat-wall overlap interval, include a 2-point straight-chord candidate.
3. **Corridor-diversified detours**: Rather than running $K$-shortest paths that return 15 minor grid shifts inside the *same* congested corridor (which VPSC would collapse anyway), re-run Hanan Dijkstra with penalized middle corridors / obstacle flanks (North-detour vs. South-detour, low-bend vs. short-detour) and deduplicate candidates that traverse the same sequence of obstacle corridors.

Each candidate $p \in P_e$ precomputes its intrinsic scalar cost terms: bend count $B_{ep} \in \mathbb{Z}_{\ge 0}$, Manhattan length $L_{ep} \ge 0$, port off-center displacement $D_{ep} \ge 0$, and traversed face/corridor resource set.

#### Linked Discrete Label Candidates (Avoiding Cartesian Blowup)
For each labeled edge $e \in E_{\text{lbl}} \subseteq E$ and candidate route $p \in P_e$, generate $4\text{–}6$ candidate label bounding boxes $\{R_{e,p,\ell}\}_{\ell \in L_{ep}}$ along $p$'s segments using `svgflow`'s exact font and vendored KaTeX metrics, pruning any box that overlaps a node interior upfront.

Instead of forming a Cartesian product of `(route, label)` pairs—which would multiply pairwise route-crossing checks by $|L_{ep}|^2 \approx 36\times$—introduce route binaries $x_{ep} \in \{0, 1\}$ and linked label-anchor binaries $y_{e,p,\ell} \in \{0, 1\}$:

$$\sum_{p \in P_e} x_{ep} = 1 \quad \forall e \in E, \qquad \sum_{\ell \in L_{ep}} y_{e,p,\ell} = x_{ep} \quad \forall e \in E_{\text{lbl}},\; p \in P_e$$

### 4.4 Hard Linear Constraints (Zero Big-$M$s)

#### (1) Port-Face & Corridor Track Capacities
Every shared node face and bounded two-walled inter-obstacle corridor cross-section $r \in \mathcal{R}$ enforces an explicit linear resource packing bound:

$$\sum_{e \in E} \sum_{p \in P_e} a_{ep,r}\, x_{ep} \;\le\; C_r \qquad \forall r \in \mathcal{R}_{\text{faces}} \cup \mathcal{R}_{\text{corridors}}$$

where $a_{ep,r} \in \mathbb{Z}_{\ge 0}$ counts parallel segment traversals of candidate $(e, p)$ across resource $r$, face slot capacity is $C_{v,s} = \lfloor L_{\text{flat}}(v, s) / \delta_{\text{slot}} \rfloor + 1$, and corridor track capacity between obstacle walls $[w_1, w_2]$ of width $W_c = w_2 - w_1$ is:

$$C_c = \begin{cases} 0 & \text{if } W_c < 2\delta_{\text{wall}} \\ \left\lfloor \dfrac{W_c - 2\delta_{\text{wall}}}{\delta_{\text{sep}}} \right\rfloor + 1 & \text{if } W_c \ge 2\delta_{\text{wall}} \end{cases}$$

When parallel routes place side-attached labels of transverse extent $\Delta_{\text{lbl}}(\ell)$ inside corridor $c$ at the same cross-section, a coupled continuous-width packing constraint reserves the required label clearance so tracks and labels fit simultaneously without VPSC separation collapse:

$$\sum_{e,p} a_{ep,c}\, x_{ep} \;+\; \sum_{(e,p,\ell) \in L_c} \frac{\max\bigl(0,\, \Delta_{\text{lbl}}(\ell) + 2.5 - \delta_{\text{sep}}\bigr)}{\delta_{\text{sep}}}\, y_{e,p,\ell} \;\le\; \frac{W_c - 2\delta_{\text{wall}}}{\delta_{\text{sep}}} + 1$$

#### (2) Opposing-Face Straight-Chord Joint Compatibility
Pairwise compatibility does not suffice for joint 1D straight-chord feasibility on a shared face $(v, s)$. Sorting straight-chord candidates in topological slot order with obstacle-clipped transverse intervals $[\ell_i, u_i]$, the MILP enforces pairwise order/span cuts ($x_a + x_b \le 1$ when $u_b - \ell_a < \delta_{\text{slot}}$), non-dominated **1D window-packing cuts** across all interval windows $[L, U]$:

$$\sum_{i \,:\, [\ell_i, u_i] \subseteq [L, U]} x_i \;\le\; \left\lfloor \frac{U - L}{\delta_{\text{slot}}} \right\rfloor + 1$$

lifted ordered-span chain cuts when intermediate chords have wider bounds than $[\ell_a, u_b]$, and boundary-push cuts against preceding/succeeding non-straight edges sharing $(v, s)$.

#### (3) Conflict Cliques for Label-Label & Label-Route Non-Overlap
Two label boxes $R_{e,p,\ell}$ and $R_{f,q,m}$ ($e \neq f$) conflict if $\operatorname{area}(R_{e,p,\ell} \cap R_{f,q,m}) > 0$; a label box $R_{e,p,\ell}$ and non-owning route $(f, q)$ ($f \neq e$) conflict if route $(f, q)$ pierces $R_{e,p,\ell}$.

> **Why Clique Strengthening Matters**: If 5 candidate labels from distinct edges all overlap a common corridor cell $g$ and we only add $\binom{5}{2} = 10$ pairwise rows $y_i + y_j \le 1$, the LP relaxation sets every $y_i = 0.25$ and satisfies $0.25 + 0.25 \le 1$ with **zero slack penalty**! Grouping mutually conflicting candidates at spatial grid cells into maximal cliques $Q \in \mathcal{Q}$ yields facets of the independent-set polytope:

$$\sum_{(e,p,\ell) \in Q_{\text{lbl}}} y_{e,p,\ell} \;+\; \sum_{(f,q) \in Q_{\text{rt}}} x_{f,q} \;\le\; 1 \qquad \forall Q \in \mathcal{Q}$$

### 4.5 Topological Crossings & Two-Sided RLT Biclique Linearization

#### Subtle Trap: Raw Polyline Intersections Miss Shared-Corridor Crossings
Before VPSC nudging, two candidates $(e, p)$ and $(f, q)$ traversing the same Hanan corridor share a **collinear** centerline segment $[t_{\text{lo}}, t_{\text{hi}}]$, so a naive perpendicular intersection check reports $0$ crossings!

Let $s_p(t_{\text{lo}}), s_p(t_{\text{hi}}) \in \{-1, 0, +1\}$ and $s_q(t_{\text{lo}}), s_q(t_{\text{hi}}) \in \{-1, 0, +1\}$ denote the transverse turn directions of paths $p$ and $q$ at the lower and upper ends of their shared collinear span $[t_{\text{lo}}, t_{\text{hi}}]$. Define the relative side preference $\operatorname{pref}(t) \in \{-1, 0, +1\}$ that places $p$ relative to $q$ without crossing at end $t$:

$$\operatorname{pref}(t) = \begin{cases} -s_q(t) & \text{if } p \text{ continues straight past } t \text{ and } q \text{ turns by } s_q(t) \neq 0 \\ +s_p(t) & \text{if } q \text{ continues straight past } t \text{ and } p \text{ turns by } s_p(t) \neq 0 \\ +s_p(t) & \text{if both turn at } t \text{ in opposite directions } s_p(t) = -s_q(t) \neq 0 \\ 0 & \text{otherwise} \end{cases}$$

**Topological Shared-Corridor Crossing Criterion** (implemented in `flow_validator.count_polyline_crossings`):
Every continuous track separation of $p$ and $q$ incurs **at least one forced crossing** inside $[t_{\text{lo}}, t_{\text{hi}}]$ if and only if:

$$\operatorname{pref}(t_{\text{lo}}) \neq 0, \qquad \operatorname{pref}(t_{\text{hi}}) \neq 0, \qquad \text{and} \qquad \operatorname{pref}(t_{\text{lo}}) = -\operatorname{pref}(t_{\text{hi}})$$

For example, if $p$ enters a vertical corridor from top-left and exits bottom-right while $q$ enters from bottom-left and exits top-right (or an `S`-jog is strictly enclosed inside a wider same-handed `S`-jog), $\operatorname{pref}(t_{\text{lo}}) = -\operatorname{pref}(t_{\text{hi}}) \neq 0$ correctly detects the unavoidable crossing.

#### Disjoint Level-Set Biclique (RLT) Linearization (Preventing $O(|E|^2 K^2)$ Blowup)
For each edge pair $e_1 < e_2$ with overlapping candidate bounding envelopes, let $M \in \mathbb{Z}_{\ge 0}^{|P_{e_1}| \times |P_{e_2}|}$ denote the unified integer crossing matrix summing perpendicular intersections, topological shared-corridor inversions, and shared-face port-stub inversions. Writing $M = \sum_{\ell=1}^{M_{\max}} B^{(\ell)}$ where $B_{p,q}^{(\ell)} = \mathbb{I}[M_{p,q} \ge \ell] \in \{0, 1\}$, `decompose_crossing_bicliques` partitions the `1`-entries of each level matrix $B^{(\ell)}$ into a minimum-cardinality set of **pairwise-disjoint combinatorial rectangles (bicliques)** $\{(A_t, C_t)\}_{t=1}^{r_\ell}$:

$$\bigcup_{t=1}^{r_\ell} (A_t \times C_t) = \bigl\{(p, q) : M_{p,q} \ge \ell\bigr\}, \qquad (A_s \times C_s) \cap (A_t \times C_t) = \emptyset \quad (s \neq t)$$

Because $\sum_{p \in P_{e_1}} x_{e_1,p} = 1$ and $\sum_{q \in P_{e_2}} x_{e_2,q} = 1$ (SOS1 multiple-choice constraints), both $\sum_{p \in A_t} x_{e_1,p} \in [0, 1]$ and $\sum_{q \in C_t} x_{e_2,q} \in [0, 1]$. Each disjoint rectangle $(A_t, C_t)$ requires **one** continuous variable $z_t \ge 0$:

$$z_t \;\ge\; \sum_{p \in A_t} x_{e_1, p} + \sum_{q \in C_t} x_{e_2, q} - 1$$

This eliminates Hanan segment-subdivision bookkeeping, reproduces the exact crossing count $M_{p^*,q^*}$ without double-counting, shrinks auxiliary crossing rows below $\min(|P_{e_1}|, |P_{e_2}|)$ per crossing edge pair, and provides an **RLT-strengthened LP relaxation** whenever either or both edges fractionally split flow across topologically similar detour variants.

### 4.6 Objective Function & Convex Face-Crowding Staircase

With hard validity enforced by constraints (1)–(3) (and multi-choice conflict cliques lifted across same-edge SOS1 label sets), the single-solve MILP minimizes a calibrated aesthetic objective:

$$\begin{aligned}
\min_{x, y, z, \tau} \quad & W_{\text{cross}} \sum_{t} z_t \;+\; \sum_{e \in E} \sum_{p \in P_e} \Bigl( W_{\text{bend}} B_{ep} + W_{\text{len}} L_{ep} + W_{\text{center}} D_{ep}^{\text{str}} \Bigr) x_{ep} \\
& + W_{\text{center}}\,\delta_{\text{slot}} \sum_{f \in \mathcal{R}_{\text{faces}}} \sum_{j \ge 1} \tau_{f, 2j-1} \;+\; \sum_{e \in E_{\text{lbl}}} \sum_{p \in P_e} \sum_{\ell \in L_{ep}} c_{e,p,\ell}^{\text{lbl}}\, y_{e,p,\ell}
\end{aligned}$$

where continuous threshold variables $\tau_{f, 2j-1} \ge \max(0,\, n_f - (2j - 1))$ exploit the exact discrete-convex identity $\lfloor n_f^2 / 4 \rfloor \equiv \sum_{j \ge 1} \max(0,\, n_f - (2j - 1))$ to price post-VPSC multi-slot off-center port displacement across bent routes sharing face $f$ with **zero** extra binary variables.

**Why calibrated single-solve weights beat strict multi-stage lexicographic solves & column generation**:
1. *No perimeter-lap artifacts*: Strict lexicographic priority ($W_{\text{cross}} / W_{\text{len}} = \infty$) forces an arrow to take a 6-bend, $900\text{ px}$ lap around the entire outer boundary of a diagram just to save one clean perpendicular crossing. Finite calibrated ratios (e.g., $1\text{ crossing} \approx 4.4\text{ bends} \approx 660\text{ px}$) produce natural human-like trade-offs in a **single** HiGHS call without $4\times$ cold-start overhead or dense stage-2 objective cuts ($\sum z \le C^*$) that degrade MIP presolve.
2. *No column generation / branch-and-price needed*: Because pairwise crossings couple columns *quadratically*, pricing new routes is not an additive dual-weighted shortest-path problem, and `scipy.optimize.milp` exposes no lazy-cut callback API. A small, topologically diverse pool ($K = 10\text{–}12$) solved once in sparse CSC form captures the discrete optimum cleanly.

### 4.7 Logic-Based Benders VPSC Interface, Post-VPSC Label IP & Optimality Scope

Once HiGHS returns an integer master solution $(x^*, y^*)$ (using a 4-tier strict-to-elastic feasibility ladder so over-constrained manual layouts degrade gracefully rather than failing):
1. **Label-Aware 1D VPSC Continuous Refinement**: Selected routes, opposing-face straight chords, and side-attached corridor label reservations (`_vpsc_label_spec`) pass through `svgflow.vpsc` (`_flow_vpsc.py`) to solve exact corner-safe port coordinates and parallel corridor track coordinates.
2. **Bellman–Ford IIS Certificates & Local Logic-Based Benders Cuts**: Because a 1D VPSC feasibility system is a difference-constraint network $t_v - t_u \ge d_{uv}$ with box bounds, any infeasibility at full separation (`scale = 1.0`) produces an exact **Irreducible Inconsistent Subsystem (IIS)** (`VpscInfeasibleError.iis_constraints`, `iis_lower`, `iis_upper`)—either a positive-weight directed cycle or an overflowing lower-to-upper bound chain extracted via Bellman–Ford predecessors in `vpsc.py`. Tracing the IIS arcs back to the $2\text{–}5$ offending route and label binaries $(S_x, S_y)$ yields a sparse local **logic-based Benders feasibility cut**:
   $$\sum_{(e,p) \in S_x} x_{ep} + \sum_{(e,p,\ell) \in S_y} y_{e,p,\ell} \;\le\; |S_x| + |S_y| - 1$$
   allowing label-only re-anchoring whenever a corridor label triggered the conflict without discarding the entire global routing.
3. **Exact Post-VPSC Label Polishing IP**: Once VPSC finalizes continuous arrow coordinates, route variables $x^*$ are fixed; a sub-millisecond pure independent-set polishing pass (`0.02 ms` certified fast-path when per-edge argmins are disjoint, HiGHS clique-IP otherwise) binds exact collision-free label placements directly onto the post-VPSC geometry, eliminating pre- vs. post-nudging label drift.
4. **Explicit Three-Level Optimality Taxonomy & Geometric Validation (`svgflow.flow_validator`)**:
   - *Master MILP*: Globally optimal discrete port, route, and label selection **within the generated candidate pool $P_e, L_{ep}$** (up to `mip_rel_gap`) under pre-refinement surrogate lengths and exact face/corridor packing bounds.
   - *1D VPSC + Post-VPSC Label IP*: Unique global quadratic optimum for continuous coordinates under the induced topological ordering, followed by exact post-nudging label assignment.
   - *Complete Fixed-Node Diagram*: Not an unrestricted continuous 2D geometric global optimum over $\mathbb{R}^{2N}$, and when user-fixed node coordinates physically preclude zero overlap, elastic fallback tiers minimize weighted overlap violations rather than raising infeasibility. Every finalized diagram is audited independently by [flow\_validator.py](../svgflow/flow_validator.py) across all 6 convex node shapes:

```python
from svgflow import Flow, FlowStyle
from svgflow.flow_validator import summarize_scoreboard, validate_flow

flow = Flow(style=FlowStyle.theme("ocean"))
flow.addGrid([[("a", "Ingest"), ("b", "Validate?")], [("c", "Retry"), ("d", "Commit")]], connect=False)
flow.addElbowEdge("a", "b", label="events")
flow.addElbowEdge("b", "d", label="valid")
flow.addElbowEdge("b", "c", label="invalid", dashed=True)
flow.addElbowEdge("c", "a", label="replay", dashed=True)

report = validate_flow(flow, name="ingest_loop")
assert report.is_valid, report.error_messages()
print(report.to_dict())
print(summarize_scoreboard([report]))
```

---

## 5. Comparison Matrix & Implementation Roadmap

| Criterion | Legacy `Flow` Heuristics | Default: VPSC + Hanan (`_flow_vpsc.py`) | Paradigm B: TSM Min-Cost Flow (Tamassia / ELK) | Optional: Hybrid Path-MILP + VPSC (HiGHS) |
| :--- | :--- | :--- | :--- | :--- |
| **Non-overlap guarantee** | No (soft penalty weights) | **Hard** along nudged 1D corridors & faces | **Hard** (auto-expands grid coordinates) | **Hard** over candidate pool (elastic fallback if layout is over-constrained) |
| **Joint route + label selection** | No (labels placed post-hoc) | No (labels placed post-hoc) | Via dummy nodes in layered DAGs | **Yes** (linked $x_{ep}, y_{e,p,\ell}$ + mixed cliques + post-VPSC polishing IP) |
| **Order independence** | Only inside `with flow.batch()` | Within batch / layout passes | **Yes** (global network flow) | **Yes** (joint MILP + global post-VPSC label IP) |
| **Works with manual `addNode(x, y)`** | **Yes** | **Yes** | Partial (compaction moves node coords) | **Yes** (fixed node coordinates + Benders IIS cuts) |
| **Measured runtime ($10\text{–}30$ nodes)** | $\sim 2\text{ ms}$ | $\sim 3\text{–}8\text{ ms}$ | $\sim 5\text{–}15\text{ ms}$ | $\sim 120\text{–}950\text{ ms}$ typical (`1.5–2.5 s` on dense 30-edge meshes) |
| **Dependencies** | `numpy` only | **`numpy` only** (shipped default) | `numpy` only | Optional `scipy>=1.9` (`svgflow[optimize]`) |

### Implementation Status & Empirical Results

1. **Completed — Core 1D VPSC Engine, Bellman–Ford IIS Certificates & Independent Validator (Zero New Dependencies)**:
   - Exact primal active-set 1D VPSC solver with positive-cycle / bound-chain IIS extraction in [vpsc.py](../svgflow/vpsc.py) + label-aware port/corridor integration in [\_flow\_vpsc.py](../svgflow/_flow_vpsc.py).
   - Solver-independent geometric validator and aesthetic metrics scoreboard in [flow\_validator.py](../svgflow/flow_validator.py), wired into all stress-test suites.
2. **Completed — Optional Hybrid Path-MILP + Logic-Based Benders VPSC Backend (`svgflow[optimize]`)**:
   - Implemented in [\_flow\_milp.py](../svgflow/_flow_milp.py) (obstacle-bounded corridor & label-width packing, 1D straight-chord window cuts, RLT biclique crossing covers, convex face-crowding staircases, local IIS Benders cuts, and post-VPSC label polishing IP) and exposed on `Flow(..., solver="fast" | "milp", time_limit=5.0, mip_rel_gap=0.01, fallback=True)`, `Figure.subflow(..., solver=...)`, and `Slide.subflow(..., solver=...)`.
   - Verified head-to-head against `solver="fast"` with [flow\_validator.py](../svgflow/flow_validator.py):
     - **17 adversarial stress & architectural diagrams** (`187` nodes, `222` elbow edges): **`17/17` valid (`0` errors, `0` warnings)**, crossings **`40` $\to$ `14` (`-65.0%`)**, bends **`226` $\to$ `190` (`-15.9%`)**, label–other-edge overlaps **`6` $\to$ `0` (`-100%`)**, worst parallel separation **`10.5 px`**.
     - **42 unseen seeded random/adversarial diagrams** (`318` nodes, `421` elbow edges): crossings **`138` $\to$ `70` (`-49.3%`)**, bends **`692` $\to$ `577` (`-16.6%`)**, straight arrows **`134` $\to$ `143`**, label–other-edge overlaps **`2` $\to$ `0` (`-100%`)**.

---

## 6. Annotated Reading List & Primary References

### Paradigm A — Quadratic Programming, VPSC & Orthogonal Connector Routing
1. **T. Dwyer, K. Marriott, and P. J. Stuckey (2006)**, *"Fast Node Overlap Removal,"* in *Proc. 13th Int. Symp. Graph Drawing (GD 2005)*, LNCS vol. 3843, Springer, pp. 153–164. DOI: [10.1007/11618058\_15](https://doi.org/10.1007/11618058_15)
   - *Why read this first*: Introduces the 1D VPSC quadratic program, block-tree active-set merging, Lagrange multiplier tree splitting, and $O(n \log n)$ sweep-line constraint generation.
2. **M. Wybrow, K. Marriott, and P. J. Stuckey (2010)**, *"Orthogonal Connector Routing,"* in *Proc. 17th Int. Symp. Graph Drawing (GD 2009)*, LNCS vol. 5849, Springer, pp. 219–231. DOI: [10.1007/978-3-642-11805-0\_22](https://doi.org/10.1007/978-3-642-11805-0_22)
   - *Why read this second*: The exact algorithm behind **`libavoid`** (used in Inkscape and Dunnart). Explains orthogonal visibility graph construction, bend+length $A^*$ search, topological ordering of shared segments to prevent unnecessary crossings, and 1D VPSC channel nudging.
3. **S. Kieffer, T. Dwyer, K. Marriott, and M. Wybrow (2016)**, *"HOLA: Human-like Orthogonal Network Layout,"* *IEEE Transactions on Visualization and Computer Graphics*, vol. 22, no. 1, pp. 349–358. DOI: [10.1109/TVCG.2015.2467451](https://doi.org/10.1109/TVCG.2015.2467451)
   - *Why it matters*: Combines stress-minimizing tree/core decomposition with VPSC separation constraints and `libavoid` routing based on empirical human diagramming studies.
4. **Open-source C++/TypeScript implementations to browse**:
   - `adaptagrams/libavoid` & `libvpsc`: <https://github.com/mjwybrow/adaptagrams>
   - `WebCola` (TypeScript port of `vpsc.ts`): <https://github.com/tgdwyer/WebCola>

### Paradigm B — Topology–Shape–Metrics (TSM), Min-Cost Flow & Port-Constrained Sugiyama
5. **R. Tamassia (1987)**, *"On Embedding a Graph in the Grid with the Minimum Number of Bends,"* *SIAM Journal on Computing*, vol. 16, no. 3, pp. 421–444. DOI: [10.1137/0216030](https://doi.org/10.1137/0216030)
   - *Foundational paper*: Proves the equivalence between minimum-bend orthogonal representations of planar graphs and minimum-cost integer network flow.
6. **U. Fößmeier and M. Kaufmann (1996)**, *"Drawing High Degree Graphs with Low Bend Numbers,"* in *Proc. 3rd Int. Symp. Graph Drawing (GD 1995)*, LNCS vol. 1027, Springer, pp. 254–266. DOI: [10.1007/BFb0021809](https://doi.org/10.1007/BFb0021809)
   - *Why it matters for `Flow`*: Introduces the **Kandinsky model**, extending Tamassia's degree-$\le 4$ network flow to realistic variable-size box nodes with arbitrarily many multi-slot edges per cardinal face.
7. **G. W. Klau and P. Mutzel (1999)**, *"Optimal Compaction of Orthogonal Grid Drawings,"* in *Proc. 7th Int. Conf. Integer Programming and Combinatorial Optimization (IPCO 1999)*, LNCS vol. 1610, Springer, pp. 304–319. DOI: [10.1007/3-540-48777-8\_23](https://doi.org/10.1007/3-540-48777-8_23)
   - *Why it matters*: Characterizes 2D orthogonal coordinate compaction via coupled horizontal/vertical "shape graphs" $(D_x, D_y)$, showing when 1D min-cost flow suffices and how branch-and-cut solves the exact 2D total-edge-length minimum.
8. **U. Brandes and B. Köpf (2002)**, *"Fast and Simple Horizontal Coordinate Assignment,"* in *Proc. 9th Int. Symp. Graph Drawing (GD 2001)*, LNCS vol. 2265, Springer, pp. 31–44. DOI: [10.1007/3-540-45848-4\_3](https://doi.org/10.1007/3-540-45848-4_3)
   - *Why it matters*: The standard $O(|V| + |E|)$ coordinate assignment algorithm for layered DAGs that aligns long edges into straight lines without unnecessary jogs.
9. **C. D. Schulze, M. Spönemann, and R. von Hanxleden (2014)**, *"Drawing Layered Graphs with Port Constraints,"* *Journal of Visual Languages & Computing*, vol. 25, no. 2, pp. 89–106. DOI: [10.1016/j.jvlc.2013.11.005](https://doi.org/10.1016/j.jvlc.2013.11.005)
   - *Why it matters*: The core architectural paper behind **Eclipse ELK (`ELK Layered`)**, detailing port side/order constraints, North/South port dummy nodes, and first-class edge-label dummy boxes.
10. **Open-source C++/Java implementations to browse**:
    - Eclipse Layout Kernel (`ELK Layered`): <https://github.com/eclipse-elk/elk>
    - Open Graph Drawing Framework (`OGDF`, full TSM + Kandinsky + compaction): <https://github.com/ogdf/ogdf>

### Paradigm C — Exact MILP / CP-SAT Formulations for Orthogonal Routing & Labeling
11. **C. Binucci, W. Didimo, G. Liotta, and M. Nonato (2005)**, *"Orthogonal Drawings of Graphs with Vertex and Edge Labels,"* *Computational Geometry: Theory and Applications*, vol. 32, no. 2, pp. 71–114. DOI: [10.1016/j.comgeo.2005.02.001](https://doi.org/10.1016/j.comgeo.2005.02.001)
    - *Directly targets our hardest problem*: Formulates exact MILP models and compaction networks for orthogonal drawings where edge labels are prescribed $W_e \times H_e$ rectangles that must never overlap nodes, edges, or other labels.
12. **M. Nöllenburg and A. Wolff (2011)**, *"Drawing and Labeling High-Quality Metro Maps by Mixed-Integer Programming,"* *IEEE Transactions on Visualization and Computer Graphics*, vol. 17, no. 5, pp. 626–641. DOI: [10.1109/TVCG.2010.81](https://doi.org/10.1109/TVCG.2010.81)
    - *Best practical guide to geometric MILP modeling*: Covers non-overlap constraints, bend penalties, topological ordering binaries, and symmetry-breaking cuts.
13. **K. G. Kakoulis and I. G. Tollis (2003)**, *"A Unified Approach to Labeling Graphical Features,"* *Computational Geometry: Theory and Applications*, vol. 25, no. 1–2, pp. 3–26. DOI: [10.1016/S0925-7721(02)00127-X](https://doi.org/10.1016/S0925-7721(02)00127-X) & **J.-H. Haunert and T. Wolff (2017)**, *"Beyond Maximum Independent Set: An Extended Integer Program for Point Labeling,"* *Proc. GIScience / IJGIS*.
    - *Discrete candidate & conflict-clique labeling*: Formalizes candidate label box generation and maximal conflict-clique inequalities ($\sum_{i \in Q} y_i \le 1$) that tighten the LP relaxation of discrete labeling IPs.
14. **Q. Huangfu and J. A. J. Hall (2018)**, *"Parallelizing the dual revised simplex method,"* *Mathematical Programming Computation*, vol. 10, pp. 119–142. DOI: [10.1007/s12532-017-0130-5](https://doi.org/10.1007/s12532-017-0130-5)
    - *HiGHS solver reference*: Algorithmic foundation of the open-source **HiGHS** MIP/LP engine bundled inside `scipy.optimize.milp`.
15. **M. Chimani, K. Klein, and T. Wiedera (2019)** / **G. Di Battista, P. Eades, R. Tamassia, and I. G. Tollis (1999)**, *Graph Drawing: Algorithms for the Visualization of Graphs*, Prentice Hall, Chapters 5 (Flow & Orthogonal Drawings) and 9 (Layered Drawings).
    - *Textbook reference*: Comprehensive mathematical proofs of network-flow orthogonalization, visibility representations, and compaction duality.
