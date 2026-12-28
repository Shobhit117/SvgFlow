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

## 4. Paradigm C: Joint Mixed-Integer Linear Programming (MILP / CP-SAT)

When node positions $(x_v, y_v)$ are **already fixed** (e.g., manual `flow.addNode(...)` diagrams or multi-panel `Figure.subflow` cells) and we want **simultaneous global optimality across discrete port choices, obstacle-avoiding orthogonal paths, parallel channel ordering, and 2D non-overlapping label placement**, the problem can be formulated as a **Mixed-Integer Linear Program (MILP)** (Binucci et al., 2005; Nöllenburg & Wolff, 2011).

For typical `Flow` diagrams ($|V| \le 35$, $|E| \le 50$), modern MILP/CP-SAT solvers—such as **HiGHS** (`scipy.optimize.milp`) or **OR-Tools CP-SAT**—solve this formulation to proven optimality in $10$–$100\text{ ms}$.

### 4.1 Sets & Geometric Constants

- **Nodes** $V$ with fixed expanded obstacle boxes $B_v = [x_v^{\min}, x_v^{\max}] \times [y_v^{\min}, y_v^{\max}]$ and corner-safe flat port intervals $[\ell_{v,p},\, u_{v,p}]$ for each cardinal port $p \in P = \{\text{N, S, E, W}\}$.
- **Routed elbow edges** $E = \{1, \dots, m\}$, with optional measured label dimensions $(W_e, H_e)$ for labeled edges $e \in E_{\text{lbl}} \subseteq E$ (measured via `svgflow`'s exact font + vendored KaTeX metrics).
- **Directed Hanan Grid Graph** $\mathcal{G}_H = (\mathcal{V}_H, \mathcal{A}_H)$:
  - Grid coordinates $X_H \times Y_H$ generated by node port stubs, padded obstacle walls, and corridor midpoints; vertices inside obstacle interiors are deleted.
  - To count $90^\circ$ bends *linearly*, split each grid vertex $g \in \mathcal{V}_H$ into a horizontal-arrival node $g^{\text{H}}$ and a vertical-arrival node $g^{\text{V}}$, connected by turn arcs $(g^{\text{H}} \leftrightarrow g^{\text{V}})$ of bend cost $1$!

### 4.2 Decision Variables

1. **Port assignment binaries** (when `from_port` / `to_port` is `None`):
   $$p_{e, s}^{\text{src}} \in \{0, 1\}, \quad p_{e, s}^{\text{dst}} \in \{0, 1\} \qquad \forall e \in E,\; s \in \{\text{N, S, E, W}\}$$
2. **Multi-commodity Hanan flow binaries**:
   $$f_{e, a} \in \{0, 1\} \qquad \forall e \in E,\; a \in \mathcal{A}_H$$
   where $f_{e, a} = 1$ iff edge $e$'s routed polyline traverses directed grid/turn arc $a$.
3. **Continuous fine-nudged track coordinates**:
   - Port transverse coordinate $t_e^{\text{src}}, t_e^{\text{dst}} \in \mathbb{R}$.
   - For each grid corridor $c$ and edge $e$ using $c$, continuous nudged transverse coordinate $\tau_{e, c} \in [\ell_c, u_c]$ and relative ordering binary $\pi_{e_1, e_2, c} \in \{0, 1\}$ for pairs sharing $c$.
4. **Crossing indicators**:
   $$\chi_{e_1, e_2, g} \in [0, 1] \qquad \forall e_1 < e_2,\; g \in \mathcal{V}_H$$
5. **Continuous 2D label box top-left coordinates & segment-anchor binaries** (for $e \in E_{\text{lbl}}$):
   $$(x_e^{\text{lbl}},\, y_e^{\text{lbl}}) \in \mathbb{R}^2, \qquad \alpha_{e, c} \in \{0, 1\}$$
   where $\alpha_{e, c} = 1$ selects which active corridor segment $c$ of edge $e$ carries its label.
6. **4-way Disjunctive Non-Overlap binaries** between every label $e \in E_{\text{lbl}}$ and every obstacle $q \in V \cup E_{\text{lbl}}$ (plus non-owning segments):
   $$\sigma_{e, q}^{\text{L}},\, \sigma_{e, q}^{\text{R}},\, \sigma_{e, q}^{\text{U}},\, \sigma_{e, q}^{\text{D}} \in \{0, 1\}$$

### 4.3 Hard Linear Constraints

#### (1) Unique Port Selection & Flow Conservation
$$\sum_{s \in P} p_{e, s}^{\text{src}} = 1, \qquad \sum_{s \in P} p_{e, s}^{\text{dst}} = 1 \qquad \forall e \in E$$

For every state node $u \in \mathcal{V}_H^{\text{state}}$ and edge $e \in E$:
$$\sum_{a \in \delta^+(u)} f_{e, a} - \sum_{a \in \delta^-(u)} f_{e, a} = \begin{cases} p_{e, s}^{\text{src}} & \text{if } u = \operatorname{port}(v_e^{\text{src}}, s) \\ -p_{e, s}^{\text{dst}} & \text{if } u = \operatorname{port}(v_e^{\text{dst}}, s) \\ 0 & \text{otherwise} \end{cases}$$

#### (2) Corner-Safe Port Bounds & Parallel Corridor Separation
For any two edges $e_1 < e_2$ that may occupy corridor $c$ (detected via active indicator $u_{e, c} = \sum_{a \in c} f_{e, a} \in \{0, 1\}$), with tight corridor width $M_c = u_c - \ell_c + \delta_{\text{sep}}$:
$$\begin{aligned}
\ell_c - M_c(1 - u_{e,c}) \;\le\; \tau_{e, c} &\;\le\; u_c + M_c(1 - u_{e,c}) \\
\tau_{e_1, c} + \delta_{\text{sep}} &\;\le\; \tau_{e_2, c} + M_c\bigl(3 - u_{e_1, c} - u_{e_2, c} - \pi_{e_1, e_2, c}\bigr) \\
\tau_{e_2, c} + \delta_{\text{sep}} &\;\le\; \tau_{e_1, c} + M_c\bigl(2 - u_{e_1, c} - u_{e_2, c} + \pi_{e_1, e_2, c}\bigr)
\end{aligned}$$
When both $u_{e_1, c} = 1$ and $u_{e_2, c} = 1$, either $\pi_{e_1, e_2, c} = 1 \implies \tau_{e_2, c} - \tau_{e_1, c} \ge \delta_{\text{sep}}$ or $\pi_{e_1, e_2, c} = 0 \implies \tau_{e_1, c} - \tau_{e_2, c} \ge \delta_{\text{sep}}$—**collinear trunk overlaps become mathematically impossible**.

#### (3) Linearized Edge Crossings
At every interior grid junction $g \in \mathcal{V}_H$, let $h_{e, g} = \sum_{a \in \text{Horiz}(g)} f_{e, a}$ and $v_{e, g} = \sum_{a \in \text{Vert}(g)} f_{e, a}$. A perpendicular crossing occurs when one edge passes horizontally through $g$ and another passes vertically:
$$\chi_{e_1, e_2, g} \ge h_{e_1, g} + v_{e_2, g} - 1, \qquad \chi_{e_1, e_2, g} \ge v_{e_1, g} + h_{e_2, g} - 1$$
(Because $\chi_{e_1, e_2, g} \ge 0$ enters the minimization objective with positive weight, $\chi$ relaxes to a **continuous** variable in $[0, 1]$ while still taking exact $\{0, 1\}$ values at every integer flow solution!)

#### (4) Exact 2D Rectangle Non-Overlap for All Labels
For every label box $R_e = [x_e^{\text{lbl}},\, x_e^{\text{lbl}} + W_e] \times [y_e^{\text{lbl}},\, y_e^{\text{lbl}} + H_e]$ and every obstacle rectangle $R_q = [x_q^0, x_q^1] \times [y_q^0, y_q^1]$ (every node $v \in V$ and every other label $e' > e$), with tight canvas constants $M_X = W_{\text{canvas}},\, M_Y = H_{\text{canvas}}$ and clearance pad $\epsilon > 0$:

$$\begin{aligned}
x_e^{\text{lbl}} + W_e + \epsilon &\;\le\; x_q^0 + M_X\bigl(1 - \sigma_{e,q}^{\text{L}}\bigr) && \text{(label strictly left of } q\text{)} \\
x_q^1 + \epsilon &\;\le\; x_e^{\text{lbl}} + M_X\bigl(1 - \sigma_{e,q}^{\text{R}}\bigr) && \text{(label strictly right of } q\text{)} \\
y_e^{\text{lbl}} + H_e + \epsilon &\;\le\; y_q^0 + M_Y\bigl(1 - \sigma_{e,q}^{\text{U}}\bigr) && \text{(label strictly above } q\text{)} \\
y_q^1 + \epsilon &\;\le\; y_e^{\text{lbl}} + M_Y\bigl(1 - \sigma_{e,q}^{\text{D}}\bigr) && \text{(label strictly below } q\text{)} \\
\sigma_{e,q}^{\text{L}} + \sigma_{e,q}^{\text{R}} + \sigma_{e,q}^{\text{U}} + \sigma_{e,q}^{\text{D}} &\;\ge\; 1 && \text{(at least one separating hyperplane holds)}
\end{aligned}$$

#### (5) Anchoring Each Label to One Active Segment of Its Own Edge
$$\sum_{c} \alpha_{e, c} = 1, \qquad \alpha_{e, c} \le u_{e, c} \qquad \forall e \in E_{\text{lbl}}$$
For the chosen corridor $c$ ($\alpha_{e, c} = 1$), linear box constraints bind the label's center within distance $g_{\text{lbl}}$ of segment $c$'s span and transverse track $\tau_{e, c}$.

### 4.4 Hierarchical Objective Function

With all geometric collisions eliminated by hard constraints (1)–(5), the objective purely ranks aesthetic quality:

$$\min \; W_{\text{cross}} \sum_{e_1 < e_2, g} \chi_{e_1, e_2, g} \;+\; W_{\text{bend}} \sum_{e \in E} \sum_{a \in \mathcal{A}_{\text{turn}}} f_{e, a} \;+\; W_{\text{len}} \sum_{e \in E} \sum_{a \in \mathcal{A}_{\text{move}}} \ell_a f_{e, a} \;+\; W_{\text{center}} \sum_{e \in E} \bigl(d_e^{\text{src}} + d_e^{\text{dst}}\bigr)$$

where $W_{\text{cross}} \gg W_{\text{bend}} \gg W_{\text{len}}, W_{\text{center}}$ (e.g., $W_{\text{cross}} = 500,\; W_{\text{bend}} = 50,\; W_{\text{len}} = 0.25,\; W_{\text{center}} = 1.5$), and $d_e^{\text{src}} \ge |t_e^{\text{src}} - c_{v, p}|$ linearizes port off-center deviation via standard epigraph inequalities $d_e \ge t_e - c$ and $d_e \ge c - t_e$.

---

## 5. Comparison Matrix & Recommended Architecture for SvgFlow

| Criterion | Current `Flow` Heuristics | Paradigm A: VPSC + Visibility (`libavoid`) | Paradigm B: TSM Min-Cost Flow (Tamassia / ELK) | Paradigm C: Exact MILP / CP-SAT (HiGHS) |
| :--- | :--- | :--- | :--- | :--- |
| **Hard zero-overlap guarantee** | No (soft penalty weights) | **Yes** along nudged corridors & faces | **Yes** (auto-expands grid coordinates) | **Yes** globally (ports + paths + 2D labels) |
| **Order independence** | Only inside `with flow.batch()` | **Yes** (global corridor solve) | **Yes** (global network flow) | **Yes** (joint global optimum) |
| **Works with manual `addNode(x, y)`** | **Yes** | **Yes** | Partial (compaction moves node coords) | **Yes** (respects fixed or bounded boxes) |
| **Auto-widens tight layout corridors** | Pre-routing estimate only | **Yes** (via 2-pass VPSC deficit feedback) | **Yes** (native in compaction LP) | **Yes** (when node coords are variables) |
| **Runtime ($30$ nodes, $45$ edges)** | $\sim 2\text{ ms}$ | $\sim 3\text{–}8\text{ ms}$ | $\sim 5\text{–}15\text{ ms}$ | $\sim 15\text{–}120\text{ ms}$ |
| **Dependencies** | `numpy` only | **`numpy` only** (~150–250 LOC) | **`numpy` only** (~400–600 LOC) | Optional `scipy>=1.9` (`HiGHS`) or `ortools` |

### Staged Implementation Roadmap When Ready

1. **Stage 1 (Core, zero dependencies — VPSC + Default Deferred Finalization)**:
   - Defer elbow routing to `_renderParts()` / explicit point reads so routing is always order-independent even without `with flow.batch():`.
   - Replace ad-hoc port Voronoi clamping and parallel channel offsets with the **1D VPSC QP solver** (`solve_vpsc_1d` above), turning corner clearance, slot separation, and corridor nudging into hard linear constraints.
   - Feed VPSC corridor deficits back into `addRow`, `addColumn`, `addGrid`, `addDag`, and `addSwimlanes` so congested label/multi-edge corridors automatically breathe by the exact required pixel delta.
2. **Stage 2 (Core `addDag` / `addSwimlanes` — ELK-Style Port & Label Dummies)**:
   - Insert explicit label dummy boxes and North/South port dummy nodes prior to coordinate assignment in `_flow_layouts.py` (Brandes–Köpf + VPSC coordinate compaction).
3. **Stage 3 (Optional `svgflow[optimize]` — Exact HiGHS MILP Backend)**:
   - Expose `Flow(..., solver="fast" | "milp" | "auto")` backed by `scipy.optimize.milp` (HiGHS) implementing Section 4's joint port + Hanan multi-commodity + 2D disjunctive label MILP for dense manual-coordinate architecture figures where publication perfection outweighs $50\text{ ms}$ solve time.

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
    - *Best practical guide to Big-$M$ geometric MILP modeling*: Clearly lays out disjunctive non-overlap constraints, angular/bend penalties, topological ordering binaries, and symmetry-breaking cuts that make geometric layout MILPs solve rapidly.
13. **M. Chimani, K. Klein, and T. Wiedera (2019)** / **G. Di Battista, P. Eades, R. Tamassia, and I. G. Tollis (1999)**, *Graph Drawing: Algorithms for the Visualization of Graphs*, Prentice Hall, Chapters 5 (Flow & Orthogonal Drawings) and 9 (Layered Drawings).
    - *Textbook reference*: Comprehensive mathematical proofs of network-flow orthogonalization, visibility representations, and compaction duality.
