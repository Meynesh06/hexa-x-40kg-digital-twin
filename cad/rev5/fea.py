#!/usr/bin/env python3
"""Stress model of the whole Rev 5 airframe, exactly as drawn in cad/hexa_x_rev5.FCStd.

    P=/Applications/FreeCAD.app/Contents/Resources/bin/python
    $P cad/rev5/fea.py --validate     known-answer problems, and CalculiX on the same meshes
    $P cad/rev5/fea.py                coarse and finer model, all cases of outputs/rev5/loads.json

Writes  outputs/rev5/stress.json, stress.md, stress_*.png. Meshes and CalculiX decks go to --work (scratch).

Method. Plates and side plates are 6-node shells at mid-surface, fittings are 10-node solids, tubes and spacers are
beams. Every part is meshed from its own CAD solid. Parts touch each other only through connectors: the average
motion of the nodes around a bolt hole (or of a glued or clamped face) is tied to a joint node by a stiff spring, so
the spring force is the bolt force. Each part is first reduced to its joints (exact for a linear model), the joints
are solved together, then every part is solved back for its stress. Linear, small displacements.

Units inside: mm, N, MPa, kg; accelerations m/s2 and rad/s2. Axes: x forward, y left, z up.
"""
import os
import sys

for _v in ("OMP_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_cache")
sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
import FreeCAD as App  # noqa: E402
import Part as Occ  # noqa: E402

import argparse  # noqa: E402  (FreeCAD removes some standard modules, so these come after it)
import hashlib  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402
import scipy.sparse as sp  # noqa: E402
from scipy.sparse.linalg import splu  # noqa: E402
from scipy.spatial import cKDTree  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "rev5"
BIN = Path("/Applications/FreeCAD.app/Contents/Resources/bin")
WORKERS = 5
# Not in any design file: elastic constants that hardly change the result. Poisson as in model/structure.py.
POISSON_AL, POISSON_PLATE, STEEL_E_MPA = 0.33, 0.30, 210000.0
PRINTED_E_MPA = 2000.0       # printed nylon trays: no data in parts.json, a usual handbook figure
KT, KR = 1e7, 1e9            # joint springs, N/mm and N mm/rad: about 50 times stiffer than the parts they join
FULL = np.array([KT] * 3 + [KR] * 3)

# ================================================================ meshing


def circles(shape):
    """Centre and radius of every round edge, to grade the mesh away from them."""
    found = {}
    for e in shape.Edges:
        if e.Curve.TypeId == "Part::GeomCircle":
            c = e.Curve.Location
            found[tuple(round(v, 3) for v in (*c, e.Curve.Radius))] = None
    return list(found)


def gmsh(brep, msh, dim, size_max, per_circle, rounds=(), growth=0.5):
    """Element size: per_circle elements round every hole, growing by `growth` mm per mm away from it, up to size_max."""
    geo = msh.with_suffix(".geo")
    fields = []
    for k, (x, y, z, r) in enumerate(rounds, 1):
        size = min(size_max, 2 * math.pi * r / per_circle)
        fields.append(f"Field[{k}] = Ball; Field[{k}].XCenter = {x}; Field[{k}].YCenter = {y}; Field[{k}].ZCenter = {z}; Field[{k}].Radius = {r + size}; "
                      f"Field[{k}].VIn = {size}; Field[{k}].VOut = {size_max}; Field[{k}].Thickness = {(size_max - size) / growth + 1e-3};")
    if fields:
        n = len(fields) + 1
        fields += [f"Field[{n}] = Min; Field[{n}].FieldsList = {{1:{n - 1}}}; Background Field = {n};"]
    listed = "\n".join(fields)
    geo.write_text(f'''SetFactory("OpenCASCADE");
Merge "{brep}";
Mesh.MeshSizeMax = {size_max}; Mesh.MeshSizeMin = 0.3; Mesh.MeshSizeFromCurvature = {per_circle};
Mesh.MeshSizeExtendFromBoundary = 0; Mesh.Algorithm = 6; Mesh.Algorithm3D = 1; Mesh.Optimize = 1;
Mesh.ElementOrder = 2; Mesh.HighOrderOptimize = 0; Mesh.MshFileVersion = 2.2; Mesh.SaveAll = 1;
{listed}
''')
    r = subprocess.run([str(BIN / "gmsh"), str(geo), f"-{dim}", "-nt", "1", "-o", str(msh), "-v", "2"], capture_output=True, text=True)
    if not msh.exists():
        raise RuntimeError(f"gmsh failed on {brep}: {r.stdout[-500:]} {r.stderr[-500:]}")
    return read_msh(msh, dim)


def read_msh(path, dim):
    """Nodes, elements (6-node triangles or 10-node tetrahedra) and, for solids, the surface triangles."""
    lines = path.read_text().split("\n")
    i = lines.index("$Nodes")
    n = int(lines[i + 1])
    raw = np.array([l.split() for l in lines[i + 2:i + 2 + n]], float)
    number = {int(k): j for j, k in enumerate(raw[:, 0])}
    i = lines.index("$Elements")
    tri, tet = [], []
    for l in lines[i + 2:i + 2 + int(lines[i + 1])]:
        w = [int(x) for x in l.split()]
        if w[1] == 9:
            tri.append(w[3 + w[2]:])
        elif w[1] == 11:
            tet.append(w[3 + w[2]:])
    renum = np.vectorize(number.get)
    tri = renum(np.array(tri))
    els = tri if dim == 2 else renum(np.array(tet))
    used = np.unique(els)
    back = np.full(n, -1)
    back[used] = np.arange(len(used))
    return raw[used, 1:], back[els], (None if dim == 2 else back[tri])


# ================================================================ elements

TRI_GP = np.array([[1 / 6, 1 / 6], [2 / 3, 1 / 6], [1 / 6, 2 / 3]])
TET_A, TET_B = 0.5854101966249685, 0.1381966011250105
TET_L = np.full((4, 4), TET_B) + np.eye(4) * (TET_A - TET_B)
TET_EDGE = [(0, 1), (1, 2), (2, 0), (3, 0), (2, 3), (1, 3)]      # gmsh order
TRI_EDGE = [(0, 1), (1, 2), (2, 0)]


def shape_area(bary, edges):
    """Quadratic shape functions and derivatives with respect to the natural coordinates (last ones)."""
    k = len(bary)
    n = [b * (2 * b - 1) for b in bary] + [4 * bary[i] * bary[j] for i, j in edges]
    d = np.zeros((k, k + len(edges)))
    for i in range(k):
        d[i, i] = 4 * bary[i] - 1
    for e, (i, j) in enumerate(edges):
        d[i, k + e], d[j, k + e] = 4 * bary[j], 4 * bary[i]
    return np.array(n), d[1:] - d[0]        # barycentric 0 = 1 - the others


def element_points(x, els, edges, gauss):
    """N, dN/dx and weight at each Gauss point: arrays (point, element, ...)."""
    k = gauss.shape[1]
    ref = {3: 0.5, 4: 1 / 6}[k]
    out = []
    for b in gauss:
        n, d = shape_area(b, edges)
        jac = np.einsum("ai,eij->eaj", d, x[els][:, :, :k - 1])
        det = np.linalg.det(jac)
        out.append((n, np.linalg.solve(jac, np.broadcast_to(d, (len(els), *d.shape))), det * ref / len(gauss)))
    return out


TRI_L = np.column_stack([1 - TRI_GP.sum(1), TRI_GP])


class Part:
    """One meshed part. Shells keep their unknowns in a local frame (rows of R: two in-plane axes and the normal)."""

    def __init__(self, name, x, els, modulus, poisson, density_kg_mm3=0.0, thickness=None, frame=None, surface=None):
        self.name, self.x, self.els, self.E, self.nu = name, x, els, modulus, poisson
        self.rho, self.t, self.surface = density_kg_mm3, thickness, surface
        self.R = np.eye(3) if frame is None else np.asarray(frame, float)
        self.shell = thickness is not None
        self.nd = 6 if self.shell else 3
        self.local = x @ self.R.T
        self.rows, self.k, self.nodes_of = [], [], []      # connector rows, spring constants, joint numbers
        self.holes = []                                    # (point, axis, radius, excluded radius) of bolts
        self.loads = []                                    # (column, node numbers, force on each node, global axes)
        if self.shell:
            det = np.array([w for _, _, w in self.points()])
            back = (det < 0).all(0)                        # a face meshed from behind would get negative stiffness
            self.els[back] = self.els[back][:, [0, 2, 1, 5, 4, 3]]
            assert (np.array([w for _, _, w in self.points()]) > 0).all(), f"{name}: inverted elements"
        else:
            self.straighten()

    def straighten(self):
        """Curved edges can turn an element inside out; give such elements straight edges."""
        for _ in range(3):
            det = np.min([w for _, _, w in element_points(self.x, self.els, TET_EDGE, TET_L)], axis=0)
            bad = self.els[det <= 0]
            for m, (i, j) in enumerate(TET_EDGE):
                self.x[bad[:, 4 + m]] = (self.x[bad[:, i]] + self.x[bad[:, j]]) / 2
        assert not len(bad), f"{self.name}: inverted elements"
        self.local = self.x

    def points(self):
        return (element_points(self.local, self.els, TRI_EDGE, TRI_L) if self.shell
                else element_points(self.local, self.els, TET_EDGE, TET_L))

    def inside_corners(self):
        """Corner nodes of a solid where two faces meet at a sharp inside angle (more than 30 degrees off flat)."""
        if self.surface is None or not len(self.surface):
            return np.zeros(0, int)
        tri = self.surface[:, :3]
        x = self.x
        normal = np.cross(x[tri[:, 1]] - x[tri[:, 0]], x[tri[:, 2]] - x[tri[:, 0]])
        normal /= np.linalg.norm(normal, axis=1)[:, None]
        mid = x[tri].mean(1)
        # outward check: the volume enclosed must be positive
        if np.einsum("ni,ni->", mid, np.cross(x[tri[:, 1]] - x[tri[:, 0]], x[tri[:, 2]] - x[tri[:, 0]])) < 0:
            normal = -normal
        edges = {}
        for k, t in enumerate(tri):
            for i, j in TRI_EDGE:
                edges.setdefault((min(t[i], t[j]), max(t[i], t[j])), []).append(k)
        found = [e for e, f in edges.items() if len(f) == 2 and normal[f[0]] @ normal[f[1]] < math.cos(math.radians(30))
                 and (mid[f[1]] - mid[f[0]]) @ normal[f[0]] > 0]
        return np.unique(np.array(found, int)) if found else np.zeros(0, int)

    def thickness(self):
        """Plate thickness, or for a fitting the shortest bolt hole, or without bolts twice volume over surface."""
        if self.t:
            return self.t
        if self.holes:
            return min(h[4] for h in self.holes)
        t = self.x[self.surface[:, :3]]
        return 2 * self.volume() / (np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum() / 2)

    def volume(self):
        return sum(w.sum() for _, _, w in self.points()) * (self.t or 1.0)

    def laws(self):
        E, nu = self.E, self.nu
        if self.shell:
            return E / (1 - nu ** 2) * np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]]), E / (2 * (1 + nu)) * 5 / 6
        g, lam = E / (2 * (1 + nu)), E * nu / ((1 + nu) * (1 - 2 * nu))
        d = np.diag([2 * g] * 3 + [g] * 3)
        d[:3, :3] += lam
        return d, None

    def strain(self, dn, n):
        """Strain matrices. Solid: 6 rows. Shell: membrane 3, curvature 3, transverse shear 2, drilling 1."""
        ne, nn = dn.shape[0], dn.shape[2]
        if not self.shell:
            b = np.zeros((ne, 6, nn, 3))
            dx, dy, dz = dn[:, 0], dn[:, 1], dn[:, 2]
            b[:, 0, :, 0], b[:, 1, :, 1], b[:, 2, :, 2] = dx, dy, dz
            b[:, 3, :, 0], b[:, 3, :, 1] = dy, dx
            b[:, 4, :, 1], b[:, 4, :, 2] = dz, dy
            b[:, 5, :, 0], b[:, 5, :, 2] = dz, dx
            return b.reshape(ne, 6, nn * 3)
        b = np.zeros((ne, 9, nn, 6))
        dx, dy = dn[:, 0], dn[:, 1]
        b[:, 0, :, 0], b[:, 1, :, 1], b[:, 2, :, 0], b[:, 2, :, 1] = dx, dy, dy, dx
        b[:, 3, :, 4], b[:, 4, :, 3], b[:, 5, :, 4], b[:, 5, :, 3] = dx, -dy, dy, -dx
        b[:, 6, :, 2], b[:, 6, :, 4], b[:, 7, :, 2], b[:, 7, :, 3] = dx, n, dy, -n
        b[:, 8, :, 5], b[:, 8, :, 0], b[:, 8, :, 1] = n, dy / 2, -dx / 2
        return b.reshape(ne, 9, nn * 6)

    def stiffness(self):
        d, g = self.laws()
        if self.shell:
            full = np.zeros((9, 9))
            full[:3, :3], full[3:6, 3:6] = d * self.t, d * self.t ** 3 / 12
            full[6, 6] = full[7, 7] = g * self.t
            full[8, 8] = 1e-3 * g * self.t                # in-plane spin has no stiffness of its own; keep it from floating
        else:
            full = d
        ke = 0
        for n, dn, w in self.points():
            b = self.strain(dn, n)
            ke = ke + np.einsum("eki,kl,elj,e->eij", b, full, b, w, optimize=True)
        dof = (self.els[:, :, None] * self.nd + np.arange(self.nd)).reshape(len(self.els), -1)
        m = dof.shape[1]
        size = len(self.x) * self.nd
        return sp.coo_matrix((ke.ravel(), (np.repeat(dof, m, 1).ravel(), np.tile(dof, (1, m)).ravel())), (size, size)).tocsc()

    # ---- joints and loads
    def average(self, nodes, point):
        """6 x 3n matrix: rigid motion (global axes) at `point` that best fits the nodes; its transpose spreads a force."""
        return average_motion(self.x[nodes], point)

    def dof_row(self, nodes, g3):
        """Turn a matrix on global nodal translations into a sparse matrix on this part's unknowns."""
        g = np.einsum("rni,ji->rnj", g3.reshape(len(g3), -1, 3), self.R)
        cols = (np.asarray(nodes)[:, None] * self.nd + np.arange(3)).ravel()
        r, c = np.meshgrid(np.arange(len(g3)), cols, indexing="ij")
        return sp.csr_matrix((g.reshape(len(g3), -1).ravel(), (r.ravel(), c.ravel())), (len(g3), len(self.x) * self.nd))

    def connect(self, nodes, point, joint, stiffness=FULL, axes=None):
        """Tie the average motion of `nodes`, taken at `point`, to a joint node. Zero stiffness = free."""
        assert len(nodes) >= 3, f"{self.name}: only {len(nodes)} nodes at {np.round(point, 1)}"
        q = np.eye(3) if axes is None else np.asarray(axes, float)
        turn = np.kron(np.eye(2), q)
        self.rows.append((np.asarray(nodes), np.asarray(point, float), turn, np.asarray(stiffness, float)))
        self.nodes_of.append(joint)
        return len(self.rows) - 1

    def matrices(self):
        g = sp.vstack([self.dof_row(n, t @ self.average(n, p)) for n, p, t, _ in self.rows]).tocsr()
        return g, np.concatenate([k for *_, k in self.rows])

    def body_field(self, columns):
        """Consistent nodal loads (global axes) for unit accelerations: 3 linear, then 3 angular about the origin."""
        f = np.zeros((len(self.x), 3, 6))
        for n, _, w in self.points():
            at = np.einsum("n,eni->ei", n, self.x[self.els]) / 1000
            m = w * (self.t or 1.0) * self.rho
            b = np.zeros((len(w), 3, 6))
            for j in range(3):
                b[:, j, j] = -1
                b[:, :, 3 + j] = -np.cross(np.eye(3)[j], at)
            np.add.at(f, self.els, np.einsum("n,e,eij->enij", n, m, b))
        return f

    def load_matrix(self, columns):
        f = np.zeros((len(self.x), 3, columns))
        f[:, :, columns - 6:] = self.body_field(columns)
        for col, nodes, force in self.loads:
            np.add.at(f[:, :, col], nodes, force)
        self.total = np.array([np.r_[f[:, :, c].sum(0), np.cross(self.x, f[:, :, c]).sum(0)] for c in range(columns)]).T
        out = np.zeros((len(self.x), self.nd, columns))
        out[:, :3] = np.einsum("ij,njc->nic", self.R, f)
        return out.reshape(-1, columns)

    def stress(self, u):
        """Nodal stresses. Solid: (node, 6). Shell: (node, 2 faces, 3) in local axes, upper face first."""
        d, _ = self.laws()
        ue = u.reshape(len(self.x), self.nd)[self.els].reshape(len(self.els), -1)
        at_gp = []
        for n, dn, _ in self.points():
            e = np.einsum("eij,ej->ei", self.strain(dn, n), ue)
            if self.shell:
                at_gp.append(np.stack([(e[:, :3] + s * self.t / 2 * e[:, 3:6]) @ d for s in (1, -1)], 1))
            else:
                at_gp.append(e @ d)
        g = np.array(at_gp)
        corner = np.tensordot(np.linalg.inv(TRI_L if self.shell else TET_L), g, 1)
        edges = TRI_EDGE if self.shell else TET_EDGE
        full = np.concatenate([corner, [(corner[i] + corner[j]) / 2 for i, j in edges]])
        total = np.zeros((len(self.x), *full.shape[2:]))
        np.add.at(total, self.els.T, full)
        return total / np.bincount(self.els.ravel(), minlength=len(self.x)).reshape(-1, *[1] * (total.ndim - 1))


def average_motion(x, point):
    n = len(x)
    c = x.mean(0)
    d = x - c
    j = (np.einsum("ni,ni->", d, d) * np.eye(3) - d.T @ d) / n
    g = np.zeros((6, n, 3))
    spin = np.linalg.solve(j, np.stack([skew(v) for v in d]).transpose(1, 0, 2).reshape(3, -1)).reshape(3, n, 3) / n
    g[3:] = spin
    g[:3] = np.eye(3)[:, None, :] / n - np.einsum("ij,jnk->ink", skew(np.asarray(point) - c), spin)
    return g.reshape(6, -1)


def skew(v):
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


def offset(a):
    """6 x 6: motion of a point rigidly held at vector a from a node."""
    m = np.eye(6)
    m[:3, 3:] = -skew(a)
    return m


def dissection(part):
    """Order the nodes by nested dissection along the longest side, so the factorisation stays small."""
    n, e = len(part.x), part.els
    rows, cols = np.repeat(e, e.shape[1], 1).ravel(), np.tile(e, (1, e.shape[1])).ravel()
    graph = sp.csr_matrix((np.ones(len(rows), np.int32), (rows, cols)), (n, n))

    def cut(ids):
        x = part.x[ids]
        v = x[:, np.argmax(np.ptp(x, axis=0))] if len(ids) else np.zeros(0)
        right = v > np.median(v) if len(ids) >= 80 else np.zeros(len(ids), bool)
        if not right.any():
            return [ids]
        mark = np.zeros(n, np.int32)
        mark[ids[right]] = 1
        edge = ~right & ((graph[ids] @ mark) > 0)
        return [*cut(ids[~right & ~edge]), *cut(ids[right]), ids[edge]]

    order = np.concatenate(cut(np.arange(n)))
    return (order[:, None] * part.nd + np.arange(part.nd)).ravel()


class Factor:
    """A free part held by nine temporary springs (rows of `hold`), whose effect is taken out again exactly."""

    def __init__(self, part):
        k = part.stiffness().tocsr()
        x = part.x
        a = int(np.argmin(x @ [1, 0.3, 0.1]))
        b = int(np.argmax(np.linalg.norm(x - x[a], axis=1)))
        c = int(np.argmax(np.linalg.norm(np.cross(x - x[a], x[b] - x[a]), axis=1)))
        dof = (np.array([a, b, c])[:, None] * part.nd + np.arange(3)).ravel()
        self.spring = float(np.median(k.diagonal()))
        self.hold = sp.csr_matrix((np.ones(9), (np.arange(9), dof)), (9, k.shape[0]))
        self.order = dissection(part)
        self.back = np.argsort(self.order)
        k = (k + self.spring * (self.hold.T @ self.hold)).tocsr()
        self.lu = splu(k[self.order][:, self.order].tocsc(), permc_spec="NATURAL", diag_pivot_thresh=0.0, options={"SymmetricMode": True})

    def solve(self, b):
        return self.lu.solve(b[self.order])[self.back]


def reduce_part(job):
    """What a part does at its joints: joint force = S x (joint node motion) - T, with T from the part's own loads.

    Unknowns are the joint forces y and the temporary spring forces m: y / k + G u = joint motion, -m / s + E u = 0,
    with B u = loads + G' y + E' m, where B is the part on its temporary springs."""
    part, columns = job
    lu = Factor(part)
    g, k = part.matrices()
    act = np.nonzero(k)[0]                                # rows with no spring carry no force
    rows = sp.vstack([g[act], lu.hold]).tocsr()
    f = part.load_matrix(columns)
    n = rows.shape[0]
    flex, own = np.zeros((n, n)), rows @ lu.solve(f)
    for i in range(0, n, 60):
        flex[:, i:i + 60] = rows @ lu.solve(rows[i:i + 60].T.toarray())
    w = np.linalg.inv(flex + np.diag(1 / np.r_[k[act], np.full(9, -lu.spring)]))
    s, t = np.zeros((len(k), len(k))), np.zeros((len(k), columns))
    s[np.ix_(act, act)] = w[:len(act), :len(act)]
    t[act] = (w @ own)[:len(act)]
    return s, t, part.total, len(part.x) * part.nd


def recover_part(job):
    """Displacements of a part for the combined cases, from its joint forces and the motion of its joints."""
    part, columns, joint_force, motion, mix = job
    lu = Factor(part)
    g, k = part.matrices()
    u = lu.solve(part.load_matrix(columns) @ mix + g.T @ joint_force)
    z = lu.solve(lu.hold.T.toarray())
    u = u - z @ np.linalg.lstsq(lu.hold @ z - np.eye(9) / lu.spring, lu.hold @ u, rcond=1e-9)[0]
    # balanced forces fix the shape of a free part but not its place: set that from the joints
    rigid = np.zeros((len(part.x), part.nd, 6))
    middle = part.x.mean(0)
    rigid[:, :3, :3] = part.R
    for d in range(3):
        rigid[:, :3, 3 + d] = np.cross(np.eye(3)[d], (part.x - middle) / 50) @ part.R.T
        if part.shell:
            rigid[:, 3:, 3 + d] = part.R[:, d] / 50
    rigid = rigid.reshape(-1, 6)
    act = k > 0
    gap = motion[act] - joint_force[act] / k[act, None] - g[act] @ u
    return u + rigid @ np.linalg.lstsq(g[act] @ rigid, gap, rcond=None)[0]


def in_turn(pool, work, jobs):
    """The two largest parts (the hub plates) run without the others beside them, to keep memory under 8 GB."""
    return [*pool.map(work, jobs[:2]), *pool.map(work, jobs[2:])]


# ================================================================ the joined model

class Model:
    def __init__(self):
        self.x, self.beams, self.links, self.parts, self.loads = [], [], [], {}, []
        self.reduced, self.soft = {}, {}         # kept so that a comparison need not reduce the parts again

    def node(self, p):
        self.x.append(np.asarray(p, float))
        return len(self.x) - 1

    def beam(self, i, j, section, name):
        self.beams.append((i, j, section, name))

    def link(self, i, j, stiffness, axes, name):
        """Spring at node j's position between two nodes."""
        self.links.append((i, j, np.asarray(stiffness, float), np.kron(np.eye(2), np.asarray(axes, float)), name))

    def push(self, col, node, wrench, at):
        """Force and moment (N, N mm) at a point, carried rigidly to a node."""
        self.loads.append((col, node, offset(np.asarray(at) - self.x[node]).T @ wrench))

    def solve(self, applied, pool):
        """applied: number of load cases. Unit accelerations fill 6 more columns; each case is then balanced."""
        columns = applied + 6
        n = 6 * len(self.x)
        k, f, total = np.zeros((n, n)), np.zeros((n, columns)), np.zeros((6, columns))
        for i, j, s, _ in self.beams:
            ke = beam_stiffness(self.x[i], self.x[j], s)
            d = np.r_[6 * i:6 * i + 6, 6 * j:6 * j + 6]
            k[np.ix_(d, d)] += ke
        for i, j, kl, t, _ in self.links:
            b = np.hstack([-t @ offset(self.x[j] - self.x[i]), t])
            d = np.r_[6 * i:6 * i + 6, 6 * j:6 * j + 6]
            k[np.ix_(d, d)] += b.T @ (kl[:, None] * b)
        for col, i, w in self.loads:
            f[6 * i:6 * i + 6, col] += w
            total[:, col] += offset(self.x[i]).T @ w
        parts = sorted(self.parts.values(), key=lambda p: -len(p.x) * p.nd)
        todo = [p for p in parts if p.name not in self.reduced]
        reduced = self.reduced
        reduced.update(zip([p.name for p in todo], in_turn(pool, reduce_part, [(p, columns) for p in todo])))
        hs = {}
        for p in parts:
            s, kg, t0, _ = reduced[p.name]
            total += t0
            h = np.zeros((6 * len(p.rows), n))
            for r, ((_, at, turn, _), i) in enumerate(zip(p.rows, p.nodes_of)):
                h[6 * r:6 * r + 6, 6 * i:6 * i + 6] = turn @ offset(at - self.x[i])
            extra = np.zeros_like(s)                    # flexibility of the bolts in series with this part
            for r, block in self.soft.get(p.name, {}).items():
                extra[6 * r:6 * r + 3, 6 * r:6 * r + 3] = block
            if extra.any():
                both = np.linalg.solve(np.eye(len(s)) + s @ extra, np.hstack([s, kg]))
                s, kg = both[:, :len(s)], both[:, len(s):]
            use = np.unique(np.nonzero(h)[1])
            k[np.ix_(use, use)] += h[:, use].T @ s @ h[:, use]
            f[use] += h[:, use].T @ kg
            hs[p.name] = (h, s, kg, extra)
        assert total.any() and all(p.volume() > 0 for p in parts)
        # accelerations that balance each case, from this model's own masses
        accel = -np.linalg.solve(total[:, applied:], total[:, :applied])
        mix = np.vstack([np.eye(applied), accel])
        f = f @ mix
        fixed = [6 * i + d for i, d in self.support]      # six restraints, only against rigid motion
        for d in fixed:
            k[d, d] += KT
        q = np.linalg.solve(k, f)
        self.reactions = -KT * q[fixed]
        self.residual = np.abs(k @ q - f).max()
        self.accel, self.inertia_matrix, self.q = accel, total[:, applied:], q
        self.applied_total = total[:, :applied]
        self.force, jobs = {}, []
        for p in parts:
            h, s, kg, extra = hs[p.name]
            f_joint = s @ h @ q - kg @ mix
            self.force[p.name] = np.array([r[2].T @ f for r, f in zip(p.rows, f_joint.reshape(len(p.rows), 6, applied))])      # global axes
            jobs.append((p, columns, f_joint, h @ q - extra @ f_joint, mix))
        self.u = dict(zip([p.name for p in parts], in_turn(pool, recover_part, jobs)))
        self.mix, self.unknowns = mix, sum(r[3] for r in reduced.values()) + n
        return self

    def beam_forces(self, b):
        """End forces in local axes (axial, 2 shears, torque, 2 moments) at both ends, for all cases."""
        i, j, s, _ = self.beams[b]
        d = np.r_[6 * i:6 * i + 6, 6 * j:6 * j + 6]
        t = np.kron(np.eye(4), beam_axes(self.x[i], self.x[j]))
        return (t @ (beam_stiffness(self.x[i], self.x[j], s) @ self.q[d])).reshape(2, 6, -1)

    def link_force(self, l):
        i, j, kl, t, _ = self.links[l]
        b = np.hstack([-t @ offset(self.x[j] - self.x[i]), t])
        return kl[:, None] * (b @ self.q[np.r_[6 * i:6 * i + 6, 6 * j:6 * j + 6]])


def beam_axes(p, q):
    e = (q - p) / np.linalg.norm(q - p)
    a = np.eye(3)[np.argmin(np.abs(e))]
    y = np.cross(a, e)
    y /= np.linalg.norm(y)
    return np.array([e, y, np.cross(e, y)])


def beam_stiffness(p, q, s):
    """Exact two-node beam with shear flexibility. s: EA, EI, GJ, GAs."""
    l = np.linalg.norm(q - p)
    k = np.zeros((12, 12))
    for a, v in ((0, s["EA"] / l), (3, s["GJ"] / l)):
        k[np.ix_([a, a + 6], [a, a + 6])] += v * np.array([[1, -1], [-1, 1]])
    phi = 12 * s["EI"] / (s["GAs"] * l ** 2)
    c = s["EI"] / (l ** 3 * (1 + phi))
    m = c * np.array([[12, 6 * l, -12, 6 * l], [6 * l, (4 + phi) * l * l, -6 * l, (2 - phi) * l * l],
                      [-12, -6 * l, 12, -6 * l], [6 * l, (2 - phi) * l * l, -6 * l, (4 + phi) * l * l]])
    k[np.ix_([1, 5, 7, 11], [1, 5, 7, 11])] += m
    flip = np.diag([1, -1, 1, -1])
    k[np.ix_([2, 4, 8, 10], [2, 4, 8, 10])] += flip @ m @ flip
    t = np.kron(np.eye(4), beam_axes(p, q))
    return t.T @ k @ t


def tube_section(outer, inner, e, g):
    a, i = math.pi / 4 * (outer ** 2 - inner ** 2), math.pi / 64 * (outer ** 4 - inner ** 4)
    return {"EA": e * a, "EI": e * i, "GJ": 2 * g * i, "GAs": g * a / 2, "A": a, "I": i, "r": outer / 2}


def von_mises(s):
    x, y, z, a, b, c = np.moveaxis(s, -1, 0)
    return np.sqrt(((x - y) ** 2 + (y - z) ** 2 + (z - x) ** 2) / 2 + 3 * (a ** 2 + b ** 2 + c ** 2))


def principal(s):
    """Largest and smallest in-plane stress of (..., 3) plane stress."""
    m, r = (s[..., 0] + s[..., 1]) / 2, np.hypot((s[..., 0] - s[..., 1]) / 2, s[..., 2])
    return m + r, m - r


# ================================================================ validation on known answers

def ccx_run(folder, name, text):
    (folder / f"{name}.inp").write_text(text)
    r = subprocess.run([str(BIN / "ccx"), name], cwd=folder, capture_output=True, text=True, env={**os.environ, "OMP_NUM_THREADS": "4"})
    dat = folder / f"{name}.dat"
    if r.returncode or not dat.exists() or not dat.stat().st_size:
        raise RuntimeError(r.stdout[-800:])
    rows = [l.split() for l in dat.read_text().split("\n")]
    return np.array([[float(v) for v in w] for w in rows if w and w[0].isdigit()])


def ccx_deck(part, fixed, loads, extra=""):
    """Same mesh in CalculiX. fixed: node numbers held in x, y, z (and rotations for shells). loads: (node, dof, value)."""
    kind, swap = ("S6", [0, 1, 2, 3, 4, 5]) if part.shell else ("C3D10", [0, 1, 2, 3, 4, 5, 6, 7, 9, 8])
    lines = ["*NODE, NSET=NALL"] + [f"{i + 1}, {p[0]:.9g}, {p[1]:.9g}, {p[2]:.9g}" for i, p in enumerate(part.x)]
    lines += [f"*ELEMENT, TYPE={kind}, ELSET=EALL"] + [f"{i + 1}, " + ", ".join(str(n + 1) for n in e[swap]) for i, e in enumerate(part.els)]
    lines += ["*MATERIAL, NAME=M", "*ELASTIC", f"{part.E}, {part.nu}"]
    lines += [f"*SHELL SECTION, ELSET=EALL, MATERIAL=M\n{part.t}" if part.shell else "*SOLID SECTION, ELSET=EALL, MATERIAL=M"]
    lines += ["*BOUNDARY"] + [f"{n + 1}, 1, {6 if part.shell else 3}" for n in fixed]
    lines += ["*STEP", "*STATIC", "*CLOAD"] + [f"{n + 1}, {d}, {v:.9g}" for n, d, v in loads]
    lines += [extra, "*NODE PRINT, NSET=NALL", "U", "*END STEP", ""]
    return "\n".join(l for l in lines if l)


def fixed_solve(part, fixed, f):
    """Plain solution with nodes held, for comparison with CalculiX."""
    k = part.stiffness()
    free = np.setdiff1d(np.arange(k.shape[0]), (np.asarray(fixed)[:, None] * part.nd + np.arange(part.nd)).ravel())
    u = np.zeros(k.shape[0])
    u[free] = splu(k[free][:, free].tocsc(), permc_spec="MMD_AT_PLUS_A", options={"SymmetricMode": True}, diag_pivot_thresh=0.0).solve(f[free])
    return u


def validate(work):
    V = App.Vector
    e, nu = 70000.0, 0.3
    results = []

    def note(what, got, expected, tolerance):
        ok = abs(got / expected - 1) <= tolerance
        results.append({"what": what, "got": float(got), "expected": float(expected), "tolerance": tolerance, "pass": bool(ok)})
        print(f"{'ok  ' if ok else 'FAIL'} {what}: {got:.5g} against {expected:.5g} ({100 * (got / expected - 1):+.2f}%)")

    # 1. cantilever tube, solid elements, arm tube size
    ro, ri, l, p = 20.0, 17.0, 300.0, 1000.0
    s = tube_section(2 * ro, 2 * ri, e, e / 2.6)
    Occ.makeCylinder(ro, l, V(), V(1, 0, 0)).cut(Occ.makeCylinder(ri, l, V(), V(1, 0, 0))).exportBrep(str(work / "v_tube.brep"))
    x, els, surf = gmsh(work / "v_tube.brep", work / "v_tube.msh", 3, 5.0, 32)
    tube = Part("tube", x, els, e, nu, surface=surf)
    root, tip = np.nonzero(x[:, 0] < 1e-6)[0], np.nonzero(x[:, 0] > l - 1e-6)[0]
    f = np.zeros((len(x), 3))
    f[tip, 2] = p / len(tip)
    u = fixed_solve(tube, root, f.ravel()).reshape(-1, 3)
    beam = p * l ** 3 / (3 * s["EI"]) + p * l / s["GAs"]
    note("cantilever tube, solid elements: tip deflection mm against beam theory", u[tip, 2].mean(), beam, 0.03)
    st = tube.stress(u.ravel())
    ring = np.abs(x[:, 0] - l / 2) < 6
    fit = np.polyfit(x[ring, 2] * (l - x[ring, 0]), st[ring, 0], 1)
    note("cantilever tube: bending stress MPa at mid length against M r / I", -fit[0] * ro * l / 2, p * l / 2 * ro / s["I"], 0.03)
    c = ccx_run(work, "v_tube", ccx_deck(tube, root, [(n, 3, p / len(tip)) for n in tip]))
    note("cantilever tube: tip deflection mm against CalculiX, same mesh", u[tip, 2].mean(), c[tip, 3].mean(), 0.005)
    m = Model()
    ns = [m.node((v, 0, 0)) for v in np.linspace(0, l, 7)]
    k = np.zeros((42, 42))
    for i, j in zip(ns, ns[1:]):
        k[6 * i:6 * i + 12, 6 * i:6 * i + 12] += beam_stiffness(m.x[i], m.x[j], s)
    fb = np.zeros(42)
    fb[6 * 6 + 2] = p
    note("cantilever tube, beam elements: tip deflection mm against theory", np.linalg.solve(k[6:, 6:], fb[6:])[32], beam, 1e-6)

    # 2. plate with a hole in tension: Howland, d/W = 0.2, stress concentration 3.14 on the gross section
    w, l, d, t, sig = 100.0, 240.0, 20.0, 3.0, 50.0
    face = Occ.makePlane(l, w, V(-l / 2, -w / 2, 0)).cut(Occ.makeCylinder(d / 2, 2, V(0, 0, -1)))
    face.exportBrep(str(work / "v_hole.brep"))
    x, els, _ = gmsh(work / "v_hole.brep", work / "v_hole.msh", 2, 6.0, 48, [(0, 0, 0, d / 2)])
    plate = Part("plate", x, els, e, nu, thickness=t)
    f = np.zeros((len(x), 6))
    for tri in els:
        for a, (i, j) in enumerate(TRI_EDGE):
            for sx in (-1, 1):
                if np.all(np.abs(x[tri[[i, j]], 0] - sx * l / 2) < 1e-6):
                    q = sx * sig * t * np.linalg.norm(x[tri[i]] - x[tri[j]])
                    f[tri[[i, j]], 0] += q / 6
                    f[tri[3 + a], 0] += 2 * q / 3
    pin = [int(np.argmin(np.linalg.norm(x - np.array([-l / 2, 0, 0]), axis=1)))]
    u = fixed_solve(plate, pin, f.ravel())
    s1 = principal(plate.stress(u))[0].max()
    note("plate with a hole, shells: peak stress MPa against Howland 3.14 x gross", s1, 3.14 * sig, 0.03)
    # the same plate bent: strip of width W as a cantilever, out-of-plane tip load, no hole effect far away
    face = Occ.makePlane(l, w, V(-l / 2, -w / 2, 0))
    face.exportBrep(str(work / "v_strip.brep"))
    x, els, _ = gmsh(work / "v_strip.brep", work / "v_strip.msh", 2, 12.0, 12)
    strip = Part("strip", x, els, e, 0.0, thickness=t)
    f = np.zeros((len(x), 6))
    end = np.nonzero(x[:, 0] > l / 2 - 1e-6)[0]
    f[end, 2] = 20.0 / len(end)
    root = np.nonzero(x[:, 0] < -l / 2 + 1e-6)[0]
    u = fixed_solve(strip, root, f.ravel()).reshape(-1, 6)
    note("strip in bending, shells: tip deflection mm against P L^3 / 3 E I", u[end, 2].mean(), 20 * l ** 3 / (3 * e * w * t ** 3 / 12), 0.01)

    # 3. two-bolt lap joint, two equal plates: each bolt carries half, and the forces balance
    bolts, over, wide, r = [-15.0, 15.0], 30.0, 30.0, 1.65
    made = []
    for name, x0, x1, z in (("lower", -120.0, over, 0.0), ("upper", -over, 120.0, 3.0)):
        face = Occ.makePlane(x1 - x0, wide, V(x0, -wide / 2, z))
        face = face.cut([Occ.makeCylinder(r, 2, V(b, 0, z - 1)) for b in bolts])
        rings = [Occ.makeFace(Occ.makeCompound([Occ.Wire(Occ.makeCircle(3.6, V(b, 0, z)))]), "Part::FaceMakerSimple") for b in bolts]
        face = Occ.makeCompound(face.Faces[0].generalFuse(rings)[1][0])
        face.exportBrep(str(work / f"v_{name}.brep"))
        x, els, _ = gmsh(work / f"v_{name}.brep", work / f"v_{name}.msh", 2, 4.0, 24, [(b, 0, z, 3.6) for b in bolts])
        made.append(Part(name, x, els, e, nu, thickness=3.0))
    m = Model()
    m.parts = {q.name: q for q in made}
    for b in bolts:
        i = m.node((b, 0, 1.5))
        for part in made:
            near = np.nonzero(np.hypot(part.x[:, 0] - b, part.x[:, 1]) < 3.61)[0]
            part.connect(near, (b, 0, part.x[0, 2]), i)
    for part, sx in zip(made, (-1, 1)):
        part.rho = 1e-6
        far = np.nonzero(np.abs(part.x[:, 0] - sx * 120) < 1e-6)[0]
        # the pulls are one thickness apart, so a small vertical pair at the ends balances their moment
        part.loads.append((0, far, np.tile([sx * p / len(far), 0, sx * p * 3.0 / 240 / len(far)], (len(far), 1))))
    m.support = [(0, d) for d in range(6)]
    with ThreadPoolExecutor(1) as pool:
        m.solve(1, pool)
    v = m.force["upper"][:, 0, 0]
    note("two-bolt lap joint: shear N of the first bolt against half the load", abs(v[0]), p / 2, 0.005)
    note("two-bolt lap joint: sum of the bolt shears N against the load", abs(v.sum()), p, 1e-4)

    # 4. two real parts, same mesh in CalculiX: a parachute lug (solid) and the payload adapter plate (shell, bent)
    doc = App.openDocument(str(ROOT / "cad" / "hexa_x_rev5.FCStd"))
    lug, adapter = (doc.getObject(n).Shape.copy() for n in ("parachute_lug_3", "payload_adapter"))
    App.closeDocument(doc.Name)
    lug.exportBrep(str(work / "v_lug.brep"))
    x, els, surf = gmsh(work / "v_lug.brep", work / "v_lug.msh", 3, 3.0, 12, circles(lug))
    part = Part("lug", x, els, 68900.0, POISSON_AL, surface=surf)
    low = np.nonzero(x[:, 2] < x[:, 2].min() + 1e-6)[0]
    eye = np.nonzero((x[:, 2] > 40) & (np.abs(np.hypot(x[:, 0] + 240, x[:, 2] - 40) - 4.25) < 0.05))[0]
    load = np.array([631.0, 0.0, 1734.0]) / len(eye)
    f = np.zeros((len(x), 3))
    f[eye] = load
    u = fixed_solve(part, low, f.ravel()).reshape(-1, 3)
    c = ccx_run(work, "v_lug", ccx_deck(part, low, [(n, d + 1, load[d]) for n in eye for d in (0, 2)]))
    i = int(np.argmax(np.abs(u).max(1)))
    note("parachute lug: largest movement mm against CalculiX, same mesh", np.linalg.norm(u[i]), np.linalg.norm(c[i, 1:4]), 0.005)
    z = adapter.BoundBox.ZMin + 1.5
    face = Occ.makeFace(Occ.makeCompound(adapter.slice(V(0, 0, 1), z)), "Part::FaceMakerBullseye")
    face.exportBrep(str(work / "v_adapter.brep"))
    x, els, _ = gmsh(work / "v_adapter.brep", work / "v_adapter.msh", 2, 6.0, 12, circles(face))
    part = Part("adapter", x, els, 43900.0, POISSON_PLATE, thickness=3.0)
    edge = np.nonzero(np.abs(x[:, 1]) > 72.9)[0]
    spots = [int(np.argmin(np.linalg.norm(x[:, :2] - q, axis=1))) for q in ((55, 36), (-55, 36), (55, -36), (-55, -36))]
    f = np.zeros((len(x), 6))
    f[spots, 2] = -50.0
    u = fixed_solve(part, edge, f.ravel()).reshape(-1, 6)
    c = ccx_run(work, "v_adapter", ccx_deck(part, edge, [(n, 3, -50.0) for n in spots]))
    note("payload adapter plate bent, shells: movement mm at the loads against CalculiX, same mesh", u[spots, 2].mean(), np.mean([c[c[:, 0] == n + 1][0, 3] for n in spots]), 0.03)
    return results


# ================================================================ the airframe

def load_json(path):
    return json.loads((ROOT / path).read_text())


def sha256(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


SHELL_NAMES = ("hub_plate_lower", "hub_plate_upper", "payload_adapter", "hatch")
SOLID_ROLES = ("block_", "ring_lower", "ring_upper", "collar", "brace_bracket", "brace_end", "foot", "cap", "piston", "bush",
               "cradle_", "parachute_lug", "payload_rail", "computer_bracket", "tray_")
SKIP = ("spacer", "strap", "parachute_foot")
# largest element mm, elements round a hole, growth of element size per mm away from a hole
SIZES = {"coarse": {"shell": (10.0, 6, 1.2), "solid": (6.0, 6, 1.2)}, "fine": {"shell": (6.5, 12, 0.8), "solid": (3.8, 9, 0.7)}}


class Airframe:
    """The model as drawn. filled=True closes the lightening holes, for the comparison only."""

    def __init__(self, work, size, filled=False, pads=False):
        sys.path.insert(0, str(ROOT / "cad" / "rev5"))
        import build as cad
        self.cad, self.work, self.size, self.filled = cad, work, size, filled
        self.full = FULL
        self.clamps = []
        self.info = load_json("outputs/rev5/cad.json")
        self.mass = load_json("outputs/rev5/mass.json")
        self.materials = load_json("design/parts.json")["_materials"]
        self.opt, self.tube = load_json("design/options.json"), load_json("design/parts.json")["arm_tube"]
        self.sd, self.search = self.opt["structure_data"], self.opt["structure_search"]
        self.fast = load_json("design/airframe.json")["values"]["fasteners"]["value"]
        self.of = {p["name"]: p for p in self.info["parts"]}
        self.scale = self.mass["worst_case_kg"] / self.mass["total_kg"]
        self.plate_e = self.sd["plates"]["toray_2510_laminate"]["modulus_mpa"] or self.search["plate_modulus_if_missing_mpa"]
        self.hole_id, self.hung = {}, {}       # which bolt a node set belongs to; force on each part at bolts that only hang items
        self.item_of = {q: i for i in self.mass["items"] for q in i["cad_parts"]}
        self.cad_strap = load_json("design/airframe.json")["values"]["strap"]["value"]
        self.model = Model()
        self.at = {}            # named joint nodes
        self.tubes = {}         # beam part -> {"beams": [...], "section", "material"}
        self.bolts = []         # what each bolt holds: bolt record, [(part, connector row, outward sign)], ...
        self.light_holes = {}
        self.mesh_parts()
        self.arms()
        self.legs()
        self.fasten()
        self.rail_contact()
        if pads:
            self.ring_pads()
        self.weigh()
        m = self.model
        low = [m_["joint"]["low"] for m_ in self.bolts if m_["use"] == "arm"]
        x = np.array([m.x[i] for i in low])
        a = low[int(np.argmin(x[:, 0]))]
        b = low[int(np.argmax(x[:, 0]))]
        c = low[int(np.argmax(x[:, 1]))]
        m.support = [(a, 0), (a, 1), (a, 2), (b, 1), (b, 2), (c, 2)]

    # ---- meshes
    def patch_radius(self, size, thickness, spacer=0.0):
        """Clamped circle at mid-plate: bolt head (or spacer) edge plus a 30 degree spread through half the plate."""
        return max(self.fast[size]["head_diameter"] / 2, spacer) + thickness / 2 * math.tan(math.radians(30))

    def mesh_parts(self):
        shapes = {}
        doc = App.openDocument(str(ROOT / self.info["cad_file"]))
        for o in doc.Objects:
            shapes[o.Name] = o.Shape.copy()
        App.closeDocument(doc.Name)
        jobs = []
        key = hashlib.sha256((sha256(self.info["cad_file"]) + str(SIZES[self.size]) + "graded").encode()).hexdigest()[:12]
        folder = self.work / f"mesh_{key}_{self.size}{'_filled' if self.filled else ''}"
        folder.mkdir(parents=True, exist_ok=True)
        for name, shape in shapes.items():
            if name not in self.of or not self.of[name]["structural"] or name.startswith(SKIP):
                continue
            web = "_web_" in name
            if web or name in SHELL_NAMES:
                if web:
                    az = math.radians(float(name.split("_")[1]))
                    frame = np.array([[math.cos(az), math.sin(az), 0], [0, 0, 1], [math.sin(az), -math.cos(az), 0]])
                else:
                    frame = np.eye(3)
                n = App.Vector(*frame[2])
                along = [v.Point.dot(n) for v in shape.Vertexes]
                t = shape.Volume / max(f.Area for f in shape.Faces)
                t = round(t, 1) if web or name != "hatch" else round(max(along) - min(along), 6)
                z = (max(along) + min(along)) / 2
                face = Occ.makeFace(Occ.makeCompound(shape.slice(n, z)), "Part::FaceMakerBullseye")
                if self.filled and name.startswith("hub_plate"):
                    face = self.fill(name, face)
                discs = []
                for b in self.info["bolts"]:
                    if name in b["through"]:
                        p = self.on_plane(b, n, z)
                        r = self.patch_radius(b["size"].split()[0], t, 4.0 if any(q.startswith("spacer") and b["size"] == "m4" for q in b["through"]) else 0)
                        discs.append(Occ.makeFace(Occ.makeCompound([Occ.Wire(Occ.makeCircle(r, p, n))]), "Part::FaceMakerSimple"))
                face = Occ.makeCompound(face.generalFuse(discs)[1][0]) if discs else face
                jobs.append((name, face, 2, t, frame))
            elif any(r in name for r in SOLID_ROLES):
                jobs.append((name, shape, 3, None, None))

        def one(job):
            name, shape, dim, t, frame = job
            store = folder / f"{name}.npz"
            if not store.exists():
                size, circle, growth = SIZES[self.size]["shell" if dim == 2 else "solid"]
                brep = folder / f"{name}.brep"
                x, e, surf = gmsh(brep, folder / f"{name}.msh", dim, size, circle, rounds[name], growth)
                np.savez(store, x=x, e=e, s=np.zeros(0) if surf is None else surf)
                (folder / f"{name}.msh").unlink()
            d = np.load(store)
            return d["x"], d["e"], d["s"]

        rounds = {name: circles(shape) for name, shape, *_ in jobs}
        for name, shape, *_ in jobs:                      # FreeCAD itself stays on one thread
            if not (folder / f"{name}.npz").exists():
                shape.exportBrep(str(folder / f"{name}.brep"))
        with ThreadPoolExecutor(WORKERS) as pool:         # gmsh runs as separate programs
            meshes = list(pool.map(one, jobs))
        for (name, _, dim, t, frame), (x, e, surf) in zip(jobs, meshes):
            material = self.of[name]["material"]
            alu = material.startswith("al")
            data = self.materials[material] if material in self.materials else {"density_kg_m3": 1e9 * self.item_of[name]["unit_mass_kg"] / self.of[name]["volume_mm3"]}
            self.model.parts[name] = Part(name, x, e, data["modulus_mpa"] if alu else PRINTED_E_MPA if name.startswith("tray_") else self.plate_e, POISSON_AL if alu else POISSON_PLATE,
                                          data["density_kg_m3"] * 1e-9 * self.scale, t, frame, surf if dim == 3 else None)

            ratio = self.model.parts[name].volume() / self.of[name]["volume_mm3"]
            assert self.filled or abs(ratio - 1) < 0.02, f"{name}: mesh volume is {ratio:.3f} of the CAD volume"

    @staticmethod
    def on_plane(b, n, z):
        """Where a bolt's axis crosses the plane x . n = z."""
        p, d = App.Vector(*b["head_mm"]), App.Vector(*b["direction"])
        return p + d * ((z - p.dot(n)) / d.dot(n))

    def fill(self, name, face):
        """Close round holes that no bolt, leg or hatch uses."""
        axes = [self.on_plane(b, App.Vector(0, 0, 1), face.BoundBox.ZMin) for b in self.info["bolts"] if name in b["through"]]
        keep, count = [], 0
        for w in face.Faces[0].Wires:
            box = w.BoundBox
            round_hole = len(w.Edges) == 1 and w.Edges[0].Curve.TypeId == "Part::GeomCircle" and w.Edges[0].Curve.Radius < 33
            if round_hole and all((a - box.Center).Length > 0.5 for a in axes) and w.Edges[0].Curve.Radius >= 7 - 1e-6:
                count += 1
            else:
                keep.append(w)
        self.light_holes[name] = count
        return Occ.makeFace(Occ.makeCompound(keep), "Part::FaceMakerBullseye")

    # ---- node picking
    def cylinder(self, part, point, axis, radius, half=1e9, tol=0.05):
        """Nodes on a cylindrical face, within +/- half of `point` along the axis."""
        d = self.model.parts[part].x - np.asarray(point)
        a = np.asarray(axis, float) / np.linalg.norm(axis)
        along = d @ a
        r = np.linalg.norm(d - np.outer(along, a), axis=1)
        return np.nonzero((np.abs(r - radius) < tol) & (np.abs(along) <= half + tol))[0]

    def line(self, name, p, q, stations, section, step=30.0, material=None):
        """A tube as beams from p to q with a joint node at each named station (distance from p)."""
        p, q = np.asarray(p, float), np.asarray(q, float)
        length = np.linalg.norm(q - p)
        cuts = sorted({0.0, length, *[round(v, 6) for v in stations.values()]})
        s = [cuts[0]]
        for a, b in zip(cuts, cuts[1:]):
            k = max(1, math.ceil((b - a) / step))
            s += [a + (b - a) * i / k for i in range(1, k + 1)]
        ids = [self.model.node(p + (q - p) * v / length) for v in s]
        first = len(self.model.beams)
        for i, j in zip(ids, ids[1:]):
            self.model.beam(i, j, section, name)
        self.tubes[name] = {"beams": range(first, len(self.model.beams)), "section": section, "material": material, "nodes": ids, "s": s}
        for key, v in stations.items():
            self.at[f"{name}:{key}"] = ids[int(np.argmin(np.abs(np.array(s) - v)))]

    # ---- arms
    def arms(self):
        cad, t = self.cad, self.tube
        sec = tube_section(t["outside_diameter_mm"], t["inside_diameter_mm"], t["axial_modulus_mpa"], t["shear_modulus_mpa"])
        for az in cad.AZIMUTHS:
            name, a = f"arm_{az:.0f}", math.radians(az)
            e = np.array([math.cos(a), math.sin(a), 0])
            x0, x1 = 1000 * cad.CLAMP["inner_radius_m"], cad.ARM_R + cad.val("arm_tube_past_motor")
            st = {"inner": cad.STATIONS[0] - x0, "outer": cad.STATIONS[1] - x0, "clamp_end": 1000 * cad.CLAMP["outer_radius_m"] - x0, "motor": cad.ARM_R - x0}
            self.line(f"{name}_tube", e * x0, e * x1, st, sec, material="arm_tube")
            side = np.array([-math.sin(a), math.cos(a), 0])
            for where, r in zip(("inner", "outer"), cad.STATIONS):
                # The halves grip the tube through one clamp node. Whether friction may also pass a bending couple (upper
                # half pulling one way along the tube, lower half the other) is the spring about `side`: see grip().
                clamp = self.model.node(e * r)
                self.clamps.append(len(self.model.links))
                self.model.link(self.at[f"{name}_tube:{where}"], clamp, [KT, KT, KT, KR, 0, KR], [e, side, [0, 0, 1]], f"{name}:{where}")
                for half in ("lower", "upper"):
                    block = f"{name}_block_{where}_{half}"
                    n = self.cylinder(block, e * r, e, cad.TUBE_R)
                    part = self.model.parts[block]
                    # three forces at the middle of the contact, no local moment over 9 mm of width
                    row = part.connect(n, part.x[n].mean(0), clamp, [KT, KT, KT, 0, 0, 0], [e, side, [0, 0, 1]])
                    self.at[f"{block}:bore"] = row

    # ---- legs
    def legs(self):
        cad = self.cad
        g, m = cad.GEAR, self.model
        thin = self.sd["leg_tubes"][g["plunger"]]
        soft = self.tube["shear_modulus_mpa"]           # the leg tube maker gives no shear modulus; the arm tube's is used
        guide_t = self.opt["arm_tubes"][g["guide"]]
        s_guide = tube_section(guide_t["outside_diameter_mm"], guide_t["inside_diameter_mm"], self.tube["axial_modulus_mpa"], soft)
        s_thin = tube_section(thin["outside_diameter_mm"], thin["inside_diameter_mm"], thin["axial_modulus_mpa"], soft)
        core = math.pi / 4 * g["core_diameter_mm"] ** 2
        # honeycomb: carries the axial force only; its stiffness does not change the forces because there is no other path
        s_core = {"EA": 500.0 * core, "EI": 1e4, "GJ": 1e4, "GAs": 1e5, "A": core, "I": 1.0, "r": g["core_diameter_mm"] / 2}
        depth, disc, ring_len = cad.val("leg_cap")[0], cad.val("leg_piston")[1], cad.val("leg_piston")[0]
        top = cad.GUIDE_END - 1000 * g["overlap_m"]
        _, foot_c, plunger_end = cad.foot_shape()
        low_end = (cad.NODE - plunger_end).Length
        spigot = cad.val("foot_fitting")[2]
        rings = {s: cad.ring(s)[1] for s in ("lower", "upper")}
        ring_s = {s: (c - cad.NODE).dot(cad.DOWN) for s, c in rings.items()}
        start = cad.CORE_TOP - depth
        bush = cad.GUIDE_END - cad.val("leg_bush_length") / 2
        collar = cad.GUIDE_END - cad.val("leg_collar")[0] / 2
        r, r_in = thin["outside_diameter_mm"] / 2, thin["inside_diameter_mm"] / 2
        up_pin, low_pin = cad.brace_pins()
        half = -cad.GROUND * math.tan(math.radians(self.search["gear"]["tip_angle_min_deg"]))
        for side, sy in (("left", 1), ("right", -1)):
            c = np.array([0, sy * foot_c.y, foot_c.z])
            self.line(f"runner_{side}", c - [half, 0, 0], c + [half, 0, 0], {"rear": half - cad.NODE.x, "front": half + cad.NODE.x}, s_thin, material="leg_tube_ec_woven")
        for corner, sign in cad.CORNERS.items():
            place = cad.leg_place(*sign)
            P = lambda v: np.array(place.multVec(App.Vector(*v)))  # noqa: E731
            axis = lambda a: P(cad.leg_axis_point(a))  # noqa: E731
            down = np.array(place.Rotation.multVec(cad.DOWN))
            frame = [down, [1, 0, 0], np.cross(down, [1, 0, 0])]
            leg = f"leg_{corner}"
            self.line(f"{leg}_guide", axis(start), axis(cad.GUIDE_END),
                      {"cap": depth / 2, "upper": ring_s["upper"] - start, "lower": ring_s["lower"] - start, "piston": top + ring_len / 2 - start,
                       "collar": collar - start, "bush": bush - start}, s_guide, material="leg_guide_rockwest")
            self.line(f"{leg}_plunger", axis(top), axis(low_end), {"piston": ring_len / 2, "bush": bush - top, "foot": low_end - spigot / 2 - top},
                      s_thin, material="leg_tube_ec_woven")
            up, lo = P(up_pin), P(low_pin)
            e = (lo - up) / np.linalg.norm(lo - up)
            to, plug = cad.val("brace_tongue")[2:4]
            self.line(f"{leg}_brace", up + e * to, lo - e * to, {"upper": plug / 2, "lower": np.linalg.norm(lo - up) - 2 * to - plug / 2}, s_thin, material="leg_tube_ec_woven")
            guide, plunger = f"{leg}_guide", f"{leg}_plunger"

            def tie(part, point, direction, radius, to_node, stiffness=self.full, axes=None, half_len=1e9):
                n = self.cylinder(part, point, direction, radius, half_len)
                return m.parts[part].connect(n, point, self.at[to_node], stiffness, axes)

            tie(f"{leg}_ring_lower", axis(ring_s["lower"]), down, cad.TUBE_R, f"{guide}:lower")
            # the upper ring only touches the guide: sideways force, nothing along it
            tie(f"{leg}_ring_upper", axis(ring_s["upper"]), down, cad.TUBE_R, f"{guide}:upper", [0, KT, KT, 0, 0, 0], frame)
            tie(f"{leg}_collar", axis(collar), down, cad.TUBE_R, f"{guide}:collar")
            tie(f"{leg}_bush", axis(bush), down, cad.TUBE_IR, f"{guide}:bush")
            tie(f"{leg}_bush", axis(bush), down, r, f"{plunger}:bush", [0, KT, KT, 0, 0, 0], frame)
            tie(f"{leg}_piston", axis(top + ring_len / 2), down, r, f"{plunger}:piston", half_len=ring_len / 2)
            tie(f"{leg}_piston", axis(top + ring_len / 2), down, cad.TUBE_IR, f"{guide}:piston", [0, KT, KT, 0, 0, 0], frame)
            tie(f"{leg}_foot", axis(low_end - spigot / 2), down, r_in, f"{plunger}:foot", half_len=spigot / 2)
            side = corner.split("_")[1]
            foot_at = np.array([sign[0] * cad.NODE.x, sign[1] * foot_c.y, foot_c.z])
            tie(f"{leg}_foot", foot_at, [1, 0, 0], r, f"runner_{side}:{corner.split('_')[0]}")
            self.at[f"{leg}_cap:row"] = tie(f"{leg}_cap", axis(cad.CORE_TOP - depth / 2), [1, 0, 0],
                                            self.fast["m3"]["diameter"] / 2 * self.search["clamp"]["hole_over_bolt"], f"{guide}:cap", axes=frame)
            for end, s in (("upper", plug / 2), ("lower", np.linalg.norm(lo - up) - 2 * to - plug / 2)):
                tie(f"{leg}_brace_end_{end}", up + e * (to + s), e, r_in, f"{leg}_brace:{end}")
            # honeycomb between piston and cap
            ends = {}
            for part, s in ((f"{leg}_cap", cad.CORE_TOP), (f"{leg}_piston", top - disc)):
                x = m.parts[part].x
                flat = np.nonzero((np.abs((x - axis(s)) @ down) < 0.05) & (np.linalg.norm(x - axis(s), axis=1) < g["core_diameter_mm"] / 2 + 0.05))[0]
                ends[part] = m.node(axis(s))
                m.parts[part].connect(flat, axis(s), ends[part])
            i, j = ends.values()
            self.tubes[f"{leg}_honeycomb"] = {"beams": range(len(m.beams), len(m.beams) + 1), "section": s_core, "material": self.of[f"{leg}_honeycomb"]["material"], "nodes": [i, j], "s": [0, 1]}
            m.beam(i, j, s_core, f"{leg}_honeycomb")

    # ---- bolts
    def hole(self, part, b):
        """Nodes of one bolt hole in a part: the clamped ring of a plate, the hole wall of a solid."""
        p = self.model.parts[part]
        d = p.x - np.array(b["head_mm"])
        a = np.array(b["direction"])
        r = np.linalg.norm(d - np.outer(d @ a, a), axis=1)
        dia = self.fast[b["size"].split()[0]]["diameter"]
        if p.shell:
            limit = self.patch_radius(b["size"].split()[0], p.t, 4.0 if b["size"] == "m4" and any(q.startswith("spacer") for q in b["through"]) else 0)
        else:
            limit = dia / 2 * self.search["clamp"]["hole_over_bolt"] + 0.03
            r = np.where((d @ a > -6) & (d @ a < b["grip_mm"] + 6), r, 1e9)
        n = np.nonzero(r < limit + 0.01)[0]
        assert len(n) >= 6, (part, b["head_mm"], len(n))
        along = (p.x[n] - np.array(b["head_mm"])) @ a
        length = p.t or along.max() - along.min()
        if b["use"] == "brace_pin" and "brace_end" not in part:
            length = 2 * self.cad.val("brace_cheek")            # two cheeks with the tongue between them
        p.holes.append((np.array(b["head_mm"]), a, r[n].min(), min(length, dia), length))
        return n, np.array(b["head_mm"]) + a * (along.max() + along.min()) / 2, length

    def fasten(self):
        m, plates = self.model, ("hub_plate_lower", "hub_plate_upper")
        e_al = self.materials["al6061_t651_plate"]["modulus_mpa"]
        self.free_holes = {}
        for number, b in enumerate(self.info["bolts"]):
            b["number"] = number
            meshed = [p for p in b["through"] if p in m.parts]
            spacer = next((p for p in b["through"] if p.startswith("spacer")), None)
            size = b["size"].split()[0]
            dia = self.fast[size]["diameter"]
            if b["use"] in ("motor", "leg_cap") or not meshed:
                if b["use"] == "leg_cap":
                    m.parts[meshed[0]].holes.append((np.array(b["head_mm"]), np.array(b["direction"]), dia / 2 * 1.1, dia, 2 * self.cad.val("leg_cap")[1]))
                continue
            found = {p: self.hole(p, b) for p in meshed}
            if len(meshed) == 1:
                self.free_holes.setdefault(tuple(b["through"]), []).append((meshed[0], found[meshed[0]]))
                continue
            record = {**b, "holds": [], "joint": {}, "spacer": spacer}
            if spacer or b["use"] == "arm":
                for key, plate in zip(("low", "up"), plates):
                    at = found[plate][1].copy()
                    at[2] = math.copysign(self.cad.HALF_GAP, at[2])      # the plate's inner face, where the spacer ends
                    record["joint"][key] = m.node(at)
                area = self.sd["bolts"][size]["tensile_area_mm2"]
                bolt_i = math.pi / 64 * (4 * area / math.pi) ** 2
                if spacer:
                    od = 2 * (4.0 if size == "m4" else 3.0)
                    hole = dia * self.search["clamp"]["hole_over_bolt"]
                    s = tube_section(od, hole, e_al, e_al / (2 * (1 + POISSON_AL)))
                    s.update(EA=s["EA"] + STEEL_E_MPA * area, EI=s["EI"] + STEEL_E_MPA * bolt_i)
                else:
                    s = {"EA": STEEL_E_MPA * area, "EI": STEEL_E_MPA * bolt_i, "GJ": STEEL_E_MPA * bolt_i / 1.3, "GAs": STEEL_E_MPA / 2.6 * area * 0.9,
                         "A": area, "I": bolt_i, "r": math.sqrt(area / math.pi)}
                key = spacer or f"arm bolt {len(self.bolts)}"
                self.tubes[key] = {"beams": range(len(m.beams), len(m.beams) + 1), "section": s, "material": "al6061_t651_plate" if spacer else "bolt",
                                   "nodes": list(record["joint"].values()), "s": [0, 1]}
                m.beam(*record["joint"].values(), s, key)
                middle = np.array([b["head_mm"][0], b["head_mm"][1], 0.0])
            else:
                shell = next((p for p in meshed if m.parts[p].shell), None)
                middle = np.mean([f[1] for f in found.values()], axis=0)
                record["joint"]["one"] = m.node(found[shell][1] if shell else middle)
            for part, (nodes, centre, length) in found.items():
                joint = min(record["joint"].values(), key=lambda i: np.linalg.norm(m.x[i] - centre))
                k, axes = self.full.copy(), None
                level = [q for q, f in found.items() if min(record["joint"].values(), key=lambda i: np.linalg.norm(m.x[i] - f[1])) == joint]
                holder = next((q for q in level if m.parts[q].shell or "brace_end" in q), level[0])
                if b["use"] == "brace_pin" and "brace_end" not in part:
                    k[3] = 0.0                   # the clevis turns freely about the pin, which lies along x
                if b["use"] == "lock pin" and part.startswith("payload_rail"):
                    k[2:] = 0.0                  # the pin locates the adapter lengthways and sideways only
                if part != holder and axes is None and k[2] and k[3]:
                    # friction under one bolt head resists about 1 N m of twist, so no bolt may carry twist about its own axis;
                    # one part at each joint keeps it, only so that the joint node itself cannot spin
                    a = np.array(b["direction"])
                    axes = beam_axes(np.zeros(3), a)
                    k[3] = 0.0
                row = m.parts[part].connect(nodes, centre, joint, k, axes)
                out = np.sign((centre - middle) @ np.array(b["direction"])) or 1.0
                record["holds"].append({"part": part, "row": row, "outward": float(out), "far": float(np.linalg.norm(centre - middle)), "length": length, "joint": joint})
            self.bolts.append(record)

    def ring_pads(self):
        """Comparison only: ring and clamp block faces stay fully pressed on the plates and may push, pull and resist
        tilting, as if glued. Real faces can only push, so the truth lies between this and bolts alone."""
        m = self.model
        for az in self.cad.AZIMUTHS:
            e = np.array([math.cos(math.radians(az)), math.sin(math.radians(az)), 0])
            side = np.array([-e[1], e[0], 0])
            for where, r in zip(("inner", "outer"), self.cad.STATIONS):
                for half, s in (("lower", -1), ("upper", 1)):
                    plate, block = m.parts[f"hub_plate_{half}"], m.parts[f"arm_{az:.0f}_block_{where}_{half}"]
                    for y in (-14.0, 0.0, 14.0):
                        p = e * r + side * y + np.array([0, 0, s * self.cad.HALF_GAP])
                        near = lambda q: (np.abs((q.x - p) @ e) < 4.51) & (np.abs((q.x - p) @ side) < 6.0)  # noqa: E731
                        on_plate = np.nonzero(near(plate))[0]
                        on_block = np.nonzero(near(block) & (np.abs(block.x[:, 2] - p[2]) < 0.05))[0]
                        if len(on_plate) >= 6 and len(on_block) >= 6:
                            j = m.node(p)
                            plate.connect(on_plate, p, j)
                            block.connect(on_block, p, j, [0, 0, KT, 0, KR, 0], [e, side, [0, 0, 1]])
        for corner, sign in self.cad.CORNERS.items():
            for side in ("lower", "upper"):
                c = np.array(self.cad.leg_place(*sign).multVec(self.cad.ring(side)[1]))
                z = (-1 if side == "lower" else 1) * self.cad.TOP
                plate, ring = m.parts[f"hub_plate_{side}"], m.parts[f"leg_{corner}_ring_{side}"]
                for a in np.radians(np.arange(8) * 45 + 10):
                    p = np.array([c[0] + 28 * math.cos(a), c[1] + 28 * math.sin(a), z])
                    on_plate = np.nonzero(np.hypot(*(plate.x - p)[:, :2].T) < 5.0)[0]
                    on_ring = np.nonzero((np.hypot(*(ring.x - p)[:, :2].T) < 5.0) & (np.abs(ring.x[:, 2] - z) < 0.05))[0]
                    if len(on_plate) < 6 or len(on_ring) < 6:
                        continue
                    j = m.node(p)
                    plate.connect(on_plate, p, j)
                    ring.connect(on_ring, p, j, [0, 0, KT, 0, 0, 0])

    def rail_contact(self):
        """The sensor adapter slides in the rail grooves: six 28 mm stretches a side, held up and down and sideways."""
        m, cad = self.model, self.cad
        ledge = cad.MOUNT_FACE + cad.val("payload_adapter")[0]
        length, y0, _ = cad.val("payload_rail")
        plate = m.parts["payload_adapter"]
        for side, s in (("left", 1), ("right", -1)):
            rail = m.parts[f"payload_rail_{side}"]
            step = length / 6
            for i in range(6):
                x = -length / 2 + step * (i + 0.5)
                a = np.nonzero((np.abs(plate.x[:, 0] - x) <= step / 2 + 0.01) & (plate.x[:, 1] * s >= y0 - 0.5))[0]
                r = np.nonzero((np.abs(rail.x[:, 0] - x) <= step / 2 + 0.01) & (np.abs(rail.x[:, 2] - ledge) < 0.05) & (rail.x[:, 1] * s >= y0 - 0.01))[0]
                p = np.array([x, s * (y0 + 4.5), ledge])
                j = m.node(p)
                plate.connect(a, p, j)
                rail.connect(r, p, j, [0, KT, KT, 0, 0, 0])

    # ---- masses
    def wrench_on(self, picks, col, wrench, at):
        """Spread a force and moment (N, N mm, at a point) over node sets of one or more parts, adding no stiffness."""
        x = np.vstack([self.model.parts[p].x[n] for p, n in picks])
        f = (average_motion(x, at).T @ wrench).reshape(-1, 3)
        i = 0
        for p, n in picks:
            self.model.parts[p].loads.append((col, n, f[i:i + len(n)]))
            if (p, n.tobytes()) in self.hole_id:
                self.hung.setdefault((self.hole_id[p, n.tobytes()], p), np.zeros((3, len(self.cases) + 6)))[:, col] += f[i:i + len(n)].sum(0)
            i += len(n)

    def carriers(self, name, seen=()):
        """Node sets of the meshed parts that hold an item, following trays, feet and straps down to them."""
        m = self.model
        if name.startswith("battery_pack"):
            k = int(name[-1])
            pack = np.array(self.of[name]["box_mm"])
            out = []
            for c in {1: ("front_left", "front_right"), 2: ("left_front", "left_rear"), 3: ("right_front", "right_rear")}[k]:
                x = m.parts[f"cradle_{c}"].x
                out.append((f"cradle_{c}", np.nonzero((np.abs(x[:, 2] - pack[0, 2]) < 0.05) & np.all((x[:, :2] > pack[0, :2] - 0.05) & (x[:, :2] < pack[1, :2] + 0.05), 1))[0]))
            return out
        out = []
        for b in self.info["bolts"]:
            if name not in b["through"]:
                continue
            i = b["through"].index(name)
            for near in sorted((p for p in b["through"] if p != name), key=lambda p: abs(b["through"].index(p) - i)):
                if near in m.parts:
                    out.append((near, self.hole(near, b)[0]))
                    self.hole_id[near, out[-1][1].tobytes()] = b["number"]
                    m.parts[near].holes.pop()
                    break
                if near not in seen and not near.startswith("spacer"):
                    deeper = [] if near in ("parachute_foot_1", "parachute_foot_2", "parachute_foot_3") else self.carriers(near, (*seen, name))
                    if deeper:
                        out += deeper
                        break
        unique = {}
        for p, n in out:
            unique.setdefault((p, n.tobytes()), (p, n))
        return list(unique.values())

    def weigh(self):
        """Inertia loads for unit accelerations, item by item, at the item's own place."""
        m = self.model
        self.cases = load_json("outputs/rev5/loads.json")["cases"]
        first = len(self.cases)
        self.items, self.where = [], []        # where: (name, point, six wrenches about it)

        def six(kg, at, own=(0, 0, 0)):
            r = np.asarray(at) / 1000
            for j in range(3):
                yield first + j, np.r_[-kg * np.eye(3)[j], 0, 0, 0]
                yield first + 3 + j, np.r_[-kg * np.cross(np.eye(3)[j], r), -1000 * np.asarray(own)[j] * np.eye(3)[j]]

        def note(name, kg, at, own=(0, 0, 0)):
            self.where.append((name, np.asarray(at, float), kg, np.array(own, float) if np.ndim(own) else np.zeros(3)))

        def on_tube(name, kg):
            t = self.tubes[name]
            s = np.array(t["s"], float)
            w = np.zeros(len(s))
            w[:-1] += np.diff(s) / 2
            w[1:] += np.diff(s) / 2
            for i, share in zip(t["nodes"], w / w.sum()):
                note(name, kg * share, m.x[i])
                for col, f in six(kg * share, m.x[i]):
                    m.push(col, i, f, m.x[i])

        nodes = np.array(m.x)
        for item in self.mass["items"]:
            kg = item["unit_mass_kg"] * self.scale
            pieces = item["cad_parts"]
            if not pieces:                                      # bolts and nuts, on the nearest joint
                for at in item["positions_mm"]:
                    i = int(np.argmin(np.linalg.norm(nodes - at, axis=1)))
                    note(item["name"], kg, at)
                    for col, f in six(kg, at):
                        m.push(col, i, f, at)
                continue
            if item["name"] == "harness":                       # straps and wires together: shared by all the straps
                picks = [q for strap in pieces for q in self.carriers(strap)]
                at = np.array(item["position_mm"])
                note("harness", kg, at)
                for col, f in six(kg, at):
                    self.wrench_on(picks, col, f, at)
                continue
            for at, name in zip(item["positions_mm"], pieces):
                at = np.array(at)
                if name in m.parts:
                    continue                                    # carried by its own mesh
                if name in self.tubes:
                    on_tube(name, kg)
                elif name.endswith("_motor"):
                    i = self.at[name.replace("_motor", "_tube:motor")]
                    note(name, kg, at, item["own_inertia_kg_m2"])
                    for col, f in six(kg, at, np.array(item["own_inertia_kg_m2"])):
                        m.push(col, i, f, at)
                elif "_plug_" in name:
                    i = self.at[name.replace("_plug_", "_tube:")]
                    note(name, kg, at)
                    for col, f in six(kg, at):
                        m.push(col, i, f, at)
                else:
                    picks = self.carriers(name)
                    assert picks, name
                    self.items.append((name, kg, sorted({p for p, _ in picks})))
                    note(name, kg, at, item["own_inertia_kg_m2"])
                    for col, f in six(kg, at, np.array(item["own_inertia_kg_m2"])):
                        self.wrench_on(picks, col, f, at)
        # applied loads, at the points given in loads.json
        for col, case in enumerate(self.cases):
            for load in case["applied"]:
                at = np.array(load["at_mm"])
                w = np.r_[load["force_n"], 1000 * np.array(load["moment_nm"])]
                if "parachute lug" in load["what"]:
                    lug = f"parachute_lug_{load['what'].split()[-1]}"
                    axis = [-at[1], at[0], 0]
                    pin = (self.search["chute"]["pin_mm"] + 0.5) / 2
                    self.wrench_on([(lug, self.cylinder(lug, at, axis, pin))], col, w, at)
                    continue
                keys = [k for k in self.at if k.endswith("_tube:motor") or k.startswith("runner")]
                i = min((self.at[k] for k in keys), key=lambda i: np.linalg.norm(m.x[i] - at))
                assert np.linalg.norm(m.x[i] - at) < 60, load
                m.push(col, i, w, at)

    def solve(self, pool):
        self.model.solve(len(self.cases), pool)
        return self

    def grip(self, on):
        """Comparison only: let friction at the clamps pass a bending couple between tube and half blocks."""
        for l in self.clamps:
            self.model.links[l][2][4] = KR if on else 0.0

    def soften(self, on):
        """Comparison only: sideways bolt flexibility by Huth (1986), carbon-epoxy bolted joints, instead of rigid bolts."""
        self.model.soft = {}
        side = lambda axes, block: axes @ block @ axes.T  # noqa: E731
        for r in self.bolts if on else []:
            d = np.array(r["direction"])
            dia = self.fast[r["size"].split()[0]]["diameter"]
            for h in r["holds"]:
                t, e = h["length"], self.model.parts[h["part"]].E
                c = 4.2 * (t / dia) ** (2 / 3) * (1 / (t * e) + 1 / (2 * t * STEEL_E_MPA))
                self.model.soft.setdefault(h["part"], {})[h["row"]] = side(self.model.parts[h["part"]].rows[h["row"]][2][:3, :3], c * (np.eye(3) - np.outer(d, d)))

    # ---- strengths
    def allowables(self, material):
        """Strengths by kind, MPa, hot where a hot factor is given, before the safety factor."""
        miss = self.search["tube_strength_if_missing_mpa"]
        if material == "arm_tube":
            t = self.tube
            return {k: t[f"{k}_strength_mpa"] for k in ("axial_tensile", "axial_compressive", "hoop_tensile", "hoop_compressive", "shear")}
        got = dict(self.materials.get(material, {}).get("strengths_mpa", {}))
        if material and material.startswith("al"):
            return {k: v * self.search["aluminium_hot_factor"] for k, v in got.items()}
        if material == "leg_tube_ec_woven":
            got = {"axial_tensile": got["axial_tensile"], "axial_compressive": miss["axial"], "shear": miss["shear"]}
        return got

    def material(self, name):
        return "arm_tube" if self.of[name]["role"] == "arm_tube" else self.of[name]["material"] or self.of[name]["bought"]

    @staticmethod
    def index(state, a):
        """(axial/X)^2 + (hoop/Y)^2 + (shear/S)^2 without the safety factor. state (..., 3)."""
        x, y, t = np.moveaxis(state, -1, 0)
        hoop = a.get("hoop_tensile", a["axial_tensile"]), a.get("hoop_compressive", a["axial_compressive"])
        return ((x / np.where(x > 0, a["axial_tensile"], a["axial_compressive"])) ** 2
                + (y / np.where(y > 0, *hoop)) ** 2 + (t / a["shear"]) ** 2)

    def strengths(self):
        """Every stress entry: {(part, case): [entry, ...]}."""
        m, out = self.model, {}
        cases = range(len(self.cases))
        for name, p in m.parts.items():
            material = self.material(name)
            allow = self.allowables(material)
            carbon = p.shell and not material.startswith("al")
            r = [np.linalg.norm((p.x - h) - np.outer((p.x - h) @ a, a), axis=1) - rad for h, a, rad, *_ in p.holes]
            reach = min([p.thickness()] + [h[3] for h in p.holes])
            read = np.all([d >= reach - 1e-6 for d in r], axis=0) if r else np.ones(len(p.x), bool)
            corner = p.inside_corners()
            if len(corner):
                read &= cKDTree(p.x[corner]).query(p.x)[0] >= reach - 1e-6
            if not read.any():
                read[:] = True
            for c in cases:
                st = p.stress(m.u[name][:, c])
                if carbon:
                    kinds = {"axial_tensile": st[..., :2].max((1, 2)).clip(0), "axial_compressive": (-st[..., :2]).max((1, 2)).clip(0),
                             "shear": np.abs(st[..., 2]).max(1), "combined": self.index(st, allow).max(1)}
                else:
                    vm = np.sqrt(st[..., 0] ** 2 - st[..., 0] * st[..., 1] + st[..., 1] ** 2 + 3 * st[..., 2] ** 2).max(1) if p.shell else von_mises(st)
                    kinds = {"yield" if allow else "stress": vm}
                entries = []
                for kind, v in kinds.items():
                    i, j = int(np.argmax(np.where(read, v, -1))), int(np.argmax(v))
                    e = {"part": name, "material": material, "kind": kind, "at_mm": p.x[i], "peak_at_mm": p.x[j], "stress_mpa": float(v[i]), "peak_mpa": float(v[j])}
                    if carbon:
                        face = int(np.argmax([{"axial_tensile": f[:2].max(), "axial_compressive": -f[:2].min(), "shear": abs(f[2]),
                                               "combined": self.index(f, allow)}[kind] for f in st[i]]))
                        e["state_mpa"] = st[i, face]
                    if i != j and v[j] > v[i]:
                        e["singular"] = "the peak is at a bolt hole or a sharp inside corner, where the value grows with every finer mesh; read one thickness (or bolt diameter) away from every such place"
                    entries.append(e)
                out[name, c] = entries
        for name, t in self.tubes.items():
            if t["material"] == "bolt":
                continue
            s, solid = t["section"], t["material"].startswith("al")
            allow = self.allowables(t["material"])
            ends = [(b, e, m.beam_forces(b) * (1 if e else -1)) for b in t["beams"] for e in (0, 1)]
            for c in cases:
                rows = []
                for b, e, f in ends:
                    n, v1, v2, tq, m1, m2 = f[e, :, c]
                    k = m.beams[b]
                    bend, shear = math.hypot(m1, m2) * s["r"] / s["I"], 2 * math.hypot(v1, v2) / s["A"] + abs(tq) * s["r"] / (2 * s["I"])
                    axial = n / s["A"]
                    if solid:                       # spacer: strain times aluminium stiffness, the bolt inside shares the load
                        e_al = self.materials[t["material"]]["modulus_mpa"]
                        axial, bend = n * e_al / s["EA"], math.hypot(m1, m2) * s["r"] * e_al / s["EI"]
                    rows.append((axial, bend, shear, m.x[k[e]]))
                rows_a = np.array([r[:3] for r in rows])
                ten, com = (rows_a[:, 0] + rows_a[:, 1]).clip(0), (rows_a[:, 1] - rows_a[:, 0]).clip(0)
                sign = np.where(ten >= com, ten, -com)

                def entry(kind, v, state=True):
                    i = int(np.argmax(v))
                    e = {"part": name, "material": t["material"], "kind": kind, "at_mm": rows[i][3], "peak_at_mm": rows[i][3], "stress_mpa": float(v[i]), "peak_mpa": float(v[i])}
                    if state:
                        a = {"axial_tensile": ten[i], "axial_compressive": -com[i]}.get(kind, sign[i])
                        e["state_mpa"] = np.array([a, 0.0, rows_a[i, 2]])
                    return e

                if solid:
                    out[name, c] = [entry("yield", np.sqrt(np.maximum(ten, com) ** 2 + 3 * rows_a[:, 2] ** 2), False)]
                elif not allow:
                    out[name, c] = [entry("axial_compressive", np.abs(rows_a[:, 0]), False)]     # honeycomb
                else:
                    zero = np.zeros(len(rows))
                    out[name, c] = [entry("axial_tensile", ten), entry("axial_compressive", com), entry("shear", rows_a[:, 2]),
                                    *([entry("hoop_tensile", zero), entry("hoop_compressive", zero)] if "hoop_tensile" in allow else []),
                                    entry("combined", self.index(np.c_[sign, zero, rows_a[:, 2]], allow))]
        # short discs in line with a bolt, and the straps: force over area
        self.disc_volume = {}
        for name in self.of:
            disc = name.startswith(("parachute_foot", "payload_spacer"))
            if disc:
                (n, b), = [(i, b) for i, b in enumerate(self.info["bolts"]) if name in b["through"]]
                part = "payload_adapter" if name.startswith("payload") else "hub_plate_upper"
                force = self.hung[n, part] @ m.mix
                box = np.array(self.of[name]["box_mm"])
                od, high = box[1, 0] - box[0, 0], box[1, 2] - box[0, 2]
                s = tube_section(od, self.fast[b["size"]]["diameter"] * self.search["clamp"]["hole_over_bolt"], 1, 1)
                self.disc_volume[name] = s["A"] * high
                for c in cases:
                    v = abs(force[2, c]) / s["A"] + math.hypot(*force[:2, c]) * high * s["r"] / s["I"]
                    at = np.array(self.of[name]["centre_mm"])
                    out[name, c] = [{"part": name, "material": self.material(name), "kind": "yield", "at_mm": at, "peak_at_mm": at, "stress_mpa": float(v), "peak_mpa": float(v)}]
            if name.startswith("strap_"):
                w, thick = self.cad_strap
                for c in cases:
                    v = self.strap_pull(name, c) / (w * thick)
                    at = np.array(self.of[name]["centre_mm"])
                    out[name, c] = [{"part": name, "material": self.material(name), "kind": "axial_tensile", "at_mm": at, "peak_at_mm": at, "stress_mpa": float(v), "peak_mpa": float(v)}]
        return out

    def strap_pull(self, strap, c):
        """Cautious pull on one side of a strap: tipping and sideways force of its pack, ignoring the pack's weight."""
        pack = f"battery_pack_{('front', 'left', 'right').index(strap.split('_')[1]) + 1}"
        (_, at, kg, _), = [w for w in self.where if w[0] == pack]
        a = self.model.accel[:, c]
        f = -kg * (a[:3] + np.cross(a[3:], at / 1000))
        box = np.array(self.of[pack]["box_mm"])
        side = math.hypot(f[0], f[1])
        return side * (at[2] - box[0, 2]) / min(box[1, :2] - box[0, :2]) / 2 + side / 4 + max(0.0, f[2]) / 4

    # ---- bolts
    def bolt_forces(self):
        """Per bolt of cad.json: tension, shear and sideways force on each part, each an array over the cases."""
        m, n = self.model, len(self.cases)
        out = {}
        for r in self.bolts:
            d = np.array(r["direction"])
            tension, shear, bearing = np.zeros(n), np.zeros(n), {}
            for joint in r["joint"].values():
                held = sorted((h for h in r["holds"] if h["joint"] == joint), key=lambda h: -h["far"])
                pull, side = np.zeros(n), np.zeros((3, n))
                two_sided = len({h["outward"] for h in held}) > 1
                for h in held:                                  # cut the bolt after each part, from the outside in
                    f = m.force[h["part"]][h["row"], :3]        # force of the joint on the part
                    lateral = f - np.outer(d, d @ f)
                    bearing[h["part"]] = np.linalg.norm(lateral, axis=0)
                    if two_sided:
                        pull, side = np.zeros(n), np.zeros((3, n))
                    pull = pull - (d @ f) * h["outward"]
                    side = side + lateral
                    tension = np.maximum(tension, pull)
                    shear = np.maximum(shear, np.linalg.norm(side, axis=0))
            if r["use"] == "brace_pin":
                shear, tension = shear / 2, tension * 0         # pin in double shear; the clevis is not pulled along it
            out[r["number"]] = [tension, shear, bearing]
        for (number, part), f in self.hung.items():
            b = self.info["bolts"][number]
            d, f = np.array(b["direction"]), f @ m.mix
            item = [q for q in b["through"] if q != part and q not in m.parts and not q.startswith("spacer")]
            away = np.sign(d @ (np.array(self.of[item[-1]]["centre_mm"]) - self.of[part]["centre_mm"])) if item else 1
            lateral = np.linalg.norm(f - np.outer(d, d @ f), axis=0)
            got = out.setdefault(number, [np.zeros(n), np.zeros(n), {}])
            got[0], got[1] = got[0] + np.maximum(0, away * (d @ f)), got[1] + lateral
            got[2][part] = got[2].get(part, 0) + lateral
            for q in item:
                if self.of[q]["structural"]:
                    got[2][q] = lateral
        for number, b in enumerate(self.info["bolts"]):
            if b["use"] == "leg_cap":
                cap = next(q for q in b["through"] if q.endswith("cap"))
                f = np.linalg.norm(m.force[cap][self.at[f"{cap}:row"], [1, 2]], axis=0)
                out[number] = [np.zeros(n), f / 2, {q: f for q in b["through"]}]
            if b["use"] == "strap":
                f = np.array([self.strap_pull(b["through"][0], c) for c in range(n)])
                out[number] = [np.zeros(n), f, {q: f for q in b["through"]}]
        return out

    # ---- quantities to set beside hand calculations
    def by_fea(self, c):
        m = self.model
        out = {k: {} for k in ("arm_root_moment_nm", "arm_root_stress_mpa", "clamp_couple_n", "plate_chord_n")}
        for name, t in self.tubes.items():
            if name.startswith("arm_") and name.endswith("_tube"):
                b = next(b for b in t["beams"] if m.beams[b][0] == self.at[f"{name}:clamp_end"])
                f = m.beam_forces(b)[0, :, c]
                s = t["section"]
                moment = math.hypot(f[4], f[5])
                out["arm_root_moment_nm"][name] = moment / 1000
                out["arm_root_stress_mpa"][name] = moment * s["r"] / s["I"] + abs(f[0]) / s["A"]
                az = name[:-5]
                out["clamp_couple_n"][name] = float(np.linalg.norm(sum(self.bore_force(f"{az}_block_inner_{h}", c) for h in ("lower", "upper"))))
                e = np.array([math.cos(math.radians(float(az[4:]))), math.sin(math.radians(float(az[4:]))), 0])
                chord = {}
                for r in self.bolts:
                    if r["use"] == "arm" and r["through"][1].startswith(f"{az}_block_inner"):
                        for h in r["holds"]:
                            if h["part"].startswith("hub_plate"):
                                chord[h["part"]] = chord.get(h["part"], 0) + e @ m.force[h["part"]][h["row"], :3, c]
                out["plate_chord_n"][name] = max(abs(v) for v in chord.values())
        case = self.cases[c]
        if "landing" in case["name"]:
            out["brace_force_n"] = {k: float(max(abs(m.beam_forces(b)[e, 0, c]) for b in t["beams"] for e in (0, 1)))
                                    for k, t in self.tubes.items() if k.endswith("_brace")}
        if case["name"] == "hard_landing_forward":
            out["leg_bending_nm"] = {}
            for k, t in self.tubes.items():
                if k.endswith("_guide"):
                    hub = next(b for b in t["beams"] if m.beams[b][0] == self.at[f"{k}:lower"])
                    pl = self.tubes[k.replace("guide", "plunger")]
                    foot = next(b for b in pl["beams"] if m.beams[b][1] == self.at[k.replace("guide", "plunger") + ":foot"])
                    out["leg_bending_nm"][k] = {"hub": abs(self.global_moment(hub, 0, c)[1]) / 1000, "foot": abs(self.global_moment(foot, 1, c)[1]) / 1000}
        return out

    def bore_force(self, block, c):
        """Force of the tube on a half block, global axes."""
        return self.model.force[block][self.at[f"{block}:bore"], :3, c]

    def global_moment(self, b, end, c):
        i, j, *_ = self.model.beams[b]
        return beam_axes(self.model.x[i], self.model.x[j]).T @ self.model.beam_forces(b)[end, 3:, c]


# ================================================================ results

LEFT_OUT = [
    ("cover", "touches only the upper plate and carries no outside load; its mass is hung on its four fasteners"),
    *[(f"arm_{az}_plug_{w}", "glued inside the tube, touches nothing else; its mass is on the tube. A beam cannot show what it is for: stopping the tube wall from bending under the clamp")
      for az in (30, 90, 150, 210, 270, 330) for w in ("inner", "outer")]]


def reserve(a, e):
    """Allowable over (safety factor x stress). For the combined entry the factor on the load that brings the index to 1."""
    allow, fs = a.allowables(e["material"]), a.factor
    if e["kind"] == "combined":
        i = float(a.index(np.array(e["state_mpa"]), allow))
        return 1 / (fs * math.sqrt(i)) if i > 0 else math.inf
    return allow[e["kind"]] / (fs * e["stress_mpa"]) if e["kind"] in allow and e["stress_mpa"] > 0 else math.inf


def summary(a, strengths=None):
    """What the comparisons are judged by: worst reserve factor of each family of parts."""
    worst = {}
    for (part, c), entries in (strengths or a.strengths()).items():
        for e in entries:
            f = reserve(a, e)
            if f < worst.get(family(part), (math.inf,))[0]:
                worst[family(part)] = (f, part, a.cases[c]["name"], e)
    return worst


FAMILIES = [("hub_plate_lower", "lower hub plate"), ("hub_plate_upper", "upper hub plate"), ("_web_", "arm side plates"), ("_block_", "arm clamp blocks"),
            ("arm_", "arm tubes"), ("ring_lower", "lower leg rings"), ("ring_upper", "upper leg rings"), ("_guide", "leg guide tubes"),
            ("_plunger", "leg sliding tubes"), ("_brace_end", "brace end fittings"), ("spacer_brace", "spacers, brace brackets"), ("brace_bracket", "brace brackets"),
            ("_brace", "leg brace tubes"), ("runner", "ground tubes"), ("_collar", "leg collars"), ("_foot_", "parachute feet"), ("_foot", "leg feet"), ("_cap", "leg caps"),
            ("_piston", "leg pistons"), ("_bush", "leg bushes"), ("spacer_cradle", "spacers, battery cradles"), ("spacer_parachute_lug", "spacers, parachute lugs"),
            ("spacer_parachute", "spacers, parachute can"), ("spacer_payload", "spacers, payload rails"), ("payload_spacer", "payload sensor spacers"), ("cradle", "battery cradles"),
            ("parachute_lug", "parachute lugs"), ("payload_rail", "payload rails"), ("payload_adapter", "payload adapter plate"), ("computer_bracket", "computer bracket"), ("hatch", "hatch")]


def family(part):
    if part.startswith("spacer_"):
        return next(label for key, label in FAMILIES if key.startswith("spacer") and part.startswith(key))
    return next((label for key, label in FAMILIES if key in part), part)


def bolt_reserve(a, number, t, v):
    b = a.info["bolts"][number]
    size = b["size"].split()[0]
    if not b["grade"]:
        return math.inf
    area = a.sd["bolts"][size]["tensile_area_mm2"]
    f_u = a.materials["steel_bolt_" + b["grade"].replace(".", "_")]["strengths_mpa"]["bolt_tensile"]
    use = a.factor * math.hypot(t / (area * f_u), v / (area * f_u * a.sd["bolts"]["shear_to_tensile_ratio"][b["grade"]]))
    return 1 / use if use else math.inf


def thickness_table(a):
    out = {n: round(p.thickness(), 3) for n, p in a.model.parts.items()}
    for n in a.of:
        if n.endswith("_guide"):
            out[n] = 3.0                                     # the cap bolt crosses both 1.5 mm walls
        elif n.startswith(("parachute_foot", "payload_spacer")):
            box = a.of[n]["box_mm"]
            out[n] = round(box[1][2] - box[0][2], 3)
        elif n.startswith("strap_"):
            out[n] = a.cad_strap[1]
    return out


def bearing_strength(a, part):
    m = a.of[part]["material"]
    if m and m.startswith("al"):
        return a.allowables(m)["bearing"]
    return a.search["carbon_bearing_mpa"] if m and ("carbon" in m or m == "leg_guide_rockwest") else None


def hand_root(a, c, name):
    """Moment at the outer clamp face from loads.json alone: every load on this arm outside the clamp, about that point."""
    az = math.radians(float(name.split("_")[1]))
    e = np.array([math.cos(az), math.sin(az), 0])
    at = e * 275.0
    case, m = a.cases[c], np.zeros(3)
    for l in case["applied"] + case["inertia"]:
        r = np.array(l["at_mm"])
        if np.linalg.norm(np.cross(e, r * [1, 1, 0])) < 1 and r @ e > 275 and np.hypot(*r[:2]) > 275 and "foot" not in l["what"]:
            m += np.cross(r - at, l["force_n"]) / 1000 + np.array(l["moment_nm"])
    return float(np.linalg.norm(m - (m @ e) * e))


def hand_values(a, c):
    """Free-body hand calculations beside the model values."""
    case = a.cases[c]
    t = a.tubes["arm_30_tube"]["section"]
    out = {"arm_root_moment_nm": {}, "arm_root_stress_mpa": {}, "clamp_couple_n": {}, "plate_chord_n": {}}
    for az in (30, 90, 150, 210, 270, 330):
        n = f"arm_{az}_tube"
        m = hand_root(a, c, n)
        out["arm_root_moment_nm"][n] = m
        out["arm_root_stress_mpa"][n] = 1000 * m * t["r"] / t["I"]
        out["clamp_couple_n"][n] = 1000 * m / 146.0
        out["plate_chord_n"][n] = 1000 * m / 51.0
    return out


def write_json(a, fine, coarse, bolts, elements, extra):
    """a: fine model. fine, coarse: strengths of the two meshes."""
    def r(v, d=4):
        return np.round(np.asarray(v, float), d).tolist()
    covered = [n for n, q in a.of.items() if q["structural"] and n not in dict(LEFT_OUT)]
    volume = {}
    for n in covered:
        if n in a.model.parts:
            volume[n] = a.model.parts[n].volume()
        elif n in a.tubes:
            t = a.tubes[n]
            length = sum(np.linalg.norm(a.model.x[a.model.beams[b][1]] - a.model.x[a.model.beams[b][0]]) for b in t["beams"])
            volume[n] = t["section"]["A"] * length
        elif n in a.disc_volume:
            volume[n] = a.disc_volume[n]
        else:                                                # strap: a band round three sides of its pack
            w, thick = a.cad_strap
            box = np.array(a.of[n]["box_mm"])
            wide, high = max(np.ptp(box, axis=0)[:2]), np.ptp(box, axis=0)[2]
            volume[n] = w * thick * (wide - 2 * thick + 2 * high)
    inputs = ["design/requirements.json", "design/parts.json", "design/options.json", "design/airframe.json", "outputs/rev5/cad.json",
              "outputs/rev5/mass.json", "outputs/rev5/structure.json", "outputs/rev5/loads.json", "cad/hexa_x_rev5.FCStd", "cad/rev5/fea.py", "cad/rev5/build.py", "model/rev5.py"]
    analyses = []
    for c, case in enumerate(a.cases):
        acc = a.model.accel[:, c]
        inertia = []
        for name, at, kg, own in a.where:
            inertia.append({"what": name, "force_n": r(-kg * (acc[:3] + np.cross(acc[3:], at / 1000)), 6), "moment_nm": r(-own * acc[3:], 6), "at_mm": r(at)})
        for name, p in a.model.parts.items():
            f = p.body_field(6) @ acc
            at = p.x.mean(0)
            total = f.sum(0)
            inertia.append({"what": name, "force_n": r(total, 6), "moment_nm": r(np.cross(p.x - at, f).sum(0) / 1000, 6), "at_mm": r(at)})
        reactions = []
        for (i, d), v in zip(a.model.support, a.model.reactions[:, c]):
            reactions.append({"force_n": r(v * np.eye(3)[d], 9), "moment_nm": [0.0, 0.0, 0.0], "at_mm": r(a.model.x[i])})
        entries = []
        for n in covered:
            low = {e["kind"]: e for e in coarse[n, c]}
            for e in fine[n, c]:
                q = {"part": n, "material": a.of[n]["material"] or ("arm_tube" if a.of[n]["role"] == "arm_tube" else a.of[n]["bought"]), "kind": e["kind"], "at_mm": r(e["at_mm"], 2)}
                if e["kind"] != "combined":
                    q |= {"stress_mpa": r(e["stress_mpa"]), "coarse_mpa": r(low[e["kind"]]["stress_mpa"]), "peak_mpa": r(e["peak_mpa"]), "peak_at_mm": r(e["peak_at_mm"], 2)}
                    if "singular" in e:
                        q["singular"] = e["singular"]
                if "state_mpa" in e:
                    q["state_mpa"] = r(e["state_mpa"])
                entries.append(q)
        rows = []
        for number, (t, v, bearing) in sorted(bolts.items()):
            b = a.info["bolts"][number]
            if sum(a.of[q]["structural"] for q in b["through"] if q in a.of) >= 2:
                rows.append({"bolt": number, "tension_n": r(t[c], 2), "shear_n": r(v[c], 2),
                             "bearing_n": {q: r(bearing[q][c], 2) if q in bearing else 0.0 for q in b["through"] if a.of[q]["structural"]}})
        fea = a.by_fea(c)
        analyses.append({"name": case["name"], "load_case": case["name"], "load_factor": 1, "parts": covered, "cad_sha256": a.info["cad_sha256"],
                         "elements": elements[0], "elements_fine": elements[1], "mesh_volume_mm3": {n: r(v, 2) for n, v in volume.items()},
                         "loads": [{k: l[k] for k in ("force_n", "moment_nm", "at_mm")} for l in case["applied"]], "inertia": inertia, "reactions": reactions,
                         "by_fea": {k: {q: ({w: r(z) for w, z in v.items()} if isinstance(v, dict) else r(v)) for q, v in d.items()} for k, d in fea.items()},
                         "strength": entries, "bolts": rows})
    t = a.tube
    data = {"inputs": {f: sha256(f) for f in inputs},
            "arm_tube": {"axial_modulus_mpa": t["axial_modulus_mpa"], "outside_diameter_mm": t["outside_diameter_mm"], "inside_diameter_mm": t["inside_diameter_mm"]},
            "thickness_mm": {n: v for n, v in thickness_table(a).items() if n in covered}, "left_out": [{"part": p, "why": w} for p, w in LEFT_OUT], "analyses": analyses, **extra}
    (OUT / "stress.json").write_text(json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n")
    return data


def run(work, sizes=("coarse", "fine")):
    """Both meshes, then the comparisons on the coarse one. Solved models are kept in the work folder."""
    import pickle
    times = {}
    with ProcessPoolExecutor(WORKERS) as pool:
        def keep(a, name):
            cad, a.cad = a.cad, None
            reduced, a.model.reduced = a.model.reduced, {}
            pickle.dump(a, open(work / f"{name}.pkl", "wb"))
            a.cad, a.model.reduced = cad, reduced

        for size in sizes:
            t0 = time.time()
            a = Airframe(work, size)
            a.factor = load_json("design/requirements.json")["strength_safety_factor"]["value"]
            a.solve(pool)
            times[size] = time.time() - t0
            keep(a, size)
            print(f"{size}: {sum(len(p.els) for p in a.model.parts.values()) + len(a.model.beams)} elements, {a.model.unknowns} unknowns, {times[size]:.0f} s", flush=True)
            if size != "coarse":
                continue
            for name, switch in (("grip", a.grip), ("soft", a.soften)):
                t0 = time.time()
                switch(True)
                a.solve(pool)
                keep(a, name)
                switch(False)
                print(f"{name}: {time.time() - t0:.0f} s", flush=True)
            base = a.model.reduced
            for name, options in (("filled", {"filled": True}), ("faces", {"pads": True})):
                t0 = time.time()
                b = Airframe(work, size, **options)
                b.factor = a.factor
                changed = [n for n in base if n.startswith("hub_plate") or (name == "faces" and ("_ring_" in n or "_block_" in n))]
                b.model.reduced = {n: v for n, v in base.items() if n not in changed}
                b.solve(pool)
                keep(b, name)
                print(f"{name}: {time.time() - t0:.0f} s", flush=True)
    (work / "times.json").write_text(json.dumps(times))


# ================================================================ pictures

def split6(els):
    """Four flat triangles per 6-node triangle, for drawing."""
    return np.vstack([els[:, [0, 3, 5]], els[:, [3, 1, 4]], els[:, [5, 4, 2]], els[:, [3, 4, 5]]])


def plate_use(a, name, c):
    """Demand over capacity on a carbon plate: safety factor times the square root of the combined index, both faces."""
    p = a.model.parts[name]
    return a.factor * np.sqrt(a.index(p.stress(a.model.u[name][:, c]), a.allowables(a.material(name))).max(1))


def draw_plate(a, name, label, c, reading, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    p = a.model.parts[name]
    tri, use = split6(p.els), plate_use(a, name, c)
    u = a.model.u[name][:, c].reshape(-1, 6)[:, :3]
    g = average_motion(p.x, p.x.mean(0))
    rigid = g @ u.ravel()
    own = u - rigid[:3] - np.cross(rigid[3:], p.x - p.x.mean(0))
    fig = plt.figure(figsize=(15, 7.2))
    ax = fig.add_axes([0.05, 0.10, 0.42, 0.76])
    levels = np.linspace(0, 2, 21)
    im = ax.tricontourf(p.x[:, 1] * -1, p.x[:, 0], tri, np.minimum(use, 1.999), levels=levels, cmap="turbo", extend="max")
    ax.tricontour(p.x[:, 1] * -1, p.x[:, 0], tri, use, levels=[1.0], colors="black", linewidths=0.8)
    ax.plot(-reading["at_mm"][1], reading["at_mm"][0], "o", ms=16, mfc="none", mec="black", mew=2)
    ax.annotate(f"worst reading:\n{1 / reserve(a, reading):.1f} x capacity", (-reading["at_mm"][1], reading["at_mm"][0]), (0.0, 0.0), fontsize=11, ha="center", va="center",
                arrowprops={"arrowstyle": "->", "lw": 1.2}, bbox={"fc": "white", "ec": "black", "pad": 3})
    ax.set_aspect("equal")
    ax.set_xlabel("mm, left of the aircraft is on the left")
    ax.set_ylabel("mm, front of the aircraft is up")
    ax.set_title("Seen from above. Demand / capacity with the 1.5 safety factor", fontsize=11)
    bar = fig.colorbar(im, cax=fig.add_axes([0.485, 0.15, 0.012, 0.66]), ticks=[0, 0.5, 1, 1.5, 2])
    bar.set_label("demand / capacity: above 1 fails (black line)")
    ax2 = fig.add_axes([0.54, 0.04, 0.38, 0.84], projection="3d")
    grow = 40 / max(np.abs(own[:, 2]).max(), 1e-9)
    grow = float(f"{grow:.1g}")
    d = p.x + own * grow
    surf = ax2.plot_trisurf(-d[:, 1], d[:, 0], tri, d[:, 2] - p.x[0, 2], cmap="coolwarm", linewidth=0, antialiased=False)
    surf.set_array((own[tri, 2]).mean(1))
    surf.set_clim(-np.abs(own[:, 2]).max(), np.abs(own[:, 2]).max())
    ax2.set_zlim(-90, 90)
    ax2.view_init(32, -60)
    ax2.set_box_aspect((1, 1, 0.35))
    ax2.set_xlabel("left - right, mm")
    ax2.set_ylabel("rear - front, mm")
    ax2.set_zticks([])
    ax2.set_title(f"Bent shape, drawn {grow:g} times too large", fontsize=11)
    fig.colorbar(surf, cax=fig.add_axes([0.945, 0.2, 0.012, 0.5])).set_label("up or down, mm")
    fig.suptitle(f"{label}, worst case: {a.cases[c]['name'].replace('_', ' ')}", fontsize=14, fontweight="bold")
    fig.savefig(path, dpi=110)
    plt.close(fig)


def draw_arm_root(a, name, c, path):
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    az = math.radians(float(name.split("_")[1]))
    turn = np.array([[math.cos(az), math.sin(az), 0], [-math.sin(az), math.cos(az), 0], [0, 0, 1]])
    fig = plt.figure(figsize=(14, 7.5))
    yield_mpa = a.allowables("al6061_t651_plate")["yield"]
    cmap, top = plt.get_cmap("turbo"), 2.0
    for k, (title, keep, view) in enumerate((("Clamp blocks (tube shown as an outline)", "_block_", (22, -125)), ("Side plates, 1 mm aluminium", "_web_", (12, -100)))):
        ax = fig.add_axes([0.01 + 0.455 * k, 0.04, 0.45, 0.84], projection="3d")
        for n, p in a.model.parts.items():
            if n.startswith(name[:-4]) and keep in n:
                st = p.stress(a.model.u[n][:, c])
                v = np.sqrt(st[..., 0] ** 2 - st[..., 0] * st[..., 1] + st[..., 1] ** 2 + 3 * st[..., 2] ** 2).max(1) if p.shell else von_mises(st)
                tri = split6(p.els if p.shell else p.surface)
                x = p.x @ turn.T
                ax.add_collection3d(Poly3DCollection(x[tri], facecolors=cmap(np.clip(a.factor * v[tri].mean(1) / yield_mpa / top, 0, 1)), edgecolors="none"))
        th = np.linspace(0, 2 * math.pi, 25)
        for r in (110, 290):
            ax.plot([r] * 25, 20 * np.cos(th), 20 * np.sin(th), color="0.4", lw=1)
        for t in th[::4]:
            ax.plot([110, 290], [20 * math.cos(t)] * 2, [20 * math.sin(t)] * 2, color="0.6", lw=0.6)
        ax.set_xlim(110, 290); ax.set_ylim(-45, 45); ax.set_zlim(-45, 45)
        ax.set_box_aspect((2, 1, 1))
        ax.view_init(*view)
        ax.set_xlabel("distance from the hub centre, mm")
        ax.set_yticks([-20, 20]); ax.set_zticks([-24, 0, 24]); ax.set_zlabel("height, mm")
        ax.set_title(title, fontsize=11)
    bar = fig.colorbar(plt.cm.ScalarMappable(plt.Normalize(0, top), cmap), cax=fig.add_axes([0.93, 0.2, 0.013, 0.55]), extend="max")
    bar.set_label("demand / capacity with the 1.5 safety factor: above 1 yields")
    fig.suptitle(f"Root of the arm at {name.split('_')[1]} degrees, worst case: {a.cases[c]['name'].replace('_', ' ')}", fontsize=14, fontweight="bold")
    fig.savefig(path, dpi=110)
    plt.close(fig)


def draw_legs(a, c, path):
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    m = a.model
    fig, axes = plt.subplots(1, 2, figsize=(15, 7.6), gridspec_kw={"left": 0.05, "right": 0.90, "top": 0.86, "bottom": 0.09, "wspace": 0.15})
    q = m.q[:, c].reshape(-1, 6)
    x = np.array(m.x)
    hub = [i for n in ("low", "up") for i in (r["joint"][n] for r in a.bolts if r["use"] == "arm")]
    g = average_motion(x[hub], x[hub].mean(0)) @ q[hub, :3].ravel()
    own = q[:, :3] - g[:3] - np.cross(g[3:], x - x[hub].mean(0))
    legs = [n for n in a.tubes if n.startswith(("leg_", "runner")) and not n.endswith("honeycomb")]
    used = [i for n in legs for i in a.tubes[n]["nodes"]]
    grow = float(f"{60 / np.abs(own[used]).max():.1g}")
    norm, cmap = plt.Normalize(0, 1.2), plt.get_cmap("turbo")
    for ax, (h, label) in zip(axes, ((0, "Seen from the left side: front is to the right"), (1, "Seen from the front"))):
        for shape, faint in ((x, True), (x + own * grow, False)):
            for n in legs:
                if h == 0 and "right" in n:
                    continue
                if h == 1 and "rear" in n:
                    continue
                t, allow = a.tubes[n], a.allowables(a.tubes[n]["material"])
                s = t["section"]
                seg, use = [], []
                for b in t["beams"]:
                    i, j = m.beams[b][:2]
                    seg.append([[shape[i, h], shape[i, 2]], [shape[j, h], shape[j, 2]]])
                    f = np.abs(m.beam_forces(b)[:, :, c])
                    bend = np.hypot(f[:, 4], f[:, 5]) * s["r"] / s["I"]
                    st = np.c_[-(f[:, 0] / s["A"] + bend), 0 * bend, 2 * np.hypot(f[:, 1], f[:, 2]) / s["A"] + f[:, 3] * s["r"] / (2 * s["I"])]
                    use.append(a.factor * math.sqrt(a.index(st, allow).max()))
                lc = LineCollection(seg, linewidths=1.2 if faint else (7 if n.endswith("guide") else 4.5), linestyles="--" if faint else "-", capstyle="round", zorder=1 if faint else 2)
                lc.set_color("0.6") if faint else (lc.set_cmap(cmap), lc.set_norm(norm), lc.set_array(np.array(use)))
                ax.add_collection(lc)
        for z in (-25.5, 25.5):
            ax.plot([-299, 299], [z, z], color="0.25", lw=2.5)
        ax.text(-430, 40, "hub plates", fontsize=10)
        ax.set_xlim(-440, 440); ax.set_ylim(-640, 260)
        ax.set_aspect("equal")
        ax.set_title(label, fontsize=11)
        ax.set_xlabel("mm"); ax.set_ylabel("height above the arm plane, mm")
    f = a.by_fea(c)["leg_bending_nm"]
    ax = axes[0]
    for n, where in (("leg_front_left_guide", 180), ("leg_rear_left_guide", -180)):
        side = 1 if where > 0 else -1
        ax.annotate(f"{f[n]['hub']:.0f} N m\nat the hub", (where, -30), (where + side * 130, -110), fontsize=10, ha="center", arrowprops={"arrowstyle": "->"})
        ax.annotate(f"{f[n]['foot']:.0f} N m\nat the foot", (where, -515), (where + side * 140, -430), fontsize=10, ha="center", arrowprops={"arrowstyle": "->"})
        load = a.cases[c]["applied"][0]["force_n"]
        ax.annotate("", (where - 90, -585), (where, -585), arrowprops={"arrowstyle": "-|>", "color": "crimson", "lw": 2})
        ax.text(where - 45, -620, f"{abs(load[0]):.0f} N drag", color="crimson", ha="center", fontsize=10)
    bar = fig.colorbar(plt.cm.ScalarMappable(norm, cmap), cax=fig.add_axes([0.925, 0.15, 0.013, 0.65]), extend="max")
    bar.set_label("tube demand / capacity with the 1.5 safety factor: above 1 fails")
    fig.suptitle(f"Legs in the {a.cases[c]['name'].replace('_', ' ')}: movement drawn {grow:g} times too large, dashed = unloaded", fontsize=14, fontweight="bold")
    fig.savefig(path, dpi=110)
    plt.close(fig)


# ================================================================ report

WORDS = {"yield": "yield", "axial_tensile": "stretching", "axial_compressive": "squashing", "shear": "shear", "combined": "combined"}
FLIGHT = ("hover", "gust", "full_thrust", "yaw_and_pitch", "motor_failure", "motor_failure_peak")


def load_model(work, name):
    import pickle
    with open(work / f"{name}.pkl", "rb") as f:
        return pickle.load(f)


def by_case(a, strengths):
    """Worst reserve factor of each family in each case: {(family, case): (factor, part, entry)}."""
    out = {}
    for (part, c), entries in strengths.items():
        for e in entries:
            k = (family(part), c)
            f = reserve(a, e)
            if f < out.get(k, (math.inf,))[0]:
                out[k] = (f, part, e)
    return out


def bearing_rows(a, bolts):
    """Worst bearing (bolt pressing sideways on its hole) by family."""
    thick, worst = thickness_table(a), {}
    for number, (_, _, bearing) in bolts.items():
        dia = a.fast[a.info["bolts"][number]["size"].split()[0]]["diameter"]
        for part, f in bearing.items():
            strength = bearing_strength(a, part) if a.of[part]["structural"] else None
            if strength is None or part not in thick:
                continue
            c = int(np.argmax(f))
            if f[c] <= 0:
                continue
            value = f[c] / (dia * thick[part])
            rf = strength / (a.factor * value)
            if rf < worst.get(family(part), (math.inf,))[0]:
                worst[family(part)] = (rf, part, a.cases[c]["name"], value, strength, f[c], number)
    return worst


def hand_brace(a, c, leg):
    """Brace force if the leg were a pin-jointed strut: moment of the foot force about the lower ring over the brace's distance from it."""
    sign = np.array([1 if "front" in leg else -1, 1 if "left" in leg else -1])
    f = sum((np.array(l["force_n"]) for l in a.cases[c]["applied"] if "foot" in l["what"] and np.sign(l["at_mm"][0]) == sign[0] and np.sign(l["at_mm"][1]) == sign[1]), np.zeros(3))
    if not f.any():
        return 0.0
    ring = a.model.x[a.at[f"leg_{leg}_guide:lower"]]
    foot = np.array([sign[0] * 180.0, sign[1] * 330.0, -551.0])
    t = a.tubes[f"leg_{leg}_brace"]
    p, q = a.model.x[t["nodes"][0]], a.model.x[t["nodes"][-1]]
    e = (q - p) / np.linalg.norm(q - p)
    return abs(np.cross(foot - ring, f)[0]) / abs(np.cross(p - ring, e)[0])


def report(work):
    import matplotlib
    matplotlib.use("Agg")
    a, low = load_model(work, "fine"), load_model(work, "coarse")
    if not (work / "validation.json").exists():
        (work / "validation.json").write_text(json.dumps(validate(work)))
    validation = json.loads((work / "validation.json").read_text())
    names = [c["name"] for c in a.cases]
    at = {n: i for i, n in enumerate(names)}
    fine, coarse, bolts = a.strengths(), low.strengths(), a.bolt_forces()
    count = [sum(len(p.els) for p in q.model.parts.values()) + len(q.model.beams) for q in (low, a)]
    others = {n: load_model(work, n) for n in ("grip", "soft", "faces", "filled")}
    side = {n: by_case(q, q.strengths()) for n, q in others.items()}
    base, table = by_case(low, coarse), by_case(a, fine)
    cases = range(len(names))
    families = sorted({k[0] for k in table}, key=lambda f: min(table[f, c][0] for c in cases if (f, c) in table))
    worst = {f: min(((table[f, c][0], c) for c in cases if (f, c) in table)) for f in families}
    comparisons = {n: {f: {names[c]: round(side[n][f, c][0], 3) for c in cases if (f, c) in side[n] and math.isfinite(side[n][f, c][0])} for f in families} for n in side}
    data = write_json(a, fine, coarse, bolts, count, {"validation": validation, "comparison_reserve_factors_coarse": comparisons})
    nice = lambda n: n.replace("_", " ")  # noqa: E731
    lines = []
    out = lines.append

    def tab(head, rows):
        out("| " + " | ".join(head) + " |")
        out("|" + "---|" * len(head))
        lines.extend("| " + " | ".join(str(v) for v in r) + " |" for r in rows)
        out("")

    num = lambda v: f"{v:.2f}" if v < 10 else "over 10"  # noqa: E731
    text = narrative(a, table, base, side, worst, at, fine)
    out("# Rev 5 stress test of the aircraft as drawn\n")
    out("Generated by `cad/rev5/fea.py`; do not edit. Nothing in the design was changed. MPa = N/mm2. Reserve factor = allowable / (1.5 x stress): **below 1.00 fails**.\n")
    lines.extend(text["result"])
    out("\n## Worst stress in each kind of part, worst first\n")
    rows = []
    for f in families:
        rf, c = worst[f]
        if not math.isfinite(rf):
            continue
        _, part, e = table[f, c]
        if e["kind"] == "combined":
            st = e["state_mpa"]
            stress, allow = f"{st[0]:.0f} / {st[1]:.0f} / {st[2]:.0f}", "index 1"
        else:
            stress, allow = f"{e['stress_mpa']:.0f}", f"{a.allowables(e['material'])[e['kind']]:.0f}"
        flight = min(table[f, c][0] for c in cases if names[c] in FLIGHT and (f, c) in table)
        rows.append((f, f"`{part}`", nice(names[c]), WORDS[e["kind"]], stress, allow, f"**{num(rf)}**" if rf < 1 else num(rf), f"**{num(flight)}**" if flight < 1 else num(flight)))
    tab(("Part", "Worst one", "Case", "Check", "Stress MPa", "Allowable MPa", "Reserve factor", "Worst in flight"), rows)
    out("*Combined* lists stress along x / along y / shear in the plate axes (for tubes: lengthways / 0 / shear); the check adds the squares of the three ratios and needs at most 1. "
        "*Worst in flight* is the lowest reserve factor in hover, gust, full thrust, yaw and pitch, motor failure and its brief peak. Arm and leg tubes: hoop stress is not in this table, see the limits below.\n")
    out("## Reserve factor in every case\n")
    short = {"hover": "hover", "gust": "gust", "full_thrust": "full thrust", "yaw_and_pitch": "yaw+pitch", "motor_failure": "motor out", "motor_failure_peak": "motor out peak", "hard_landing_level": "land level",
             "hard_landing_one_side": "land one side", "hard_landing_forward": "land forward", "parachute_opening": "chute opens", "parachute_landing": "chute lands", "handling_two_tips": "lift by tips"}
    tab(("Part", *[short[n] for n in names]), [(f, *[(f"**{table[f, c][0]:.2f}**" if table[f, c][0] < 1 else num(table[f, c][0])) if (f, c) in table else "-" for c in cases])
                                                for f in families if worst[f][0] < 2])
    out("Parts not listed stay above 2 in every case.\n")
    out("## Bolts and bolt holes\n")
    seen = {}
    for number, (t, v, _) in bolts.items():
        b = a.info["bolts"][number]
        rf = [bolt_reserve(a, number, t[c], v[c]) for c in cases]
        c = int(np.argmin(rf))
        use = b["use"] or {"brace": "brace bracket, through the hub", "cradl": "battery cradle, through the hub", "paylo": "payload rail, through the hub", "parac": "parachute can, through the hub"}.get(b["through"][0][:5], "")
        use = {"arm": "arm clamp, through the hub", "web": "side plate screws", "lug": "parachute lug, through the hub", "leg_ring": "leg ring to hub plate", "brace_pin": "brace pins", "leg_cap": "leg cap cross bolt",
               "strap": "strap screws", "payload": "payload sensor screws", "equipment": "equipment and trays", "hatch": "hatch screws"}.get(use, use)
        if not use:
            other = next((q for q in b["through"] if not q.startswith(("hub_plate", "spacer"))), "")
            use = {"brace_": "brace bracket, through the hub", "cradle": "battery cradle, through the hub", "payloa": "payload rail, through the hub", "parach": "parachute can, through the hub"}.get(other[:6], other)
        if math.isfinite(rf[c]) and rf[c] < seen.get(use, (math.inf,))[0]:
            seen[use] = (rf[c], b, names[c], t[c], v[c], number)
    tab(("Bolts", "Size", "Case", "Pull N", "Shear N", "Reserve factor"),
        [(u, f"{r[1]['size'].upper()} {r[1]['grade']}", nice(r[2]), f"{r[3]:.0f}", f"{r[4]:.0f}", f"**{num(r[0])}**" if r[0] < 1 else num(r[0])) for u, r in sorted(seen.items(), key=lambda x: x[1][0]) if r[0] < 10])
    out("Bolts are checked as if friction carried nothing. Bearing is the bolt pressing sideways on its hole, force / (diameter x thickness):\n")
    bear = bearing_rows(a, bolts)
    tab(("Hole in", "Case", "Force N", "Bearing MPa", "Allowable MPa", "Reserve factor"),
        [(f, nice(r[2]), f"{r[5]:.0f}", f"{r[3]:.0f}", f"{r[4]:.0f}", f"**{num(r[0])}**" if r[0] < 1 else num(r[0])) for f, r in sorted(bear.items(), key=lambda x: x[1][0]) if r[0] < 5])
    out("## Hand calculation beside the model\n")
    rows = []
    pick = {"arm_root_moment_nm": "Arm bending moment at the outer clamp face, N m: loads outside the clamp x distance", "clamp_couple_n": "Force on the inner clamp, N: M / 146 mm",
            "plate_chord_n": "Force along one hub plate between the clamps, N: M / 51 mm"}
    for case in ("full_thrust", "handling_two_tips", "hard_landing_forward"):
        c = at[case]
        hand, got = hand_values(a, c), a.by_fea(c)
        for k, label in pick.items():
            n = max(hand["arm_root_moment_nm"], key=hand["arm_root_moment_nm"].get)
            rows.append((label, f"{nice(case)}, arm {n.split('_')[1]}", f"{hand[k][n]:.0f}", f"{got[k][n]:.0f}", f"{100 * (got[k][n] / hand[k][n] - 1):+.0f}%"))
    for case in ("hard_landing_level", "hard_landing_one_side", "hard_landing_forward"):
        got = a.by_fea(at[case])["brace_force_n"]["leg_front_left_brace"]
        rows.append(("Brace force, N: foot force about the lower ring / distance to the brace", f"{nice(case)}, front left", f"{hand_brace(a, at[case], 'front_left'):.0f}", f"{got:.0f}", "see below"))
    c = at["hard_landing_forward"]
    drag = abs(a.cases[c]["applied"][0]["force_n"][0])
    ring_z = a.model.x[a.at["leg_front_left_guide:lower"]][2]
    foot_z = a.model.x[a.at["leg_front_left_plunger:foot"]][2]
    f = a.by_fea(c)["leg_bending_nm"]["leg_front_left_guide"]
    rows.append(("Leg bending front to back, N m: drag x height, hub plus foot", "hard landing forward, front left", f"{drag * (ring_z - foot_z) / 1000:.0f}", f"{f['hub'] + f['foot']:.0f}", f"{100 * ((f['hub'] + f['foot']) / (drag * (ring_z - foot_z) / 1000) - 1):+.0f}%"))
    tab(("Quantity and hand formula", "Where", "By hand", "Model", "Difference"), rows)
    lines.extend(text["hand"])
    out("\n## Is the model itself sound?\n")
    out("Known-answer problems, and CalculiX (an independent program) on the same meshes:\n")
    tab(("Check", "This program", "Expected", "Difference"), [(v["what"], f"{v['got']:.4g}", f"{v['expected']:.4g}", f"{100 * (v['got'] / v['expected'] - 1):+.2f}%") for v in validation])
    react = np.abs(a.model.reactions).sum(0)
    applied = [sum(np.abs(l["force_n"]).sum() for l in case["applied"]) for case in a.cases]
    out(f"Balance: the six restraints together carry at most {react.max():.1e} N, against {min(applied):.0f} N or more applied. Modelled mass {-a.model.inertia_matrix[0, 0]:.3f} kg against {a.mass['worst_case_kg']:.3f} kg in mass.json.\n")
    out(f"Mesh: {count[0]:,} elements, then {count[1]:,} ({count[1] / count[0]:.1f} times). Governing values of the parts below a reserve factor of 2:\n")
    rows = []
    for f in families:
        rf, c = worst[f]
        if rf < 2:
            _, part, e = table[f, c]
            other = next(x for x in coarse[part, c] if x["kind"] == e["kind"])
            r2 = reserve(a, other)
            rows.append((f, nice(names[c]), WORDS[e["kind"]], f"{r2:.2f}", f"{rf:.2f}", f"{100 * (r2 / rf - 1):+.0f}%"))
    tab(("Part", "Case", "Check", "Coarse mesh", "Finer mesh", "Stress change"), rows)
    out("## What the assumptions are worth\n")
    out("Worst reserve factor on the coarse mesh when one assumption is changed. If a verdict changes along a row, that part needs a better model or a test before it is believed.\n")
    show = [f for f in families if worst[f][0] < 1.3]
    w = lambda t, f: min(t[f, c][0] for c in cases if (f, c) in t)  # noqa: E731
    tab(("Part", "As reported", "Clamp friction passes bending", "Bolts flexible sideways (Huth)", "Faces glued together", "Lightening holes closed"),
        [(f, *[f"**{w(t, f):.2f}**" if w(t, f) < 1 else num(w(t, f)) for t in (base, side["grip"], side["soft"], side["faces"], side["filled"])]) for f in show])
    lines.extend(text["assumptions"])
    lines.extend(text["limits"])
    (OUT / "stress.md").write_text("\n".join(lines).rstrip().replace("| -0% |", "| 0% |").replace("| +0% |", "| 0% |") + "\n")
    pictures = [("hub_plate_lower", "Lower hub plate", "stress_hub_lower.png"), ("hub_plate_upper", "Upper hub plate", "stress_hub_upper.png")]
    for name, label, file in pictures:
        rf, c = min((min(reserve(a, e) for e in fine[name, c]), c) for c in cases)
        draw_plate(a, name, label, c, min(fine[name, c], key=lambda e: reserve(a, e)), OUT / file)
    rf, c, part = min((table[f, c][0], c, table[f, c][1]) for f in ("arm side plates", "arm clamp blocks") for c in cases)
    draw_arm_root(a, "_".join(part.split("_")[:2]) + "_tube", c, OUT / "stress_arm_root.png")
    draw_legs(a, at["hard_landing_forward"], OUT / "stress_legs_forward.png")
    return data


def narrative(a, table, base, side, worst, at, fine):
    """The written parts of stress.md. Every number comes from the results."""
    T = lambda f, case: table[f, at[case]][0]  # noqa: E731
    low, up = "lower hub plate", "upper hub plate"
    fails = [f for f, (rf, _) in worst.items() if rf < 1]
    flight = [f for f in fails if min(table[f, at[n]][0] for n in FLIGHT) < 1]
    every = [f for f in fails if all(min(side[n][f, c][0] for c in range(len(a.cases)) if (f, c) in side[n]) < 1 for n in side)]
    c1 = at["hard_landing_one_side"]
    e = min(fine["hub_plate_lower", c1], key=lambda e: reserve(a, e))
    p = a.model.parts["hub_plate_lower"]
    i = int(np.argmin(np.linalg.norm(p.x - e["at_mm"], axis=1)))
    st = p.stress(a.model.u["hub_plate_lower"][:, c1])[i]
    stretch, bend = np.abs(st.mean(0)).max(), np.abs(st[0] - st[1]).max() / 2
    alone = {k["kind"]: reserve(a, k) for k in fine["hub_plate_lower", at["full_thrust"]]}
    cf = at["hard_landing_forward"]
    leg = a.by_fea(cf)["leg_bending_nm"]["leg_front_left_guide"]
    push = max(abs(a.model.beam_forces(b)[k, 0, cf]) for n, t in a.tubes.items() if n.endswith("honeycomb") for b in t["beams"] for k in (0, 1))
    crush = load_json("outputs/rev5/structure.json")["runs"][0]["gear"]["crush_force_n"] * a.search["sampled"]["crush_strength_factor"]["range"][1]
    ring = max(float(np.linalg.norm(a.model.force[f"leg_{q}_ring_lower"][0, :2, c])) for q in ("front_left", "front_right", "rear_left", "rear_right") for c in (c1, cf))
    r_mean, wall = 19.25, 1.5
    hoop = 6 * a.search["ring_moment_factor"] * ring / (5 + 1.56 * math.sqrt(r_mean * wall)) * r_mean / wall ** 2
    bolts = a.sd["bolts"]["m3"]
    grip = 2 * a.search["sampled"]["clamp_friction"]["value"] * bolts["12.9"][0] * 1000 * 0.7 * (1 - a.search["sampled"]["preload_loss_fraction"]["value"])
    drop = {f: (min(base[f, c][0] for c in range(12)), min(side["filled"][f, c][0] for c in range(12))) for f in (low, up)}
    chute = base[low, at["parachute_opening"]][0], side["filled"][low, at["parachute_opening"]][0]
    result = [
        "## Result\n",
        f"**The aircraft as drawn does not pass.** {len(fails)} of the {len(worst)} kinds of part fall below a reserve factor of 1 in at least one case. The worst is the lower hub plate at {worst[low][0]:.2f} in the one-sided hard landing: "
        f"it is asked for about {1 / worst[low][0]:.0f} times what it can safely carry.\n",
        f"- **Landing and parachute:** both hub plates, the arm side plates, the leg rings and several spacers fail in every landing case.",
        f"- **Handling (lifted by two arm tips):** both hub plates fail ({T(low, 'handling_two_tips'):.2f} and {T(up, 'handling_two_tips'):.2f}).",
        f"- **Flight:** hover ({T(low, 'hover'):.2f}) and gust ({T(low, 'gust'):.2f}) pass. Full thrust ({T(low, 'full_thrust'):.2f}) and the brief peak after a motor failure ({T(low, 'motor_failure_peak'):.2f}) fail. "
        f"Steady flight after a motor failure is just short ({T(low, 'motor_failure'):.2f}). Below 1 somewhere in flight: {'; '.join(flight)}.",
        f"- **What passes everywhere:** the arm tubes ({worst['arm tubes'][0]:.2f}), the sliding leg tubes ({worst['leg sliding tubes'][0]:.2f}), the braces and the ground tubes. The tubes are sound; the joints and plates between them are not.\n",
        "![Lower hub plate](stress_hub_lower.png)\n",
        "![Upper hub plate](stress_hub_upper.png)\n",
        "## What was modelled and how\n",
        "One linear model of the whole aircraft takes all 12 cases of `loads.json`. Think of it as a frame analysis in which the joints and plates are meshed in full:\n",
        "- **Hub plates, arm side plates, payload adapter, hatch:** thin plate elements (they bend and stretch), cut from the CAD at mid-thickness, with every hole.",
        "- **Clamp blocks, leg rings, collars, feet, caps, pistons, bushes, brackets, cradles, rails, lugs, trays:** solid elements from the CAD shapes.",
        "- **Arm tubes, leg tubes, braces, ground tubes, spacers:** beams. Parachute feet, payload spacers and battery straps: force over area.",
        "- **Bolts:** stiff connectors at the real holes, one per bolt, tied to the clamped circle under the head. Parts pull and push on each other only there. No bolt carries twist about its own axis, which only friction under the head could resist. Glued joints share all forces over the glued face.",
        f"- **Arm clamps:** each half block pushes on the tube in three directions. Friction is not trusted to carry bending as well: that would need up to three times the roughly {grip:.0f} N one half block can grip.",
        "- **Legs:** the guide tube is glued to the lower ring and only touches the upper ring, as drawn. The sliding tube bears on the piston and the bush; the honeycomb carries its push.",
        "- **Weights:** every item in `mass.json`, at its own place and scaled to the worst-case 50.95 kg, is thrown against the acceleration of the case. Nothing holds the aircraft: six restraints stop it drifting and carry practically nothing.",
        "- **Peaks:** at bolt holes and sharp inside corners the calculated value grows without limit as the mesh gets finer. There the stress is read one thickness (or one bolt diameter, if less) away. The highest value anywhere is also in `stress.json`.",
        "- **Assumed because no data exist:** plate stiffness 43,900 MPa (the Toray sheet gives none), plate fibres along the aircraft's x and y axes, the arm tube's shear stiffness for the leg tubes, 2,000 MPa for the printed trays.\n",
        "Left out: the cover and the glued plugs inside the arm tubes (their weight is in). Electronics, batteries, payload and parachute can are weights, not stiffeners.\n"]
    hand = [
        "**Arm moment and clamp force agree with hand statics to about 1%.** The other two rows are meant to disagree, and why is the main finding:\n",
        "- **Plate chord force.** The sizing assumed the two hub plates work like the flanges of a deep beam, 51 mm apart, with the side plates as the web. As drawn the side plates are screwed only to the clamp blocks, by one small screw at each corner, and not to the hub plates. "
        "The flanges are therefore hardly connected to the web. Only a quarter to a half of the expected chord force appears, and the rest of the moment goes through the 3 mm plates as bending, where they are weak.",
        "- **Brace force.** The hand value treats the leg as pinned at the hub. The guide tube is really held by two rings, so it resists bending itself and takes roughly half the load off the brace.\n",
        "## What fails and why\n",
        f"1. **Hub plates at the legs (landing).** A leg pushes up with about 1.1 to 1.2 kN. Only the lower ring is glued to it, so all of that enters the lower plate, through four small bolts, and must travel sideways to the arms by bending a 3 mm sheet. At the worst point bending is {bend:.0f} MPa and stretching only {stretch:.0f} MPa. "
        "It is like standing a column on a thin slab with no beam under it.",
        f"2. **Hub plates at the arm clamps (full thrust, handling).** The moment described above. This does not depend on the severe combined check: at full thrust the lower plate also fails on squashing alone ({alone['axial_compressive']:.2f}) and on stretching alone ({alone['axial_tensile']:.2f}).",
        "3. **Arm side plates.** The half blocks rock, and the 1 mm sheet is bent at its screws. The screws also overload the holes sideways.",
        "4. **Spacers between the plates.** The two plates try to slide past each other. The thin spacers are the only thing stopping them, so they bend like short posts and yield. They were never meant for this.",
        f"5. **Leg rings and their bolts.** The four bolts sit on one side of the ring, within 5 mm of the edge of the leg hole, and fight each other: up to {max(v[1].max() for k, v in a.bolt_forces().items() if a.info['bolts'][k]['use'] == 'leg_ring'):.0f} N in one M4.",
        f"6. **Leg feet (forward landing only).** {T('leg feet', 'hard_landing_forward'):.2f} with drag against {T('leg feet', 'hard_landing_level'):.2f} without.\n",
        "![Arm root](stress_arm_root.png)\n",
        "### Does the missing front-to-back bracing matter?\n",
        f"**Yes, but fixing it alone would not save the hub.** The drag of 566 N per foot has no brace in that direction, so each leg works as a post fixed top and bottom: {leg['hub']:.0f} N m at the hub and {leg['foot']:.0f} N m at the foot, the latter only because the ground tube ties front and rear legs together. "
        f"The tubes nearly survive it (guide tube {T('leg guide tubes', 'hard_landing_forward'):.2f}, sliding tube {T('leg sliding tubes', 'hard_landing_forward'):.2f}). The feet do not ({T('leg feet', 'hard_landing_forward'):.2f}), and the rings pass the moment into the hub plates. "
        f"But the lower plate already fails in a level landing with no drag at all ({T(low, 'hard_landing_level'):.2f} against {T(low, 'hard_landing_forward'):.2f} with drag). The hub comes first, the bracing second.\n",
        "![Legs in the forward landing](stress_legs_forward.png)\n",
        "### Do the lightening holes matter?\n",
        f"**They make things worse but are not the cause.** With every lightening hole closed (same mesh size) the worst reserve factor of the lower plate goes from {drop[low][0]:.2f} to {drop[low][1]:.2f}, and of the upper plate from {drop[up][0]:.2f} to {drop[up][1]:.2f}, within the accuracy of the mesh. "
        f"The clearest effect is under the parachute: lower plate {chute[0]:.2f} with holes, {chute[1]:.2f} without. The worst points are at bolts, not at the holes. Solid plates still fail.\n"]
    assumptions = [
        f"These fail whichever assumption is used: {'; '.join(every)}. Real faces can only push, so gluing them is more than real joints can do; the truth should lie between the first and the *faces glued* column.\n"]
    limits = [
        "## What this analysis cannot show\n",
        "- **It is linear.** A reserve factor of 0.1 does not predict a stress of ten times the strength: the part would crack or yield first and the load would move. It means *redesign*, not *how it breaks*.",
        f"- **Tube walls being crushed locally.** Beams cannot show it, so no hoop stress is given. A rough ring formula, with the sizing's moment factor for a clamp, gives about {hoop:.0f} MPa in the leg guide tube at the lower ring ({ring:.0f} N sideways on a 5 mm ring, no plug inside) against 320 MPa. "
        "That formula was not made for a glued ring and may be several times too high, but it is a warning: this place needs its own detailed model or a plug.",
        "- **Bolt tightness, slipping, glue strength, loosening and fatigue** stay with the hand checks in `structure.md`.",
        "- **Edges of the side plates resting on the hub plates** are ignored. They could push, which would help a little.",
        f"- **The honeycomb limit in the forward landing.** The load case puts equal upward force on all four feet, but the drag also pushes some legs harder: up to {push:.0f} N in the model against the {crush:.0f} N at which the honeycomb crushes. A real leg would shorten first and the force would move to the others.",
        "- **Legs are at full length, as drawn.** That is the start of the crush, with the longest lever arm.",
        "- **Buckling, ply-by-ply failure and pulling a bolt through the carbon** are not checked.",
        "- **The strengths are not confirmed.** The plate's shear strength is for a single ply, measured hot and wet, and its tension and compression values already include a hole. Both make the plate checks cautious. On landing the hub plates fail by far more than that caution; at full thrust a tested plate strength could narrow the gap.",
        "- **The aircraft is too heavy.** The loads use the 50.95 kg measured from the CAD, not the 47 kg limit. At 47 kg the cases that grow with weight would be about 8% better: the plates would then just pass steady flight after a motor failure, but full thrust, handling and every landing would still fail.",
        "- **Mesh.** The parts whose stress changes by more than 5% between the two meshes are in the mesh table; their values are good to roughly the change shown.\n",
        "## What to change first\n",
        "Not analysed yet, in this order:\n",
        "1. **Make the hub a real box.** Bend a flange on the top and bottom of each arm side plate and bolt it to both hub plates along its length, so the plates carry stretching and squashing instead of bending.",
        "2. **Hold each leg by both plates.** Replace the two thin rings with one block that fills the 48 mm gap, clamps the leg and bolts through both plates, placed next to an arm side plate so the load has a direct path.",
        "3. **Then size again:** plate thickness, side plate thickness and front-to-back bracing. Thickening the plates first would cost weight to hide a missing load path."]
    return {"result": result, "hand": hand, "assumptions": assumptions, "limits": limits}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--report", action="store_true", help="only rewrite the outputs from the solved models in --work")
    ap.add_argument("--work", type=Path, default=Path(os.environ.get("TMPDIR", "/tmp")) / "hexa_fea")
    args = ap.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    if args.validate:
        (args.work / "validation.json").write_text(json.dumps(validate(args.work)))
    else:
        if not args.report:
            run(args.work)
        report(args.work)
