"""Can four fixed rotors both lift the winged drone and pull it along? Size that design and compare it with separate motors.

    .venv/bin/python winged/shared_rotors.py              search, and write winged/results/shared_rotors.{json,md,svg}
    .venv/bin/python winged/shared_rotors.py --self-test  the rotor model against test tables and a real aircraft first

The rotors are fixed to the aircraft and lean forward. To hover, the aircraft tips back until they point straight up; to cruise
it levels out, so they pull forwards and still carry part of the weight. Only real motor and propeller sets are used: each one is
fitted to its own bench table, then rotor theory carries it into forward flight. Weights come from winged/sizing.py.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import brentq, least_squares

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sizing  # noqa: E402

G, HOT, THIN = sizing.G, sizing.HOT, sizing.THIN
given, limit, density = sizing.given, sizing.limit, sizing.rev5.density_kg_m3
CASES = sizing.CASES
SOLIDITY, SLOPE, CAMBER = 0.06, 5.7, 0.07       # blade area over disc area, lift per radian, no-lift angle: usual for these propellers
KAPPA = 1.15                                    # induced power over ideal
URL = "https://www.ligpower.com/product/"
# Bench rows: thrust g, rpm, torque N m, electrical W. Weights in kg; controller weights are placeholders, as are most propeller weights.
# Left out: MN701-S and MN705-S, whose tables imply motors 96 to 97% efficient, which is not believable.
ROTORS = {
    "v505": ("T-Motor V505 KV260, 17x5.8", 17, 0.255, 0.075, 0.03, 22, [(2329, 5293, .47, 359.8), (3203, 6202, .63, 558.1), (4093, 6993, .82, 780.7), (5149, 7817, 1.02, 1088), (6292, 8580, 1.25, 1451), (8741, 10075, 1.76, 2484)], URL + "v505-vtol-motor.html"),
    "v602": ("T-Motor V602 KV180, 22x7.4", 22, 0.345, 0.075, 0.05, 22, [(2407, 3016, .62, 243.9), (3527, 3594, .91, 417.6), (4646, 4069, 1.20, 624.4), (5737, 4478, 1.48, 852.6), (6986, 4887, 1.81, 1147), (9749, 5700, 2.56, 1990)], URL + "v602-vtol-motor.html"),
    "v605": ("T-Motor V605 KV210, 22x7.4", 22, 0.385, 0.109, 0.05, 22, [(2898, 3444, .73, 345.4), (4385, 4226, 1.09, 618.2), (5788, 4859, 1.44, 927.1), (7383, 5487, 1.84, 1334), (9108, 6025, 2.28, 1827), (12761, 7036, 3.26, 3183)], URL + "v605-vtol-motor.html"),
    "mn8012": ("T-Motor MN8012 KV100, 28x9.2", 28, 0.351, 0.075, 0.085, 25, [(1674, 1632, .55, 125), (2565, 2003, .83, 217), (3810, 2412, 1.22, 374), (5132, 2781, 1.61, 563), (6513, 3125, 2.03, 796), (9546, 3751, 2.97, 1399)], URL + "mn8012-motor-antigravity-type.html"),
    "mn8012_30": ("T-Motor MN8012 KV100, 30x10.5", 30, 0.351, 0.075, 0.097, 25, [(2285, 1581, .80, 172), (3636, 1984, 1.27, 324), (5109, 2339, 1.77, 528), (6663, 2654, 2.30, 783), (8344, 2954, 2.87, 1095), (11826, 3483, 4.06, 1873)], URL + "mn8012-motor-antigravity-type.html"),
    "mn8014": ("T-Motor MN8014 KV100, 30x10.5", 30, 0.439, 0.109, 0.097, 25, [(2720, 1725, .94, 220), (3949, 2062, 1.36, 370), (5851, 2494, 2.01, 642), (7798, 2865, 2.67, 987), (9815, 3198, 3.36, 1392), (13940, 3775, 4.79, 2423)], URL + "mn8014-motor-antigravity-type.html"),
}
ROTOR_COUNT = 4
# value, cautious, optimistic, source
CHOICES = {
    "parachute_kg": (0.65, 0.9, 0.6, "sourced: DRS-25 about 0.60 to 0.65 kg, ParaSafe 0.65 to 0.9 kg, listings only"),
    "backup_battery_kg": (0.15, 0.25, 0.1, "assumed: runs controls and parachute if the main battery fails; carried when there is one main battery"),
    "parasitic_drag": (0.040, 0.048, 0.034, "assumed: a little under the 0.045 of the design with stopped propellers"),
    "body_tilt_extra_kg": (0.3, 0.5, 0.1, "assumed: legs that let it stand tipped back"),
}
LIFT_RESERVE = 1.5      # full thrust over weight at 2000 m, proposed: enough to climb and to fight gusts
LEANS = range(10, 45, 5)   # for the chart
# Lean and span were chosen on 2026-12-27: more lean or span adds about 2 km, but the aircraft must then stand tipped further back
# and the wing gets too thin for its spar.
SETTINGS = {"lean_deg": (20,), "cruise_m_s": (limit("cruise_speed_m_s")[0], sum(limit("cruise_speed_m_s")) / 2, limit("cruise_speed_m_s")[1]), "span_m": (3.75,), "stall_m_s": (13.0, 13.5, 14.5), "battery_count": (1, 2)}


def spar_tube(mass_kg, span, chord):
    """A round carbon tube as thick as the wing allows, with the thinnest wall of 2 mm or more that is strong enough. (outside mm, inside mm, MPa with the safety factor, kg)"""
    lift = given("load_factor") * limit("strength_safety_factor") * mass_kg * G
    moment = lift / 2 * 4 / (3 * math.pi) * span / 2
    outside = math.floor(0.8 * given("wing_thickness") * chord * 1000)
    for wall in (2, 2.5, 3, 4):
        inside = outside - 2 * wall
        stress = moment * 1000 / (math.pi / 32 * (outside ** 4 - inside ** 4) / outside)
        if stress <= given("spar_strength_mpa"):
            break
    return outside, inside, stress, math.pi / 4 * (outside ** 2 - inside ** 2) * 1.53e-3 * span


def choice(name, case):
    return CHOICES[name][CASES.index(case) if case != "expected" else 0] if case != "cautious" else CHOICES[name][1]


# ---------------------------------------------------------------- one rotor

class Rotor:
    """A real propeller and motor, fitted to its bench table: blade angle, blade drag and motor losses."""

    def __init__(self, key):
        self.name, inches, self.motor_kg, self.controller_kg, self.propeller_kg, temperature, self.rows, self.source = ROTORS[key]
        self.radius = inches * 0.0254 / 2
        self.area = math.pi * self.radius ** 2
        self.bench = density(0, temperature)

        def misfit(x):
            out = []
            for grams, rpm, torque, _ in self.rows:
                tip = rpm * math.pi / 30 * self.radius
                thrust, power = self.hover_at(tip, self.bench, x[0], x[1])
                out += [math.log(thrust * 1000 / G / grams), math.log(power / (torque * rpm * math.pi / 30))]
            return out
        self.angle, self.blade_drag = least_squares(misfit, [0.1, 0.02]).x
        self.fit_error = float(np.max(np.abs(np.expm1(misfit((self.angle, self.blade_drag))))))
        speed = np.array([r[1] * math.pi / 30 for r in self.rows])
        torque = np.array([r[2] for r in self.rows])
        lost = np.array([r[3] for r in self.rows]) - speed * torque
        self.losses = np.maximum(0, np.linalg.lstsq(np.stack([speed, torque ** 2], 1), lost, rcond=None)[0])
        self.top_tip = self.rows[-1][1] * math.pi / 30 * self.radius
        self.top_torque = self.rows[-1][2]

    def thrust_coefficient(self, inflow, slip, angle):
        """slip: speed along the disc over tip speed. The blade angle falls towards the tip as on a propeller, plus camber."""
        return SOLIDITY * SLOPE / 2 * (angle * (0.5 + 0.95 * slip ** 2) + CAMBER * (1 / 3 + slip ** 2 / 2) - inflow / 2)

    def hover_at(self, tip, rho, angle, blade_drag):
        inflow = brentq(lambda x: 2 * x * x - self.thrust_coefficient(x, 0, angle), 0, 1)
        thrust = 2 * inflow ** 2 * rho * self.area * tip ** 2
        return thrust, KAPPA * thrust * inflow * tip + SOLIDITY * blade_drag / 8 * rho * self.area * tip ** 3

    def working(self, thrust, through, along, rho):
        """Shaft power, tip speed and electrical power for a thrust, with air moving through and along the disc. None if out of reach."""
        ideal = brentq(lambda v: thrust - 2 * rho * self.area * v * math.hypot(along, through + v), 0, 60)

        def excess(tip):
            return self.thrust_coefficient((through + ideal) / tip, along / tip, self.angle) * rho * self.area * tip ** 2 - thrust
        high = 1.5 * self.top_tip
        if excess(high) < 0:
            return None
        tip = brentq(excess, 5, high)
        slip = along / tip
        shaft = thrust * (through + KAPPA * ideal) + SOLIDITY * self.blade_drag / 8 * (1 + 4.65 * slip ** 2) * rho * self.area * tip ** 3
        speed = tip / self.radius
        torque = shaft / speed
        if tip > self.top_tip or torque > self.top_torque or slip > 0.5:
            return None
        return shaft, tip, shaft + self.losses @ [speed, torque ** 2]

    def most_thrust(self, rho):
        return self.rows[-1][0] / 1000 * G * rho / self.bench


FITTED = {k: Rotor(k) for k in ROTORS}


def cruise(rotor, count, mass_kg, speed, lean, span, area, parasitic, rho, extra_drag=0.0):
    """Share the weight between wing and rotors so that nothing accelerates. Returns electrical W of all rotors, or None."""
    weight, a = mass_kg * G, math.radians(lean)

    def pull_short(total):          # rotors: total x sin(lean) forwards, total x cos(lean) upwards
        lift = weight - total * math.cos(a)
        return total * math.sin(a) - sizing.drag_n(max(lift, 0) / G, speed, span, area, parasitic, rho) - extra_drag
    top = weight / max(math.cos(a), 0.05)
    if pull_short(top) < 0:
        return None
    total = brentq(pull_short, 0, top)
    one = rotor.working(total / count, speed * math.sin(a), speed * math.cos(a), rho)
    return one and {"electrical_w": count * one[2], "thrust_n": total, "carried_by_rotors": total * math.cos(a) / weight, "rpm": one[1] / rotor.radius * 30 / math.pi}


# ---------------------------------------------------------------- the aircraft

def aircraft(key, battery, count_b, span, stall, case="expected", area=None):
    """Takeoff weight and wing of a design, from the weights in sizing.py. None if it runs away."""
    rotor, pack = FITTED[key], sizing.D["batteries"][battery]
    motor = {"propeller_m": 2 * rotor.radius}
    layout = sizing.D["lift_layouts"]["four"]
    loads = {"payload": limit("payload_mass_kg"), "batteries": count_b * (pack["mass_kg"] + pack["mass_tolerance_kg"]),
             "rotors, motors, controllers": ROTOR_COUNT * (rotor.motor_kg + rotor.controller_kg + rotor.propeller_kg),
             "equipment": given("equipment_kg", case), "parachute": choice("parachute_kg", case),
             "backup battery": choice("backup_battery_kg", case) if count_b == 1 else 0, "legs for standing tipped back": choice("body_tilt_extra_kg", case)}
    mass = 20.0
    for _ in range(100):
        wing = area or sizing.wing_area(mass, stall, given("max_lift_coefficient", case), HOT)
        arm, tailplane, fin = sizing.tail(layout, motor, wing / span, span, wing)
        front = sizing.positions(layout, motor, wing / span)[0][0]
        frame = sizing.frame_kg(mass, span, wing, case, tailplane + fin, sizing.boom_m(motor, layout, wing / span), front + arm + 0.2)
        frame["spar"] = spar_tube(mass, span, wing / span)[3]       # sizing.py takes thin caps at full depth, which is too light for a tube
        new = sum(loads.values()) + sum(frame.values())
        if new > 60:
            return None
        if abs(new - mass) < 1e-6:
            break
        mass = new
    return {"mass": mass, "wing": wing, "tail": (arm, tailplane, fin), "spar": spar_tube(mass, span, wing / span), "weights": {**loads, **frame}}


def fly(design, case="expected", area=None, body=None):
    """Everything about one design. design: rotor, battery, battery_count, span_m, stall_m_s, lean_deg, cruise_m_s."""
    body = body or aircraft(design["rotor"], design["battery"], design["battery_count"], design["span_m"], design["stall_m_s"], case, area)
    if not body:
        return None
    rotor, pack, mass = FITTED[design["rotor"]], sizing.D["batteries"][design["battery"]], body["mass"]
    kept = sum(sizing.lift_kept(sizing.D["lift_layouts"]["four"], {"propeller_m": 2 * rotor.radius}, body["wing"] / design["span_m"], case)) / 4
    hover = rotor.working(mass * G / ROTOR_COUNT / kept, 0, 0, HOT)
    speed = design["cruise_m_s"]
    sensor = 0.5 * HOT * given("hanging_sensor_drag_area_m2", case) * speed ** 2
    level = cruise(rotor, ROTOR_COUNT, mass, speed, design["lean_deg"], design["span_m"], body["wing"], choice("parasitic_drag", case), HOT, sensor)
    if not hover or not level:
        return None
    loss = 1 + given("electrical_loss_pct") / 100
    extra = given("avionics_power_w") + limit("payload_power_w")
    hover_w, cruise_w = ROTOR_COUNT * hover[2] * loss + extra, level["electrical_w"] * loss + extra
    usable = given("usable_energy_fraction") * design["battery_count"] * pack["energy_wh"]
    minutes = 60 * (usable - hover_w * given("vertical_flight_min", case) / 60) / cruise_w
    turn = 2 * math.pi * speed / (G * math.tan(math.radians(given("bank_deg"))))
    line = given("line_length_km")
    km = max(0, 60 * (minutes - given("climb_and_transit_min"))) / (1000 * line / speed + turn) * line
    volts = pack["cells"] * given("end_of_flight_cell_v")
    stall = math.sqrt(2 * mass * G / (HOT * body["wing"] * given("max_lift_coefficient", case)))
    out = {**design, "takeoff_kg": mass, "wing_area_m2": body["wing"], "survey_km": km, "flight_min": minutes, "hover_w": hover_w, "cruise_w": cruise_w,
           "carried_by_rotors": level["carried_by_rotors"], "cruise_rpm": level["rpm"], "hover_rpm": hover[1] / rotor.radius * 30 / math.pi, "stall_now_m_s": stall,
           "lift_reserve": ROTOR_COUNT * rotor.most_thrust(THIN) * kept / (mass * G), "hover_a_per_battery": hover_w / volts / design["battery_count"],
           "battery_constant_a": pack["constant_current_a"], "tail_arm_m": body["tail"][0], "tailplane_m2": body["tail"][1], "fin_m2": body["tail"][2],
           "spar_mm_mpa_kg": list(body["spar"]), "weights_kg": body["weights"]}
    out["rejected"] = [why for why, bad in [("too heavy", mass > limit("takeoff_mass_max_kg")), ("too short a survey", km < limit("survey_line_min_km")),
                                            ("too little lift in reserve", out["lift_reserve"] < LIFT_RESERVE), ("stalls too fast", stall > limit("stall_speed_max_m_s") + 1e-6),
                                            ("battery overloaded in vertical flight", out["hover_a_per_battery"] > out["battery_constant_a"])] if bad]
    return out


def search():
    found = []
    s = SETTINGS
    for key in ROTORS:
        for battery in sizing.D["batteries"]:
            for count_b in s["battery_count"]:
                for span in s["span_m"]:
                    for stall in s["stall_m_s"]:
                        body = aircraft(key, battery, count_b, span, stall)
                        if not body or body["mass"] > 30:
                            continue
                        rows = [fly({"rotor": key, "battery": battery, "battery_count": count_b, "span_m": span, "stall_m_s": stall, "lean_deg": lean, "cruise_m_s": v}, body=body)
                                for lean in s["lean_deg"] for v in s["cruise_m_s"]]
                        found += [r for r in rows if r]
    return found


def again(r, case):
    """The same aircraft and wing with other inputs."""
    return fly({k: r[k] for k in ("rotor", "battery", "battery_count", "span_m", "stall_m_s", "lean_deg", "cruise_m_s")}, case, r["wing_area_m2"])


# ---------------------------------------------------------------- tests

FIXAR = {"mass_kg": 24.9, "speed_m_s": 16, "span_m": 2.8, "lean_deg": 48, "cruise_w": (400, 600), "average_w": 2397.6 / 3.5,
         "source": "Rotors at about 42 degrees to the ground when standing, so 48 from upright; 400 to 600 W for all four motors in cruise, 2 kW in hover, https://www.uncrewed-systems.com/?p=15541. "
                   "210 minutes on 2398 Wh, datasheet. Wing area is not published: 2.0 m2 assumed for its double wing. Its KDE propellers are not named: the 28 to 30 inch sets here stand in"}


def self_test():
    r = FITTED["mn8012"]
    # Theory at rest: ideal induced speed for 50 N is sqrt(T / 2 rho A).
    still = math.sqrt(50 / (2 * 1.225 * r.area))
    got = r.working(50, 0, 0, 1.225)
    assert got[0] > 50 * still, "shaft power below the ideal"
    # Climbing at speed V costs at least thrust x V more than ideal hover saves.
    assert r.working(50, 5, 0, 1.225)[0] > got[0]
    # A little speed along the disc makes lifting cheaper, as for any helicopter.
    assert r.working(50, 0, 10, 1.225)[0] < got[0]
    outside, inside, stress, _ = spar_tube(20.5, 3.75, 0.336)      # by hand: 5.7 x 201 N, half at 0.796 m, is 456 N m; a 32/28 tube has 1331 mm3
    assert (outside, inside) == (32, 28) and math.isclose(stress, 342, rel_tol=0.01)
    for name, rotor in FITTED.items():
        assert rotor.fit_error < 0.12, (name, rotor.fit_error)
        best = max(q * n * math.pi / 30 / w for _, n, q, w in rotor.rows)
        assert best < 0.92, f"{name}: its table implies a motor {best:.0%} efficient"
        for grams, rpm, torque, watts in rotor.rows[1:-1]:       # the last row is the motor's limit, where a small misfit goes over it
            shaft, tip, electrical = rotor.working(grams / 1000 * G, 0, 0, rotor.bench)
            assert math.isclose(electrical, watts, rel_tol=0.15), (name, grams, electrical, watts)
    print("rotor fits: worst miss on thrust or torque " + ", ".join(f"{k} {100 * v.fit_error:.0f}%" for k, v in FITTED.items()))
    bad = 0
    for what, watts, low, high in fixar_test():
        ok = low <= watts <= high
        bad += not ok
        print(f"{'pass' if ok else 'FAIL'}  {what}: {watts:.0f} W, accepted {low:.0f} to {high:.0f}")
    if bad:
        sys.exit("self-test failed: FIXAR 025 is not reproduced, nothing written")
    print("self-test passed")


def fixar_test():
    """Cruise power of a real aircraft with four fixed leaning rotors: from 25% under its lowest published figure to 25% over its highest."""
    rows = []
    for key in ("mn8012", "mn8012_30"):
        level = cruise(FITTED[key], 4, FIXAR["mass_kg"], FIXAR["speed_m_s"], FIXAR["lean_deg"], FIXAR["span_m"], 2.0, CHOICES["parasitic_drag"][0], 1.225)
        rows.append((f"FIXAR 025 in cruise, with {FITTED[key].name}", level["electrical_w"] if level else float("inf"), 0.75 * FIXAR["cruise_w"][0], 1.25 * FIXAR["average_w"]))
    return rows


# ---------------------------------------------------------------- output

def old_designs():
    """Separate motors, from winged/sizing.py, by the new failure rules. (name, motors, result)"""
    out = []
    for layout, name, chute in (("nose_and_tail", "Six lift motors and a cruise motor, no parachute", 0.0), ("four", "Four lift motors, a cruise motor and a parachute", CHOICES["parachute_kg"][0])):
        held = sizing.D["assumptions"]["equipment_kg"]
        kept = held["value"]
        held["value"] = kept + chute
        rows = [r for r in sizing.search() if r["layout"] == layout and "falls after a motor loss" not in set(r["rejected"]) - ({"falls after a motor loss"} if chute else set())]
        held["value"] = kept
        ignore = {"cannot land after losing a battery"} | ({"falls after a motor loss"} if chute else set())
        fits = [r for r in rows if set(r["rejected"]) <= ignore]
        if chute:
            fits = [r for r in fits if reserve_of_old(r) >= LIFT_RESERVE]
        best = max(fits, key=lambda r: r["survey_km"], default=None)
        out.append((name, (7 if layout == "nose_and_tail" else 5), best))
    return out


def reserve_of_old(r):
    m, l, chord = sizing.D["lift_motors"][r["motor"]], sizing.D["lift_layouts"][r["layout"]], r["wing_area_m2"] / r["span_m"]
    return sum(sizing.lift_kept(l, m, chord, "expected")) * m["rows"][-1][0] / 1000 * THIN / density(0, m["bench_temperature_c"]) / r["takeoff_kg"]


def strength(r):
    """Designs that hold up with cautious inputs first, then distance with those inputs."""
    c = again(r, "cautious")
    return (-len(c["rejected"]), c["survey_km"]) if c else (-9, 0)


def main():
    self_test()
    found = search()
    passing = [r for r in found if not r["rejected"]]
    best = {n: max((r for r in passing if r["battery_count"] == n), key=strength, default=None) for n in (1, 2)}
    old = old_designs()
    report = {"tried": len(found), "passing": len(passing), "fixar": [{"what": w, "ours_w": float(x)} for w, x, _, _ in fixar_test()],
              "best": {str(n): r and {c: again(r, c) for c in CASES} for n, r in best.items()}, "separate_motors": [{"name": n, "motors": k, "design": r} for n, k, r in old]}
    out = HERE / "results"

    def rounded(x):
        if isinstance(x, dict):
            return {k: rounded(v) for k, v in x.items()}
        return [rounded(v) for v in x] if isinstance(x, (list, tuple)) else round(float(x), 3) if isinstance(x, (float, np.floating)) else x
    (out / "shared_rotors.json").write_text(json.dumps(rounded(report), indent=1) + "\n")
    page = markdown(report, best, old)
    (out / "shared_rotors.md").write_text(page)
    chart(passing, best)
    print("\n" + page)


def markdown(report, best, old):
    out = ["# Four rotors that both lift and cruise", "", "Generated by `winged/shared_rotors.py`; do not edit. A first sizing: nothing here is drawn, stress-tested or flown.", "",
           f"{report['tried']} designs could fly level; {report['passing']} meet every limit with the expected inputs. Every propeller and motor is a real set with a published bench table."]
    for n, r in best.items():
        out += ["", f"## With {'one main battery' if n == 1 else 'two batteries'}", ""]
        if not r:
            out.append("**No design passes.**")
            continue
        e, pack = report["best"][str(n)], sizing.D["batteries"][r["battery"]]
        out += [f"{FITTED[r['rotor']].name}; {n} x {pack['capacity_ah']:g} Ah, 12 cells; span {r['span_m']:g} m, wing {r['wing_area_m2']:.2f} m2; rotors lean {r['lean_deg']} degrees from upright; cruise {r['cruise_m_s']:g} m/s.", "",
                "| | Cautious | Expected | Optimistic | Limit |", "|---|---:|---:|---:|---:|"]
        for name, key, form, bound in (("Takeoff weight, kg", "takeoff_kg", "{:.1f}", f"at most {limit('takeoff_mass_max_kg'):g}"), ("Survey line per flight, km", "survey_km", "{:.0f}", f"at least {limit('survey_line_min_km'):g}"),
                                       ("Flight time, minutes", "flight_min", "{:.0f}", ""), ("Lift in reserve at 2000 m, over weight", "lift_reserve", "{:.2f}", f"at least {LIFT_RESERVE} (proposed)"),
                                       ("Current per battery in vertical flight, A", "hover_a_per_battery", "{:.0f}", f"at most {pack['constant_current_a']:g}"), ("Power in vertical flight, W", "hover_w", "{:.0f}", ""),
                                       ("Power in cruise, W", "cruise_w", "{:.0f}", ""), ("Weight carried by the rotors in cruise, %", "carried_by_rotors", "{:.0%}", ""), ("Rotor speed, hover, rpm", "hover_rpm", "{:.0f}", ""), ("Rotor speed, cruise, rpm", "cruise_rpm", "{:.0f}", ""),
                                       ("Stall speed, m/s", "stall_now_m_s", "{:.1f}", f"at most {limit('stall_speed_max_m_s'):g}")):
            out.append(f"| {name} | " + " | ".join(form.format(e[c][key]) if e[c] else "no answer" for c in CASES) + f" | {bound} |")
        for c in CASES:
            out += ["", f"{c.capitalize()} inputs: " + ("no answer." if not e[c] else "meets every limit." if not e[c]["rejected"] else "**fails**: " + ", ".join(e[c]["rejected"]) + ".")]
        out += ["", "| Weight | kg |", "|---|---:|"] + [f"| {k} | {v:.2f} |" for k, v in r["weights_kg"].items() if v] + [f"| **Total** | **{r['takeoff_kg']:.2f}** |"]
    out += ["", "## Against separate lift and cruise motors", "", "Judged by the new rules: a motor or battery failure is met by gliding or the parachute.", "", "| Design | Motors | Batteries | Takeoff kg | Survey km |", "|---|---:|---:|---:|---:|"]
    for name, motors, r in old:
        out.append(f"| {name} | {motors} | {r['battery_count']} | {r['takeoff_kg']:.1f} | {r['survey_km']:.0f} |" if r else f"| {name} | {motors} | | none passes | |")
    out += [f"| Four shared rotors and a parachute | 4 | {n} | {r['takeoff_kg']:.1f} | {r['survey_km']:.0f} |" for n, r in best.items() if r]
    out += ["", "## Reproducing FIXAR 025", "", FIXAR["source"] + ".", "", "| Stand-in propeller | Ours, W | Published, W |", "|---|---:|---:|"]
    out += [f"| {x['what'].split('with ')[1]} | {x['ours_w']:.0f} | 400 to 600 claimed, {FIXAR['average_w']:.0f} average over a flight |" for x in report["fixar"]]
    out += ["", "## Not covered", "", "Changing between hover and cruise, control in gusts, wind while standing tipped back, how the hanging sensor and its cable clear the rotors, rotor and wing disturbing each other, heat, stress, the parachute's opening height, and patents on this layout. "
            "The rotor theory is simple: it is checked at rest against bench tables, and in forward flight only against FIXAR's published power."]
    return "\n".join(out) + "\n"


def chart(passing, best):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"svg.hashsalt": "shared", "font.size": 11})
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.6))
    for n, colour in ((1, "#2563eb"), (2, "#94a3b8")):
        rows = [r for r in passing if r["battery_count"] == n]
        axes[0].scatter([r["takeoff_kg"] for r in rows], [r["survey_km"] for r in rows], s=8, color=colour, label=f"{n} main batter{'y' if n == 1 else 'ies'}", rasterized=True)
        r = best[n]
        if r:
            axes[0].plot(r["takeoff_kg"], r["survey_km"], "*", color="black", markersize=14)
            leans = list(LEANS)
            km = [(lambda x: x["survey_km"] if x else float("nan"))(fly({**{k: r[k] for k in ("rotor", "battery", "battery_count", "span_m", "stall_m_s", "cruise_m_s")}, "lean_deg": a}, area=r["wing_area_m2"])) for a in leans]
            axes[1].plot(leans, km, "o-", color=colour, label=f"{n} main batter{'y' if n == 1 else 'ies'}")
    axes[0].axvline(limit("takeoff_mass_max_kg"), color="black", linestyle="--", linewidth=1)
    axes[0].set(xlabel="Takeoff weight, kg", ylabel="Survey line per flight, km", title="Designs that meet every limit; stars are chosen")
    axes[1].set(xlabel="Rotor lean from upright, degrees", ylabel="Survey line per flight, km", title="Effect of the rotor angle")
    for ax in axes:
        ax.axhline(limit("survey_line_min_km"), color="black", linestyle="--", linewidth=1)
        ax.spines[["top", "right"]].set_visible(False)
        ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(HERE / "results/shared_rotors.svg", metadata={"Date": None}, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif sys.argv[1:]:
        sys.exit(__doc__)
    else:
        main()
