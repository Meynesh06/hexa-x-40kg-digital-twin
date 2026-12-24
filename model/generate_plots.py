#!/usr/bin/env python3
"""
Phase 4a: Generate 5 publication-grade SVG engineering plots from model outputs.
Pure Python 3 stdlib (zero external dependencies).
"""

from __future__ import annotations

import csv
import json
import math
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"

BG = "#ffffff"
PANEL = "#f8fafc"
GRID = "#e2e8f0"
AXIS = "#334155"
TEXT = "#0f172a"
MUTED = "#475569"
BLUE = "#2563eb"
TEAL = "#0d9488"
AMBER = "#d97706"
RED = "#dc2626"
PURPLE = "#7c3aed"
SLATE = "#64748b"
GREEN = "#16a34a"


def read_csv_rows(name: str) -> list[dict[str, str]]:
    with (OUT / name).open("r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def svg_header(w: int, h: int, title: str, subtitle: str = "") -> list[str]:
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, sans-serif">',
        f'<rect width="{w}" height="{h}" fill="{BG}"/>',
        f'<text x="32" y="34" font-size="18" font-weight="700" fill="{TEXT}">{escape(title)}</text>',
    ]
    if subtitle:
        lines.append(f'<text x="32" y="54" font-size="12" fill="{MUTED}">{escape(subtitle)}</text>')
    return lines


def nice_ticks(vmin: float, vmax: float, count: int = 6) -> list[float]:
    if vmax <= vmin:
        return [vmin]
    raw_step = (vmax - vmin) / max(1, count - 1)
    mag = 10 ** math.floor(math.log10(raw_step))
    frac = raw_step / mag
    if frac <= 1.0:
        step = 1.0 * mag
    elif frac <= 2.0:
        step = 2.0 * mag
    elif frac <= 2.5:
        step = 2.5 * mag
    elif frac <= 5.0:
        step = 5.0 * mag
    else:
        step = 10.0 * mag
    start = math.floor(vmin / step) * step
    ticks = []
    cur = start
    while cur <= vmax + 1e-9:
        if cur >= vmin - 1e-9:
            ticks.append(round(cur, 6))
        cur += step
    return ticks


def polyline(points: list[tuple[float, float]], color: str, width: float = 2.4, dash: str = "") -> str:
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<polyline fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round"{d} points="{pts}"/>'


def draw_axes_panel(
    lines: list[str],
    x0: float,
    y0: float,
    pw: float,
    ph: float,
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
    xlabel: str,
    ylabel: str,
    yfmt: str = "{:.0f}",
    xfmt: str = "{:.0f}",
) -> tuple:
    lines.append(f'<rect x="{x0}" y="{y0}" width="{pw}" height="{ph}" fill="{PANEL}" stroke="{GRID}" stroke-width="1"/>')

    def sx(v: float) -> float:
        return x0 + (v - xmin) / (xmax - xmin) * pw

    def sy(v: float) -> float:
        return y0 + ph - (v - ymin) / (ymax - ymin) * ph

    for yt in nice_ticks(ymin, ymax, 6):
        yy = sy(yt)
        lines.append(f'<line x1="{x0}" y1="{yy:.1f}" x2="{x0 + pw}" y2="{yy:.1f}" stroke="{GRID}" stroke-width="1"/>')
        lines.append(f'<text x="{x0 - 8}" y="{yy + 4:.1f}" font-size="11" fill="{MUTED}" text-anchor="end">{yfmt.format(yt)}</text>')
    for xt in nice_ticks(xmin, xmax, 6):
        xx = sx(xt)
        lines.append(f'<line x1="{xx:.1f}" y1="{y0}" x2="{xx:.1f}" y2="{y0 + ph}" stroke="{GRID}" stroke-width="1"/>')
        lines.append(f'<text x="{xx:.1f}" y="{y0 + ph + 18}" font-size="11" fill="{MUTED}" text-anchor="middle">{xfmt.format(xt)}</text>')

    lines.append(f'<line x1="{x0}" y1="{y0 + ph}" x2="{x0 + pw}" y2="{y0 + ph}" stroke="{AXIS}" stroke-width="1.4"/>')
    lines.append(f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y0 + ph}" stroke="{AXIS}" stroke-width="1.4"/>')
    lines.append(f'<text x="{x0 + pw/2:.1f}" y="{y0 + ph + 40}" font-size="12" font-weight="600" fill="{TEXT}" text-anchor="middle">{escape(xlabel)}</text>')
    lines.append(f'<text x="{x0 - 48:.1f}" y="{y0 + ph/2:.1f}" font-size="12" font-weight="600" fill="{TEXT}" text-anchor="middle" transform="rotate(-90 {x0 - 48:.1f} {y0 + ph/2:.1f})">{escape(ylabel)}</text>')
    return sx, sy


def plot_1_propulsion_calibration(res: dict) -> None:
    rows = read_csv_rows("propulsion_calibration.csv")
    cal = res["propulsion_calibration_p80"]
    k_f = cal["k_f_n_s2"]
    g = 9.80665

    w, h = 980, 440
    lines = svg_header(
        w, h,
        "Propulsion Bench Calibration: T-Motor P80 III KV100 + G30×10.5 (12S ~48 V)",
        f"Quadratic fit k_F = {k_f:.4e} N/(rad/s)² (R² = {cal['r2_kf']:.5f})  |  k_M/k_F = {cal['moment_constant_m']:.4f} m  |  Hover FM = {cal['hover_figure_of_merit']:.3f}",
    )

    # Left panel: Thrust vs RPM
    sx, sy = draw_axes_panel(lines, 82, 85, 390, 290, 1500, 4000, 0, 160, "Rotor Speed (RPM)", "Static Thrust per Rotor (N)")
    fit_pts = []
    for rpm in range(1550, 3950, 50):
        om = rpm * 2 * math.pi / 60.0
        fit_pts.append((sx(rpm), sy(k_f * om * om)))
    lines.append(polyline(fit_pts, BLUE, 2.5))
    for r in rows:
        rpm = float(r["rpm"])
        tn = float(r["thrust_n"])
        lines.append(f'<circle cx="{sx(rpm):.1f}" cy="{sy(tn):.1f}" r="4.2" fill="#fff" stroke="{RED}" stroke-width="2"/>')
    # Hover operating point marker
    hov_rpm = res["baseline_summary"]["hover_rpm_sl"]
    hov_t = (res["baseline_summary"]["mtow_kg"] * g) / 6.0
    lines.append(f'<circle cx="{sx(hov_rpm):.1f}" cy="{sy(hov_t):.1f}" r="6.5" fill="{GREEN}" stroke="#fff" stroke-width="1.5"/>')
    lines.append(f'<text x="{sx(hov_rpm)+10:.1f}" y="{sy(hov_t)-8:.1f}" font-size="11" font-weight="600" fill="{GREEN}">Hover ({hov_t:.1f} N @ {hov_rpm:.0f} RPM)</text>')
    # Legend
    lines.append(f'<line x1="100" y1="105" x2="124" y2="105" stroke="{BLUE}" stroke-width="2.5"/>')
    lines.append(f'<text x="130" y="109" font-size="11" fill="{TEXT}">Quadratic fit (k_F·ω²)</text>')
    lines.append(f'<circle cx="112" cy="123" r="4" fill="#fff" stroke="{RED}" stroke-width="2"/>')
    lines.append(f'<text x="130" y="127" font-size="11" fill="{TEXT}">T-Motor bench datasheet (14 pts)</text>')

    # Right panel: Efficiency (gf/W) vs Thrust (N)
    sx2, sy2 = draw_axes_panel(lines, 560, 85, 390, 290, 20, 150, 5, 13, "Static Thrust per Rotor (N)", "Thrust Efficiency (gf/W)", yfmt="{:.0f}")
    eff_pts = [(sx2(float(r["thrust_n"])), sy2(float(r["eff_gf_per_w"]))) for r in rows]
    lines.append(polyline(eff_pts, TEAL, 2.5))
    for r in rows:
        lines.append(f'<circle cx="{sx2(float(r["thrust_n"])):.1f}" cy="{sy2(float(r["eff_gf_per_w"])):.1f}" r="3.8" fill="{TEAL}"/>')
    hov_eff = res["baseline_summary"]["hover_eff_gf_per_w"]
    lines.append(f'<line x1="{sx2(hov_t):.1f}" y1="85" x2="{sx2(hov_t):.1f}" y2="375" stroke="{GREEN}" stroke-width="1.3" stroke-dasharray="5,4"/>')
    lines.append(f'<text x="{sx2(hov_t)+6:.1f}" y="110" font-size="11" font-weight="600" fill="{GREEN}">Hover: {hov_eff:.2f} gf/W</text>')

    lines.append("</svg>")
    (OUT / "plot_1_propulsion_calibration.svg").write_text("\n".join(lines), encoding="utf-8")


def plot_2_mass_power_breakdown(res: dict) -> None:
    mb = res["mass_breakdown_kg"]
    mtow = res["baseline_summary"]["mtow_kg"]
    mass_items = [
        ("Battery (3× 12S 33 Ah)", mb["battery_3x_12s_33ah"], BLUE),
        ("Mission Payload", mb["payload"], AMBER),
        ("Bare CF Airframe", mb["airframe_bare_cf"], SLATE),
        ("Motors (6× P80 III)", mb["motors_6x_p80_iii"], TEAL),
        ("Avionics & Wiring", mb["avionics_wiring_sensors"], PURPLE),
        ("Props (6× G30×10.5)", mb["props_6x_g30x105"], "#0284c7"),
        ("ESCs (6× FLAME 80A)", mb["escs_6x_flame_80a"], GREEN),
        ("Payload Mount", mb["payload_mount"], "#94a3b8"),
    ]

    # Power breakdown at hover (from speed polar v=0 + avionics)
    polar0 = read_csv_rows("sweep_speed_polar.csv")[0]
    p_ind = float(polar0["p_induced_w"])
    p_prof = float(polar0["p_profile_w"])
    p_prop_bus = float(polar0["p_prop_bus_w"])
    p_elec_loss = max(0.0, p_prop_bus - (p_ind + p_prof))
    p_avio = res["baseline_summary"]["avionics_power_w"]
    p_tot = p_ind + p_prof + p_elec_loss + p_avio
    pwr_items = [
        ("Induced Power (Ideal×κ)", p_ind, BLUE),
        ("Blade Profile Power", p_prof, TEAL),
        ("Motor/ESC I²R & Core Loss", p_elec_loss, RED),
        ("Avionics & Comms (India)", p_avio, PURPLE),
    ]

    w, h = 980, 440
    lines = svg_header(
        w, h,
        "Baseline Mass Budget & Hover Power Breakdown (ISA MSL)",
        f"Converged MTOW = {mtow:.2f} kg (Payload fraction {100*mb['payload']/mtow:.1f}%, Battery fraction {100*mb['battery_3x_12s_33ah']/mtow:.1f}%)  |  Total Hover Power = {p_tot:.0f} W",
    )

    # Left: Horizontal bar chart for mass
    lines.append(f'<text x="32" y="88" font-size="13" font-weight="700" fill="{TEXT}">Mass Breakdown (kg)</text>')
    max_m = 16.0
    x_bar, bar_w, y_cur = 195, 240, 108
    for label, val, col in mass_items:
        bw = (val / max_m) * bar_w
        pct = 100.0 * val / mtow
        lines.append(f'<text x="{x_bar - 10}" y="{y_cur + 17}" font-size="11.5" fill="{TEXT}" text-anchor="end">{escape(label)}</text>')
        lines.append(f'<rect x="{x_bar}" y="{y_cur}" width="{bar_w}" height="24" rx="4" fill="{PANEL}" stroke="{GRID}"/>')
        lines.append(f'<rect x="{x_bar}" y="{y_cur}" width="{bw:.1f}" height="24" rx="4" fill="{col}"/>')
        lines.append(f'<text x="{x_bar + bw + 7:.1f}" y="{y_cur + 16}" font-size="11" font-weight="600" fill="{TEXT}">{val:.2f} kg ({pct:.1f}%)</text>')
        y_cur += 36

    # Right: Horizontal bar chart for hover power + summary KPI card
    lines.append(f'<text x="540" y="88" font-size="13" font-weight="700" fill="{TEXT}">Hover Power Breakdown (W)</text>')
    max_p = 3200.0
    x_p, pw_max, yp = 710, 185, 108
    for label, val, col in pwr_items:
        bw = (val / max_p) * pw_max
        pct = 100.0 * val / p_tot
        lines.append(f'<text x="{x_p - 10}" y="{yp + 17}" font-size="11.5" fill="{TEXT}" text-anchor="end">{escape(label)}</text>')
        lines.append(f'<rect x="{x_p}" y="{yp}" width="{pw_max}" height="24" rx="4" fill="{PANEL}" stroke="{GRID}"/>')
        lines.append(f'<rect x="{x_p}" y="{yp}" width="{bw:.1f}" height="24" rx="4" fill="{col}"/>')
        lines.append(f'<text x="{x_p + bw + 6:.1f}" y="{yp + 16}" font-size="10.5" font-weight="600" fill="{TEXT}">{val:.0f} W ({pct:.1f}%)</text>')
        yp += 40

    # KPI card bottom right
    b = res["baseline_summary"]
    lines.append(f'<rect x="540" y="290" width="405" height="106" rx="8" fill="{PANEL}" stroke="{GRID}" stroke-width="1.2"/>')
    lines.append(f'<text x="558" y="314" font-size="12" font-weight="700" fill="{TEXT}">Key Converged Design Metrics (India Compliant)</text>')
    kpis = [
        f"• Disk Loading: {b['disk_loading_kg_m2']:.2f} kg/m² ({b['disk_loading_n_m2']:.1f} N/m²)",
        f"• Wheelbase / Tip Gap: {b['wheelbase_m']:.2f} m / {b['rotor_tip_clearance_m']*1000:.0f} mm ({b['rotor_tip_clearance_pct_d']:.1f}% D)",
        f"• Hover Endurance: {b['endurance_hover_sl_80dod_min']:.1f} min (80% DoD) | {b['endurance_hover_sl_85dod_min']:.1f} min (85% DoD)",
        f"• Mission Endurance: {b['endurance_mission_sl_80dod_min']:.1f} min (80% DoD) | {b['endurance_mission_sl_85dod_min']:.1f} min (85% DoD)",
    ]
    for i, txt in enumerate(kpis):
        lines.append(f'<text x="558" y="{336 + i*17}" font-size="11" fill="{MUTED}">{escape(txt)}</text>')

    lines.append("</svg>")
    (OUT / "plot_2_mass_power_breakdown.svg").write_text("\n".join(lines), encoding="utf-8")


def plot_3_speed_power_polar(res: dict) -> None:
    rows = read_csv_rows("sweep_speed_polar.csv")
    w, h = 920, 440
    lines = svg_header(
        w, h,
        "Forward-Flight Power Polar (Glauert Momentum + Profile + Parasitic Drag)",
        "Baseline 38.23 kg Hexa-X at ISA MSL  |  Equivalent flat-plate area C_D·A = 0.336 m²",
    )
    sx, sy = draw_axes_panel(lines, 82, 82, 790, 295, 0, 20, 0, 4800, "Airspeed (m/s)", "Electrical / Mechanical Power (W)")

    def curve(col_key: str, color: str, width: float = 2.4, dash: str = "") -> None:
        pts = [(sx(float(r["speed_m_s"])), sy(float(r[col_key]))) for r in rows]
        lines.append(polyline(pts, color, width, dash))

    curve("p_total_w", BLUE, 3.0)
    curve("p_induced_w", TEAL, 2.0, "6,3")
    curve("p_profile_w", PURPLE, 2.0, "6,3")
    curve("p_parasitic_w", AMBER, 2.0, "4,3")

    # Best endurance & range markers
    ve = res["baseline_summary"]["best_endurance_speed_m_s"]
    pe = res["baseline_summary"]["best_endurance_power_w"]
    vr = res["baseline_summary"]["best_range_speed_m_s"]
    pr = float([r for r in rows if float(r["speed_m_s"]) == vr][0]["p_total_w"])

    lines.append(f'<circle cx="{sx(ve):.1f}" cy="{sy(pe):.1f}" r="6" fill="{GREEN}" stroke="#fff" stroke-width="1.5"/>')
    lines.append(f'<text x="{sx(ve):.1f}" y="{sy(pe)+22:.1f}" font-size="11" font-weight="700" fill="{GREEN}" text-anchor="middle">Min Power: {ve:.0f} m/s ({pe:.0f} W)</text>')

    lines.append(f'<line x1="{sx(0):.1f}" y1="{sy(0):.1f}" x2="{sx(vr):.1f}" y2="{sy(pr):.1f}" stroke="{RED}" stroke-width="1.2" stroke-dasharray="4,4"/>')
    lines.append(f'<circle cx="{sx(vr):.1f}" cy="{sy(pr):.1f}" r="6" fill="{RED}" stroke="#fff" stroke-width="1.5"/>')
    lines.append(f'<text x="{sx(vr)-8:.1f}" y="{sy(pr)-12:.1f}" font-size="11" font-weight="700" fill="{RED}" text-anchor="end">Max Range: {vr:.0f} m/s ({res["baseline_summary"]["best_range_80dod_km"]:.1f} km)</text>')

    # Legend box
    lx, ly = 650, 96
    lines.append(f'<rect x="{lx}" y="{ly}" width="208" height="90" rx="6" fill="#fff" stroke="{GRID}"/>')
    legend = [
        ("Total Bus Power", BLUE, ""),
        ("Induced Power (shaft)", TEAL, "6,3"),
        ("Profile Power (shaft)", PURPLE, "6,3"),
        ("Parasitic Drag Power", AMBER, "4,3"),
    ]
    for i, (lbl, col, dash) in enumerate(legend):
        yy = ly + 18 + i * 19
        d = f' stroke-dasharray="{dash}"' if dash else ""
        lines.append(f'<line x1="{lx+12}" y1="{yy}" x2="{lx+36}" y2="{yy}" stroke="{col}" stroke-width="2.4"{d}/>')
        lines.append(f'<text x="{lx+44}" y="{yy+4}" font-size="11" fill="{TEXT}">{escape(lbl)}</text>')

    lines.append("</svg>")
    (OUT / "plot_3_speed_power_polar.svg").write_text("\n".join(lines), encoding="utf-8")


def plot_4_mission_discharge(res: dict) -> None:
    rows = read_csv_rows("mission_discharge.csv")
    t_max = max(float(r["time_min"]) for r in rows) + 2.0
    m85 = res["mission_85dod_summary"]
    m80 = res["mission_80dod_summary"]

    w, h = 980, 440
    lines = svg_header(
        w, h,
        "Time-Stepped Mixed Mission Discharge (Climb + Cruise 12 m/s + Hover + Return)",
        f"12S3P Tattu 33 Ah Semi-Solid (4,396 Wh)  |  80% DoD = {m80['endurance_min']:.1f} min  |  85% DoD = {m85['endurance_min']:.1f} min  |  I²R Loss = {m85['wh_loss_ir']:.0f} Wh",
    )

    # Left: Cell terminal voltage & SoC (%)
    sx, sy = draw_axes_panel(lines, 82, 85, 390, 290, 0, t_max, 3.1, 4.3, "Mission Time (min)", "Cell Terminal Voltage (V)", yfmt="{:.2f}")
    v_pts = [(sx(float(r["time_min"])), sy(float(r["v_cell_v"]))) for r in rows]
    ocv_pts = [(sx(float(r["time_min"])), sy(float(r["v_ocv_v"]) / 12.0)) for r in rows]
    lines.append(polyline(ocv_pts, SLATE, 1.8, "5,3"))
    lines.append(polyline(v_pts, BLUE, 2.5))
    lines.append(f'<line x1="82" y1="{sy(3.30):.1f}" x2="472" y2="{sy(3.30):.1f}" stroke="{RED}" stroke-width="1.4" stroke-dasharray="5,4"/>')
    lines.append(f'<text x="90" y="{sy(3.30)-6:.1f}" font-size="10.5" font-weight="600" fill="{RED}">3.30 V/cell cutoff floor</text>')
    lines.append(f'<line x1="{sx(45):.1f}" y1="85" x2="{sx(45):.1f}" y2="375" stroke="{GREEN}" stroke-width="1.4" stroke-dasharray="4,4"/>')
    lines.append(f'<text x="{sx(45)-4:.1f}" y="102" font-size="10.5" font-weight="600" fill="{GREEN}" text-anchor="end">45 min target</text>')
    # Legend
    lines.append(f'<line x1="280" y1="104" x2="304" y2="104" stroke="{SLATE}" stroke-width="1.8" stroke-dasharray="5,3"/>')
    lines.append(f'<text x="310" y="108" font-size="11" fill="{TEXT}">Open-circuit V/cell</text>')
    lines.append(f'<line x1="280" y1="122" x2="304" y2="122" stroke="{BLUE}" stroke-width="2.5"/>')
    lines.append(f'<text x="310" y="126" font-size="11" fill="{TEXT}">Under-load V/cell</text>')

    # Right: Static TWR vs Mission Time
    sx2, sy2 = draw_axes_panel(lines, 560, 85, 390, 290, 0, t_max, 1.2, 2.6, "Mission Time (min)", "Available Static TWR (ratio)", yfmt="{:.1f}")
    twr_pts = [(sx2(float(r["time_min"])), sy2(float(r["twr_static"]))) for r in rows]
    lines.append(polyline(twr_pts, TEAL, 2.6))
    lines.append(f'<line x1="560" y1="{sy2(1.6):.1f}" x2="950" y2="{sy2(1.6):.1f}" stroke="{AMBER}" stroke-width="1.4" stroke-dasharray="5,4"/>')
    lines.append(f'<text x="568" y="{sy2(1.6)-6:.1f}" font-size="10.5" font-weight="600" fill="{AMBER}">Min EOD TWR Guideline (1.6:1)</text>')
    lines.append(f'<line x1="560" y1="{sy2(2.0):.1f}" x2="950" y2="{sy2(2.0):.1f}" stroke="{SLATE}" stroke-width="1.2" stroke-dasharray="3,4"/>')
    lines.append(f'<text x="568" y="{sy2(2.0)+14:.1f}" font-size="10.5" fill="{SLATE}">Nominal 2.0:1 reference</text>')
    lines.append(f'<line x1="{sx2(m85["endurance_min"]):.1f}" y1="85" x2="{sx2(m85["endurance_min"]):.1f}" y2="375" stroke="{GREEN}" stroke-width="1.4" stroke-dasharray="4,4"/>')
    lines.append(f'<text x="{sx2(m85["endurance_min"])-4:.1f}" y="102" font-size="10.5" font-weight="600" fill="{GREEN}" text-anchor="end">{m85["endurance_min"]:.1f} min</text>')

    lines.append("</svg>")
    (OUT / "plot_4_mission_discharge.svg").write_text("\n".join(lines), encoding="utf-8")


def plot_5_sweeps_envelope(res: dict) -> None:
    pl_rows = read_csv_rows("sweep_payload.csv")
    alt_rows = read_csv_rows("sweep_altitude.csv")

    w, h = 980, 440
    lines = svg_header(
        w, h,
        "Operational Endurance Envelope: Payload & India Altitude Derating",
        "Hover endurance with 20% SoC reserve (80% DoD) vs 15% reserve (85% DoD)  |  Target: 45+ min @ 10 kg payload",
    )

    # Left panel: Endurance vs Payload
    sx, sy = draw_axes_panel(lines, 82, 85, 390, 290, 0, 16, 25, 85, "Payload Mass (kg)", "Hover Endurance (min)")
    lines.append(polyline([(sx(float(r["payload_kg"])), sy(float(r["endurance_sl_85_min"]))) for r in pl_rows], BLUE, 2.5))
    lines.append(polyline([(sx(float(r["payload_kg"])), sy(float(r["endurance_sl_80_min"]))) for r in pl_rows], TEAL, 2.3))
    lines.append(polyline([(sx(float(r["payload_kg"])), sy(float(r["endurance_blr_80_min"]))) for r in pl_rows], AMBER, 2.1, "6,3"))
    lines.append(f'<line x1="82" y1="{sy(45):.1f}" x2="472" y2="{sy(45):.1f}" stroke="{RED}" stroke-width="1.4" stroke-dasharray="5,4"/>')
    lines.append(f'<text x="90" y="{sy(45)-6:.1f}" font-size="10.5" font-weight="600" fill="{RED}">45 min target</text>')
    lines.append(f'<line x1="{sx(10):.1f}" y1="85" x2="{sx(10):.1f}" y2="375" stroke="{SLATE}" stroke-width="1.2" stroke-dasharray="3,4"/>')
    # Legend
    lx, ly = 265, 96
    lines.append(f'<rect x="{lx}" y="{ly}" width="196" height="68" rx="5" fill="#fff" stroke="{GRID}"/>')
    for i, (lbl, col, dash) in enumerate([
        ("ISA MSL (85% DoD)", BLUE, ""),
        ("ISA MSL (80% DoD)", TEAL, ""),
        ("Bengaluru 920m 34°C (80%)", AMBER, "6,3"),
    ]):
        yy = ly + 16 + i * 19
        d = f' stroke-dasharray="{dash}"' if dash else ""
        lines.append(f'<line x1="{lx+10}" y1="{yy}" x2="{lx+30}" y2="{yy}" stroke="{col}" stroke-width="2.2"{d}/>')
        lines.append(f'<text x="{lx+36}" y="{yy+4}" font-size="10.5" fill="{TEXT}">{escape(lbl)}</text>')

    # Right panel: Altitude Sweep (ISA vs ISA+15C)
    sx2, sy2 = draw_axes_panel(lines, 560, 85, 390, 290, 0, 3500, 30, 52, "Altitude MSL (m)", "Hover Endurance at 10 kg (min)", xfmt="{:.0f}")
    lines.append(polyline([(sx2(float(r["altitude_m"])), sy2(float(r["endurance_isa_80_min"]))) for r in alt_rows], BLUE, 2.5))
    lines.append(polyline([(sx2(float(r["altitude_m"])), sy2(float(r["endurance_hot15_80_min"]))) for r in alt_rows], RED, 2.3, "6,3"))
    lines.append(f'<line x1="560" y1="{sy2(45):.1f}" x2="950" y2="{sy2(45):.1f}" stroke="{GREEN}" stroke-width="1.4" stroke-dasharray="5,4"/>')
    lines.append(f'<text x="568" y="{sy2(45)-6:.1f}" font-size="10.5" font-weight="600" fill="{GREEN}">45 min target</text>')

    # Plot India city markers on hot curve
    for atm in res["atmosphere_envelope"]:
        if atm["case"] in ("Delhi_216m_45C", "Bengaluru_920m_34C", "HighAlt_2000m_17C"):
            ax = sx2(atm["altitude_m"])
            ay = sy2(atm["endurance_hover_80dod_min"])
            lines.append(f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="4.5" fill="{AMBER}" stroke="#fff" stroke-width="1.2"/>')
            short = atm["case"].split("_")[0]
            lines.append(f'<text x="{ax+6:.1f}" y="{ay+14:.1f}" font-size="10" font-weight="600" fill="{AMBER}">{short}</text>')

    lx2, ly2 = 755, 96
    lines.append(f'<rect x="{lx2}" y="{ly2}" width="184" height="50" rx="5" fill="#fff" stroke="{GRID}"/>')
    for i, (lbl, col, dash) in enumerate([
        ("ISA Standard (80% DoD)", BLUE, ""),
        ("ISA + 15°C Hot (80% DoD)", RED, "6,3"),
    ]):
        yy = ly2 + 16 + i * 19
        d = f' stroke-dasharray="{dash}"' if dash else ""
        lines.append(f'<line x1="{lx2+10}" y1="{yy}" x2="{lx2+30}" y2="{yy}" stroke="{col}" stroke-width="2.2"{d}/>')
        lines.append(f'<text x="{lx2+36}" y="{yy+4}" font-size="10.5" fill="{TEXT}">{escape(lbl)}</text>')

    lines.append("</svg>")
    (OUT / "plot_5_sweeps_envelope.svg").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    res = json.loads((OUT / "model_results.json").read_text(encoding="utf-8"))
    plot_1_propulsion_calibration(res)
    plot_2_mass_power_breakdown(res)
    plot_3_speed_power_polar(res)
    plot_4_mission_discharge(res)
    plot_5_sweeps_envelope(res)
    print("Generated 5 SVG engineering plots in", OUT)


if __name__ == "__main__":
    main()
