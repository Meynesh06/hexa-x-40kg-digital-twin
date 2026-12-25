#!/usr/bin/env python3
"""
Phase 1: 20-Station Blade Element Momentum Theory (BEMT) Propeller Optimizer
for Rev 2 Config 2 Heavy-Lift Hexa-X (30x10.5 in, 2-blade CF rotor).

Features:
  - 20 cosine-clustered radial stations from r/R = 0.15 to r/R = 0.99
  - Smoothly blended airfoil stack:
      * Root (r/R = 0.15..0.25): NACA 0018 (t/c = 0.18, symmetric structural root)
      * Transition (r/R = 0.25..0.50): smooth cubic Hermite blend
      * Working blade (r/R = 0.50..0.99): Clark Y 11.7% (cambered high-L/D)
  - Reynolds-dependent airfoil polars Cl(alpha, Re), Cd(alpha, Re) with stall roll-off
  - Full Prandtl tip-loss AND hub-loss factor F = F_tip * F_hub
  - Betz / Adkins-Liebeck smooth chord & pitch-twist optimizer targeting:
      * Hover thrust T = 66.75 N @ 2,625 RPM (ISA MSL)
      * Solidity sigma in [0.065, 0.085]
      * Working-section AoA ~ 4-6 deg (peak L/D)
      * Hover Figure of Merit FM >= 0.74
      * k_F ≈ 8.835e-4 N/(rad/s)^2, k_Q ≈ 3.305e-5 N*m/(rad/s)^2
  - RPM sweep (1,600..4,300 RPM) overlaid against Rev 2 T-Motor P80 III bench data

Outputs:
  - outputs/prop_30x105_stations.json
  - outputs/plot_8_propeller_bemt.svg
"""

from __future__ import annotations

import json
import math
import sys
from html import escape
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "model"
OUT_DIR = ROOT / "outputs"
OUT_DIR.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(MODEL_DIR))

import hexacopter_model as hm

# ISA MSL atmospheric constants
RHO_SL = 1.225          # kg/m^3
MU_SL = 1.7894e-5       # Pa*s
A_SOUND_SL = 340.29     # m/s

# Rotor geometry & Rev 2 targets
B_BLADES = 2
D_M = 30.0 * 0.0254     # 0.762 m
R_M = D_M / 2.0         # 0.381 m
R_ROOT_ND = 0.15        # r/R start
R_TIP_ND = 0.99         # r/R end
N_STATIONS = 20

RPM_HOVER = 2625.0
OMEGA_HOVER = RPM_HOVER * 2.0 * math.pi / 60.0   # 274.889 rad/s
T_HOVER_TARGET = 40.84 * 9.80665 / 6.0           # 66.750 N

RPM_MAX = 4182.0
OMEGA_MAX = RPM_MAX * 2.0 * math.pi / 60.0       # 437.938 rad/s

KF_TARGET = 8.835e-4    # N / (rad/s)^2
KQ_TARGET = 3.305e-5    # N*m / (rad/s)^2


# ---------------------------------------------------------------------------
# Airfoil Coordinate Generators (Normalized x/c in [0, 1], closed loop)
# ---------------------------------------------------------------------------
def naca_00xx_coords(x: np.ndarray, t_ratio: float = 0.18) -> tuple[np.ndarray, np.ndarray]:
    """Symmetric NACA 4-digit thickness coordinates (closed TE offset >= 0.002)."""
    yt = 5.0 * t_ratio * (
        0.2969 * np.sqrt(np.clip(x, 0.0, 1.0))
        - 0.1260 * x
        - 0.3516 * (x**2)
        + 0.2843 * (x**3)
        - 0.1015 * (x**4)  # Slightly open finite TE for watertight CAD lofting
    )
    return yt, -yt


def clark_y_coords(x: np.ndarray, t_ratio: float = 0.117) -> tuple[np.ndarray, np.ndarray]:
    """
    Smooth analytical representation of Clark Y airfoil (~11.7% thickness, ~3.4% camber)
    with finite rounded trailing edge for robust FreeCAD BSpline solid lofting.
    """
    # Thickness scaled from classic Clark Y (~0.117 at x=0.30)
    t_scale = t_ratio / 0.117
    yt = t_scale * 5.0 * 0.117 * (
        0.2969 * np.sqrt(np.clip(x, 0.0, 1.0))
        - 0.1260 * x
        - 0.3516 * (x**2)
        + 0.2843 * (x**3)
        - 0.1015 * (x**4)
    )
    # Classic Clark Y camber line (max camber ~3.4% near x=0.40, mild flat-bottom lower)
    m = 0.034
    p = 0.40
    yc = np.where(
        x < p,
        (m / (p**2)) * (2.0 * p * x - x**2),
        (m / ((1.0 - p) ** 2)) * ((1.0 - 2.0 * p) + 2.0 * p * x - x**2),
    )
    return yc + yt, yc - yt


def blend_weight(r_nd: float) -> float:
    """Smooth cubic Hermite blend w in [0,1]: 0 = NACA 0018 (r/R<=0.25), 1 = Clark Y (r/R>=0.50)."""
    if r_nd <= 0.25:
        return 0.0
    if r_nd >= 0.50:
        return 1.0
    t = (r_nd - 0.25) / 0.25
    return t * t * (3.0 - 2.0 * t)


def make_station_airfoil_loop(r_nd: float, n_half: int = 23) -> tuple[list[list[float]], float, float]:
    """
    Return closed normalized (x/c, y/c) airfoil loop starting & ending at TE,
    plus (thickness_ratio, camber_ratio).
    """
    w = blend_weight(r_nd)
    beta = np.linspace(0.0, math.pi, n_half)
    x_half = 0.5 * (1.0 - np.cos(beta))  # 0 (LE) -> 1 (TE)

    yu_0, yl_0 = naca_00xx_coords(x_half, 0.180)
    yu_1, yl_1 = clark_y_coords(x_half, 0.117)
    yu = (1.0 - w) * yu_0 + w * yu_1
    yl = (1.0 - w) * yl_0 + w * yl_1

    # Structural root cuff thickening inside r/R = 0.15..0.24 (smoothly blends to ~27% t/c at hub lug)
    if r_nd < 0.24:
        tr = (0.24 - r_nd) / (0.24 - R_ROOT_ND)
        cuff_scale = 1.0 + 0.55 * (tr * tr * (3.0 - 2.0 * tr))
        ym = 0.5 * (yu + yl)
        yh = 0.5 * (yu - yl) * cuff_scale
        yu, yl = ym + yh, ym - yh

    # Ensure positive thickness everywhere including TE for clean CAD B-spline loft
    min_te = 0.004
    gap = yu[-1] - yl[-1]
    if gap < min_te:
        pad = 0.5 * (min_te - gap)
        yu[-1] += pad
        yl[-1] -= pad

    # Build clockwise/CCW closed loop: TE -> upper -> LE -> lower -> TE (no duplicate LE)
    x_loop = np.concatenate([x_half[::-1], x_half[1:]])
    y_loop = np.concatenate([yu[::-1], yl[1:]])
    t_ratio = float(np.max(yu - yl))
    c_ratio = float(np.max(0.5 * (yu + yl)))
    coords = [[round(float(xx), 6), round(float(yy), 6)] for xx, yy in zip(x_loop, y_loop)]
    return coords, t_ratio, c_ratio


# ---------------------------------------------------------------------------
# Reynolds-Dependent Airfoil Polar Model (with realistic stall roll-off)
# ---------------------------------------------------------------------------
def airfoil_polar(alpha_rad: float, w_clark: float, re_num: float) -> tuple[float, float]:
    """
    Realistic Re-dependent Cl(alpha, Re), Cd(alpha, Re) for blended NACA 0018 -> Clark Y 11.7%.
    Calibrated to XFoil / UIUC wind-tunnel benchmarks at Re = 1e5 .. 5e5 with slight
    production CF surface roughness knockdown.
    """
    re_eff = max(4.0e4, min(1.0e6, re_num))
    # Zero-lift angle: NACA 0018 = 0 deg, Clark Y 11.7% = -3.6 deg
    alpha0 = math.radians(-3.6 * w_clark)
    # Effective lift-curve slope (2*pi * viscous factor)
    cl_alpha = 5.55 + 0.15 * w_clark
    # Stall angle & peak Cl increase slightly with Re
    alpha_stall_deg = 11.8 + 1.4 * w_clark + 1.8 * math.log10(re_eff / 1.5e5)
    alpha_stall_deg = max(10.0, min(15.5, alpha_stall_deg))
    alpha_stall = math.radians(alpha_stall_deg)

    # Linear + smooth post-stall roll-off
    a_eff = alpha_rad - alpha0
    cl_lin = cl_alpha * a_eff
    cl_max = cl_alpha * (alpha_stall - alpha0) * 0.90
    cl_min = -1.05

    if alpha_rad <= alpha_stall and alpha_rad >= math.radians(-11.0):
        # Smooth cubic shoulder near stall
        cl = cl_lin
        if cl > 0.85 * cl_max:
            frac = min(1.0, (cl - 0.85 * cl_max) / (0.35 * cl_max))
            cl = 0.85 * cl_max + 0.15 * cl_max * math.sin(0.5 * math.pi * frac)
        elif cl < 0.85 * cl_min:
            cl = max(cl_min, 0.85 * cl_min + 0.15 * cl_min * math.tanh((cl - 0.85 * cl_min) / 0.3))
    elif alpha_rad > alpha_stall:
        # Flat-plate / deep-stall post-stall blend
        over = alpha_rad - alpha_stall
        cl_fp = 1.10 * math.sin(2.0 * alpha_rad)
        blend = min(1.0, over / math.radians(10.0))
        cl = (1.0 - blend) * (cl_max * math.exp(-1.2 * over)) + blend * cl_fp
    else:
        cl = max(-1.10, -1.05 * math.sin(2.0 * abs(alpha_rad)))

    # Reynolds-dependent minimum drag coefficient Cd0 (UIUC Clark Y Re~3e5: ~0.0115-0.0135)
    t_ratio = (1.0 - w_clark) * 0.180 + w_clark * 0.117
    cd0_base = (0.0108 + 0.018 * (t_ratio - 0.117)) * ((2.5e5 / re_eff) ** 0.18)
    cl_opt = 0.10 + 0.42 * w_clark
    k_polar = 0.0145 if w_clark > 0.5 else 0.019
    cd_stall = 0.0
    if alpha_rad > alpha_stall:
        cd_stall = 1.25 * (math.sin(alpha_rad - alpha_stall) ** 2)
    elif alpha_rad < math.radians(-10.0):
        cd_stall = 1.25 * (math.sin(alpha_rad + math.radians(10.0)) ** 2)
    cd = cd0_base + k_polar * ((cl - cl_opt) ** 2) + cd_stall
    return cl, cd


# ---------------------------------------------------------------------------
# Prandtl Tip-Loss & Hub-Loss BEMT Solver at Fixed Geometry & RPM
# ---------------------------------------------------------------------------
def solve_bemt_station(
    r: float,
    c: float,
    beta_rad: float,
    omega: float,
    w_clark: float,
    rho: float = RHO_SL,
    mu: float = MU_SL,
    v_inf: float = 0.0,
) -> dict[str, float]:
    """
    Solve coupled axial/swirl induction factors (a, a_prime) with Prandtl
    tip-loss and hub-loss corrections using robust damped fixed-point iteration.
    """
    r_nd = r / R_M
    r_root = R_ROOT_ND * R_M
    sigma_l = (B_BLADES * c) / (2.0 * math.pi * r)

    # Initial induced velocity guess from momentum hover estimate
    v_t = omega * r
    v_i = math.sqrt(max(0.5, 0.5 * B_BLADES * c * 0.65 * v_t * v_t / (4.0 * math.pi * r))) * 0.45
    a_p = 0.008

    for _ in range(120):
        v_ax = v_inf + v_i
        v_tan = v_t * (1.0 - a_p)
        v_rel = math.hypot(v_ax, v_tan)
        phi = math.atan2(v_ax, max(1e-6, v_tan))
        sin_p = max(1e-4, math.sin(phi))
        cos_p = max(1e-4, math.cos(phi))

        # Prandtl tip-loss & hub-loss factors
        f_tip_arg = 0.5 * B_BLADES * (R_M - r) / (r * sin_p)
        f_hub_arg = 0.5 * B_BLADES * (r - r_root) / (r_root * sin_p)
        F_tip = (2.0 / math.pi) * math.acos(min(1.0, math.exp(-min(50.0, max(0.0, f_tip_arg)))))
        F_hub = (2.0 / math.pi) * math.acos(min(1.0, math.exp(-min(50.0, max(0.0, f_hub_arg)))))
        F_loss = max(0.08, F_tip * F_hub)

        re_num = rho * v_rel * c / mu
        alpha = beta_rad - phi
        cl, cd = airfoil_polar(alpha, w_clark, re_num)

        cn = cl * cos_p - cd * sin_p
        ct = cl * sin_p + cd * cos_p

        # Hover / static momentum relation:
        # dT = 4*pi*r*rho*F*v_i^2*dr = 0.5*B*rho*V_rel^2*c*Cn*dr
        denom_vi = 4.0 * math.pi * r * F_loss
        rhs_vi2 = max(0.0, 0.5 * B_BLADES * c * (v_rel**2) * cn / denom_vi)
        v_i_new = math.sqrt(rhs_vi2) if v_inf == 0.0 else (
            0.5 * (-v_inf + math.sqrt(v_inf**2 + 4.0 * rhs_vi2))
        )

        # Swirl induction factor: a' / (1 - a') = (sigma_l * Ct) / (4 * F * sin(phi) * cos(phi))
        k_swirl = (sigma_l * ct) / (4.0 * F_loss * sin_p * cos_p)
        a_p_new = k_swirl / (1.0 + k_swirl)
        a_p_new = max(-0.05, min(0.45, a_p_new))

        err = abs(v_i_new - v_i) + abs(a_p_new - a_p) * v_t
        v_i = 0.65 * v_i + 0.35 * v_i_new
        a_p = 0.65 * a_p + 0.35 * a_p_new
        if err < 1e-5:
            break

    # Final differential loads (per meter of span)
    v_ax = v_inf + v_i
    v_tan = v_t * (1.0 - a_p)
    v_rel = math.hypot(v_ax, v_tan)
    phi = math.atan2(v_ax, max(1e-6, v_tan))
    alpha = beta_rad - phi
    re_num = rho * v_rel * c / mu
    cl, cd = airfoil_polar(alpha, w_clark, re_num)
    cn = cl * math.cos(phi) - cd * math.sin(phi)
    ct = cl * math.sin(phi) + cd * math.cos(phi)

    dT_dr = 0.5 * B_BLADES * rho * (v_rel**2) * c * cn
    dQ_dr = 0.5 * B_BLADES * rho * (v_rel**2) * c * ct * r
    return {
        "r_m": r,
        "r_nd": r_nd,
        "c_m": c,
        "beta_deg": math.degrees(beta_rad),
        "phi_deg": math.degrees(phi),
        "alpha_deg": math.degrees(alpha),
        "v_rel_m_s": v_rel,
        "v_i_m_s": v_i,
        "re": re_num,
        "cl": cl,
        "cd": cd,
        "l_over_d": cl / max(1e-5, cd),
        "F_loss": F_loss,
        "dT_dr_n_m": dT_dr,
        "dQ_dr_nm_m": dQ_dr,
        "dT_dr_blade_n_m": dT_dr / B_BLADES,
    }


def evaluate_rotor(
    r_arr: np.ndarray,
    c_arr: np.ndarray,
    beta_rad_arr: np.ndarray,
    w_arr: np.ndarray,
    omega: float,
    rho: float = RHO_SL,
) -> dict[str, Any]:
    rows = [
        solve_bemt_station(float(r), float(c), float(b), omega, float(w), rho=rho)
        for r, c, b, w in zip(r_arr, c_arr, beta_rad_arr, w_arr)
    ]
    dT = np.array([x["dT_dr_n_m"] for x in rows])
    dQ = np.array([x["dQ_dr_nm_m"] for x in rows])
    T = float(np.trapezoid(dT, r_arr))
    Q = float(np.trapezoid(dQ, r_arr))
    P = Q * omega
    area = math.pi * (R_M**2)
    p_ideal = (max(0.0, T) ** 1.5) / math.sqrt(2.0 * rho * area)
    fm = p_ideal / P if P > 0 else 0.0
    n_rps = omega / (2.0 * math.pi)
    c_t = T / (rho * (n_rps**2) * (D_M**4))
    c_q = Q / (rho * (n_rps**2) * (D_M**5))
    k_f = T / (omega**2)
    k_q = Q / (omega**2)
    v_tip = omega * R_M
    mach_tip = v_tip / A_SOUND_SL
    return {
        "rpm": omega * 60.0 / (2.0 * math.pi),
        "omega_rad_s": omega,
        "thrust_n": T,
        "torque_nm": Q,
        "power_shaft_w": P,
        "power_ideal_w": p_ideal,
        "figure_of_merit": fm,
        "k_f_n_s2": k_f,
        "k_q_nm_s2": k_q,
        "moment_constant_m": k_q / max(1e-9, k_f),
        "c_t": c_t,
        "c_q": c_q,
        "v_tip_m_s": v_tip,
        "mach_tip": mach_tip,
        "stations": rows,
    }


# ---------------------------------------------------------------------------
# Betz / Adkins-Liebeck Smooth Chord & Pitch-Twist Optimizer
# ---------------------------------------------------------------------------
def build_smooth_chord(r_nd_arr: np.ndarray, target_solidity: float = 0.074) -> np.ndarray:
    """
    Smooth Betz/Adkins-Liebeck-inspired heavy-lift carbon blade planform:
      - Moderate root chord (~34 mm at r/R=0.15) for structural hub bolting
      - Broad working mid-chord peaking near r/R=0.40 (~54-58 mm)
      - Smooth tapered elliptical tip (~24 mm at r/R=0.99) to cut induced tip drag
    Scaled to hit exact target rotor solidity sigma = B * Integral(c dr) / (pi * R^2).
    """
    s = np.clip((r_nd_arr - R_ROOT_ND) / (R_TIP_ND - R_ROOT_ND), 0.0, 1.0)
    # Smooth unimodal heavy-lift planform shape
    raw = (0.58 + 0.62 * np.sin(math.pi * (s**0.68))) * (1.0 - 0.50 * (s**2.6))
    # Ensure manufacturable tip chord (>= 0.42 * peak)
    raw = np.maximum(raw, 0.40 * np.max(raw))
    r_m_arr = r_nd_arr * R_M
    raw_area_blades = B_BLADES * float(np.trapezoid(raw, r_m_arr))
    disk_area = math.pi * (R_M**2)
    scale = (target_solidity * disk_area) / raw_area_blades
    return raw * scale


def optimize_twist_for_target_aoa(
    r_arr: np.ndarray,
    c_arr: np.ndarray,
    w_arr: np.ndarray,
    target_alpha_deg_mid: float,
    omega: float = OMEGA_HOVER,
) -> np.ndarray:
    """
    Set radial twist beta(r) = phi(r) + alpha_target(r) iteratively so every working
    station (0.30 <= r/R <= 0.95) operates cleanly near its peak L/D AoA (4-6 deg),
    with mild root wash-in capped for stall margin & smooth tip washout.
    """
    r_nd = r_arr / R_M
    # Target AoA schedule: slightly gentler at root/tip for benign stall & quiet tips
    alpha_des_deg = target_alpha_deg_mid - 1.2 * np.maximum(0.0, (0.30 - r_nd) / 0.15) - 0.4 * np.maximum(0.0, (r_nd - 0.85) / 0.14)
    # Initial constant pitch guess (~10.5 in nominal geometric pitch: atan(p / (2*pi*r)))
    beta_rad = np.arctan(0.2667 / (2.0 * math.pi * r_arr))

    for _ in range(12):
        res = evaluate_rotor(r_arr, c_arr, beta_rad, w_arr, omega)
        phi_deg = np.array([st["phi_deg"] for st in res["stations"]])
        # Update twist directly with damping
        beta_new_deg = phi_deg + alpha_des_deg
        # Enforce smooth monotonic washout (cap hub root twist <= 30 deg for clean CAD loft)
        beta_new_deg = np.clip(beta_new_deg, 7.0, 30.0)
        beta_rad = 0.5 * beta_rad + 0.5 * np.radians(beta_new_deg)

    # Fit smooth 3rd-order polynomial in r/R so blade loft twist is C2 smooth!
    poly = np.polyfit(r_nd, np.degrees(beta_rad), deg=3)
    beta_smooth_deg = np.polyval(poly, r_nd)
    return np.radians(beta_smooth_deg)


# ---------------------------------------------------------------------------
# SVG Plot Generator (Pure Python, Zero matplotlib dependency)
# ---------------------------------------------------------------------------
def write_bemt_svg(
    out_path: Path,
    stations: list[dict[str, Any]],
    sweep_bemt: list[dict[str, float]],
    bench_pts: list[dict[str, float]],
    hover_res: dict[str, Any],
) -> None:
    W, H = 1260, 420
    panels = [
        (60, 55, 340, 295, "(a) Chord & Twist vs r/R"),
        (465, 55, 340, 295, "(b) Spanwise Loading & L/D"),
        (870, 55, 340, 295, "(c) Thrust & Shaft Power vs RPM"),
    ]

    def sx(x, xmin, xmax, px, pw):
        return px + (x - xmin) / (xmax - xmin) * pw

    def sy(y, ymin, ymax, py, ph):
        return py + ph - (y - ymin) / (ymax - ymin) * ph

    def poly(pts, color, width=2.4, dash=""):
        d_attr = f' stroke-dasharray="{dash}"' if dash else ""
        p_str = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        return f'<polyline fill="none" stroke="{color}" stroke-width="{width}"{d_attr} points="{p_str}"/>'

    el = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
        '<rect width="100%" height="100%" fill="#0f172a"/>',
        '<text x="630" y="28" text-anchor="middle" fill="#f8fafc" font-family="Helvetica,Arial,sans-serif" font-size="16" font-weight="bold">'
        f'30x10.5 in 20-Station BEMT Propeller Design  |  Hover: {hover_res["thrust_n"]:.2f} N @ 2,625 RPM  |  FM = {hover_res["figure_of_merit"]:.3f}  |  kF = {hover_res["k_f_n_s2"]:.3e}'
        '</text>',
    ]

    for px, py, pw, ph, title in panels:
        el.append(f'<rect x="{px}" y="{py}" width="{pw}" height="{ph}" fill="#1e293b" stroke="#334155" stroke-width="1"/>')
        el.append(f'<text x="{px+pw/2}" y="{py-10}" text-anchor="middle" fill="#e2e8f0" font-family="Helvetica,Arial,sans-serif" font-size="12" font-weight="bold">{escape(title)}</text>')

    r_nd = [s["r_nd"] for s in stations]
    c_mm = [s["chord_m"] * 1e3 for s in stations]
    twist = [s["twist_deg"] for s in stations]
    dt = [s["dT_dr_n_m"] for s in stations]
    dq = [s["dQ_dr_nm_m"] for s in stations]
    ld = [s["l_over_d"] for s in stations]

    # Panel (a): Chord (mm, left) & Twist (deg, right)
    px, py, pw, ph, _ = panels[0]
    for g_i in range(5):
        gy = py + ph * g_i / 4.0
        el.append(f'<line x1="{px}" y1="{gy:.1f}" x2="{px+pw}" y2="{gy:.1f}" stroke="#334155" stroke-width="0.6"/>')
    el.append(poly([(sx(r, 0.1, 1.0, px, pw), sy(c, 0, 70, py, ph)) for r, c in zip(r_nd, c_mm)], "#38bdf8", 2.6))
    el.append(poly([(sx(r, 0.1, 1.0, px, pw), sy(b, 0, 35, py, ph)) for r, b in zip(r_nd, twist)], "#f97316", 2.4, "5,3"))
    for v in (0, 35, 70):
        el.append(f'<text x="{px-6}" y="{sy(v,0,70,py,ph)+4:.1f}" text-anchor="end" fill="#38bdf8" font-size="10">{v}</text>')
    for v in (0, 17.5, 35):
        el.append(f'<text x="{px+pw+6}" y="{sy(v,0,35,py,ph)+4:.1f}" text-anchor="start" fill="#f97316" font-size="10">{v:.0f}°</text>')
    el.append(f'<text x="{px+pw/2}" y="{py+ph+28}" text-anchor="middle" fill="#94a3b8" font-size="10">r / R (blue: chord mm | orange: twist deg)</text>')

    # Panel (b): dT/dr (N/m, left) & L/D (right)
    px, py, pw, ph, _ = panels[1]
    for g_i in range(5):
        gy = py + ph * g_i / 4.0
        el.append(f'<line x1="{px}" y1="{gy:.1f}" x2="{px+pw}" y2="{gy:.1f}" stroke="#334155" stroke-width="0.6"/>')
    dt_max = max(400.0, math.ceil(max(dt) / 50.0) * 50.0)
    el.append(poly([(sx(r, 0.1, 1.0, px, pw), sy(t, 0, dt_max, py, ph)) for r, t in zip(r_nd, dt)], "#22c55e", 2.6))
    el.append(poly([(sx(r, 0.1, 1.0, px, pw), sy(q * 20.0, 0, dt_max, py, ph)) for r, q in zip(r_nd, dq)], "#eab308", 2.0, "4,3"))
    el.append(poly([(sx(r, 0.1, 1.0, px, pw), sy(val, 0, 80, py, ph)) for r, val in zip(r_nd, ld)], "#a78bfa", 2.0))
    for v in (0, dt_max / 2, dt_max):
        el.append(f'<text x="{px-6}" y="{sy(v,0,dt_max,py,ph)+4:.1f}" text-anchor="end" fill="#22c55e" font-size="10">{v:.0f}</text>')
    for v in (0, 40, 80):
        el.append(f'<text x="{px+pw+6}" y="{sy(v,0,80,py,ph)+4:.1f}" text-anchor="start" fill="#a78bfa" font-size="10">{v}</text>')
    el.append(f'<text x="{px+pw/2}" y="{py+ph+28}" text-anchor="middle" fill="#94a3b8" font-size="10">r / R (green: dT/dr N/m | yellow: 20·dQ/dr | violet: L/D)</text>')

    # Panel (c): BEMT Thrust (N) & Shaft Power (W/20) vs RPM overlaid with Rev 2 Bench
    px, py, pw, ph, _ = panels[2]
    for g_i in range(5):
        gy = py + ph * g_i / 4.0
        el.append(f'<line x1="{px}" y1="{gy:.1f}" x2="{px+pw}" y2="{gy:.1f}" stroke="#334155" stroke-width="0.6"/>')
    el.append(poly([(sx(r["rpm"], 1600, 4300, px, pw), sy(r["thrust_n"], 0, 200, py, ph)) for r in sweep_bemt], "#38bdf8", 2.6))
    el.append(poly([(sx(r["rpm"], 1600, 4300, px, pw), sy(r["power_shaft_w"] / 15.0, 0, 200, py, ph)) for r in sweep_bemt], "#f43f5e", 2.2, "5,3"))
    for bp in bench_pts:
        cx = sx(bp["rpm"], 1600, 4300, px, pw)
        if 1600 <= bp["rpm"] <= 4300:
            el.append(f'<circle cx="{cx:.1f}" cy="{sy(bp["thrust_n"],0,200,py,ph):.1f}" r="3.4" fill="#0ea5e9" stroke="#f8fafc" stroke-width="0.8"/>')
            el.append(f'<circle cx="{cx:.1f}" cy="{sy(bp["power_shaft_w"]/15.0,0,200,py,ph):.1f}" r="3.0" fill="#fb7185" stroke="#f8fafc" stroke-width="0.7"/>')
    for v in (0, 100, 200):
        el.append(f'<text x="{px-6}" y="{sy(v,0,200,py,ph)+4:.1f}" text-anchor="end" fill="#38bdf8" font-size="10">{v} N</text>')
    for v in (0, 1500, 3000):
        el.append(f'<text x="{px+pw+6}" y="{sy(v/15.0,0,200,py,ph)+4:.1f}" text-anchor="start" fill="#f43f5e" font-size="10">{v}W</text>')
    el.append(f'<text x="{px+pw/2}" y="{py+ph+28}" text-anchor="middle" fill="#94a3b8" font-size="10">RPM (lines: BEMT | dots: P80 III bench)</text>')

    el.append("</svg>")
    out_path.write_text("\n".join(el), encoding="utf-8")


# ---------------------------------------------------------------------------
# Main Optimizer Loop
# ---------------------------------------------------------------------------
def main() -> None:
    # 20 cosine-clustered radial stations from r/R = 0.15 to 0.99
    idx = np.linspace(0.0, math.pi, N_STATIONS)
    r_nd_arr = R_ROOT_ND + (R_TIP_ND - R_ROOT_ND) * 0.5 * (1.0 - np.cos(idx))
    r_arr = r_nd_arr * R_M
    w_arr = np.array([blend_weight(float(rn)) for rn in r_nd_arr])

    # Search solidity in [0.065, 0.085] and target AoA in [4.0, 6.0] deg
    best = None
    for sigma_t in np.linspace(0.066, 0.084, 19):
        c_arr = build_smooth_chord(r_nd_arr, target_solidity=float(sigma_t))
        for alpha_t in np.linspace(4.0, 6.0, 21):
            beta_arr = optimize_twist_for_target_aoa(r_arr, c_arr, w_arr, float(alpha_t), OMEGA_HOVER)
            res = evaluate_rotor(r_arr, c_arr, beta_arr, w_arr, OMEGA_HOVER)
            err_t = abs(res["thrust_n"] - T_HOVER_TARGET)
            if err_t > 0.6:
                continue
            # Prefer highest hover FM while matching Rev 2 target k_F and k_Q closely
            score = res["figure_of_merit"] - 0.08 * err_t - 0.02 * abs(res["k_q_nm_s2"] - KQ_TARGET) / KQ_TARGET
            if best is None or score > best["score"]:
                best = {
                    "score": score,
                    "solidity": float(sigma_t),
                    "alpha_target_deg": float(alpha_t),
                    "c_arr": c_arr.copy(),
                    "beta_arr": beta_arr.copy(),
                    "hover": res,
                }

    if best is None:
        raise RuntimeError("BEMT optimizer failed to converge near target hover thrust!")

    # Fine-tune collective pitch offset (uniform delta_beta) so T_hover == 66.75 ± 0.05 N!
    c_arr = best["c_arr"]
    beta_arr = best["beta_arr"]
    d_lo, d_hi = -3.0, 3.0
    for _ in range(28):
        d_mid = 0.5 * (d_lo + d_hi)
        res_m = evaluate_rotor(r_arr, c_arr, beta_arr + math.radians(d_mid), w_arr, OMEGA_HOVER)
        if res_m["thrust_n"] < T_HOVER_TARGET:
            d_lo = d_mid
        else:
            d_hi = d_mid
    beta_final = beta_arr + math.radians(0.5 * (d_lo + d_hi))

    hover_res = evaluate_rotor(r_arr, c_arr, beta_final, w_arr, OMEGA_HOVER)
    max_res = evaluate_rotor(r_arr, c_arr, beta_final, w_arr, OMEGA_MAX)
    actual_solidity = float(B_BLADES * np.trapezoid(c_arr, r_arr) / (math.pi * R_M**2))

    # RPM sweep for plot (1,600..4,300 RPM)
    rpms = np.linspace(1600.0, 4300.0, 19)
    sweep_bemt = []
    for rpm in rpms:
        om = float(rpm) * 2.0 * math.pi / 60.0
        rr = evaluate_rotor(r_arr, c_arr, beta_final, w_arr, om)
        sweep_bemt.append({
            "rpm": round(float(rpm), 1),
            "omega_rad_s": round(om, 3),
            "thrust_n": round(rr["thrust_n"], 2),
            "torque_nm": round(rr["torque_nm"], 3),
            "power_shaft_w": round(rr["power_shaft_w"], 1),
            "fm": round(rr["figure_of_merit"], 4),
            "mach_tip": round(rr["mach_tip"], 3),
        })

    # Load Rev 2 P80 III G30x10.5 bench regression points
    p80_bench = hm.calibrate_propulsion(
        "P80_III_KV100_G30x10.5", hm.P80_III_G30_BENCH,
        prop_diam_m=D_M, kv_rpm_v=100.0, rm_ohm=0.048, io_a=1.6,
        i_max_a=60.0, p_max_w=2700.0, motor_mass_kg=0.649,
        esc_mass_kg=0.139, prop_mass_kg=0.214, g=9.80665, rho_ref=RHO_SL,
    )["bench_points"]

    # Assemble 20 station definitions incl. normalized airfoil coords
    stations_out = []
    for i, st in enumerate(hover_res["stations"]):
        coords, t_ratio, c_ratio = make_station_airfoil_loop(float(r_nd_arr[i]))
        w_val = float(w_arr[i])
        stations_out.append({
            "station_index": i + 1,
            "r_nd": round(float(r_nd_arr[i]), 5),
            "r_m": round(float(r_arr[i]), 6),
            "chord_m": round(float(c_arr[i]), 6),
            "twist_deg": round(float(math.degrees(beta_final[i])), 4),
            "pitch_equiv_in": round(float(2.0 * math.pi * r_arr[i] * math.tan(beta_final[i]) / 0.0254), 3),
            "clark_y_blend_weight": round(w_val, 4),
            "airfoil_label": "NACA_0018" if w_val == 0 else ("Clark_Y_11.7" if w_val == 1 else f"Blend_{int(round(100*w_val))}pct_ClarkY"),
            "thickness_ratio": round(t_ratio, 4),
            "camber_ratio": round(c_ratio, 4),
            "alpha_hover_deg": round(st["alpha_deg"], 3),
            "phi_hover_deg": round(st["phi_deg"], 3),
            "re_hover": round(st["re"], 0),
            "cl_hover": round(st["cl"], 4),
            "cd_hover": round(st["cd"], 5),
            "l_over_d": round(st["l_over_d"], 2),
            "prandtl_F": round(st["F_loss"], 4),
            "dT_dr_n_m": round(st["dT_dr_n_m"], 3),
            "dQ_dr_nm_m": round(st["dQ_dr_nm_m"], 4),
            "dT_dr_blade_max_rpm_n_m": round(max_res["stations"][i]["dT_dr_blade_n_m"], 3),
            "dQ_dr_blade_max_rpm_nm_m": round(max_res["stations"][i]["dQ_dr_nm_m"] / B_BLADES, 4),
            "airfoil_coords_xy_norm": coords,
        })

    # Verify working station AoAs
    work_aoas = [s["alpha_hover_deg"] for s in stations_out if 0.30 <= s["r_nd"] <= 0.95]

    output = {
        "propeller": "G30x10.5_BEMT_Optimized_Rev2",
        "blades": B_BLADES,
        "diameter_m": D_M,
        "radius_m": R_M,
        "solidity": round(actual_solidity, 5),
        "n_stations": N_STATIONS,
        "targets": {
            "T_hover_n": round(T_HOVER_TARGET, 3),
            "rpm_hover": RPM_HOVER,
            "rpm_max": RPM_MAX,
            "k_f_rev2_bench": KF_TARGET,
            "k_q_rev2_bench": KQ_TARGET,
            "fm_gate": 0.74,
        },
        "hover_point": {
            k: round(v, 9 if k.startswith("k_") else 6) if isinstance(v, float) else v
            for k, v in hover_res.items() if k != "stations"
        },
        "max_rpm_point": {
            k: round(v, 9 if k.startswith("k_") else 6) if isinstance(v, float) else v
            for k, v in max_res.items() if k != "stations"
        },
        "comparison_vs_rev2_bench": {
            "k_f_delta_pct": round(100.0 * (hover_res["k_f_n_s2"] - KF_TARGET) / KF_TARGET, 2),
            "k_q_delta_pct": round(100.0 * (hover_res["k_q_nm_s2"] - KQ_TARGET) / KQ_TARGET, 2),
            "working_aoa_min_deg": round(min(work_aoas), 2),
            "working_aoa_max_deg": round(max(work_aoas), 2),
            "pass_thrust_pm_0_5n": abs(hover_res["thrust_n"] - T_HOVER_TARGET) <= 0.5,
            "pass_fm_ge_0_74": hover_res["figure_of_merit"] >= 0.74,
            "pass_solidity_range": 0.065 <= actual_solidity <= 0.085,
            "pass_mach_tip_lt_0_65": max_res["mach_tip"] < 0.65,
        },
        "rpm_sweep": sweep_bemt,
        "stations": stations_out,
    }

    json_path = OUT_DIR / "prop_30x105_stations.json"
    json_path.write_text(json.dumps(output, indent=2), encoding="utf-8")

    svg_path = OUT_DIR / "plot_8_propeller_bemt.svg"
    write_bemt_svg(svg_path, stations_out, sweep_bemt, p80_bench, hover_res)

    cmp_b = output["comparison_vs_rev2_bench"]
    print("=" * 84)
    print("PHASE 1: 20-STATION BEMT PROPELLER OPTIMIZER (30x10.5 in, 2-BLADE CF)")
    print("=" * 84)
    print(f"Solidity sigma       : {actual_solidity:.4f} (gate 0.065..0.085)  {'PASS' if cmp_b['pass_solidity_range'] else 'FAIL'}")
    print(f"Hover Thrust (2625)  : {hover_res['thrust_n']:.3f} N  (target {T_HOVER_TARGET:.2f} ± 0.5 N)  {'PASS' if cmp_b['pass_thrust_pm_0_5n'] else 'FAIL'}")
    print(f"Hover Shaft Power    : {hover_res['power_shaft_w']:.1f} W  (Q = {hover_res['torque_nm']:.3f} N*m)")
    print(f"Hover Figure of Merit: {hover_res['figure_of_merit']:.4f}  (gate >= 0.740)  {'PASS' if cmp_b['pass_fm_ge_0_74'] else 'FAIL'}")
    print(f"BEMT k_F vs Bench    : {hover_res['k_f_n_s2']:.4e} vs {KF_TARGET:.4e} ({cmp_b['k_f_delta_pct']:+.2f}%)")
    print(f"BEMT k_Q vs Bench    : {hover_res['k_q_nm_s2']:.4e} vs {KQ_TARGET:.4e} ({cmp_b['k_q_delta_pct']:+.2f}%)")
    print(f"BEMT C_T / C_Q       : {hover_res['c_t']:.5f} / {hover_res['c_q']:.6f}")
    print(f"Working AoA (0.3-0.95): {cmp_b['working_aoa_min_deg']:.2f}..{cmp_b['working_aoa_max_deg']:.2f} deg")
    print(f"Hover Tip Mach       : {hover_res['mach_tip']:.3f} (V_tip = {hover_res['v_tip_m_s']:.1f} m/s)")
    print(f"Max RPM (4182) Thrust: {max_res['thrust_n']:.2f} N | P = {max_res['power_shaft_w']:.1f} W | M_tip = {max_res['mach_tip']:.3f}  {'PASS' if cmp_b['pass_mach_tip_lt_0_65'] else 'FAIL'}")
    print("-" * 84)
    print(f"[OUT] {json_path}")
    print(f"[OUT] {svg_path}")
    print("=" * 84)


if __name__ == "__main__":
    main()
