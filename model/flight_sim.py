"""Rev 5 flight simulation: many six-degree-of-freedom flights with spread inputs.

Writes outputs/rev5/flight_sim.json. It proposes load inputs; it never edits design/.
The same code runs on numpy (CPU) and torch (GPU). SI units. World z up; body x forward, y left, z up.

    python model/flight_sim.py [--flights N] [--cpu]
    python model/flight_sim.py --replay      rerun the replay flights with numpy and compare with the file
    python model/flight_sim.py --table       print the stored results
    python model/flight_sim.py --pack [ZIP]  zip the inputs for Colab
"""
import argparse
import hashlib
import json
import math
import platform
import re
import sys
import time
import zipfile
from pathlib import Path

import numpy as np

import rev5

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "outputs" / "rev5" / "flight_sim.json"
PACKED = ["design/options.json", "design/requirements.json", "design/parts.json", "model/rev5.py",
          "model/flight_sim.py"]
G = rev5.G_M_S2
FOOT_M = 0.3048
AZIMUTHS_DEG = [30, 90, 150, 210, 270, 330]
SPINS = [1, -1, 1, -1, 1, -1]
FAILED, OPPOSITE = 0, 3  # motors at 30 and 210 degrees
FAIL_TIME_S = 2.0
PEAK_START_S = 4.0
GUST_START_S = 5.0
CPU_FLIGHTS = 100
TIME_METRICS = ("time_to_land_s", "seconds_above_30a")
LOW_IS_WORSE = ("pack_voltage_min_v", "lift_margin")

# name, index, length s, wind (True = mean + turbulence), gust, mode
SCENARIOS = [("hover_turbulence", 0, 60.0, True, False, "hold"),
             ("gust_from_mean", 1, 12.0, True, True, "hold"),
             ("gust_from_calm", 2, 12.0, False, True, "hold"),
             ("landing", 3, 30.0, True, False, "land"),
             ("motor_failure_landing", 4, 80.0, True, False, "fail"),
             ("parachute", 5, 60.0, False, False, "chute")]


def signed(x):
    """A 64-bit pattern as a signed int64 value."""
    return x - (1 << 64) if x >= (1 << 63) else x


GOLD, MIX1, MIX2 = signed(0x9E3779B97F4A7C15), signed(0xBF58476D1CE4E5B9), signed(0x94D049BB133111EB)


class Sim:
    """Inputs and every calculation, on one backend."""

    def __init__(self, cpu):
        self.o, self.r, self.p = (json.loads((ROOT / "design" / f"{n}.json").read_text())
                                  for n in ("options", "requirements", "parts"))
        self.xp, self.device, self.backend = np, "cpu", "numpy"
        if not cpu:
            try:
                import torch
                if torch.cuda.is_available():
                    self.xp, self.device, self.backend = torch, "cuda", "torch"
            except ImportError:
                pass
        o, r, p = self.o, self.r, self.p
        self.q = o["flight_sim"]
        self.load = {k: v for k, v in o["load_assumptions"].items() if k != "_about"}
        self.seed = self.q["seed"]

        motor, tube, pack = p["motor"], p["arm_tube"], p["battery_pack"]
        assert motor["count"] == len(AZIMUTHS_DEG), "written for six rotors"
        self.radius_m = rev5.arm_radius_m(motor["propeller_diameter_m"], motor["count"],
                                          rev5.assumption(o, "tip_gap_min_fraction_of_diameter"))
        self.prop_radius_m = motor["propeller_diameter_m"] / 2.0
        self.disc_m2 = math.pi * self.prop_radius_m ** 2
        self.motor_kg = motor["mass_kg"]
        root_m = rev5.assumption(o, "arm_root_radius_m")
        self.tube_kg = tube["mass_kg_per_m"] * (self.radius_m - root_m)
        self.mid_m, self.half_m = (self.radius_m + root_m) / 2.0, (self.radius_m - root_m) / 2.0
        self.packs = pack["count"]
        self.cells = int(re.search(r"(\d+)S\d+P", pack["name"])[1])
        self.extra_w = rev5.assumption(o, "avionics_power_w") + r["payload_power_in_hover_time_w"]["value"]
        self.loss = 1.0 + r["hover_loss_allowance_pct"]["value"] / 100.0
        self.rotor_inertia = self.load["rotor_inertia_kg_m2"]["value"]
        self.continuous_a = motor["continuous_current_a"]
        self.bench_v = motor["bench_voltage_v"]
        self.low_v, self.low_max_g = motor["low_voltage_v"], motor["low_voltage_max_thrust_g"]
        rows = motor["bench_table"]["rows"]
        self.table = {"voltage_v": self.bench_v, "rows": rows}
        self.table_max_g = rows[-1][2]
        self.volt_exponent = math.log(self.table_max_g / self.low_max_g) / math.log(self.bench_v / self.low_v)
        self.columns = {c: self.arr([row[c] for row in rows]) for c in (1, 2, 3, 4)}
        airs = rev5.approved_air(r)
        self.air_density = [rev5.density_kg_m3(*a) for a in airs]
        self.bench_density = rev5.density_kg_m3(0.0, motor["bench_temperature_c"])
        self.hover_air_index = len(airs) - 1
        self.cds_m2 = (self.load["parachute_drag_coefficient"]["value"] * math.pi
                       * self.load["parachute_diameter_m"]["value"] ** 2 / 4.0)

        angles = [math.radians(a) for a in AZIMUTHS_DEG]
        self.hubs_np = np.array([[self.radius_m * math.cos(a), self.radius_m * math.sin(a), 0.0] for a in angles])
        self.hubs = self.arr(self.hubs_np)
        self.spins = self.arr(SPINS)

    # ---- backend ---------------------------------------------------------------------------------
    def arr(self, data):
        if self.backend == "numpy":
            return np.asarray(data, dtype=np.float64)
        return self.xp.asarray(data, dtype=self.xp.float64, device=self.device)

    def iarr(self, data):
        if self.backend == "numpy":
            return np.asarray(data, dtype=np.int64)
        return self.xp.asarray(data, dtype=self.xp.int64, device=self.device)

    def host(self, x):
        return x if self.backend == "numpy" else x.detach().cpu().numpy()

    def full(self, n, value):
        return self.arr(np.full(n, value, dtype=np.float64))

    def clip(self, x, low, high):
        """low and high may each be a number or a tensor."""
        x = self.xp.where(x < low, low, x)
        return self.xp.where(x > high, high, x)

    # ---- random numbers --------------------------------------------------------------------------
    def uniform(self, scenario, n, step, channels):
        """splitmix64 of (flight, step, channel) in [0, 1), shape (n, len(channels)). int64 wraps like uint64."""
        def shift(x, bits):  # logical right shift
            return (x >> bits) & ((1 << (64 - bits)) - 1)

        k = self.iarr(np.arange(n))[:, None] * (1 << 32) + step * 32 + self.iarr(channels)[None, :]
        x = (k + 1) * GOLD + (self.seed + scenario)
        z = (x ^ shift(x, 30)) * MIX1
        z = (z ^ shift(z, 27)) * MIX2
        z = z ^ shift(z, 31)
        top = shift(z, 11)
        if self.backend == "numpy":
            return top.astype(np.float64) * 2.0 ** -53
        return top.to(self.xp.float64) * 2.0 ** -53

    def normals(self, u):
        """Box-Muller on channel pairs: (n, 2m) uniforms to (n, 2m) normals."""
        xp = self.xp
        out = []
        for j in range(0, u.shape[1], 2):
            radius = xp.sqrt(-2.0 * xp.log(1.0 - u[:, j]))
            angle = 2.0 * math.pi * u[:, j + 1]
            out += [radius * xp.cos(angle), radius * xp.sin(angle)]
        return xp.stack(out, 1)

    # ---- inputs ----------------------------------------------------------------------------------
    def dispersions(self, scenario, n):
        xp, q = self.xp, self.q
        u = self.uniform(scenario, n, 0, list(range(26)))

        def spread(channel, pair):
            return pair[0] + u[:, channel] * (pair[1] - pair[0])

        if self.backend == "numpy":
            air = np.floor(5.0 * u[:, 22]).astype(np.int64)
        else:
            air = xp.floor(5.0 * u[:, 22]).to(xp.int64)
        d = {"mass": spread(0, q["mass_kg"]),
             "cg_x": spread(1, q["cg_xy_m"]), "cg_y": spread(2, q["cg_xy_m"]),
             "z_c": spread(3, self.load["other_mass_centre_height_m"]["range"]),
             "i_centre": spread(4, self.load["centre_inertia_kg_m2"]["range"]),
             "factor": spread(5, q["fleet_thrust_factor"])[:, None]
             * xp.stack([spread(c, q["motor_thrust_factor"]) for c in range(6, 12)], 1),
             "lag": spread(12, q["rotor_lag_s"]), "drag_area": spread(13, q["body_drag_area_m2"]),
             "k_h": spread(14, q["rotor_drag_per_thrust_s_m"]), "yaw_drag": spread(15, q["yaw_drag_nms2"]),
             "solidity": spread(16, q["solidity"]), "charge": spread(17, q["battery_charge"]),
             "resistance": spread(18, q["pack_resistance_ohm"]), "detect": spread(19, q["failure_detect_s"]),
             "heading": 2.0 * math.pi * u[:, 20], "gust_length": spread(21, q["gust_length_s"]),
             "rho": self.arr(self.air_density)[air], "delay": spread(23, q["parachute"]["deploy_delay_s"]),
             "fill": spread(24, q["parachute"]["fill_constant"]),
             "start_speed": spread(25, q["parachute"]["start_speed_m_s"])}
        return d

    def nominal(self, n, mass_kg):
        """No spread: thrust factors 1, centre of gravity over the hub, everything else mid-range."""
        d = self.dispersions(0, n)
        q = self.q

        def mid(pair):
            return self.full(n, (pair[0] + pair[1]) / 2.0)

        d.update(mass=self.full(n, mass_kg), cg_x=self.full(n, 0.0), cg_y=self.full(n, 0.0),
                 z_c=mid(self.load["other_mass_centre_height_m"]["range"]),
                 i_centre=mid(self.load["centre_inertia_kg_m2"]["range"]),
                 factor=self.arr(np.ones((n, 6))), lag=mid(q["rotor_lag_s"]),
                 drag_area=mid(q["body_drag_area_m2"]), k_h=mid(q["rotor_drag_per_thrust_s_m"]),
                 yaw_drag=mid(q["yaw_drag_nms2"]), solidity=mid(q["solidity"]), charge=mid(q["battery_charge"]),
                 resistance=mid(q["pack_resistance_ohm"]), detect=mid(q["failure_detect_s"]),
                 heading=self.full(n, 0.0), rho=self.full(n, self.air_density[self.hover_air_index]))
        return d

    def inertia(self, d):
        """(n, 3) principal inertia about the mass centre, and the mass centre height."""
        m, mt, big_r = self.motor_kg, self.tube_kg, self.radius_m
        mass = d["mass"]
        centre_kg = mass - 6.0 * (m + mt)
        z_g = centre_kg * d["z_c"] / mass
        tubes = mt * (self.mid_m ** 2 + self.half_m ** 2 / 3.0)
        roll = (d["i_centre"] + 3.0 * m * big_r ** 2 + 3.0 * tubes + centre_kg * (d["z_c"] - z_g) ** 2
                + 6.0 * (m + mt) * z_g ** 2)
        yaw = d["i_centre"] + 6.0 * m * big_r ** 2 + 6.0 * tubes
        return self.xp.stack([roll, roll, yaw], 1), z_g

    # ---- rotor -----------------------------------------------------------------------------------
    def table_column(self, grams, column, low_exponent):
        """As rev5.table_value, for tensors. Held at the last row above it."""
        x, y = self.columns[2], self.columns[column]
        inside = self.clip(grams, x[0], x[-1])
        i = self.xp.searchsorted(x, inside, side="right") - 1
        i = self.xp.where(i > len(x) - 2, len(x) - 2, i)
        linear = y[i] + (y[i + 1] - y[i]) * (inside - x[i]) / (x[i + 1] - x[i])
        return self.xp.where(grams < x[0], y[0] * (grams / x[0]) ** low_exponent, linear)

    def inflow(self, t0, gain, v0, v_h, w_c, two_rho_a):
        """Thrust after inflow: exactly 8 half-step updates of the induced velocity, from v0."""
        xp = self.xp

        def thrust(v_i):
            t = t0 + gain * (v0 - v_i - w_c)
            return xp.where(t > 0.0, t, 0.0)

        v_i = v0
        for _ in range(8):
            v_i = 0.5 * v_i + 0.5 * thrust(v_i) / (two_rho_a * xp.sqrt(v_h * v_h + (v_i + w_c) ** 2 + 1e-6))
        return thrust(v_i)

    # ---- rigid body ------------------------------------------------------------------------------
    def rotation(self, quat):
        """Body to world, (n, 3, 3), from (w, x, y, z)."""
        w, x, y, z = quat[:, 0], quat[:, 1], quat[:, 2], quat[:, 3]
        rows = [[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]]
        return self.xp.stack([self.xp.stack(row, 1) for row in rows], 1)

    def cross(self, a, b):
        return self.xp.stack([a[..., 1] * b[..., 2] - a[..., 2] * b[..., 1],
                              a[..., 2] * b[..., 0] - a[..., 0] * b[..., 2],
                              a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]], a.ndim - 1)

    def derivative(self, state, held):
        """State (n, 13) = position, velocity, quaternion, body rates. Returns rate of change, thrust, moment."""
        xp = self.xp
        vel, quat, rate = state[:, 3:6], state[:, 6:10], state[:, 10:13]
        rot = self.rotation(quat)
        air_body = xp.einsum("nji,nj->ni", rot, vel - held["wind"])
        hub = air_body[:, None, :] + self.cross(rate[:, None, :] + 0.0 * held["arms"], held["arms"])
        u_x, u_y, w_c = hub[..., 0], hub[..., 1], hub[..., 2]
        thrust = self.inflow(held["t0"], held["gain"], held["v0"], xp.sqrt(u_x * u_x + u_y * u_y), w_c,
                             held["two_rho_a"])
        drag_h = held["k_h"] * thrust
        rotor = xp.stack([-drag_h * u_x, -drag_h * u_y, thrust], 2)
        speed = xp.sqrt((air_body * air_body).sum(1))
        force = rotor.sum(1) - (held["half_rho_a"] * speed)[:, None] * air_body
        moment = self.cross(held["arms"], rotor).sum(1)
        zero = 0.0 * speed
        yaw = -held["torque"] - held["yaw_drag"] * rate[:, 2] * abs(rate[:, 2])
        moment = moment + xp.stack([zero, zero, yaw], 1)
        momentum = held["inertia"] * rate + xp.stack([zero, zero, held["spin_momentum"]], 1)
        d_rate = (moment - self.cross(rate, momentum)) / held["inertia"]
        d_vel = xp.einsum("nij,nj->ni", rot, force) / held["mass"][:, None]
        d_vel = d_vel - xp.stack([zero, zero, zero + G], 1)
        w, x, y, z = quat[:, 0], quat[:, 1], quat[:, 2], quat[:, 3]
        p, q, r = rate[:, 0], rate[:, 1], rate[:, 2]
        d_quat = 0.5 * xp.stack([-x * p - y * q - z * r, w * p + y * r - z * q,
                                 w * q - x * r + z * p, w * r + x * q - y * p], 1)
        ds = xp.stack([*(vel[:, j] for j in range(3)), *(d_vel[:, j] for j in range(3)),
                       *(d_quat[:, j] for j in range(4)), *(d_rate[:, j] for j in range(3))], 1)
        return ds, thrust, moment

    def rk4(self, state, held, dt):
        k1, thrust, moment = self.derivative(state, held)
        k2 = self.derivative(state + 0.5 * dt * k1, held)[0]
        k3 = self.derivative(state + 0.5 * dt * k2, held)[0]
        k4 = self.derivative(state + dt * k3, held)[0]
        new = state + dt / 6.0 * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
        quat = new[:, 6:10] / self.xp.sqrt((new[:, 6:10] ** 2).sum(1))[:, None]
        new = self.xp.stack([*(new[:, j] for j in range(6)), *(quat[:, j] for j in range(4)),
                             *(new[:, j] for j in range(10, 13))], 1)
        return new, thrust, moment

    # ---- wind ------------------------------------------------------------------------------------
    def turbulence(self, dt):
        """Constants of the Dryden filters (MIL-F-8785C, low altitude) at one step size."""
        height_ft = self.q["turbulence_height_m"] / FOOT_M
        base = 0.177 + 0.000823 * height_ft
        mean = self.r["steady_wind_max_m_s"]["value"]
        sigma_w = 0.1 * mean
        c = {"speed": max(mean, 1.0), "mean": mean, "sigma_u": sigma_w / base ** 0.4, "sigma_w": sigma_w,
             "length_u": height_ft / base ** 1.2 * FOOT_M, "length_w": height_ft * FOOT_M}
        c["e_u"] = math.exp(-dt * c["speed"] / c["length_u"])
        for axis, length in (("v", c["length_u"]), ("w", c["length_w"])):
            theta = dt * c["speed"] / length
            e = math.exp(-theta)
            # Q = S - Phi S Phi', S = [[1, .5], [.5, .5]], Phi = [[e, 0], [theta e, e]]
            q11 = 1.0 - e * e
            q21 = 0.5 - e * e * (theta + 0.5)
            q22 = 0.5 - e * e * (theta * theta + theta + 0.5)
            l11 = math.sqrt(q11)
            l21 = q21 / l11
            c[axis] = (e, theta * e, l11, l21, math.sqrt(q22 - l21 * l21))
        return c

    def turbulence_start(self, scenario, n):
        z = self.normals(self.uniform(scenario, n, 0, list(range(26, 32))))
        # Cholesky factor of S is [[1, 0], [.5, .5]]
        return [z[:, 0], z[:, 1], 0.5 * z[:, 1] + 0.5 * z[:, 2], z[:, 3], 0.5 * z[:, 3] + 0.5 * z[:, 4]]

    def turbulence_step(self, c, filters, scenario, n, step):
        z = self.normals(self.uniform(scenario, n, step, list(range(6))))
        u, vp, vq, wp, wq = filters
        out = [c["e_u"] * u + math.sqrt(1.0 - c["e_u"] ** 2) * z[:, 0]]
        for axis, p, q, a, b in (("v", vp, vq, 1, 2), ("w", wp, wq, 3, 4)):
            e, theta_e, l11, l21, l22 = c[axis]
            out += [e * p + l11 * z[:, a], theta_e * p + e * q + l21 * z[:, a] + l22 * z[:, b]]
        return out

    def turbulence_speeds(self, c, filters):
        u, vp, vq, wp, wq = filters
        a, b = math.sqrt(3.0) / math.sqrt(2.0), (1.0 - math.sqrt(3.0)) / math.sqrt(2.0)
        return (c["sigma_u"] * u, c["sigma_u"] * (a * vp + b * vq), c["sigma_w"] * (a * wp + b * wq))

    # ---- flight ----------------------------------------------------------------------------------
    def controller_gains(self):
        """Nominal inertia for the attitude loop: mid-range mass and inertia."""
        mass = sum(self.q["mass_kg"]) / 2.0
        inertia, _ = self.inertia(self.nominal(1, mass))
        return inertia[0]

    def fly(self, d, n, scenario, length_s, wind=False, gust=False, mode="hold", dt=None, open_loop=None,
            start=None, climb=False):
        """One batch. open_loop = fixed rotor commands (n, 6) with the controller off; start = state (n, 13)."""
        xp, q, c = self.xp, self.q, self.q["control"]
        dt = dt or q["dt_s"]
        steps = int(round(length_s / dt))
        zero, one = self.full(n, 0.0), self.full(n, 1.0)
        mass = d["mass"]
        inertia, z_g = self.inertia(d)
        arms = self.hubs[None, :, :] - xp.stack([d["cg_x"], d["cg_y"], z_g], 1)[:, None, :]
        rho = d["rho"]
        ratio = rho / self.bench_density
        weight = mass * G
        nominal_inertia = self.controller_gains()

        height = q["survey_height_m"] if mode == "fail" else q["landing_start_m"] if mode == "land" else 0.0
        if start is None:
            columns = [zero] * 13
            columns[2] = zero + height
            columns[6] = one
            state = xp.stack(columns, 1)
        else:
            state = start
        t0 = xp.stack([weight / 6.0] * 6, 1) if open_loop is None else open_loop
        lag_step = (1.0 - xp.exp(-dt / d["lag"]))[:, None]

        # Mixing: rows collective, roll, pitch, yaw over the rotor commands, at the nominal hub positions.
        hover_bench_g = weight / 6.0 / ratio / G * 1000.0
        torque_per_thrust = self.table_column(hover_bench_g, 3, 1.0) * ratio / (weight / 6.0)
        mix = xp.stack([xp.stack([one] * 6, 1),
                        xp.stack([zero + float(y) for y in self.hubs_np[:, 1]], 1),
                        xp.stack([zero - float(x) for x in self.hubs_np[:, 0]], 1),
                        xp.stack([-s * torque_per_thrust for s in SPINS], 1)], 1)
        unmix = xp.linalg.pinv(mix)
        four = [i for i in range(6) if i not in (FAILED, OPPOSITE)]
        rows = np.stack([np.ones(6), self.hubs_np[:, 1], -self.hubs_np[:, 0]])[:, four]
        unmix_four = np.zeros((6, 3))
        unmix_four[four] = np.linalg.pinv(rows)
        unmix_four = self.arr(unmix_four)
        failed_mask = self.arr([1.0 if i == FAILED else 0.0 for i in range(6)])[None, :]
        stopped = self.arr([1.0 if i in (FAILED, OPPOSITE) else 0.0 for i in range(6)])[None, :]

        dead_w = self.extra_w
        v_low, v_high = q["cell_volts_at_20_and_100_pct"]
        rest_v = self.cells * (v_low + (v_high - v_low) * (d["charge"] - 0.2) / 0.8)
        pack_r = d["resistance"] / self.packs
        hover_w = self.table_column(hover_bench_g, 1, 1.5) * self.bench_v * ratio
        total_a = (6.0 * hover_w * self.loss + dead_w) / rest_v

        if wind:
            turb = self.turbulence(dt)
            filters = self.turbulence_start(scenario, n)
        mean = self.r["steady_wind_max_m_s"]["value"] if wind else 0.0
        gust_peak = self.r["gust_m_s"]["value"]
        along = xp.stack([xp.cos(d["heading"]), xp.sin(d["heading"]), zero], 1)
        left = xp.stack([-xp.sin(d["heading"]), xp.cos(d["heading"]), zero], 1)
        up = xp.stack([zero, zero, one], 1)

        i_xy_x, i_xy_y, i_z = zero, zero, zero
        peak_from = PEAK_START_S if scenario < 4 else 0.0
        landing_allowed = mode in ("land", "fail")
        down = mass < 0.0  # all False: has touched down
        peak = {k: zero for k in ("thrust_ratio", "total_thrust_ratio", "roll_pitch_rate_rad_s", "yaw_rate_rad_s",
                                  "motor_current_a", "pack_current_a", "position_error_m", "tilt_deg")}
        volt_min = zero + 1e9
        touch = {k: zero for k in ("touchdown_vertical_m_s", "touchdown_sideways_m_s", "touchdown_tilt_deg",
                                   "time_to_land_s")}
        current_sum = xp.stack([zero] * 6, 1)
        above_s = current_sum
        count = zero
        lift_margin = zero + 1e9

        for step in range(1, steps + 1):
            t = (step - 1) * dt
            volts = rest_v - total_a * pack_r
            limit_g = self.clip(self.low_max_g * (volts / self.low_v) ** self.volt_exponent, 0.0,
                                float(self.table_max_g))
            limit = limit_g / 1000.0 * G * ratio
            failed = mode == "fail" and t >= FAIL_TIME_S
            detected = (t >= FAIL_TIME_S + d["detect"]) if mode == "fail" else down

            if open_loop is None:
                pos, vel = state[:, 0:3], state[:, 3:6]
                rot = self.rotation(state[:, 6:10])
                rate = state[:, 10:13]
                landing = detected if mode == "fail" else (one > 0.0) if mode == "land" else (zero > 0.0)
                e_x, e_y = pos[:, 0], pos[:, 1]
                i_xy_x = self.clip(i_xy_x - c["position_ki"] * e_x * dt, -c["position_i_max"], c["position_i_max"])
                i_xy_y = self.clip(i_xy_y - c["position_ki"] * e_y * dt, -c["position_i_max"], c["position_i_max"])
                a_x = -c["position_kp"] * e_x - c["position_kv"] * vel[:, 0] + i_xy_x
                a_y = -c["position_kp"] * e_y - c["position_kv"] * vel[:, 1] + i_xy_y
                size = xp.sqrt(a_x * a_x + a_y * a_y)
                scale = xp.where(size > c["horizontal_max_m_s2"], c["horizontal_max_m_s2"] / (size + 1e-300), 1.0)
                target_z = 1e6 if climb else height
                vz_target = self.clip(c["height_kp"] * (target_z - pos[:, 2]),
                                      -q["descent_speed_m_s"], q["descent_speed_m_s"])
                vz_land = -self.clip(q["touchdown_speed_m_s"]
                                     + c["flare_gain_per_s"] * (pos[:, 2] - c["flare_height_m"]),
                                     q["touchdown_speed_m_s"], q["descent_speed_m_s"])
                error = xp.where(landing, vz_land, vz_target) - vel[:, 2]
                i_z = self.clip(i_z + c["height_ki"] * error * dt, -c["vertical_max_m_s2"], c["vertical_max_m_s2"])
                a_z = self.clip(c["height_kv"] * error + i_z, -c["vertical_max_m_s2"], c["vertical_max_m_s2"])
                want = xp.stack([a_x * scale, a_y * scale, a_z + G], 1)
                b = want / xp.sqrt((want ** 2).sum(1))[:, None]
                body_z = rot[:, :, 2]
                collective = mass * (want * body_z).sum(1)
                tilt_error = xp.einsum("nji,nj->ni", rot, self.cross(body_z, b))
                w, z = c["attitude_rad_s"], c["damping"]
                tau_x = nominal_inertia[0] * (w * w * tilt_error[:, 0] - 2.0 * z * w * rate[:, 0])
                tau_y = nominal_inertia[1] * (w * w * tilt_error[:, 1] - 2.0 * z * w * rate[:, 1])
                yaw = xp.arctan2(rot[:, 1, 0], rot[:, 0, 0])
                tau_z = self.clip(nominal_inertia[2] * (-c["yaw_kp"] * yaw - c["yaw_kd"] * rate[:, 2]),
                                  -c["yaw_torque_max_nm"], c["yaw_torque_max_nm"])
                demand = xp.stack([collective, tau_x, tau_y, tau_z], 1)
                command = xp.einsum("nij,nj->ni", unmix, demand)
                command = self.clip(command, q["min_thrust_n"], limit[:, None])
                if mode == "fail":
                    reduced = xp.einsum("ij,nj->ni", unmix_four, demand[:, 0:3])
                    reduced = self.clip(reduced, q["min_thrust_n"], limit[:, None])
                    reduced = xp.where(stopped > 0.0, 0.0, reduced)
                    command = xp.where(detected[:, None], reduced, command)
                t0 = t0 + (command - t0) * lag_step
                if failed:
                    t0 = xp.where(failed_mask > 0.0, 0.0, t0)

            bench_g = t0 / ratio[:, None] / G * 1000.0
            torque = self.table_column(bench_g, 3, 1.0) * ratio[:, None]
            omega = self.table_column(bench_g, 4, 0.5) * (2.0 * math.pi / 60.0)
            power = self.table_column(bench_g, 1, 1.5) * self.bench_v * ratio[:, None]
            current = power * self.loss / volts[:, None]
            total_a = current.sum(1) + dead_w / volts

            if wind:
                filters = self.turbulence_step(turb, filters, scenario, n, step)
                u, v, w_gust = self.turbulence_speeds(turb, filters)
                air = along * (mean + u)[:, None] + left * v[:, None] + up * w_gust[:, None]
            else:
                air = along * 0.0
            if gust:
                phase = (t - GUST_START_S) / d["gust_length"]
                pulse = xp.where((phase > 0.0) & (phase < 1.0), 0.5 * (1.0 - xp.cos(2.0 * math.pi * phase)), 0.0)
                air = air + along * ((gust_peak - mean) * pulse)[:, None]

            used = t0 * d["factor"]
            held = {"t0": used, "v0": xp.sqrt(used / (2.0 * rho[:, None] * self.disc_m2)),
                    "gain": (rho * self.disc_m2 * self.prop_radius_m * d["solidity"] * q["lift_slope_per_rad"]
                             / 4.0)[:, None] * omega,
                    "two_rho_a": (2.0 * rho * self.disc_m2)[:, None], "k_h": d["k_h"][:, None], "arms": arms,
                    "wind": air, "half_rho_a": 0.5 * rho * d["drag_area"], "yaw_drag": d["yaw_drag"],
                    "torque": (torque * self.spins[None, :]).sum(1),
                    "spin_momentum": self.rotor_inertia * (omega * self.spins[None, :]).sum(1),
                    "inertia": inertia, "mass": mass}
            state, thrust, moment = self.rk4(state, held, dt)

            end = step * dt
            live = ~down
            counted = live & (end > peak_from)
            rot = self.rotation(state[:, 6:10])
            tilt = xp.arccos(self.clip(rot[:, 2, 2], -1.0, 1.0)) * (180.0 / math.pi)
            pos = state[:, 0:3]
            values = {"thrust_ratio": xp.amax(thrust, 1) / (weight / 6.0),
                      "total_thrust_ratio": thrust.sum(1) / weight,
                      "roll_pitch_rate_rad_s": xp.sqrt(state[:, 10] ** 2 + state[:, 11] ** 2),
                      "yaw_rate_rad_s": abs(state[:, 12]), "motor_current_a": xp.amax(current, 1),
                      "pack_current_a": total_a / self.packs,
                      "position_error_m": xp.sqrt(pos[:, 0] ** 2 + pos[:, 1] ** 2), "tilt_deg": tilt}
            for k, value in values.items():
                peak[k] = xp.where(counted, xp.maximum(peak[k], value), peak[k])
            volt_min = xp.where(counted, xp.minimum(volt_min, volts), volt_min)
            if failed:
                # xp.where, not bool arithmetic: torch would make that float32
                count = count + xp.where(live, 1.0, zero)
                current_sum = current_sum + xp.where(live[:, None], current, 0.0)
                above_s = above_s + xp.where(live[:, None] & (current > self.continuous_a), dt, 0.0 * above_s)
                lift_margin = xp.where(live, xp.minimum(lift_margin, 4.0 * limit / weight), lift_margin)
            if landing_allowed:
                now = live & (state[:, 2] <= 0.0)
                for k, value in (("touchdown_vertical_m_s", -state[:, 5]),
                                 ("touchdown_sideways_m_s", xp.sqrt(state[:, 3] ** 2 + state[:, 4] ** 2)),
                                 ("touchdown_tilt_deg", tilt), ("time_to_land_s", zero + end)):
                    touch[k] = xp.where(now, value, touch[k])
                down = down | now
                if step % 200 == 0 and bool(down.all()):
                    break

        metrics = dict(peak, pack_voltage_min_v=volt_min)
        if landing_allowed:
            metrics.update(touch)
        if mode == "fail":
            metrics.update(motor_current_mean_a=xp.amax(current_sum / count[:, None], 1),
                           seconds_above_30a=xp.amax(above_s, 1), lift_margin=lift_margin)
        last = {"state": state, "thrust": thrust, "t0": used, "gain": held["gain"], "moment": moment,
                "current_table": self.table_column(bench_g, 1, 1.5)}
        return metrics, int(n - down.sum()) if landing_allowed else 0, last

    # ---- parachute -------------------------------------------------------------------------------
    def parachute(self, mass, rho, body_area, delay, fill, start_speed, dt=0.001, length_s=60.0):
        """Point mass, motors off, no wind. State (n, 4) = x, z, vx, vz.

        Each flight keeps its own clock: the step that would cross the delay is cut short, so the canopy is
        released exactly at the delay, and filling is stepped at dt from there.
        """
        xp = self.xp
        q = self.q["parachute"]
        diameter = self.load["parachute_diameter_m"]["value"]
        zero = 0.0 * mass
        state = xp.stack([zero, zero + q["start_height_m"], start_speed, zero], 1)
        released = mass < 0.0
        down = released
        t, t_fill, v_release = zero, zero + 1.0, zero
        peak, touch_speed = zero, zero

        def area(at):
            frac = self.clip((at - delay) / t_fill, 0.0, 1.0)
            return xp.where(released, self.cds_m2 * frac ** q["area_exponent"], body_area)

        def derivative(s, a):
            vx, vz = s[:, 2], s[:, 3]
            k = 0.5 * rho * a * xp.sqrt(vx * vx + vz * vz) / mass
            return xp.stack([vx, vz, -k * vx, -G - k * vz], 1)

        for step in range(1, int(round(length_s / dt)) + 2):
            now = ~released & (t >= delay - 1e-9)
            speed = xp.sqrt(state[:, 2] ** 2 + state[:, 3] ** 2)
            v_release = xp.where(now, speed, v_release)
            t_fill = xp.where(now, fill * diameter / (speed + 1e-300), t_fill)
            released = released | now
            size = xp.where(~released & (delay - t < dt), delay - t, dt)
            h = size[:, None]
            a_mid = area(t + 0.5 * size)
            k1 = derivative(state, area(t))
            k2 = derivative(state + 0.5 * h * k1, a_mid)
            k3 = derivative(state + 0.5 * h * k2, a_mid)
            k4 = derivative(state + h * k3, area(t + size))
            state = state + h / 6.0 * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
            t = t + size
            v2 = state[:, 2] ** 2 + state[:, 3] ** 2
            live = ~down
            force = 0.5 * rho * v2 * area(t)
            peak = xp.where(live & released, xp.maximum(peak, force), peak)
            landed = live & (state[:, 1] <= 0.0)
            touch_speed = xp.where(landed, xp.sqrt(v2), touch_speed)
            down = down | landed
            if step % 200 == 0 and bool(down.all()):
                break

        factor = peak / (0.5 * rho * v_release ** 2 * self.cds_m2)
        metrics = {"speed_at_release_m_s": v_release, "peak_force_n": peak, "opening_factor": factor}
        return metrics, int(len(mass) - down.sum()), touch_speed

    def scenario(self, spec, n):
        name, index, length_s, wind, gust, mode = spec
        d = self.dispersions(index, n)
        if mode == "chute":
            metrics, not_landed, _ = self.parachute(d["mass"], d["rho"], d["drag_area"], d["delay"], d["fill"],
                                                    d["start_speed"], length_s=length_s)
        else:
            metrics, not_landed, _ = self.fly(d, n, index, length_s, wind, gust, mode)
        return {k: np.asarray(self.host(v), dtype=np.float64) for k, v in metrics.items()}, not_landed

    # ---- validation ------------------------------------------------------------------------------
    def validate(self):
        results = []

        def check(name, value, expected, tolerance):
            value, expected, tolerance = float(value), float(expected), float(tolerance)
            ok = bool(abs(value - expected) <= tolerance)
            results.append({"name": name, "value": value, "expected": expected, "tolerance": tolerance, "pass": ok})
            print(f"  {'pass' if ok else 'FAIL'}  {name}: {value:.10g}, expected {expected:.10g} "
                  f"+/- {tolerance:.3g}", flush=True)

        xp, h = self.xp, self.host
        takeoff = self.r["takeoff_mass_max_kg"]["value"]
        weight = takeoff * G

        # 1 and 3: hover trim, steady climb
        d = self.nominal(1, takeoff)
        rho = self.air_density[self.hover_air_index]
        ratio = rho / self.bench_density
        _, _, last = self.fly(d, 1, 0, 5.0)
        each = weight / 6.0
        thrust = h(last["thrust"])[0]
        check("1 hover trim, rotor thrust N", thrust[np.argmax(abs(thrust - each))], each, 1e-6)
        current = h(last["current_table"])[0]
        expected_a = rev5.current_a(self.table, each / ratio / G * 1000.0)
        check("1 hover trim, table current A", current[np.argmax(abs(current - expected_a))], expected_a, 1e-6)

        _, _, last = self.fly(d, 1, 0, 40.0, climb=True)
        climb = self.q["descent_speed_m_s"]
        area = float(h(d["drag_area"])[0])
        check("3 steady climb, total thrust N", h(last["thrust"])[0].sum(), weight + 0.5 * rho * area * climb ** 2,
              1e-4)
        t0, gain = float(h(last["t0"])[0, 0]), float(h(last["gain"])[0, 0])
        w_c = float(h(last["state"])[0, 5])
        v0 = math.sqrt(t0 / (2.0 * rho * self.disc_m2))
        low, high = 0.0, 50.0
        for _ in range(100):
            v_i = (low + high) / 2.0
            right = max(0.0, t0 + gain * (v0 - v_i - w_c)) / (2.0 * rho * self.disc_m2
                                                             * math.sqrt((v_i + w_c) ** 2 + 1e-6))
            low, high = (v_i, high) if right > v_i else (low, v_i)
        check("3 steady climb, rotor thrust against bisection N", h(last["thrust"])[0, 0],
              t0 + gain * (v0 - v_i - w_c), 1e-4)

        # 2 and 4: free fall and torque-free spin, rotors stopped and no drag
        d = self.nominal(1, takeoff)
        d.update(drag_area=self.full(1, 0.0), yaw_drag=self.full(1, 0.0))
        off = self.arr(np.zeros((1, 6)))
        _, _, last = self.fly(d, 1, 0, 2.0, open_loop=off)
        check("2 free fall 2 s, distance m", -h(last["state"])[0, 2], 0.5 * G * 4.0, 1e-9)

        inertia = h(self.inertia(d)[0])[0]
        state = np.zeros((1, 13))
        state[0, 6] = 1.0
        state[0, 10:13] = (1.0, 2.0, 3.0)
        energy0 = 0.5 * float(inertia @ state[0, 10:13] ** 2)
        momentum0 = inertia * state[0, 10:13]
        state = self.arr(state)
        worst_energy, worst_momentum = 0.0, 0.0
        for _ in range(100):  # sampled every 0.1 s
            _, _, last = self.fly(d, 1, 0, 0.1, open_loop=off, start=state)
            state = last["state"]
            s = h(state)[0]
            momentum = h(self.rotation(state[:, 6:10]))[0] @ (inertia * s[10:13])
            worst_energy = max(worst_energy, abs(0.5 * float(inertia @ s[10:13] ** 2) - energy0))
            worst_momentum = max(worst_momentum, float(np.linalg.norm(momentum - momentum0)))
        check("4 torque-free spin, largest energy change J", worst_energy, 0.0, 1e-6)
        check("4 torque-free spin, largest angular momentum change kg m2/s", worst_momentum, 0.0, 1e-6)

        # 5: failed motor
        d = self.nominal(1, takeoff)
        d.update(solidity=self.full(1, 0.0))
        equal = self.arr(np.array([[0.0, 1.0, 1.0, 0.0, 1.0, 1.0]]) * weight / 4.0)
        _, _, last = self.fly(d, 1, 0, self.q["dt_s"], open_loop=equal)
        check("5 four equal rotors, yaw moment N m", h(last["moment"])[0, 2], 0.0, 1e-9)
        shares = [0.0, 2.5, 1.5, 1.0, 1.5, 2.5]  # by azimuth; motor 30 failed, 210 opposite
        five = [s / 9.0 * weight for s in shares]
        _, _, last = self.fly(d, 1, 0, 40.0, open_loop=self.arr([five]))
        tau = -sum(s * rev5.table_value(self.table, t / ratio / G * 1000.0, 3, 1.0) * ratio
                   for s, t in zip(SPINS, five) if t)
        c2 = float(h(d["yaw_drag"])[0])
        c1 = float(h(d["k_h"])[0]) * weight * self.radius_m ** 2
        spin = math.copysign((-c1 + math.sqrt(c1 * c1 + 4.0 * c2 * abs(tau))) / (2.0 * c2), tau)
        check("5 five rotors, final spin rad/s", h(last["state"])[0, 12], spin, 1e-4)

        # 6: turbulence
        n = 1024
        dt = self.q["dt_s"]
        turb = self.turbulence(dt)
        filters = self.turbulence_start(0, n)
        start = [h(x) for x in self.turbulence_speeds(turb, filters)]
        lags = [int(round(turb[k] / turb["speed"] / dt)) for k in ("length_u", "length_u", "length_w")]
        ends = [None] * 3
        for step in range(1, max(lags) + 1):
            filters = self.turbulence_step(turb, filters, 0, n, step)
            if step in lags:
                now = self.turbulence_speeds(turb, filters)
                for axis in range(3):
                    if lags[axis] == step:
                        ends[axis] = h(now[axis])
        for axis, name in enumerate(("along", "across", "vertical")):
            sigma = turb["sigma_w" if axis == 2 else "sigma_u"]
            theta = lags[axis] * dt * turb["speed"] / turb["length_w" if axis == 2 else "length_u"]
            a, b = start[axis], ends[axis]
            check(f"6 turbulence {name} variance (m/s)2, {n} flights", np.mean(b * b), sigma ** 2,
                  5.0 * sigma ** 2 * math.sqrt(2.0 / n))
            check(f"6 turbulence {name} correlation at one time constant",
                  np.mean(a * b) / math.sqrt(np.mean(a * a) * np.mean(b * b)),
                  math.exp(-theta) * (1.0 if axis == 0 else 1.0 - theta / 2.0), 5.0 / math.sqrt(n))

        # 7: parachute. Gravity still acts on a 1e9 kg mass, so the speed only stays constant through
        # filling and fall when the start speed is far above the fall speed. Hence 3000 m/s for this test.
        rho_one, body = self.full(1, rho), self.full(1, sum(self.q["body_drag_area_m2"]) / 2.0)
        par = self.q["parachute"]
        metrics, _, _ = self.parachute(self.full(1, 1e9), rho_one, body, self.full(1, par["deploy_delay_s"][0]),
                                       self.full(1, par["fill_constant"][1]), self.full(1, 3000.0))
        check("7 parachute, opening factor of 1e9 kg at 3000 m/s", h(metrics["opening_factor"])[0], 1.0, 1e-3)
        _, _, touch = self.parachute(self.full(1, takeoff), rho_one, body, self.full(1, par["deploy_delay_s"][0]),
                                     self.full(1, par["fill_constant"][0]), self.full(1, par["start_speed_m_s"][1]))
        check("7 parachute, final descent speed m/s", h(touch)[0],
              math.sqrt(2.0 * takeoff * G / (rho * self.cds_m2)), 1e-4)

        # 8: step size
        d = self.dispersions(2, self.q["replay_flights"])
        n = self.q["replay_flights"]
        coarse = h(self.fly(d, n, 2, 12.0, gust=True, dt=dt)[0]["thrust_ratio"])
        fine = h(self.fly(d, n, 2, 12.0, gust=True, dt=dt / 2.0)[0]["thrust_ratio"])
        check(f"8 step size, largest relative change of peak thrust ratio, {n} flights",
              np.max(abs(coarse - fine) / fine), 0.0, 0.005)
        return results


# ---- results --------------------------------------------------------------------------------------
def quantile(ordered, per_mille):
    """sorted[ceil(q n) - 1], with q in thousandths so that the ceiling is exact."""
    return float(ordered[max(0, -(-per_mille * len(ordered) // 1000) - 1)])


def summarise(name, values):
    ordered = np.sort(values)
    if name in LOW_IS_WORSE:
        return {"p50": quantile(ordered, 500), "p0.1": quantile(ordered, 1), "min": float(ordered[0]),
                "worst_flight": int(np.argmin(values))}
    return {"p50": quantile(ordered, 500), "p99": quantile(ordered, 990), "p999": quantile(ordered, 999),
            "max": float(ordered[-1]), "worst_flight": int(np.argmax(values))}


def difference(name, scenario, stored, other, dt):
    """Largest replay difference, relative to max(1, |value|). Times may differ by one step."""
    a, b = np.asarray(stored, float), np.asarray(other, float)
    gap = np.abs(a - b)
    if name in TIME_METRICS:
        step = 0.001 if scenario == "parachute" else dt
        gap = np.where(gap <= step * 1.001, 0.0, gap)
    return float(np.max(gap / np.maximum(1.0, np.abs(a))))


def propose(scenarios):
    by_name = {s["name"]: s["metrics"] for s in scenarios}
    flight = [s[0] for s in SCENARIOS[:5]]
    wanted = {"gust_thrust_ratio": ("thrust_ratio", flight[:3]),
              "pitch_rate_rad_s": ("roll_pitch_rate_rad_s", flight),
              "landing_speed_m_s": ("touchdown_vertical_m_s", flight[3:]),
              "parachute_opening_speed_m_s": ("speed_at_release_m_s", ["parachute"]),
              "parachute_opening_factor": ("opening_factor", ["parachute"])}
    out = {}
    for key, (metric, names) in wanted.items():
        worst = max(names, key=lambda s: by_name[s][metric]["max"])
        out[key] = {k: by_name[worst][metric][k] for k in ("p50", "p999", "max")}
        out[key]["from"] = worst
    return out


def file_hash(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def run(sim, flights):
    started = time.time()
    print(f"backend {sim.backend} on {sim.device}, {flights} flights per scenario")
    print("validation:", flush=True)
    validation = sim.validate()
    if not all(v["pass"] for v in validation):
        sys.exit("validation failed: no scenarios run, nothing written")

    replay_n = min(flights, sim.q["replay_flights"])
    scenarios, replay, worst_difference = [], {}, None
    other = Sim(cpu=True) if sim.backend == "torch" else None
    for spec in SCENARIOS:
        began = time.time()
        values, not_landed = sim.scenario(spec, flights)
        assert all(np.isfinite(v).all() for v in values.values()), f"{spec[0]}: a result is not a number"
        scenarios.append({"name": spec[0], "index": spec[1], "flights": flights,
                          "metrics": {k: summarise(k, v) for k, v in values.items()}, "not_landed": not_landed})
        replay[spec[0]] = {k: [float(x) for x in v[:replay_n]] for k, v in values.items()}
        if other:
            again, _ = other.scenario(spec, replay_n)
            gap = max(difference(k, spec[0], again[k], replay[spec[0]][k], sim.q["dt_s"]) for k in again)
            worst_difference = max(gap, worst_difference or 0.0)
        print(f"{spec[0]}: {time.time() - began:.1f} s", flush=True)

    versions = {"python": platform.python_version(), "numpy": np.__version__,
                "torch": sim.xp.__version__ if sim.backend == "torch" else None}
    device = sim.xp.cuda.get_device_name(0) if sim.backend == "torch" else "cpu"
    result = {"inputs": {path: file_hash(path) for path in PACKED},
              "run": {"backend": sim.backend, "device": device, "dtype": "float64", "flights": flights,
                      "seed": sim.seed, "versions": versions, "cpu_gpu_max_difference": worst_difference},
              "validation": validation, "scenarios": scenarios, "replay": replay, "proposed": propose(scenarios)}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, indent=1, allow_nan=False) + "\n")
    table(sim)
    print(f"wrote {OUTPUT} in {time.time() - started:.0f} s")


def table(sim):
    result = json.loads(OUTPUT.read_text())
    run_info = result["run"]
    print(f"\n{run_info['flights']} flights per scenario on {run_info['device']} ({run_info['backend']}); "
          f"CPU/GPU difference: {run_info['cpu_gpu_max_difference']}")
    if run_info["flights"] < sim.q["flights"]:
        print(f"SMALL RUN: the design calls for {sim.q['flights']} flights. p99.9 is only the largest value.")
    print(f"validation: {sum(v['pass'] for v in result['validation'])} of {len(result['validation'])} passed")
    for s in result["scenarios"]:
        print(f"\n{s['name']} (not landed: {s['not_landed']})")
        for name, m in s["metrics"].items():
            cells = "  ".join(f"{k} {v:.4g}" for k, v in m.items() if k != "worst_flight")
            print(f"  {name:26s} {cells}  (flight {m['worst_flight']})")
    print("\nproposed load inputs (the script does not change design/):")
    for key, m in result["proposed"].items():
        item = sim.load[key]
        low, high = item["range"]
        where = "inside" if low <= m["max"] <= high else "OUTSIDE"
        print(f"  {key:28s} p50 {m['p50']:.3g}  p99.9 {m['p999']:.3g}  max {m['max']:.3g}  from {m['from']}; "
              f"now {item['value']} ({low} to {high}); max is {where} the range")


def replay_check(sim):
    stored = json.loads(OUTPUT.read_text())
    stale = [p for p, h in stored["inputs"].items() if file_hash(p) != h]
    worst = 0.0
    for spec in SCENARIOS:
        n = len(next(iter(stored["replay"][spec[0]].values())))
        values, _ = sim.scenario(spec, n)
        gap = max(difference(k, spec[0], v, values[k], sim.q["dt_s"]) for k, v in stored["replay"][spec[0]].items())
        print(f"{spec[0]}: {n} flights, largest difference {gap:.3g}", flush=True)
        worst = max(worst, gap)
    if stale or worst > 1e-6:
        sys.exit(f"replay FAILED: largest difference {worst:.3g}, changed inputs {stale}")
    print(f"replay matches: largest difference {worst:.3g}")


def self_test(sim):
    """The random numbers against the same recipe in plain Python integers."""
    mask = (1 << 64) - 1
    got = sim.host(sim.uniform(5, 3, 77, [0, 31]))
    for flight in range(3):
        for column, channel in enumerate((0, 31)):
            k = (flight << 32) + (77 << 5) + channel
            x = (sim.seed + 5 + (k + 1) * 0x9E3779B97F4A7C15) & mask
            z = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & mask
            z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & mask
            z ^= z >> 31
            assert got[flight, column] == (z >> 11) * 2.0 ** -53, "random numbers differ from plain Python"


def pack(target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for path in PACKED:
            z.write(ROOT / path, path)
    print(f"wrote {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--flights", type=int, help=f"default: all on a GPU, {CPU_FLIGHTS} on a CPU")
    parser.add_argument("--cpu", action="store_true", help="use numpy even if a GPU is there")
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--table", action="store_true")
    parser.add_argument("--pack", nargs="?", type=Path, const=ROOT / "colab_rev5" / "flight_sim_inputs.zip")
    args = parser.parse_args()
    if args.pack:
        return pack(args.pack)
    sim = Sim(cpu=args.cpu or args.replay or args.table)
    if args.table:
        return table(sim)
    self_test(sim)
    if args.replay:
        return replay_check(sim)
    flights = args.flights or (sim.q["flights"] if sim.backend == "torch" else CPU_FLIGHTS)
    if flights < 1:
        sys.exit("--flights must be at least 1")
    run(sim, flights)


if __name__ == "__main__":
    main()
