"""Rev 5 design physics. Pure functions, SI units (tube diameters and moduli arrive in mm and MPa).

`o` is design/options.json and `r` is design/requirements.json, both already parsed.
"""
import functools
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import linprog

G_M_S2 = 9.80665
SEA_LEVEL_PA = 101325.0
GAS_CONSTANT_AIR_J_KGK = 287.05287
# The search contract fixes the real drones' own electronics load; it is in neither input file.
REAL_DRONE_AVIONICS_W = 50.0


def density_kg_m3(altitude_m, temperature_c):
    """ISA pressure at altitude with the real temperature."""
    pressure_pa = SEA_LEVEL_PA * (1.0 - 2.25577e-5 * altitude_m) ** 5.25588
    return pressure_pa / (GAS_CONSTANT_AIR_J_KGK * (temperature_c + 273.15))


def assumption(o, key):
    return o["assumptions"][key]["value"]


def hover_air(r):
    """(altitude_m, temperature_c) from a name such as Delhi_216m_45C."""
    match = re.search(r"_(\d+)m_(-?\d+)C$", r["hover_time_condition"]["value"])
    return float(match[1]), float(match[2])


def approved_air(r):
    cold = r["temperature_min_c"]["value"]
    top = r["altitude_max_m"]["value"]
    return [(0.0, cold), (0.0, r["temperature_max_c"]["value"]), (top, cold),
            (top, r["temperature_at_altitude_max_c"]["value"]), hover_air(r)]


def hover_table(motor, voltage_v):
    """The motor table whose voltage is nearest the given voltage."""
    return min(motor["tables"], key=lambda t: abs(t["voltage_v"] - voltage_v))


def table_value(table, thrust_g, column, low_exponent):
    """Interpolate column (1 = current, 4 = rpm) in thrust. None beyond the last row.

    Below the first row the value follows thrust**low_exponent.
    """
    rows = table["rows"]
    if thrust_g > rows[-1][2]:
        return None
    if thrust_g < rows[0][2]:
        return rows[0][column] * (thrust_g / rows[0][2]) ** low_exponent
    return float(np.interp(thrust_g, [x[2] for x in rows], [x[column] for x in rows]))


def current_a(table, bench_thrust_g):
    return table_value(table, bench_thrust_g, 1, 1.5)


def rpm(table, bench_thrust_g):
    return table_value(table, bench_thrust_g, 4, 0.5)


def density_ratio(motor, air):
    return density_kg_m3(*air) / density_kg_m3(0.0, motor["bench_temperature_c"])


def motors_power_w(table, ratio, thrusts_g, loss_pct):
    """Electrical power of all motors at the given real thrusts. None if any is off the table."""
    currents = [current_a(table, t / ratio) for t in thrusts_g]
    if any(c is None for c in currents):
        return None
    return table["voltage_v"] * sum(currents) * ratio * (1.0 + loss_pct / 100.0)


def hover_current_a(table, ratios, thrust_g, loss_pct, voltage_v):
    """Largest current of one motor at the given thrust over the air density ratios. None if off the table."""
    powers = [motors_power_w(table, ratio, [thrust_g], loss_pct) for ratio in ratios]
    return None if None in powers else max(powers) / voltage_v


def max_thrust_bench_g(o, motor, voltage_v):
    tables = sorted(motor["tables"], key=lambda t: t["voltage_v"])
    low, high = tables[0], tables[-1]
    low_max, high_max = low["rows"][-1][2], high["rows"][-1][2]
    if len(tables) > 1:
        exponent = math.log(high_max / low_max) / math.log(high["voltage_v"] / low["voltage_v"])
    else:
        exponent = assumption(o, "thrust_voltage_exponent_if_one_table")
    thrust_g = low_max * (voltage_v / low["voltage_v"]) ** exponent
    return min(thrust_g, low_max) if voltage_v < low["voltage_v"] else thrust_g


@functools.lru_cache(maxsize=None)
def failure_thrusts(motor_count):
    """Thrusts (fraction of max) giving the most lift with motor 0 failed and no roll or pitch moment.

    The motors are evenly spaced with a central centre of gravity, so every failed motor is the same case.
    """
    angles = np.pi * (2 * np.arange(motor_count) + 1) / motor_count
    result = linprog(-np.ones(motor_count), A_eq=np.vstack([np.cos(angles), np.sin(angles)]),
                     b_eq=[0.0, 0.0], bounds=[(0, 0)] + [(0, 1)] * (motor_count - 1))
    assert result.success, result.message
    return tuple(float(x) for x in np.round(result.x, 9))


def arm_radius_m(diameter_m, motor_count, gap_fraction):
    return diameter_m * (1.0 + gap_fraction) / (2.0 * math.sin(math.pi / motor_count))


def cantilever_hz(stiffness_ei_nm2, length_m, tip_mass_kg, beam_mass_kg):
    stiffness_n_m = 3.0 * stiffness_ei_nm2 / length_m ** 3
    return math.sqrt(stiffness_n_m / (tip_mass_kg + 33.0 / 140.0 * beam_mass_kg)) / (2.0 * math.pi)


def worst_mass_kg(o, kind, part):
    tolerance = part.get("mass_tolerance_kg")
    if tolerance is None:
        tolerance = assumption(o, "unknown_mass_tolerance_fraction")[kind] * part["mass_kg"]
    return part["mass_kg"] + tolerance


def other_mass_budget_kg(o, r, takeoff_kg, motor, motor_count, battery, pack_count, tube):
    radius_m = arm_radius_m(motor["propeller_diameter_m"], motor_count,
                            assumption(o, "tip_gap_min_fraction_of_diameter"))
    tube_nominal_kg = tube["mass_kg_per_m"] * (radius_m - assumption(o, "arm_root_radius_m"))
    tube_worst_kg = tube_nominal_kg * (1.0 + assumption(o, "unknown_mass_tolerance_fraction")["arm_tube"])
    return (takeoff_kg - r["payload_mass_max_kg"]["value"]
            - motor_count * worst_mass_kg(o, "motor", motor)
            - pack_count * worst_mass_kg(o, "battery", battery)
            - motor_count * tube_worst_kg)


def evaluate(o, r, takeoff_kg, keys):
    """Judge one (motor, motor_count, battery, pack_count, arm_tube) at takeoff_kg. Unrounded."""
    motor_key, n, battery_key, packs, tube_key = keys
    motor, battery, tube = o["motors"][motor_key], o["batteries"][battery_key], o["arm_tubes"][tube_key]
    table = hover_table(motor, battery["nominal_voltage_v"])
    loss_pct = r["hover_loss_allowance_pct"]["value"]
    extra_w = assumption(o, "avionics_power_w") + r["payload_power_in_hover_time_w"]["value"]
    share_g = 1000.0 * takeoff_kg / n

    radius_m = arm_radius_m(motor["propeller_diameter_m"], n,
                            assumption(o, "tip_gap_min_fraction_of_diameter"))
    other_kg = other_mass_budget_kg(o, r, takeoff_kg, motor, n, battery, packs, tube)

    # Hover time
    motors_w = motors_power_w(table, density_ratio(motor, hover_air(r)), [share_g] * n, loss_pct)
    hover_min = None
    if motors_w is not None:
        energy_wh = (assumption(o, "usable_energy_fraction") * battery["capacity_ah"]
                     * battery["nominal_voltage_v"] * packs)
        hover_min = 60.0 * energy_wh / (motors_w + extra_w)

    # One motor failed
    fractions = failure_thrusts(n)
    end_v = assumption(o, "end_of_flight_voltage_v")
    thin = (r["altitude_max_m"]["value"], r["temperature_at_altitude_max_c"]["value"])
    lift_g = sum(fractions) * max_thrust_bench_g(o, motor, end_v) * density_ratio(motor, thin)
    failure_ratio = lift_g / (1000.0 * takeoff_kg)

    # Pack current
    failed_g = [1000.0 * takeoff_kg * f / sum(fractions) for f in fractions]
    powers = [motors_power_w(table, density_ratio(motor, air), thrusts, loss_pct)
              for air in approved_air(r) for thrusts in ([share_g] * n, failed_g)]
    pack_a = None if None in powers else (max(powers) + extra_w) / end_v / packs

    # Hover current per motor, the motor's own share only
    ratios = [density_ratio(motor, air) for air in approved_air(r)]
    motor_a = hover_current_a(table, ratios, share_g, loss_pct, end_v)
    motor_rating_a = motor["continuous_current_a"]

    # Arm frequency, for information only (vibration is limited by level, not by frequency)
    free_m = radius_m - assumption(o, "arm_clamp_end_radius_m")
    outer_m, inner_m = tube["outside_diameter_mm"] / 1000.0, tube["inside_diameter_mm"] / 1000.0
    ei_nm2 = tube["axial_modulus_mpa"] * 1e6 * math.pi * (outer_m ** 4 - inner_m ** 4) / 64.0
    arm_hz = cantilever_hz(ei_nm2, free_m, motor["mass_kg"], tube["mass_kg_per_m"] * free_m)
    gust_low, gust_high = assumption(o, "gust_thrust_ratio")
    light_g = share_g * gust_low * (takeoff_kg - r["payload_mass_max_kg"]["value"]) / takeoff_kg
    low_rpm = [rpm(table, light_g / d) for d in ratios]
    high_rpm = [rpm(table, share_g * gust_high / d) for d in ratios]
    rotor_hz = None
    if None not in low_rpm + high_rpm:
        rotor_hz = [min(low_rpm) / 60.0, max(high_rpm) / 60.0]

    above_rating = share_g > motor["rated_thrust_g"][1] or hover_min is None or rotor_hz is None
    fails_motor = failure_ratio < r["motor_failure_lift_ratio_min"]["value"] or pack_a is None
    tube_limit = tube["temperature_max_c"]
    rejected = [reason for reason, hit in [
        ("tube does not fit motor clamp", tube["outside_diameter_mm"] != motor["tube_mount_mm"]),
        ("motor too hot", motor["ambient_c"][1] < r["temperature_max_c"]["value"]),
        # +20 C allowance for direct sun
        ("tube too hot", tube_limit is None or tube_limit < r["temperature_max_c"]["value"] + 20),
        ("motor above rating", above_rating),
        ("battery current", pack_a is not None and pack_a > battery["continuous_current_highest_claim_a"]),
        ("motor current", motor_a is not None and motor_rating_a is not None and motor_a > motor_rating_a),
        ("motor failure", fails_motor),
        ("hover time", hover_min is not None and hover_min < r["hover_time_min"]["value"]),
        ("no mass left", other_kg < assumption(o, "other_mass_min_kg")),
    ] if hit]

    rating_a = battery["continuous_current_a"]
    needs = [what for what, hit in [
        ("motor current rating", motor_rating_a is None),
        ("battery current rating", pack_a is not None
         and pack_a <= battery["continuous_current_highest_claim_a"]
         and (rating_a is None or pack_a > rating_a)),
        ("battery data", not battery["confirmed"]),
        ("tube data", not tube["confirmed"]),
    ] if hit]

    return {"motor": motor_key, "motor_count": n, "battery": battery_key, "pack_count": packs,
            "arm_tube": tube_key, "arm_radius_m": radius_m, "hover_min": hover_min,
            "other_mass_budget_kg": other_kg, "failure_ratio": failure_ratio, "pack_current_a": pack_a,
            "hover_current_a": motor_a,
            "arm_hz": arm_hz, "rotor_hz": rotor_hz, "rejected": rejected, "needs_confirmation": needs}


def ideal_power_w(thrust_n, density, diameter_m):
    """Momentum theory, one rotor."""
    return thrust_n ** 1.5 / math.sqrt(2.0 * density * math.pi * diameter_m ** 2 / 4.0)


def real_drone_predictions(o, r):
    # The real drones give no motor voltage, so use the tables nearest the searched packs' voltage.
    voltage_v = float(np.median([b["nominal_voltage_v"] for b in o["batteries"].values()]))
    loss = r["hover_loss_allowance_pct"]["value"] / 100.0
    results = []
    for drone in o["real_drones"]:
        thrust_n = drone["flown_mass_kg"] * G_M_S2 / drone["rotors"]
        loading_n_m2 = thrust_n / (math.pi * drone["propeller_diameter_m"] ** 2 / 4.0)
        efficiencies = []
        for motor in o["motors"].values():
            table = hover_table(motor, voltage_v)
            diameter_m = motor["propeller_diameter_m"]
            bench_n = loading_n_m2 * math.pi * diameter_m ** 2 / 4.0
            bench_g = 1000.0 * bench_n / G_M_S2
            if table["rows"][0][2] <= bench_g <= table["rows"][-1][2]:
                bench_density = density_kg_m3(0.0, motor["bench_temperature_c"])
                efficiencies.append(ideal_power_w(bench_n, bench_density, diameter_m)
                                    / (table["voltage_v"] * current_a(table, bench_g)))
        predicted_min = None
        if efficiencies:
            ideal_w = drone["rotors"] * ideal_power_w(
                thrust_n, drone["air_density_kg_m3"], drone["propeller_diameter_m"])
            power_w = ideal_w / float(np.median(efficiencies)) * (1.0 + loss) + REAL_DRONE_AVIONICS_W
            predicted_min = 60.0 * drone["battery_wh"] * drone["energy_used_fraction"] / power_w
        results.append({"name": drone["name"], "published_min": drone["time_min"],
                        "predicted_min": predicted_min, "use_in_test": drone["use_in_test"]})
    return results


def self_test():
    design = Path(__file__).resolve().parents[1] / "design"
    o = json.loads((design / "options.json").read_text())

    assert round(density_kg_m3(0.0, 25.0), 3) == 1.184

    for motor in o["motors"].values():
        for table in motor["tables"]:
            for row in table["rows"]:
                assert current_a(table, row[2]) == row[1] and rpm(table, row[2]) == row[4]
            assert current_a(table, table["rows"][-1][2] + 1) is None
            first = table["rows"][0]
            assert math.isclose(current_a(table, first[2] / 4), first[1] / 8)
            assert math.isclose(rpm(table, first[2] / 4), first[4] / 2)

    # Motor 0 failed: the opposite motor stops too and the other four run at full thrust.
    assert sorted(failure_thrusts(6)) == [0, 0, 1, 1, 1, 1]
    assert failure_thrusts(6)[3] == 0
    assert sorted(failure_thrusts(8)) == [0, 0, 1, 1, 1, 1, 1, 1]

    # k = 3 * 1000 / 1^3 = 3000 N/m. 3 kg: sqrt(1000) / 2 pi = 5.0329 Hz.
    assert round(cantilever_hz(1000.0, 1.0, 3.0, 0.0), 4) == 5.0329
    # A 140/33 kg beam adds 1 kg: sqrt(750) / 2 pi = 4.3586 Hz.
    assert round(cantilever_hz(1000.0, 1.0, 3.0, 140.0 / 33.0), 4) == 4.3586

    # 2 A at 54 V with 10% loss drawn at 49.5 V: 54 * 2 * 1.1 / 49.5 = 2.4 A.
    # Below the first row: at 500 g the thinner of two airs governs (0.707 A against 0.5 A at double density).
    flat = {"voltage_v": 54.0, "rows": [[50, 2.0, 1000, 1.0, 1000]]}
    assert math.isclose(hover_current_a(flat, [1.0], 1000, 10.0, 49.5), 2.4)
    assert math.isclose(hover_current_a(flat, [1.0, 2.0], 500, 0.0, 54.0), 2.0 * 0.5 ** 1.5)
    assert hover_current_a(flat, [1.0], 1001, 10.0, 49.5) is None

    # Mass budget on round made-up numbers. Hexagon radius = D * 1.1 = 1.1 m, tube 1.0 m per arm.
    # 40 - 10 - 6*(1.0+0.02) - 2*(5.0+0.2) - 6*(0.3*1.0*1.05) = 30 - 6.12 - 10.4 - 1.89 = 11.59 kg
    fake_o = {"assumptions": {
        "tip_gap_min_fraction_of_diameter": {"value": 0.1}, "arm_root_radius_m": {"value": 0.1},
        "unknown_mass_tolerance_fraction": {"value": {"motor": 0.02, "battery": 0.04, "arm_tube": 0.05}}}}
    budget = other_mass_budget_kg(
        fake_o, {"payload_mass_max_kg": {"value": 10.0}}, 40.0,
        {"propeller_diameter_m": 1.0, "mass_kg": 1.0, "mass_tolerance_kg": None}, 6,
        {"mass_kg": 5.0, "mass_tolerance_kg": 0.2}, 2, {"mass_kg_per_m": 0.3})
    assert math.isclose(budget, 11.59), budget
    print("self-test passed")


if __name__ == "__main__":
    if sys.argv[1:] != ["--self-test"]:
        sys.exit("usage: python model/rev5.py --self-test")
    self_test()
