#!/usr/bin/env python3
"""
Shared Rev 4 Engineering Utilities:
  - Self-contained executive HTML presentation builder (base64 PNG + inline SVG)
  - 3D Lambert-shaded FreeCAD tessellation renderer
  - Atomic checkpoint updater for outputs/loop_progress.json
  - Standard CSV BOM writer & Boolean interference checker helpers
"""

from __future__ import annotations

import base64
import csv
import html
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_cache")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

ROOT = Path(__file__).resolve().parents[2]
OUT_REV4 = ROOT / "outputs" / "rev4"
PRES_DIR = ROOT / "outputs" / "presentations"
SUBASM_DIR = ROOT / "cad" / "subassemblies"
FEM_REV4 = ROOT / "cad" / "fem_rev4"
PROGRESS_FILE = ROOT / "outputs" / "loop_progress.json"

for d in (OUT_REV4, PRES_DIR, SUBASM_DIR, FEM_REV4):
    d.mkdir(parents=True, exist_ok=True)


def write_bom_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fieldnames = [
        "part_number",
        "name",
        "subsystem",
        "qty",
        "material",
        "unit_mass_g",
        "total_mass_g",
        "fastener_spec",
        "torque_nm",
        "loctite_adhesive",
        "notes",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fieldnames})


def update_loop_progress(
    pillar: str,
    status: str,
    metrics: dict[str, Any],
    gates: dict[str, bool],
    artifacts: list[str],
    iterations: int = 1,
    notes: str = "",
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "project": "Hexa-X 40kg Digital Twin — Rev 4 Master Closed-Loop Engineering",
        "updated_utc": "",
        "pillars": {},
    }
    if PROGRESS_FILE.exists():
        try:
            data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    data["updated_utc"] = datetime.now(timezone.utc).isoformat()
    passed = sum(1 for v in gates.values() if v)
    total = len(gates)
    data.setdefault("pillars", {})[pillar] = {
        "status": status,
        "gates_passed": passed,
        "gates_total": total,
        "all_gates_pass": passed == total and total > 0,
        "iterations": iterations,
        "metrics": metrics,
        "gates": gates,
        "artifacts": artifacts,
        "notes": notes,
    }
    tmp = PROGRESS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(PROGRESS_FILE)
    return data


def _img_to_data_uri(path: Path) -> str:
    if not path.exists():
        return ""
    ext = path.suffix.lower().lstrip(".")
    mime = "image/png" if ext == "png" else ("image/svg+xml" if ext == "svg" else "image/jpeg")
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _read_svg_inline(path: Path) -> str:
    if not path.exists():
        return f"<p class='muted'>Missing SVG: {html.escape(str(path))}</p>"
    txt = path.read_text(encoding="utf-8")
    idx = txt.find("<svg")
    return txt[idx:] if idx >= 0 else txt


def shape_to_tris_np(shape: Any, lin_defl_mm: float = 3.5) -> np.ndarray:
    solids = shape.Solids if getattr(shape, "Solids", None) else [shape]
    chunks = []
    for sol in solids:
        pts, facets = sol.tessellate(lin_defl_mm)
        if not facets:
            continue
        arr = np.array([[p.x, p.y, p.z] for p in pts], dtype=float)
        idx = np.array(facets, dtype=int)
        chunks.append(arr[idx])
    return np.concatenate(chunks, axis=0) if chunks else np.zeros((0, 3, 3))


def shaded_colors(
    tris: np.ndarray,
    base_rgb: tuple[float, float, float],
    alpha: float = 1.0,
    light_dir: np.ndarray | None = None,
) -> np.ndarray:
    if light_dir is None:
        light_dir = np.array([0.55, -0.45, 0.70])
        light_dir /= np.linalg.norm(light_dir)
    v1 = tris[:, 1, :] - tris[:, 0, :]
    v2 = tris[:, 2, :] - tris[:, 0, :]
    n = np.cross(v1, v2)
    nl = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, np.maximum(nl, 1e-9))
    lam = np.abs(n @ light_dir)
    intensity = 0.40 + 0.60 * lam
    cols = np.clip(intensity[:, None] * np.array(base_rgb)[None, :], 0.0, 1.0)
    a = np.full((len(tris), 1), alpha)
    return np.hstack([cols, a])


def render_freecad_view(
    items: list[tuple[str, Any, tuple[float, float, float], float]],
    out_path: Path,
    title: str,
    xlim: tuple[float, float],
    ylim: tuple[float, float],
    zlim: tuple[float, float],
    elev: float = 22.0,
    azim: float = -48.0,
    figsize: tuple[float, float] = (9.6, 6.8),
    dpi: int = 160,
    lin_defl_mm: float = 2.5,
    extra_lines: list[tuple[list[float], list[float], list[float], str, str, float]] | None = None,
) -> Path:
    light = np.array([0.55, -0.45, 0.70])
    light /= np.linalg.norm(light)
    fig = plt.figure(figsize=figsize, dpi=dpi)
    ax = fig.add_subplot(111, projection="3d")
    fig.patch.set_facecolor("#f8fafc")
    ax.set_facecolor("#f8fafc")
    for lbl, shp, rgb, alpha in items:
        defl = lin_defl_mm * 2.5 if "Prop_" in lbl else lin_defl_mm
        tris = shape_to_tris_np(shp, defl)
        if len(tris) == 0:
            continue
        col = shaded_colors(tris, rgb, alpha=alpha, light_dir=light)
        poly = Poly3DCollection(tris, facecolors=col, edgecolors="none", linewidths=0.0)
        ax.add_collection3d(poly)
    if extra_lines:
        for xs, ys, zs, color, ls, lw in extra_lines:
            ax.plot(xs, ys, zs, color=color, linestyle=ls, linewidth=lw)
    dx = max(1.0, xlim[1] - xlim[0])
    dy = max(1.0, ylim[1] - ylim[0])
    dz = max(1.0, zlim[1] - zlim[0])
    m = max(dx, dy, dz)
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.set_zlim(*zlim)
    ax.set_box_aspect([dx / m, dy / m, dz / m])
    ax.view_init(elev=elev, azim=azim)
    ax.set_xlabel("X (mm, Fwd)", fontsize=9)
    ax.set_ylabel("Y (mm, Left)", fontsize=9)
    ax.set_zlabel("Z (mm, Up)", fontsize=9)
    ax.tick_params(labelsize=8)
    ax.set_title(title, fontsize=11.0, fontweight="bold", color="#0f172a", pad=12)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_path, dpi=dpi)
    plt.close(fig)
    return out_path


def build_pillar_html(
    pillar_id: str,
    title: str,
    subtitle: str,
    kpis: list[tuple[str, str, str]],
    images: list[tuple[str, Path, str]],
    svgs: list[tuple[str, Path, str]],
    tables: list[tuple[str, list[str], list[list[str]]]],
    gates: dict[str, tuple[bool, str, str]],
    math_notes: list[str],
    nav_links: list[tuple[str, str]] | None = None,
    out_path: Path | None = None,
    iteration_log: list[str] | None = None,
) -> Path:
    if out_path is None:
        out_path = PRES_DIR / f"pillar_{pillar_id}_review.html"
    if nav_links is None:
        nav_links = [
            ("A: Propulsion", "pillar_A_review.html"),
            ("B: Power", "pillar_B_review.html"),
            ("C: Avionics", "pillar_C_review.html"),
            ("D: Master CAD", "pillar_D_review.html"),
            ("E: CFD/FSI", "pillar_E_review.html"),
            ("F: Modal/Crash", "pillar_F_review.html"),
            ("G: Colab G4", "pillar_G_master_review.html"),
        ]

    n_pass = sum(1 for ok, _, _ in gates.values() if ok)
    n_tot = len(gates)
    badge_cls = "badge-pass" if n_pass == n_tot else "badge-fail"
    badge_txt = f"{n_pass}/{n_tot} GATES PASS" if n_pass == n_tot else f"{n_pass}/{n_tot} PASS — REVIEW"

    nav_html = "".join(
        f'<a href="{html.escape(href)}" class="{"active" if f"pillar_{pillar_id}_" in href else ""}">{html.escape(lbl)}</a>'
        for lbl, href in nav_links
    )
    kpi_html = "".join(
        f'<div class="kpi"><div class="kpi-label">{html.escape(lbl)}</div>'
        f'<div class="kpi-val">{html.escape(val)}</div>'
        f'<div class="kpi-sub">{html.escape(sub)}</div></div>'
        for lbl, val, sub in kpis
    )

    img_html = ""
    if images:
        cards = []
        for cap, pth, desc in images:
            uri = _img_to_data_uri(pth)
            if not uri:
                continue
            cards.append(
                f'<div class="media-card">'
                f'<div class="media-title">{html.escape(cap)}</div>'
                f'<img src="{uri}" alt="{html.escape(cap)}" />'
                f'<div class="media-desc">{html.escape(desc)}</div></div>'
            )
        img_html = f'<section><h2>3D FreeCAD Renders &amp; Inspection Views</h2><div class="grid-2">{"".join(cards)}</div></section>'

    svg_html = ""
    if svgs:
        cards = []
        for cap, pth, desc in svgs:
            inline = _read_svg_inline(pth)
            cards.append(
                f'<div class="media-card svg-card">'
                f'<div class="media-title">{html.escape(cap)}</div>'
                f'<div class="svg-wrap">{inline}</div>'
                f'<div class="media-desc">{html.escape(desc)}</div></div>'
            )
        svg_html = f'<section><h2>Engineering Schematics &amp; Quantitative Plots</h2><div class="stack">{"".join(cards)}</div></section>'

    table_html = ""
    for ttitle, headers, rows in tables:
        ths = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
        trs = "".join(
            "<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>"
            for r in rows
        )
        table_html += (
            f'<div class="card"><h3>{html.escape(ttitle)}</h3>'
            f'<div class="table-wrap"><table><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table></div></div>'
        )
    if table_html:
        table_html = f"<section><h2>Data Tables, Mass/Power Rollup &amp; Fastener BOM</h2>{table_html}</section>"

    gate_rows = "".join(
        f'<tr><td class="mono">{html.escape(gk)}</td>'
        f'<td>{html.escape(actual)}</td>'
        f'<td>{html.escape(target)}</td>'
        f'<td><span class="pill {"pill-pass" if ok else "pill-fail"}">{"PASS" if ok else "FAIL"}</span></td></tr>'
        for gk, (ok, actual, target) in gates.items()
    )

    notes_li = "".join(f"<li>{html.escape(n)}</li>" for n in math_notes)
    iter_html = ""
    if iteration_log:
        items_li = "".join(f"<li>{html.escape(x)}</li>" for x in iteration_log)
        iter_html = f'<div class="card"><h3>Closed-Loop Iteration Log</h3><ul>{items_li}</ul></div>'

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    doc_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Rev 4 Hexa-X — Pillar {html.escape(pillar_id)}: {html.escape(title)}</title>
<style>
  :root {{
    --navy:#0f172a; --navy-2:#1e293b; --slate:#334155; --muted:#64748b;
    --border:#e2e8f0; --bg:#f8fafc; --card:#ffffff;
    --blue:#0284c7; --green:#059669; --green-soft:#d1fae5;
    --red:#dc2626; --red-soft:#fee2e2; --amber:#d97706;
    --mono:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace;
    --sans:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Inter,Helvetica,Arial,sans-serif;
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:var(--sans); color:var(--navy); background:var(--bg); line-height:1.5; }}
  .topbar {{ position:sticky; top:0; z-index:100; background:rgba(15,23,42,.97); color:#f8fafc; border-bottom:1px solid rgba(148,163,184,.2); }}
  .topbar-inner {{ max-width:1280px; margin:0 auto; padding:10px 24px; display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }}
  .brand {{ font-weight:700; font-size:14px; display:flex; align-items:center; gap:9px; }}
  .dot {{ width:10px; height:10px; border-radius:999px; background:{"#10b981" if n_pass==n_tot else "#ef4444"}; box-shadow:0 0 0 4px {"rgba(16,185,129,.22)" if n_pass==n_tot else "rgba(239,68,68,.22)"}; }}
  .nav {{ display:flex; gap:4px; flex-wrap:wrap; }}
  .nav a {{ color:#cbd5e1; text-decoration:none; font-size:12px; padding:5px 10px; border-radius:7px; }}
  .nav a:hover, .nav a.active {{ background:rgba(255,255,255,.14); color:#fff; }}
  main {{ max-width:1280px; margin:0 auto; padding:26px 24px 56px; }}
  .hero {{ background:linear-gradient(135deg,#0f172a 0%,#1e293b 65%,#0c4a6e 100%); color:#f8fafc; border-radius:16px; padding:28px 30px; box-shadow:0 12px 30px rgba(15,23,42,.15); margin-bottom:24px; display:flex; justify-content:space-between; align-items:flex-start; gap:18px; flex-wrap:wrap; }}
  .hero h1 {{ margin:0 0 6px; font-size:26px; letter-spacing:-.02em; }}
  .hero p {{ margin:0; color:#cbd5e1; font-size:14px; max-width:800px; }}
  .badge {{ font-family:var(--mono); font-size:12px; font-weight:700; padding:8px 14px; border-radius:999px; white-space:nowrap; }}
  .badge-pass {{ background:#059669; color:#fff; }}
  .badge-fail {{ background:#dc2626; color:#fff; }}
  .kpi-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr)); gap:14px; margin-bottom:26px; }}
  .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px 18px; box-shadow:0 2px 10px rgba(15,23,42,.04); }}
  .kpi-label {{ font-size:11.5px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted); font-weight:600; }}
  .kpi-val {{ font-size:22px; font-weight:800; color:var(--navy); margin:4px 0 2px; font-family:var(--mono); }}
  .kpi-sub {{ font-size:12px; color:var(--slate); }}
  section {{ margin-bottom:28px; }}
  h2 {{ font-size:18px; margin:0 0 12px; padding-bottom:6px; border-bottom:2px solid var(--border); color:var(--navy); }}
  h3 {{ font-size:14.5px; margin:0 0 10px; color:var(--navy-2); }}
  .grid-2 {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(460px,1fr)); gap:16px; }}
  .stack {{ display:flex; flex-direction:column; gap:16px; }}
  .card, .media-card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; box-shadow:0 2px 10px rgba(15,23,42,.04); margin-bottom:14px; }}
  .media-title {{ font-weight:700; font-size:13.5px; margin-bottom:8px; color:var(--navy-2); }}
  .media-card img {{ width:100%; height:auto; border-radius:8px; border:1px solid var(--border); background:#f8fafc; }}
  .svg-wrap svg {{ width:100%; height:auto; max-height:520px; display:block; margin:0 auto; }}
  .media-desc {{ font-size:12.5px; color:var(--muted); margin-top:8px; }}
  .table-wrap {{ overflow-x:auto; }}
  table {{ width:100%; border-collapse:collapse; font-size:12.5px; }}
  th, td {{ text-align:left; padding:8px 10px; border-bottom:1px solid var(--border); vertical-align:top; }}
  th {{ background:#f1f5f9; font-weight:700; color:var(--navy-2); position:sticky; top:0; }}
  tr:hover td {{ background:#f8fafc; }}
  .mono {{ font-family:var(--mono); }}
  .pill {{ display:inline-block; padding:2px 9px; border-radius:999px; font-size:11px; font-weight:700; font-family:var(--mono); }}
  .pill-pass {{ background:var(--green-soft); color:var(--green); }}
  .pill-fail {{ background:var(--red-soft); color:var(--red); }}
  ul {{ margin:6px 0 0; padding-left:20px; font-size:13px; color:var(--slate); }}
  li {{ margin-bottom:4px; }}
  footer {{ max-width:1280px; margin:0 auto; padding:18px 24px 36px; font-size:12px; color:var(--muted); border-top:1px solid var(--border); }}
  .muted {{ color:var(--muted); }}
</style>
</head>
<body>
<header class="topbar">
  <div class="topbar-inner">
    <div class="brand"><span class="dot"></span>Hexa-X 40 kg Digital Twin — Rev 4 Engineering Review</div>
    <nav class="nav">{nav_html}</nav>
  </div>
</header>
<main>
  <div class="hero">
    <div>
      <h1>Pillar {html.escape(pillar_id)} — {html.escape(title)}</h1>
      <p>{html.escape(subtitle)}</p>
    </div>
    <div class="badge {badge_cls}">{html.escape(badge_txt)}</div>
  </div>
  <div class="kpi-grid">{kpi_html}</div>
  <section>
    <h2>Automated Verification Gate Scorecard</h2>
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Gate Identifier</th><th>Measured / Computed</th><th>Requirement</th><th>Status</th></tr></thead>
          <tbody>{gate_rows}</tbody>
        </table>
      </div>
    </div>
  </section>
  {img_html}
  {svg_html}
  {table_html}
  <section>
    <h2>First-Principles Notes &amp; Iteration Audit</h2>
    <div class="card"><h3>Derivations &amp; Key Assumptions</h3><ul>{notes_li}</ul></div>
    {iter_html}
  </section>
</main>
<footer>Generated automatically by the Rev 4 closed-loop engineering pipeline · {ts} · Non-destructive baseline: Rev 2 &amp; Rev 3 preserved untouched.</footer>
</body>
</html>"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(doc_html, encoding="utf-8")
    return out_path
