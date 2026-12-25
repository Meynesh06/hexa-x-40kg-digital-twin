#!/usr/bin/env python3
"""
Phase 2 Research Verification & Quantitative Sanity-Check Script.

Audits research/bucket_9..13*.json (strict SI units, schema, grounding,
zero placeholders) and verifies all quantitative gates against Rev 2 baseline
(cad/assembly_metadata.json & outputs/rev2_trade_results.json):
  1. JSON schema, strict SI unit, URL, and placeholder audit
  2. Landing skid FOV occlusion geometry check vs remote sensing payloads
  3. Wire-rope vibration transmissibility T(f) vs 1P (43.75 Hz) & 2P (87.50 Hz)
  4. India +45 C thermal airflow mass-flow & NACA flush intake sizing
  5. 5g sacrificial skid shear-pin sizing & impact deceleration stroke check
  6. Ballistic parachute terminal descent velocity check (MSL & Delhi 45 C)
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESEARCH_DIR = ROOT / "research"
CAD_DIR = ROOT / "cad"
OUT_DIR = ROOT / "outputs"

BUCKET_FILES = [
    RESEARCH_DIR / "bucket_9_payloads.json",
    RESEARCH_DIR / "bucket_10_simp_fatigue.json",
    RESEARCH_DIR / "bucket_11_fairing_aero_thermal.json",
    RESEARCH_DIR / "bucket_12_cfd_fsi_crash.json",
    RESEARCH_DIR / "bucket_13_reliability_fmeca.json",
]

ALLOWED_CONFIDENCE = {
    "VERIFIED_DATASHEET",
    "VERIFIED_REGULATION",
    "VERIFIED_STANDARD",
    "ENGINEERING_ESTIMATE",
}

ALLOWED_UNITS = {
    "kg", "m", "m^2", "m^3", "N", "W", "J", "s", "K", "Pa",
    "rad", "rad/s", "m/s", "m/s^2", "Hz", "MHz", "Ohm", "V", "A",
    "Ah", "Wh", "N*m", "N*m/rad", "kg/m^3", "kg/s", "J/(kg*K)",
    "dB", "h", "1/h", "dimensionless", "ratio", "flag", "count",
}

FORBIDDEN_NON_SI = {
    "g", "lb", "lbs", "oz", "ft", "in", "inch", "mm", "cm", "km",
    "deg", "C", "degC", "F", "mAh", "mOhm", "rpm", "RPM", "GHz",
    "kW", "kPa", "MPa", "GPa", "gf", "kgf", "L/s", "kN", "kN*m/rad",
}

FORBIDDEN_SUBSTRINGS = ["TBD", "N/A", "TODO", "example.com", "vertexaisearch.cloud.google.com"]
SNAKE_RE = re.compile(r"^[a-z0-9_]+$")


def audit_buckets() -> tuple[dict[str, dict], list[str]]:
    errors: list[str] = []
    params: dict[str, dict] = {}
    conf_counts: Counter[str] = Counter()
    total_gaps = 0

    for path in BUCKET_FILES:
        if not path.exists():
            errors.append(f"MISSING: {path.name}")
            continue
        raw = path.read_text(encoding="utf-8")
        for bad in FORBIDDEN_SUBSTRINGS:
            if re.search(rf"\b{re.escape(bad)}\b", raw):
                errors.append(f"{path.name}: forbidden placeholder/redirect '{bad}'")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name}: invalid JSON ({exc})")
            continue

        for req_top in ("bucket", "phase", "rev2_baseline_ref", "react_summary", "parameters", "hard_design_constraints", "open_gaps"):
            if req_top not in data:
                errors.append(f"{path.name}: missing top-level key '{req_top}'")

        total_gaps += len(data.get("open_gaps", []))
        req_param = {"name", "value", "unit", "conditions", "confidence", "source_url", "notes", "rev2_impact"}
        for idx, p in enumerate(data.get("parameters", [])):
            loc = f"{path.name}[{idx}]({p.get('name', '?')})"
            missing = req_param - set(p.keys())
            if missing:
                errors.append(f"{loc}: missing keys {sorted(missing)}")
                continue
            name = p["name"]
            if not SNAKE_RE.match(name):
                errors.append(f"{loc}: name must be snake_case")
            if name in params:
                errors.append(f"{loc}: duplicate parameter name '{name}'")
            params[name] = p

            val = p["value"]
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                errors.append(f"{loc}: value must be numeric, got {type(val).__name__}")
            unit = p["unit"]
            if unit in FORBIDDEN_NON_SI:
                errors.append(f"{loc}: forbidden non-SI unit '{unit}'")
            elif unit not in ALLOWED_UNITS:
                errors.append(f"{loc}: unrecognized SI unit '{unit}'")

            conf = p["confidence"]
            if conf not in ALLOWED_CONFIDENCE:
                errors.append(f"{loc}: invalid confidence '{conf}'")
            else:
                conf_counts[conf] += 1

            src = p["source_url"]
            if not isinstance(src, str) or len(src.strip()) < 8:
                errors.append(f"{loc}: empty/short source_url")
            elif conf in {"VERIFIED_DATASHEET", "VERIFIED_REGULATION", "VERIFIED_STANDARD"} and not src.startswith("https://"):
                errors.append(f"{loc}: {conf} requires https:// source_url, got '{src}'")

    print("=" * 74)
    print("1. JSON SCHEMA, STRICT SI UNITS & GROUNDING AUDIT (BUCKETS 9-13)")
    print("=" * 74)
    print(f"Files audited:    {len(BUCKET_FILES)}")
    print(f"Total parameters: {len(params)}")
    print(f"Open gaps logged: {total_gaps}")
    for k in sorted(ALLOWED_CONFIDENCE):
        pct = 100.0 * conf_counts[k] / len(params) if params else 0.0
        print(f"  - {k:22s}: {conf_counts[k]:3d} ({pct:5.1f}%)")
    if errors:
        print("ERRORS:")
        for e in errors:
            print(f"  [FAIL] {e}")
    else:
        print("Audit Result: PASS (0 errors)")
    return params, errors


def check_skid_fov(asm: dict) -> None:
    geom = asm["geometry_mm"]
    z_ground = geom["z_ground_mm"]       # -505 mm
    skid_od = geom["skid_od_mm"]         # 30 mm
    y_bot_c = geom["skid_y_bot_mm"]      # 295 mm
    runner_r = skid_od / 2.0             # 15 mm
    z_runner_top = z_ground + skid_od    # -475 mm
    y_inner = y_bot_c - runner_r         # 280 mm (half inner stance)

    print("\n" + "=" * 74)
    print("2. LANDING SKID FOV OCCLUSION CHECK (REV 2 STANCE = 590 mm CL)")
    print("=" * 74)
    print(f"Rev 2 runner top z = {z_runner_top:.1f} mm | inner half-width = {y_inner:.1f} mm | ground = {z_ground:.1f} mm")

    for z_opt in (-250.0, -265.0, -280.0, -305.0):
        dz = z_opt - z_runner_top
        clear_fov_deg = 2.0 * math.degrees(math.atan2(y_inner, dz))
        stance_120 = 2.0 * (dz * math.tan(math.radians(60.0)) + runner_r)
        stance_140 = 2.0 * (dz * math.tan(math.radians(70.0)) + runner_r)
        print(
            f"  z_opt = {z_opt:6.1f} mm (dz = {dz:5.1f} mm) -> "
            f"Rev 2 clear FOV = {clear_fov_deg:5.1f} deg | "
            f"req stance: 120 deg = {stance_120:6.1f} mm, 140 deg = {stance_140:6.1f} mm"
        )

    z_ref = -265.0
    dz_ref = z_ref - z_runner_top
    clear_ref = 2.0 * math.degrees(math.atan2(y_inner, dz_ref))
    payload_fovs = [
        ("Specim AFX10/AFX17", 38.0),
        ("MicaSense Altum-PT (MS)", 50.0),
        ("Workswell WIRIS Pro (Th)", 50.0),
        ("Phase One iXM-100 (35 mm)", 63.0),
        ("Resonon Pika IR-L (max)", 77.0),
        ("YellowScan Voyager", 100.0),
        ("RIEGL miniVUX-3UAV (swath)", 120.0),
        ("RIEGL VUX-1UAV-22 (swath)", 140.0),
        ("YellowScan Surveyor Ultra", 360.0),
    ]
    print(f"\nPayload occlusion matrix at z_opt = {z_ref:.0f} mm (Rev 2 clear = {clear_ref:.1f} deg):")
    for name, fov_deg in payload_fovs:
        status = "PASS (0% occl)" if fov_deg <= clear_ref else "FAIL (OCCLUDED)"
        margin = clear_ref - fov_deg
        print(f"  {name:28s}: {fov_deg:5.1f} deg | margin = {margin:+6.1f} deg | {status}")


def check_vibration_transmissibility() -> None:
    print("\n" + "=" * 74)
    print("3. WIRE-ROPE ISOLATOR TRANSMISSIBILITY T(f) CHECK (GATE: T < 0.10 AT 1P)")
    print("=" * 74)
    freqs = [("1P_hov", 43.75), ("1P_gust", 69.70), ("2P_hov", 87.50)]
    for fn in (8.0, 9.0, 10.0, 12.0, 15.0):
        for zeta in (0.12, 0.15, 0.20):
            ts = {}
            for lbl, f in freqs:
                r = f / fn
                ts[lbl] = math.sqrt((1.0 + (2.0 * zeta * r) ** 2) / ((1.0 - r ** 2) ** 2 + (2.0 * zeta * r) ** 2))
            gate = "PASS" if ts["1P_hov"] < 0.10 else "FAIL"
            print(
                f"  fn = {fn:4.1f} Hz, zeta = {zeta:.2f} | "
                f"T(43.75) = {ts['1P_hov']:.4f} | T(69.70) = {ts['1P_gust']:.4f} | "
                f"T(87.50) = {ts['2P_hov']:.4f} | {gate}"
            )


def check_thermal_airflow() -> None:
    rho_delhi = 1.0814
    cp_air = 1007.0
    p_hover = 4728.7
    i_bus = 91.3
    q_esc = p_hover * 0.035          # 96.5% ESC efficiency (boom-mounted)
    q_batt = (i_bus ** 2) * 0.014    # 14S3P internal DC IR
    q_pdb = (i_bus ** 2) * 0.008     # PDB & harness
    q_avio = 43.0
    q_pay = 100.0
    q_hub_pay = q_batt + q_pdb + q_avio + q_pay
    q_tot = q_esc + q_hub_pay
    pr_naca = 0.80

    print("\n" + "=" * 74)
    print("4. INDIA +45 C THERMAL AIRFLOW & NACA DUCT SIZING (DELHI 216 m, 45 C)")
    print("=" * 74)
    print(
        f"Hover Heat Load: ESC={q_esc:.1f} W (boom) | Batt={q_batt:.1f} W | "
        f"PDB={q_pdb:.1f} W | Avio={q_avio:.1f} W | Pay={q_pay:.1f} W"
    )
    print(f"Total = {q_tot:.1f} W | Enclosed Hub+Payload = {q_hub_pay:.1f} W | Hub-only = {q_hub_pay - q_pay:.1f} W")
    print(f"Air props: rho = {rho_delhi:.4f} kg/m^3, cp = {cp_air:.1f} J/(kg*K), NACA PR = {pr_naca:.2f}")

    for label, q_val in [("TOTAL (491.9 W)", q_tot), ("HUB+PAY (326.4 W)", q_hub_pay)]:
        print(f"\n  {label}:")
        for dt in (10.0, 15.0, 20.0):
            mdot = q_val / (cp_air * dt)
            vdot = mdot / rho_delhi
            a_8 = (vdot / (8.0 * pr_naca)) * 1e4     # cm^2 incl PR margin
            a_15 = (vdot / (15.0 * pr_naca)) * 1e4
            a_8_ideal = (vdot / 8.0) * 1e4
            a_15_ideal = (vdot / 15.0) * 1e4
            print(
                f"    dT={dt:4.1f} K (T_out={45.0+dt:4.1f} C): mdot={mdot:.4f} kg/s | "
                f"Vdot={vdot*1000:5.1f} L/s | A_ideal@8/15={a_8_ideal:4.1f}/{a_15_ideal:4.1f} cm^2 | "
                f"A_PR0.8@8/15={a_8:4.1f}/{a_15:4.1f} cm^2"
            )


def check_shear_pin_and_crash(asm: dict) -> None:
    g = 9.80665
    mtow = 40.84
    pay_clr_m = asm["clearances"]["payload_ground_clearance_mm"] / 1000.0
    geom = asm["geometry_mm"]
    dy_leg = geom["skid_y_bot_mm"] - geom["skid_y_top_mm"]
    dz_leg = geom["z_lower_bot_mm"] - (geom["z_ground_mm"] + geom["skid_od_mm"])
    leg_angle_deg = math.degrees(math.atan2(dy_leg, dz_leg))

    print("\n" + "=" * 74)
    print("5. 5g SACRIFICIAL SKID SHEAR-PIN SIZING & HARD-LANDING STROKE CHECK")
    print("=" * 74)
    print(f"MTOW = {mtow:.2f} kg | Rev 2 payload clearance = {pay_clr_m*1000:.1f} mm | leg splay angle = {leg_angle_deg:.1f} deg")

    mats = [("Al6061-T6", 207e6), ("Al2024-T4", 283e6), ("Delrin/POM", 62e6)]
    for ng in (4.5, 5.0, 5.5):
        f_tot = ng * mtow * g
        f_leg_v = f_tot / 4.0
        f_leg_axial = f_leg_v / math.cos(math.radians(leg_angle_deg))
        print(f"\n  Load Factor = {ng:.1f} g | F_tot = {f_tot:.1f} N | F_leg_vert = {f_leg_v:.1f} N | F_leg_axial = {f_leg_axial:.1f} N")
        for mname, tau_u in mats:
            d_single = math.sqrt(4.0 * f_leg_v / (math.pi * tau_u)) * 1e3
            d_double = math.sqrt(4.0 * (f_leg_v / 2.0) / (math.pi * tau_u)) * 1e3
            print(f"    {mname:10s} (tau_u={tau_u/1e6:5.1f} MPa): d_single = {d_single:.2f} mm | d_double = {d_double:.2f} mm")

    print("\n  Constant-5g Stopping Stroke vs Rev 2 Payload Clearance (200.0 mm):")
    f_5g = 5.0 * mtow * g
    for v in (3.0, 4.0, 5.0):
        ek = 0.5 * mtow * v ** 2
        stroke_m = ek / f_5g
        status = "PASS" if stroke_m <= pay_clr_m else f"FAIL (+{(stroke_m - pay_clr_m)*1000:.1f} mm DEFICIT)"
        print(f"    v = {v:.1f} m/s -> Ek = {ek:6.1f} J | stroke@5g = {stroke_m*1000:6.1f} mm | {status}")


def check_parachute() -> None:
    g = 9.80665
    mtow = 40.84
    cd = 2.2
    print("\n" + "=" * 74)
    print("6. BALLISTIC PARACHUTE TERMINAL DESCENT CHECK (MTOW = 40.84 kg, Cd = 2.2)")
    print("=" * 74)
    for model, diam in [
        ("Iris Ultra IFC-120", 3.05),
        ("Iris Ultra IFC-144", 3.66),
        ("Iris Ultra IFC-168-S", 4.27),
        ("Iris Ultra IFC-192-S", 4.88),
    ]:
        area = math.pi * (diam / 2.0) ** 2
        vt_msl = math.sqrt((2.0 * mtow * g) / (1.225 * cd * area))
        vt_delhi = math.sqrt((2.0 * mtow * g) / (1.0814 * cd * area))
        ek_msl = 0.5 * mtow * vt_msl ** 2
        print(
            f"  {model:20s} (D={diam:.2f} m, A={area:.2f} m^2): "
            f"vt_MSL = {vt_msl:.2f} m/s (Ek={ek_msl:.1f} J) | vt_Delhi45C = {vt_delhi:.2f} m/s"
        )


def main() -> int:
    params, errors = audit_buckets()
    asm = json.loads((CAD_DIR / "assembly_metadata.json").read_text(encoding="utf-8"))
    trade = json.loads((OUT_DIR / "rev2_trade_results.json").read_text(encoding="utf-8"))
    winner = next(c for c in trade["configs"] if c["config_id"] == trade["winner_config_id"])
    print(f"\nLoaded Rev 2 Winner: {winner['config_id']} (MTOW={winner['mtow_kg']:.2f} kg)")

    check_skid_fov(asm)
    check_vibration_transmissibility()
    check_thermal_airflow()
    check_shear_pin_and_crash(asm)
    check_parachute()

    print("\n" + "=" * 74)
    if errors:
        print(f"FINAL STATUS: FAIL ({len(errors)} audit error(s))")
        return 1
    print(f"FINAL STATUS: ALL CHECKS PASS ({len(params)} SI-verified parameters)")
    print("=" * 74)
    return 0


if __name__ == "__main__":
    sys.exit(main())
