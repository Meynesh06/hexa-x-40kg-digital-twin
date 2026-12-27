"""Rough comparison of aircraft types by kilometres of survey line per flight.

    python model/concepts.py              compare the types and write outputs/concepts/
    python model/concepts.py --self-test  reproduce published figures of real aircraft first

Every type gets the same battery, payload, air and reserve. Weights beyond the motors and packs are fractions taken from
real aircraft or our own CAD, so this ranks types; it does not size a design. SI units unless the name says otherwise.
"""
import json
import math
import sys
from pathlib import Path

import rev5

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "concepts"
C, O, R = (json.loads((ROOT / "design" / f"{n}.json").read_text()) for n in ("concepts", "options", "requirements"))
G = rev5.G_M_S2
PACK = O["batteries"][C["battery"]["value"]]
PACK_KG = rev5.worst_mass_kg(O, "battery", PACK)
USABLE_WH = rev5.assumption(O, "usable_energy_fraction") * PACK["capacity_ah"] * PACK["nominal_voltage_v"]
ELECTRONICS_W = rev5.assumption(O, "avionics_power_w") + R["payload_power_in_hover_time_w"]["value"]
MAX_KG = R["takeoff_mass_max_kg"]["value"]
AIR = rev5.density_kg_m3(*rev5.hover_air(R))
TUBE = O["arm_tubes"]["rockwest_46708"]
LOSS_PCT = R["hover_loss_allowance_pct"]["value"]
CASES = ("pessimistic", "expected", "optimistic")
TYPES = {"quad": "Four rotors", "hex": "Six rotors", "octo": "Eight rotors", "stacked": "Eight rotors in stacked pairs",
         "helicopter": "Single main rotor", "winged": "Winged, vertical takeoff"}
MOTOR_LOSS = {"quad": "falls", "winged": "falls if it happens in the few minutes of vertical flight; can glide or land under power otherwise",
              "helicopter": "survives with two motors on the rotor, as on the Velos V3; the rotor head has no backup"}


def pick(entry, case):
    if case == "expected" or "range" not in entry:
        return entry["value"]
    return entry["range"][case == "optimistic"]


def solve_mass(payload_kg, fixed_kg, fraction):
    """Takeoff weight when a fraction of it is structure."""
    return (payload_kg + fixed_kg) / (1 - fraction)


def lines_km(minutes, speed, turn_s, line_km):
    """Survey line flown in the time left after climb and landing, with a turn after every line."""
    line_s = 1000 * line_km / speed
    return max(0.0, 60 * minutes) / (line_s + turn_s) * line_km


def rotor_power_w(motor, count, mass_kg, factor=1.0):
    """Electrical hover power from the maker's table, as in the main search. None if a motor is outside its rating."""
    share_g = 1000 * mass_kg / count * factor ** (2 / 3)  # the bench thrust that costs `factor` more power
    if share_g > motor["rated_thrust_g"][1]:
        return None
    table = rev5.hover_table(motor, PACK["nominal_voltage_v"])
    return rev5.motors_power_w(table, rev5.density_ratio(motor, rev5.hover_air(R)), [share_g] * count, LOSS_PCT)


def lift_after_failure(motor, kind, count, mass_kg, factor):
    """Lift over weight with one motor lost, at the altitude limit, end-of-flight voltage and no tilting moment."""
    thin = (R["altitude_max_m"]["value"], R["temperature_at_altitude_max_c"]["value"])
    # Stacked: the other motor on that arm and one on the opposite arm keep it level, so six of eight can push.
    working = 6.0 if kind == "stacked" else sum(rev5.failure_thrusts(count))
    best_g = rev5.max_thrust_bench_g(O, motor, rev5.assumption(O, "end_of_flight_voltage_v")) / factor ** (2 / 3)
    return working * best_g * rev5.density_ratio(motor, thin) / (1000 * mass_kg)


def multirotor(kind, payload_kg, case):
    m = C["multirotor"]
    count, arms = {"quad": (4, 4), "hex": (6, 6), "octo": (8, 8), "stacked": (8, 4)}[kind]
    factor = pick(C["stacked_rotors"]["power_factor"], case) if kind == "stacked" else 1.0
    need = R["motor_failure_lift_ratio_min"]["value"]
    best = None
    for key, motor in O["motors"].items():
        radius = rev5.arm_radius_m(motor["propeller_diameter_m"], arms, rev5.assumption(O, "tip_gap_min_fraction_of_diameter"))
        arm_kg = arms * TUBE["mass_kg_per_m"] * (radius - rev5.assumption(O, "arm_root_radius_m")) * 1.05
        for packs in range(1, 7):
            fixed = m["equipment_kg"]["value"] + count * rev5.worst_mass_kg(O, "motor", motor) + arm_kg + packs * PACK_KG
            kg = solve_mass(payload_kg, fixed, pick(m["structure_fraction"], case))
            power = rotor_power_w(motor, count, kg, factor) if kg <= MAX_KG else None
            if power is None:
                continue
            lift = lift_after_failure(motor, kind, count, kg, factor)
            if kind != "quad" and lift < need:
                continue
            minutes = 60 * packs * USABLE_WH / (power + ELECTRONICS_W)
            if best is None or minutes > best["minutes"]:
                best = {"mass_kg": kg, "packs": packs, "minutes": minutes, "power_w": power + ELECTRONICS_W, "lift_after_failure": lift,
                        "span_m": 2 * radius + motor["propeller_diameter_m"], "motor": key}
    if best:
        useful, speed, turn = best["minutes"] - m["climb_and_landing_min"]["value"], m["survey_speed_m_s"]["value"], m["turn_s"]["value"]
        best["km"] = {str(n): lines_km(useful, speed, turn, n) for n in C["line_length_km"]["value"]}
        slow = C["gamma_speed_max_m_s"]["value"]
        best["slow_km"] = {str(n): lines_km(useful, slow, turn, n) for n in C["line_length_km"]["value"]}
    return best


def helicopter(payload_kg, case):
    h, m = C["helicopter"], C["multirotor"]
    best = None
    for packs in range(1, 7):
        kg = solve_mass(payload_kg, h["equipment_kg"]["value"] + packs * PACK_KG, pick(h["empty_fraction"], case))
        if kg > MAX_KG:
            break
        disc = kg / h["disc_loading_kg_m2"]["value"]
        power = helicopter_power_w(kg, disc, AIR, pick(h["efficiency"], case)) + ELECTRONICS_W
        minutes = 60 * packs * USABLE_WH / power
        if best is None or minutes > best["minutes"]:
            best = {"mass_kg": kg, "packs": packs, "minutes": minutes, "power_w": power, "span_m": 2 * math.sqrt(disc / math.pi)}
    if best:
        useful, turn = best["minutes"] - m["climb_and_landing_min"]["value"], m["turn_s"]["value"]
        for name, speed in (("km", h["survey_speed_m_s"]["value"]), ("slow_km", C["gamma_speed_max_m_s"]["value"])):
            best[name] = {str(n): lines_km(useful, speed, turn, n) for n in C["line_length_km"]["value"]}
    return best


def helicopter_power_w(mass_kg, disc_m2, density, efficiency):
    return (mass_kg * G) ** 1.5 / math.sqrt(2 * density * disc_m2) / efficiency


def cruise_w(mass_kg, speed, glide_times_efficiency):
    return mass_kg * G * speed / glide_times_efficiency


def winged(payload_kg, case):
    w = C["winged"]
    speed = pick(w["survey_speed_m_s"], case)
    sensor_w = 0.5 * AIR * pick(C["hanging_sensor_drag_area_m2"], case) * speed ** 3 / w["propulsion_efficiency"]["value"]
    best = None
    for packs in range(1, 7):
        kg = solve_mass(payload_kg, w["equipment_kg"]["value"] + packs * PACK_KG, pick(w["empty_fraction"], case))
        if kg > MAX_KG:
            break
        lift_w = rotor_power_w(O["motors"][w["lift_motor"]["value"]], 4, kg) or lift_estimate_w(kg)
        power = cruise_w(kg, speed, pick(w["glide_times_efficiency"], case)) + sensor_w + ELECTRONICS_W
        left_wh = packs * USABLE_WH - lift_w * pick(w["vertical_flight_min"], case) / 60
        minutes = 60 * left_wh / power
        if best is None or minutes > best["minutes"]:
            best = {"mass_kg": kg, "packs": packs, "minutes": minutes, "power_w": power, "lift_w": lift_w, "speed_m_s": speed}
    if best:
        radius = speed ** 2 / (G * math.tan(math.radians(w["bank_deg"]["value"])))
        # A teardrop turn onto the next line, taken as one full circle.
        turn = 2 * math.pi * radius / speed
        useful = best["minutes"] - w["climb_and_transit_min"]["value"]
        best["km"] = {str(n): lines_km(useful, speed, turn, n) for n in C["line_length_km"]["value"]}
        best["turn_s"] = turn
    return best


def lift_estimate_w(kg):
    """Vertical flight above the lift motors' hover rating, allowed for a few minutes: scale from their rated point."""
    motor = O["motors"][C["winged"]["lift_motor"]["value"]]
    rated_kg = 4 * motor["rated_thrust_g"][1] / 1000
    return rotor_power_w(motor, 4, rated_kg) * (kg / rated_kg) ** 1.5


def score(kind, payload_kg, case):
    if kind == "winged":
        return winged(payload_kg, case)
    return helicopter(payload_kg, case) if kind == "helicopter" else multirotor(kind, payload_kg, case)


# ---------------------------------------------------------------- real aircraft

def real_aircraft_tests():
    """[(what, ours, published, lowest and highest ratio accepted)]. Bands as in the main search, wider where a figure is a claim."""
    rows = [(f"{d['name']}, minutes", d["predicted_min"], d["published_min"], 0.80, 1.05)
            for d in rev5.real_drone_predictions(O, R) if d["use_in_test"]]
    real = C["real_aircraft"]

    f = real["flycart_30"]                    # a stacked aircraft: efficiency from the motor tables, loss from the stacked factor
    disc = f["rotors"] * math.pi * f["propeller_m"] ** 2 / 4
    for state in ("empty", "full"):
        thrust = f[f"{state}_kg"] * G
        loading_g = thrust / disc             # N/m2, matched to the motor tables
        eff = sorted(e for e in (table_efficiency(m, loading_g) for m in O["motors"].values()) if e)
        ideal = thrust ** 1.5 / math.sqrt(2 * 1.225 * disc)
        watts = ideal / eff[len(eff) // 2] * C["stacked_rotors"]["power_factor"]["value"] * (1 + LOSS_PCT / 100) + rev5.REAL_DRONE_AVIONICS_W
        rows.append((f"{f['name']}, {state} hover, minutes", 60 * f["energy_wh"] / watts, f[f"{state}_hover_min"], 0.80, 1.10))
    km = f["empty_hover_min"] * 60 * 15 / 1000
    rows.append((f"{f['name']}, distance at 15 m/s if survey power were hover power, km", km, f["empty_flight_km_at_15_m_s"], 0.85, 1.10))

    d = real["deltaquad_evo"]                 # the expected glide figure comes from FIXAR 025, so this one is a real test
    watts = cruise_w(d["mass_kg"], d["speed_m_s"], C["winged"]["glide_times_efficiency"]["value"])
    rows.append((f"{d['name']}, minutes", 60 * d["energy_wh"] / watts, d["time_min"], 0.70, 1.05))

    p = real["survey_paper"]
    spacing_km = p["line_spacing_m"] / 1000
    rows.append((f"{p['name']}: six rotors, km of line", multirotor("hex", 3, "expected")["km"]["1"], p["multirotor_km2"] / spacing_km, 0.5, 3.0))
    rows.append((f"{p['name']}: winged, km of line", winged(3, "expected")["km"]["1"], p["winged_km2"] / spacing_km, 0.5, 3.0))
    return rows


def table_efficiency(motor, loading_n_m2):
    """Ideal over electrical power of a motor and propeller at a disc loading. None outside its table."""
    table, d = rev5.hover_table(motor, 54.0), motor["propeller_diameter_m"]
    thrust = loading_n_m2 * math.pi * d ** 2 / 4
    grams = 1000 * thrust / G
    if not table["rows"][0][2] <= grams <= table["rows"][-1][2]:
        return None
    return rev5.ideal_power_w(thrust, rev5.density_kg_m3(0, motor["bench_temperature_c"]), d) / (table["voltage_v"] * rev5.current_a(table, grams))


def self_test():
    assert math.isclose(solve_mass(10, 10, 0.5), 40)
    assert math.isclose(lines_km(10, 10, 100, 1), 3)       # 100 s line and 100 s turn: 600 s give three lines
    assert math.isclose(cruise_w(10, 10, G), 100)
    assert math.isclose(helicopter_power_w(1 / G, 0.5, 1.0, 0.5), 2)
    # The hexacopter here must agree with the main search, which has its own code.
    kg, keys = 45.16, ("hobbywing_x9_g2l", 6, C["battery"]["value"], 2, "rockwest_46708")
    ours = 60 * 2 * USABLE_WH / (rotor_power_w(O["motors"][keys[0]], 6, kg) + ELECTRONICS_W)
    assert math.isclose(ours, rev5.evaluate(O, R, kg, keys)["hover_min"], rel_tol=1e-9)
    assert math.isclose(lift_after_failure(O["motors"][keys[0]], "hex", 6, kg, 1.0), rev5.evaluate(O, R, kg, keys)["failure_ratio"], rel_tol=1e-9)
    bad = 0
    for what, ours, published, low, high in real_aircraft_tests():
        ok = low <= ours / published <= high
        bad += not ok
        print(f"{'pass' if ok else 'FAIL'}  {what}: {ours:.1f} against {published:g}, ratio {ours / published:.2f} ({low:g} to {high:g})")
    if bad:
        sys.exit(f"self-test failed: {bad} real aircraft outside their band, so the comparison is not written")
    print("self-test passed")


# ---------------------------------------------------------------- output

def main():
    self_test()
    results = {k: {str(p): {c: score(k, p, c) for c in CASES} for p in C["payloads_kg"]["value"]} for k in TYPES}
    OUT.mkdir(parents=True, exist_ok=True)
    tests = [{"what": w, "ours": round(a, 2), "published": b, "ratio": round(a / b, 3)} for w, a, b, _, _ in real_aircraft_tests()]

    def rounded(x):
        return {k: rounded(v) for k, v in x.items()} if isinstance(x, dict) else round(x, 2) if isinstance(x, float) else x
    (OUT / "concepts.json").write_text(json.dumps({"tests": tests, "results": rounded(results)}, indent=1) + "\n")
    page = markdown(results)
    (OUT / "concepts.md").write_text(page)
    chart(results)
    print("\n" + page)


def markdown(results):
    def km(r, field="km", n="3"):
        cells = [r[c][field][n] if r[c] and field in r[c] else None for c in CASES]
        return "does not fit" if cells[1] is None else f"{cells[1]:.0f} ({cells[0]:.0f} to {cells[2]:.0f})" if cells[0] is not None else f"{cells[1]:.0f} (up to {cells[2]:.0f})"
    out = ["# Aircraft types compared", "", "Generated by `model/concepts.py`; do not edit. Rough estimates to rank types, not designs. Delhi, 45 C, 20% battery left, "
           f"at most {MAX_KG:g} kg. The best number of packs is chosen for each. Brackets: pessimistic to optimistic inputs."]
    for n in map(str, C["line_length_km"]["value"]):
        out += ["", f"## Survey line per flight, km, with {n} km lines", "", "| Type | " + " | ".join(f"{p} kg payload" for p in C["payloads_kg"]["value"]) + " |",
                "|---|" + "---:|" * len(C["payloads_kg"]["value"])]
        out += [f"| {TYPES[k]} | " + " | ".join(km(r[str(p)], n=n) for p in C["payloads_kg"]["value"]) + " |" for k, r in results.items()]
    out += ["", "## Expected case in detail", "", "| Type | Payload kg | Takeoff kg | Packs | Minutes | Power W | Lift after a motor failure |", "|---|---:|---:|---:|---:|---:|---|"]
    for k, r in results.items():
        for p in C["payloads_kg"]["value"]:
            e = r[str(p)]["expected"]
            if e:
                lift = f"{e['lift_after_failure']:.2f}" + ("" if e["lift_after_failure"] >= R["motor_failure_lift_ratio_min"]["value"] else ", **falls**") if "lift_after_failure" in e else MOTOR_LOSS[k]
                out.append(f"| {TYPES[k]} | {p} | {e['mass_kg']:.1f} | {e['packs']} | {e['minutes']:.0f} | {e['power_w']:.0f} | {lift} |")
    slow = C["gamma_speed_max_m_s"]["value"]
    out += ["", f"## Slow surveys, at most {slow:g} m/s, 1 km lines", "", "| Type | " + " | ".join(f"{p} kg payload" for p in C["payloads_kg"]["value"]) + " |",
            "|---|" + "---:|" * len(C["payloads_kg"]["value"])]
    out += [f"| {TYPES[k]} | " + (" | ".join(km(r[str(p)], "slow_km", "1") for p in C["payloads_kg"]["value"]) if k != "winged"
                                    else " | ".join("cannot fly this slowly" for _ in C["payloads_kg"]["value"])) + " |" for k, r in results.items()]
    out += ["", "## Not covered", "", "Cost, upkeep, wind, steep ground, battery current limits, structure and control. Winged and helicopter weights scale from much lighter aircraft.",
            "The drag of a hanging sensor is a guess, and matters most for the winged type.", "", "## Reproducing real aircraft", "", "| Test | Ours | Published | Ratio |", "|---|---:|---:|---:|"]
    out += [f"| {w} | {a:.1f} | {b:g} | {a / b:.2f} |" for w, a, b, _, _ in real_aircraft_tests()]
    return "\n".join(out) + "\n"


def chart(results):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"svg.hashsalt": "concepts", "font.size": 11})
    payloads = C["payloads_kg"]["value"]
    fig, axes = plt.subplots(1, len(payloads), figsize=(13, 4.2), sharey=True, sharex=True)
    for ax, p in zip(axes, payloads):
        for y, k in enumerate(reversed(TYPES)):
            r = results[k][str(p)]
            if not r["expected"]:
                ax.text(1, y, "does not fit", va="center", color="dimgray")
                continue
            low, mid, high = (r[c]["km"]["3"] if r[c] else 0 for c in CASES)
            ax.barh(y, mid, color="#2563eb" if k == "winged" else "#94a3b8", height=0.6)
            ax.plot([low, high], [y, y], color="black", linewidth=1.5)
            ax.text(max(high, mid) + 2, y, f"{mid:.0f} ({low:.0f} to {high:.0f})", va="center", fontsize=10)
        ax.set_title(f"{p} kg payload")
        ax.set_xlabel("km of survey line per flight")
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_yticks(range(len(TYPES)), list(reversed(TYPES.values())))
    axes[0].margins(x=0.35)
    fig.suptitle("Survey line per flight by aircraft type (3 km lines; black lines show pessimistic to optimistic)")
    fig.tight_layout()
    fig.savefig(OUT / "concepts.svg", metadata={"Date": None})
    plt.close(fig)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif sys.argv[1:]:
        sys.exit(__doc__)
    else:
        main()
