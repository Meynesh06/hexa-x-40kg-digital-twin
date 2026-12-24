#!/usr/bin/env python3
"""
Phase 2 Validator: Strict schema, SI unit, confidence-tag, source-grounding,
and India DGCA/WPC RF compliance validator for research/bucket_1..7.json.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESEARCH_DIR = ROOT / "research"

ALLOWED_CONFIDENCE = {
    "VERIFIED_DATASHEET",
    "VERIFIED_REGULATION",
    "ENGINEERING_ESTIMATE",
}

ALLOWED_UNITS = {
    # Base & derived SI + explicitly permitted mission units from spec
    "kg",
    "m",
    "m^2",
    "N",
    "W",
    "s",
    "K",
    "Pa",
    "rad",
    "rad/s",
    "rad/(s*V)",
    "m/s",
    "m/s^2",
    "kg/m",
    "kg/m^3",
    "Hz",
    "1/h",
    "MHz",
    "dBm",
    "Ohm",
    "Wh",
    "Wh/kg",
    "V",
    "A",
    "Ah",
    "N*s/m",
    "N*s",
    # Non-dimensional structural/index tags
    "ratio",
    "dimensionless",
    "flag",
    "count",
    "id",
}

FORBIDDEN_NON_SI_UNITS = {
    "g",
    "lb",
    "lbs",
    "oz",
    "ft",
    "in",
    "inch",
    "mm",
    "cm",
    "km",
    "mph",
    "knots",
    "deg",
    "C",
    "degC",
    "F",
    "mAh",
    "mOhm",
    "rpm",
    "RPM",
    "GHz",
    "kW",
    "kPa",
    "MPa",
    "GPa",
    "gf",
    "kgf",
}

SNAKE_CASE_RE = re.compile(r"^[a-z0-9_]+$")


def validate_all() -> int:
    errors: list[str] = []
    warnings: list[str] = []
    confidence_counts: Counter[str] = Counter()
    total_params = 0
    total_gaps = 0
    all_params: dict[str, dict] = {}

    expected_files = [RESEARCH_DIR / f"bucket_{i}.json" for i in range(1, 8)]
    for path in expected_files:
        if not path.exists():
            errors.append(f"MISSING FILE: {path}")
            continue

        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"INVALID JSON in {path.name}: {exc}")
            continue

        # Top-level schema
        required_top = {"bucket", "parameters", "open_gaps"}
        missing_top = required_top - set(data.keys())
        if missing_top:
            errors.append(f"{path.name}: missing top-level keys {sorted(missing_top)}")
            continue

        if not isinstance(data["bucket"], str) or not data["bucket"]:
            errors.append(f"{path.name}: 'bucket' must be a non-empty string")
        if not isinstance(data["parameters"], list) or len(data["parameters"]) == 0:
            errors.append(f"{path.name}: 'parameters' must be a non-empty list")
        if not isinstance(data["open_gaps"], list):
            errors.append(f"{path.name}: 'open_gaps' must be a list")
        else:
            total_gaps += len(data["open_gaps"])

        required_param = {
            "name",
            "value",
            "unit",
            "conditions",
            "confidence",
            "source_url",
            "notes",
        }
        for idx, p in enumerate(data["parameters"]):
            total_params += 1
            loc = f"{path.name}[{idx}] ({p.get('name', '?')})"
            missing_p = required_param - set(p.keys())
            if missing_p:
                errors.append(f"{loc}: missing keys {sorted(missing_p)}")
                continue

            name = p["name"]
            if not isinstance(name, str) or not SNAKE_CASE_RE.match(name):
                errors.append(f"{loc}: 'name' must be snake_case")
            if name in all_params:
                errors.append(f"{loc}: duplicate parameter key '{name}'")
            all_params[name] = p

            val = p["value"]
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                errors.append(f"{loc}: 'value' must be numeric, got {type(val).__name__}")

            unit = p["unit"]
            if unit in FORBIDDEN_NON_SI_UNITS:
                errors.append(f"{loc}: forbidden non-SI unit '{unit}'")
            elif unit not in ALLOWED_UNITS:
                errors.append(f"{loc}: unrecognized unit '{unit}'")

            conf = p["confidence"]
            if conf not in ALLOWED_CONFIDENCE:
                errors.append(f"{loc}: invalid confidence '{conf}'")
            else:
                confidence_counts[conf] += 1

            src = p["source_url"]
            if not isinstance(src, str) or len(src.strip()) < 8:
                errors.append(f"{loc}: 'source_url' is empty or too short")
            elif conf in {"VERIFIED_DATASHEET", "VERIFIED_REGULATION"} and not src.startswith(
                ("http://", "https://")
            ):
                errors.append(
                    f"{loc}: {conf} requires an HTTP(S) source_url, got '{src}'"
                )

    # --- Cross-bucket India DGCA & WPC compliance assertions ---
    if "wpc_india_telemetry_band_low_mhz" in all_params:
        lo = all_params["wpc_india_telemetry_band_low_mhz"]["value"]
        hi = all_params["wpc_india_telemetry_band_high_mhz"]["value"]
        if not (lo >= 865.0 and hi <= 867.0):
            errors.append(f"WPC violation: sub-GHz band {lo}-{hi} MHz outside 865-867 MHz")

    for name, p in all_params.items():
        if p.get("unit") == "MHz":
            v = p["value"]
            if 902.0 <= v <= 928.0:
                errors.append(f"CRITICAL WPC VIOLATION: {name}={v} MHz is inside prohibited 915 MHz band!")
            if "freq" in name and not (
                (865.0 <= v <= 867.0)
                or (2400.0 <= v <= 2483.5)
                or (5725.0 <= v <= 5875.0)
            ):
                errors.append(f"WPC violation: operating frequency {name}={v} MHz outside India de-licensed bands")

    if "dgca_green_zone_max_agl" in all_params:
        if all_params["dgca_green_zone_max_agl"]["value"] > 120.0:
            errors.append("DGCA violation: Green Zone max AGL exceeds 120 m")

    if "arm_radius_m" in all_params and "g30x105_diameter_m" in all_params:
        R = all_params["arm_radius_m"]["value"]
        D = all_params["g30x105_diameter_m"]["value"]
        gap = R - D
        if gap <= 0.05 * D:
            errors.append(f"Geometry violation: rotor tip gap {gap:.3f} m < 5% of D ({D:.3f} m)")
        elif gap < 0.10 * D:
            warnings.append(f"Tight tip clearance: {gap:.3f} m ({100*gap/D:.1f}% of D)")

    print("=" * 68)
    print("PHASE 2 RESEARCH VALIDATION SUMMARY")
    print("=" * 68)
    print(f"Files checked:        {len(expected_files)}")
    print(f"Total parameters:     {total_params}")
    print(f"Open gaps logged:     {total_gaps}")
    for k in sorted(ALLOWED_CONFIDENCE):
        pct = (100.0 * confidence_counts[k] / total_params) if total_params else 0.0
        print(f"  - {k:22s}: {confidence_counts[k]:3d} ({pct:5.1f}%)")
    if warnings:
        print("\nWARNINGS:")
        for w in warnings:
            print(f"  [WARN] {w}")
    if errors:
        print("\nERRORS:")
        for e in errors:
            print(f"  [FAIL] {e}")
        print("=" * 68)
        return 1

    print("\nSTATUS: PASS (0 errors — schema, SI units, grounding, India DGCA/WPC OK)")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    sys.exit(validate_all())
