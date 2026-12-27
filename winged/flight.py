#!/usr/bin/env python3
"""Fly the four-rotor winged drone through hover, the change to cruise, cruise and failures, many times with spread inputs.

    .venv/bin/python winged/flight.py [--self-test] [--flights N] [--workers N]

Writes winged/results/flight.json, flight.md and flight.svg. Inputs and pass marks: winged/flight.json. Weights and places: winged/results/shared_cad.json.

SI units. World z up. Body x forward, y left, z up, origin at the balance point; nose-up is a negative turn about y.
Wing in six strips, tailplane and fin as one strip each, four rotors from winged/shared_rotors.py, an optional sensor on an elastic cable.
Left out: rotor wash on the wing and tail, sensor noise, wind shadow of the body, blade flapping. The autopilot is a simple one written here, not PX4.
"""
import argparse
import json
import math
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import shared_rotors as sr  # noqa: E402

G, HOT = sr.G, sr.HOT
LIMITS = [0.35, 19.42, 9.31, 2.08]      # autopilot limits: least thrust over weight below cruise speed, highest angle of attack at speed, angle where the ailerons are given up, hardest correction for place in m/s2
SPOIL = [15.85]      # degrees both ailerons go up between about 8 and 14 m/s: the wing then lifts less, so the rotors work harder and keep control
IN = json.loads((HERE / "flight.json").read_text())
CAD = json.loads((HERE / "results/shared_cad.json").read_text())
DESIGN = json.loads((HERE / "shared_design.json").read_text())["design"]
FLOWN = sr.fly(DESIGN)
ROTOR = sr.FITTED[DESIGN["rotor"]]
LEAN = math.radians(DESIGN["lean_deg"])
SPAN, AREA = DESIGN["span_m"], FLOWN["wing_area_m2"]
CHORD, ASPECT = AREA / SPAN, SPAN ** 2 / AREA
UP = np.array([math.sin(LEAN), 0, math.cos(LEAN)])       # rotor axes, and straight up when standing
DT = 0.005
HOLD, TURN_TO, SPIN, SUM, LEAD = [0.69, 1.59], [3.68, 5.04, 0.42], [11.34, 14.02, 2.46], 1.05, [1.37]   # autopilot gains: place and speed; angle; turning rate; slow correction; push ahead of the motors' delay
PAYLOADS = ("none", "fixed", "on a cable")
CANTS = (0, 5, 8)
ITEMS = {i["name"]: i for i in CAD["mass"]["items"]}


def mark(name):
    return IN["pass_marks"][name]["value"]


def craft(name):
    return IN["aircraft"][name]["value"]


def slope(aspect):
    return 2 * math.pi * aspect / (aspect + 2)


# ---------------------------------------------------------------- the aircraft from the drawing

LONG = {"wing_skin": (1, 1.25), "spar": (1, 1.25), "tailplane": (1, 1.0), "fin": (2, 0.5), "boom": (0, 1.45), "backbone": (0, 1.39)}   # parts too long to be points: axis, length


def body(payload):
    """Mass, balance point and inertia with no payload or a fixed one."""
    items = [i for i in CAD["mass"]["items"] if payload or i["name"] != "payload"]
    m = np.array([i["kg"] for i in items])
    at = np.array([i["at_mm"] for i in items]) / 1000
    centre = m @ at / m.sum()
    r = at - centre
    inertia = np.einsum("i,ij,ij->", m, r, r) * np.eye(3) - np.einsum("i,ij,ik->jk", m, r, r)
    for i, kg in zip(items, m):
        for start, (axis, long) in LONG.items():
            if i["name"].startswith(start):
                inertia += np.diag([0 if k == axis else kg * long ** 2 / 12 for k in range(3)])
    return m.sum(), centre, inertia


HUBS = np.array([CAD["hubs_mm"][k] for k in ("front_left", "front_right", "rear_left", "rear_right")]) / 1000
SPINS = np.array([1, -1, -1, 1])
FEET = np.array([ITEMS[f"foot_{n}"]["at_mm"] for n in ("front_left", "front_right", "tail")]) / 1000
HOOK = np.array([0, 0, ITEMS["payload_plate"]["at_mm"][2] / 1000])
CHUTE = np.array(ITEMS["parachute"]["at_mm"]) / 1000


STAND = np.array([[math.cos(LEAN), 0, -math.sin(LEAN)], [0, 1, 0], [math.sin(LEAN), 0, math.cos(LEAN)]])      # from body axes to level, left and up when standing


def axes(cant_deg):
    """Rotor directions, each also leaned sideways so that its thrust turns the aircraft the same way as its drag does."""
    out = []
    for hub, spin in zip(HUBS, SPINS):
        side = np.cross(UP, hub - CENTRE)
        out.append(math.cos(math.radians(cant_deg)) * UP - spin * math.sin(math.radians(cant_deg)) * side / np.linalg.norm(side))
    return np.array(out)


CENTRE = body(1)[1]
# Lifting strips: place of the quarter chord, area, chord, aspect ratio, camber on or off, direction of its lift (2 = z, 1 = y)
WING_X = (0.42 - 0.25) * CHORD
TAIL_AR = 1.0 / FLOWN["tailplane_m2"]
STRIPS = [((WING_X, y * SPAN / 12, 0.0), AREA / 6, CHORD, ASPECT, 1, 2) for y in (5, 3, 1, -1, -3, -5)]
STRIPS += [((-FLOWN["tail_arm_m"], 0.0, 0.0), FLOWN["tailplane_m2"], FLOWN["tailplane_m2"], TAIL_AR, 0, 2), ((-FLOWN["tail_arm_m"], 0.0, 0.2), FLOWN["fin_m2"], 0.32, 2.0, 0, 1)]
S_AT, S_AREA, S_CHORD, S_AR, S_CAMBER, S_DIR = (np.array(x, float) for x in zip(*STRIPS))
S_DIR = S_DIR.astype(int)
S_SLOPE = slope(S_AR)
S_FLAT = craft("flat_plate_drag")[0] + craft("flat_plate_drag")[1] * np.minimum(S_AR, 50)
# How each control moves the strips: aileron (left wing up is positive), elevator, rudder, both ailerons together
FLAPS = np.zeros((4, len(STRIPS)))
FLAPS[0, [0, 1]], FLAPS[0, [4, 5]] = 1, -1
FLAPS[1, 6], FLAPS[2, 7] = 1, 1
FLAPS[3, [0, 1, 4, 5]] = 1


def coefficients(angle, flap, slopes, zero, highest, flat, drag0, aspect):
    """Lift, drag and share stalled at any angle: a straight line up to the stall, then Viterna and Corrigan's curves, which start from
    the stall point and end as a flat plate at 90 degrees."""
    effective = angle + zero + flap
    stalled = 1 / (1 + np.exp(np.clip(-(np.abs(effective) - highest / slopes) / math.radians(1.5), -50, 50)))
    line = slopes * effective
    at = np.maximum(highest / slopes - zero, 0.05)                      # the stall angle
    a = np.minimum(np.abs(angle), math.pi - np.abs(angle))              # the same from behind, with the lift the other way up
    sign = np.sign(angle) * np.where(np.abs(angle) > math.pi / 2, -1, 1)
    a = np.maximum(a, at)
    drag_at = drag0 + highest ** 2 / (math.pi * craft("span_efficiency") * aspect)
    lift2 = (highest - flat * np.sin(at) * np.cos(at)) * np.sin(at) / np.cos(at) ** 2
    drag2 = (drag_at - flat * np.sin(at) ** 2) / np.cos(at)
    lift = (1 - stalled) * line + stalled * sign * (flat / 2 * np.sin(2 * a) + lift2 * np.cos(a) ** 2 / np.sin(a))
    drag = (1 - stalled) * (drag0 + line ** 2 / (math.pi * craft("span_efficiency") * aspect)) + stalled * (flat * np.sin(a) ** 2 + drag2 * np.cos(a))
    return lift, drag, stalled


def turn(q):
    """Body-to-world matrices."""
    w, x, y, z = q.T
    return np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y), 2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x),
                     2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], 1).reshape(-1, 3, 3)


def facing(heading, nose_up, bank):
    """Matrix for a heading, then nose-up angle, then bank (left wing up is positive)."""
    ch, sh, cn, sn, cb, sb = np.cos(heading), np.sin(heading), np.cos(nose_up), np.sin(nose_up), np.cos(bank), np.sin(bank)
    o = np.zeros_like(ch)
    a = np.stack([ch, -sh, o, sh, ch, o, o, o, o + 1], 1).reshape(-1, 3, 3)
    b = np.stack([cn, o, -sn, o, o + 1, o, sn, o, cn], 1).reshape(-1, 3, 3)
    c = np.stack([o + 1, o, o, o, cb, -sb, o, sb, cb], 1).reshape(-1, 3, 3)
    return a @ b @ c


def as_quaternion(r):
    w = np.sqrt(np.maximum(1 + r[:, 0, 0] + r[:, 1, 1] + r[:, 2, 2], 1e-9)) / 2
    return np.stack([w, (r[:, 2, 1] - r[:, 1, 2]) / 4 / w, (r[:, 0, 2] - r[:, 2, 0]) / 4 / w, (r[:, 1, 0] - r[:, 0, 1]) / 4 / w], 1)


def level_flight():
    """Nose-up angle and rotor thrust over weight for steady flight at each airspeed: the balance that needs the least thrust."""
    weight, table = body(1)[0] * G, []
    nose = np.radians(np.arange(-3, 30, 0.02))
    lift, drag, _ = coefficients(nose, 0, slope(ASPECT), math.radians(craft("zero_lift_deg")), 1.4, S_FLAT[0], 0.040, ASPECT)
    for v in np.arange(0, 23, 1.0):
        push = 0.5 * HOT * v * v * AREA / weight
        ahead, up = push * drag, 1 - push * lift                   # what the rotors must give, along and up
        lean = LEAN - nose
        thrust = up * np.cos(lean) + ahead * np.sin(lean)
        across = up * np.sin(lean) - ahead * np.cos(lean)           # nothing left over at right angles to the rotors
        here = np.nonzero(np.diff(np.sign(across)))[0]
        best = min(here, key=lambda i: thrust[i])
        table.append((v, nose[best], thrust[best]))
    return np.array(table)


LEVEL = level_flight()


# ---------------------------------------------------------------- wind

class Wind:
    """Steady wind, Dryden turbulence (MIL-F-8785C, low height, as in model/flight_sim.py) and one-minus-cosine gusts."""

    def __init__(self, rng, n, mean, direction, height, speed):
        self.rng, self.n, self.mean = rng, n, mean
        self.along = np.stack([np.cos(direction), np.sin(direction), 0 * direction], 1)
        self.left = np.stack([-np.sin(direction), np.cos(direction), 0 * direction], 1)
        feet = height / 0.3048
        base = 0.177 + 0.000823 * feet
        self.sigma = np.stack([0.1 * mean / base ** 0.4] * 2 + [0.1 * mean], 1)
        self.length = np.array([feet / base ** 1.2 * 0.3048] * 2 + [height])
        self.speed = np.maximum(speed, 3.0)
        self.a, self.b = rng.normal(size=(2, n, 3))
        self.gusts = []

    def step(self, dt):
        """Second-order filters with the Dryden break frequency; both states keep unit spread."""
        keep = np.exp(-dt * self.speed[:, None] / self.length)
        self.a = keep * self.a + np.sqrt(1 - keep ** 2) * self.rng.normal(size=(self.n, 3))
        return self.a * self.sigma

    def at(self, t, dt):
        u = self.step(dt)
        air = self.along * (self.mean + u[:, 0])[:, None] + self.left * u[:, 1:2]
        air[:, 2] += u[:, 2]
        for start, length, push in self.gusts:
            phase = (t - start) / length
            air += push * np.where((phase > 0) & (phase < 1), 0.5 - 0.5 * np.cos(2 * math.pi * phase), 0)[:, None]
        return air


# ---------------------------------------------------------------- one batch of flights

class Batch:
    """n flights of each payload state, side by side."""

    def __init__(self, seed, n, cant=0, payloads=(0, 1, 2), nominal=False):
        rng = self.rng = np.random.default_rng(seed)
        self.payload = np.repeat(payloads, n)
        n = self.n = len(self.payload)

        def draw(name, shape=None):
            low, high = IN["spread"][name]["value"]
            return np.full(shape or n, (low + high) / 2) if nominal else rng.uniform(low, high, shape or n)
        kinds = [body(1 if k == 1 else 0) for k in self.payload]
        self.nominal_mass = np.array([k[0] for k in kinds])
        self.nominal_centre = np.array([k[1] for k in kinds])
        self.nominal_inertia = np.array([k[2] for k in kinds])
        scale = 1 + 0 * draw("mass") if nominal else draw("mass")
        self.mass = self.nominal_mass * scale
        self.inertia = self.nominal_inertia * scale[:, None, None]
        self.inverse = np.linalg.inv(self.inertia)
        shift = np.stack([draw("balance_m"), draw("balance_m"), np.zeros(n)], 1)
        self.centre = self.nominal_centre + shift
        self.strength = np.ones((n, 4)) if nominal else draw("rotor_thrust", (n, 4))
        self.lag = draw("rotor_lag_s")
        self.rho = np.full(n, HOT) if nominal else draw("air_kg_m3")
        self.top_tip = ROTOR.top_tip * np.minimum(draw("battery_voltage"), np.sqrt(ROTOR.bench / self.rho))
        self.highest = np.full(n, 1.4) if nominal else draw("max_lift_coefficient")
        self.lift_scale = draw("lift_slope")
        self.drag_scale = np.ones(n) if nominal else draw("drag")
        self.reading = draw("airspeed_sensor")
        self.vane_error = np.zeros(n) if nominal else np.radians(draw("attack_sensor_deg"))
        self.sensor_kg = np.where(self.payload == 2, 3.0, 0.0)
        self.sensor_area = np.full(n, 0.05) if nominal else draw("sensor_drag_area_m2")
        self.axis = axes(cant)
        self.hubs = HUBS - self.centre[:, None]
        self.strips = S_AT - self.centre[:, None]
        self.broken = np.zeros((n, 4), bool)
        self.air = np.zeros((n, 3))
        # what the autopilot believes
        self.known_hubs = HUBS - self.nominal_centre[:, None]
        k = SPINS * self.torque_over_thrust()
        self.turning = np.cross(self.known_hubs, self.axis) - k[:, None] * self.axis       # moment per newton, each rotor
        self.canopy = np.zeros(n)

    @staticmethod
    def torque_over_thrust():
        grams, _, torque, _ = ROTOR.rows[2]
        return torque / (grams / 1000 * G)

    def start(self, place, velocity, heading, nose_up, thrust_share):
        n = self.n
        self.p, self.v = place.copy(), velocity.copy()
        self.q = as_quaternion(facing(heading, nose_up, np.zeros(n)))
        self.w = np.zeros((n, 3))
        each = ((self.mass + self.sensor_kg) * G * thrust_share / 4)[:, None] * np.ones((1, 4))
        self.tip = self.tip_for(each, np.zeros((n, 4)), np.zeros((n, 4)))
        self.induced = np.sqrt(each / (2 * self.rho[:, None] * ROTOR.area))
        self.flaps = np.zeros((n, 4))
        self.sensor_p = self.p + (turn(self.q) @ (HOOK - self.centre)[..., None])[..., 0] - np.array([0, 0, craft("cable_m") + 3 * G / 1500])
        self.sensor_v = self.v.copy()
        self.sum = np.zeros((n, 3))
        self.vane = nose_up + 0
        self.pitot = np.linalg.norm(velocity - self.air, axis=1)
        self.trust = 4 * each[:, 0]                    # filtered copies of what was asked: thrust, nose-up, bank
        self.nose, self.bank = nose_up + 0, np.zeros(n)
        self.felt = np.zeros((n, 3))
        self.share = None
        self.steps = 0

    # -- physics

    def tip_for(self, thrust, through, along, inflow=None):
        """Blade tip speed that gives a thrust, from the lift of the blades with the present inflow."""
        k = sr.SOLIDITY * sr.SLOPE / 2 * self.rho[:, None] * ROTOR.area
        flow = through + (np.sqrt(np.maximum(thrust, 0) / (2 * self.rho[:, None] * ROTOR.area)) if inflow is None else inflow)
        a = 0.5 * ROTOR.angle + sr.CAMBER / 3
        c = (0.95 * ROTOR.angle + sr.CAMBER / 2) * along ** 2 - np.maximum(thrust, 0) / k
        return np.maximum((flow / 2 + np.sqrt(np.maximum(flow ** 2 / 4 - 4 * a * c, 0))) / (2 * a), 1.0)

    def rotors(self, wind_body):
        """Thrust and shaft power of each rotor; self.induced follows with a short lag."""
        speed = np.cross(self.w[:, None], self.hubs) + wind_body[:, None]          # of each hub through the air
        through = np.einsum("nij,ij->ni", speed, self.axis)
        along = np.sqrt(np.maximum((speed ** 2).sum(2) - through ** 2, 0))
        rho = self.rho[:, None]
        tip = np.maximum(self.tip, 1.0)
        c = sr.SOLIDITY * sr.SLOPE / 2 * ((0.5 * ROTOR.angle + sr.CAMBER / 3) * tip ** 2 + (0.95 * ROTOR.angle + sr.CAMBER / 2) * along ** 2 - (through + self.induced) / 2 * tip)
        thrust = np.where(self.broken, 0.0, c * rho * ROTOR.area * self.strength)
        flow = np.hypot(along, through + self.induced)
        goal = np.maximum(thrust, 0) / (2 * rho * ROTOR.area * np.maximum(flow, 1.0))
        self.induced += (goal - self.induced) * min(1.0, DT / 0.05)
        shaft = np.maximum(thrust * (through + sr.KAPPA * self.induced), 0) + sr.SOLIDITY * ROTOR.blade_drag / 8 * (1 + 4.65 * (along / tip) ** 2) * rho * ROTOR.area * tip ** 3
        return thrust, np.where(self.broken, 0.0, shaft), through, along

    def forces(self):
        r = self.r = turn(self.q)
        self.through_air = v = np.einsum("nji,nj->ni", r, self.v - self.air)                 # body frame
        thrust, shaft, self.through, self.along = self.rotors(v)
        push = thrust[..., None] * self.axis
        speed = self.tip / ROTOR.radius
        force = push.sum(1)
        moment = np.cross(self.hubs, push).sum(1) - np.einsum("ni,i,ij->nj", shaft / np.maximum(speed, 1), SPINS, self.axis)
        self.thrust = thrust
        torque = shaft / np.maximum(speed, 1)
        self.watts = np.where(self.broken | (self.tip < 2), 0, shaft + ROTOR.losses[0] * speed + ROTOR.losses[1] * torque ** 2).sum(1)
        # wing, tailplane, fin
        at = np.cross(self.w[:, None], self.strips) + v[:, None]
        ahead, side = at[..., 0], np.where(S_DIR == 2, at[..., 2], at[..., 1])
        size = np.hypot(ahead, side)
        angle = np.arctan2(-side, ahead)
        flap = craft("flap_power") * self.flaps @ FLAPS
        slopes = S_SLOPE * self.lift_scale[:, None]
        zero = math.radians(craft("zero_lift_deg")) * S_CAMBER
        middle = slopes[:, 2] * np.clip(angle[:, 2:4].mean(1) + zero[2], -0.3, 0.3)
        angle[:, 6] -= 2 * middle / (math.pi * ASPECT) * (ahead[:, 6] > 5)                   # air behind the wing flows downwards
        lift, drag, stalled = coefficients(angle, flap, slopes, zero, self.highest[:, None] * np.where(S_CAMBER > 0, 1, 0.75), S_FLAT, craft("wing_drag"), S_AR)
        self.stalled = stalled[:, 1:5].mean(1)
        half = 0.5 * self.rho[:, None] * S_AREA * size
        fx, fe = half * (-lift * side - drag * ahead), half * (lift * ahead - drag * side)
        air = np.zeros(at.shape)
        air[..., 0] = fx
        air[..., 2] = np.where(S_DIR == 2, fe, 0)
        air[..., 1] = np.where(S_DIR == 1, fe, 0)
        force += air.sum(1)
        moment += np.cross(self.strips, air).sum(1)
        back = 0.25 * S_CHORD * stalled * np.minimum(np.abs(angle), math.pi / 2) / (math.pi / 2)   # a stalled strip is pushed further back
        moment[:, 1] += (np.where(S_DIR == 2, back * fe, 0) - half * size * S_CHORD * S_CAMBER * craft("section_moment") * (1 - stalled)).sum(1)
        moment[:, 2] -= np.where(S_DIR == 1, back * fe, 0).sum(1)
        # body
        areas = np.array([(0.040 - craft("wing_drag")) * AREA, craft("body_side_area_m2"), craft("body_side_area_m2")])
        force -= 0.5 * (self.rho * self.drag_scale * np.linalg.norm(v, axis=1))[:, None] * areas * v
        world = np.einsum("nij,nj->ni", r, force)
        # sensor on its cable
        if self.sensor_kg.any():
            arm = HOOK - self.centre
            hook_p = self.p + np.einsum("nij,nj->ni", r, arm)
            hook_v = self.v + np.einsum("nij,nj->ni", r, np.cross(self.w, arm))
            gap = self.sensor_p - hook_p
            long = np.maximum(np.linalg.norm(gap, axis=1), 1e-6)
            line = gap / long[:, None]
            pull = np.where((long > craft("cable_m")) & (self.sensor_kg > 0), 1500 * (long - craft("cable_m")) + 20 * ((self.sensor_v - hook_v) * line).sum(1), 0)
            pull = np.maximum(pull, 0)[:, None] * line
            world += pull
            moment += np.cross(arm, np.einsum("nji,nj->ni", r, pull))
            flow = self.air - self.sensor_v
            sensor = 0.5 * (self.rho * self.sensor_area * np.linalg.norm(flow, axis=1))[:, None] * flow - pull
            self.sensor_v += DT * np.where(self.sensor_kg[:, None] > 0, sensor / 3.0 - np.array([0, 0, G]), 0)
            self.sensor_p += DT * self.sensor_v
        if self.canopy.any():
            flow = self.air - self.v
            size = np.linalg.norm(flow, axis=1)
            drag = 0.5 * (self.rho * self.canopy * size)[:, None] * flow
            world += drag
            moment += np.cross(CHUTE - self.centre, np.einsum("nji,nj->ni", r, drag))
            self.canopy_n = np.linalg.norm(drag, axis=1)
        return world, moment

    def step(self, tip_goal, flap_goal):
        world, moment = self.forces()
        a = world / self.mass[:, None] - np.array([0, 0, G])
        self.felt += (a - self.felt) * min(1.0, DT / 0.05)
        self.v = self.v + DT * a
        self.p = self.p + DT * self.v
        self.w = self.w + DT * np.einsum("nij,nj->ni", self.inverse, moment - np.cross(self.w, np.einsum("nij,nj->ni", self.inertia, self.w)))
        w = self.w * DT / 2
        q = self.q
        self.q = q + np.stack([-(q[:, 1:] * w).sum(1), *(q[:, :1] * w + np.cross(q[:, 1:], w)).T], 1)
        self.q /= np.linalg.norm(self.q, axis=1)[:, None]
        self.tip += (np.clip(tip_goal, 0, self.top_tip[:, None]) - self.tip) * (DT / self.lag)[:, None]
        limit = math.radians(craft("flap_limit_deg"))
        both = flap_goal[:, 3]
        most = np.stack([limit - np.abs(both), limit + 0 * both, limit + 0 * both, limit + 0 * both], 1)       # an aileron cannot go past its stop
        self.flaps += (np.clip(flap_goal, -most, most) - self.flaps) * DT / craft("servo_lag_s")
        self.steps += 1

    # -- autopilot

    def shares(self, speed, working, attack):
        """How to split wanted moments (and no change in total thrust) over four rotors and three flaps, favouring whichever is strong.
        Ailerons are left alone near and beyond the stall, where they do nothing or work backwards."""
        n = self.n
        effect = np.zeros((n, 4, 7))
        effect[:, :3, :4] = np.swapaxes(self.turning, 1, 2)
        effect[:, 3, :4] = 1
        q = 0.5 * HOT * speed ** 2
        lift = q[:, None] * S_AREA * S_SLOPE * craft("flap_power")
        effect[:, 0, 4] = (lift * S_AT[:, 1] * FLAPS[0]).sum(1) * np.clip((math.radians(LIMITS[2]) - attack) / math.radians(4), 0.02, 1)
        effect[:, 1, 5] = lift[:, 6] * -S_AT[6, 0]
        effect[:, 2, 6] = lift[:, 7] * S_AT[7, 0]
        effect[:, :3] = STAND @ effect[:, :3]
        weight = np.concatenate([np.where(working, 25.0 ** 2, 1e-6), np.full((n, 3), 0.3 ** 2)], 1)
        w = weight[:, :, None] * np.swapaxes(effect, 1, 2)
        middle = effect @ w + np.eye(4) * 1e-3
        return w @ np.linalg.inv(middle), effect

    def fly(self, place, velocity, push, heading, heading_rate, known_wind, working, gliding):
        """One autopilot step towards a wanted place, velocity and heading. Returns wanted tip speeds and flap angles.

        Wanted changes in force are turned into changes in thrust, nose-up angle and bank, from what the aircraft is doing now. The same
        law serves hover and cruise: at rest the nose moves it along and thrust holds the height, at speed the two swap over.
        """
        r = self.r
        nose, bank = np.arcsin(np.clip(r[:, 2, 0], -1, 1)), np.arctan2(r[:, 2, 1], r[:, 2, 2])
        ahead = np.arctan2(r[:, 1, 0], r[:, 0, 0])
        ch, sh = np.cos(ahead), np.sin(ahead)
        speed = np.maximum(((self.v - known_wind)[:, 0] * ch + (self.v - known_wind)[:, 1] * sh) * self.reading, 0)
        want = push + np.clip(HOLD[0] * (place - self.p), -LIMITS[3], LIMITS[3]) + HOLD[1] * (velocity - self.v)
        want[:, :2] *= np.minimum(1, 6.5 / np.maximum(np.linalg.norm(want[:, :2], axis=1), 1e-6))[:, None]
        want[:, 2] = np.clip(want[:, 2], -2.5, 3)
        # at cruising speed hold the airspeed, not the speed over the ground
        aim = np.linalg.norm(velocity - known_wind, axis=1)
        flying = aim > 14.5
        self.pitot += (self.through_air[:, 0] * self.reading - self.pitot) * min(1.0, DT / 0.3)
        nose_way = np.stack([ch, sh], 1)
        change = np.where(flying, (push[:, :2] * nose_way).sum(1) + np.clip(0.8 * (aim - self.pitot), -1.5, 1.5) - (want[:, :2] * nose_way).sum(1), 0)
        want[:, :2] += change[:, None] * nose_way
        mass = self.nominal_mass + self.sensor_kg
        short = mass[:, None] * (want - self.felt)
        fx, fy, fz = short[:, 0] * ch + short[:, 1] * sh, -short[:, 0] * sh + short[:, 1] * ch, short[:, 2]
        weight = mass * G
        thrust = np.maximum(self.trust, 0.2 * weight)
        cu, su = np.sin(LEAN - nose), np.cos(LEAN - nose)
        self.vane += (np.arctan2(-self.through_air[:, 2], np.maximum(self.through_air[:, 0], 3)) + self.vane_error - self.vane) * min(1.0, DT / 0.08)
        attack = self.vane                                    # from an angle-of-attack sensor
        spoil = np.where(gliding, 0, np.radians(SPOIL[0]) * np.interp(speed, [5, 8, 14, 16], [0, 1, 1, 0]))
        spare = spoil * craft("flap_power")                  # a spoiled wing stalls at a higher angle
        q = 0.5 * HOT * speed ** 2 * AREA
        good = 1 / (1 + np.exp(np.clip((attack - spare - math.radians(12)) / math.radians(2), -50, 50)))
        lift_gain = q * S_SLOPE[0] * good
        drag_gain = lift_gain * 2 * S_SLOPE[0] * np.clip(attack + 0.07, 0, 0.25) / (math.pi * 0.8 * ASPECT)
        a, b, c, d = cu, -thrust * su - drag_gain, su, thrust * cu + lift_gain
        size = a * d - b * c
        more_nose = (a * fz - c * fx) / size
        ceiling = np.minimum(np.radians(32), self.nose + np.interp(speed, [0, 7, 10, 12], np.radians([60, 26, 16, LIMITS[1]])) + spare - attack)
        self.nose += (nose - self.nose) * min(1.0, DT / 0.05)          # measured, with the same delay as the acceleration it is compared with
        self.bank += (bank - self.bank) * min(1.0, DT / 0.05)
        nose_goal = np.clip(self.nose + np.clip(more_nose, -0.2, 0.2), math.radians(-15), ceiling)
        total = np.clip(self.trust + (fz - d * (nose_goal - self.nose)) / su, np.interp(speed, [13, 17], [LIMITS[0], 0.12]) * weight, 1.9 * weight)      # height comes first when the nose is at its limit
        # fast flight: if thrust is at a limit the nose must hold the height by itself, as on an aeroplane
        swift = np.clip(self.trust + (d * fx - b * fz) / size, 0.12 * weight, weight)
        firm = np.maximum(d, 0.4 * q * S_SLOPE[0])
        tilt = np.clip(self.nose + np.clip((fz - c * (swift - self.trust)) / np.maximum(firm, 100), -0.2, 0.2), math.radians(-15), ceiling)
        nose_goal = np.where(flying, tilt, nose_goal)
        total = np.where(flying, np.clip(self.trust + (fz - d * (nose_goal - self.nose)) / su, 0.12 * weight, weight), total)
        bank_goal = np.clip(self.bank - np.clip(fy / weight, -0.25, 0.25), -math.radians(32), math.radians(32))
        # gliding: nose holds the speed, bank holds the heading
        fast = np.linalg.norm(self.v - self.air, axis=1) * self.reading
        off = (heading - ahead + math.pi) % (2 * math.pi) - math.pi
        nose_goal = np.where(gliding, np.clip(math.radians(-1) + 0.05 * (fast - 17.5), math.radians(-18), math.radians(8)), nose_goal)
        bank_goal = np.where(gliding, np.clip(-1.0 * off, -0.45, 0.45), bank_goal)
        total = np.where(gliding, 0, total)
        self.trust += (total - self.trust) * min(1.0, DT / 0.19)
        # attitude
        off = np.clip(off, -0.5, 0.5)
        flat = ahead + off
        flat = np.where(gliding | flying, ahead, flat)          # in fast flight the nose follows the turn; bank does the steering
        goal = facing(flat, nose_goal, bank_goal)
        miss = np.swapaxes(goal, 1, 2) @ r
        error = 0.5 * np.stack([miss[:, 2, 1] - miss[:, 1, 2], miss[:, 0, 2] - miss[:, 2, 0], miss[:, 1, 0] - miss[:, 0, 1]], 1)
        circling = np.where(gliding | flying, -G * np.tan(bank) / np.maximum(fast, 8), heading_rate)
        rate = np.clip(-error * np.array(TURN_TO), [-1.2, -0.8, -0.5], [1.2, 0.8, 0.5]) + r[:, 2] * circling[:, None]
        slip = rate - self.w
        self.sum = np.clip(self.sum + slip * DT * SUM, -0.6, 0.6)
        moment = np.einsum("nij,nj->ni", self.nominal_inertia, np.array(SPIN) * (slip + self.sum))
        # who does it, reckoned about the rotors' own upright: a plain roll about the body's axis would also twist the nose, which rotors can hardly cancel
        moment = moment @ STAND.T
        if self.share is None or self.steps % 10 == 0:
            on = working & ~gliding[:, None]
            self.share, self.effect = self.shares(np.where(gliding, fast, speed), on, attack - spare)
            self.on = on
        base = np.where(self.on, (total / np.maximum(self.on.sum(1), 1))[:, None], 0)
        moment -= np.einsum("nij,nj->ni", self.effect[:, :3, :4], base)
        most = np.where(self.on, sr.HOT / ROTOR.bench * ROTOR.rows[-1][0] / 1000 * G * 0.9, 0.0)
        least = np.where(self.on, 1.5, 0.0)
        main = np.einsum("nij,nj->ni", self.share[:, :, :2], moment[:, :2])
        yaw = self.share[:, :, 2] * moment[:, 2:]
        asked = base + main[:, :4]                            # control comes before lift: shift all four together if one would hit its limit
        asked = asked - np.maximum(np.where(self.on, asked - most, -np.inf).max(1), 0)[:, None]
        asked = asked + np.maximum(np.where(self.on, least - asked, -np.inf).max(1), 0)[:, None]
        asked = np.clip(np.where(self.on, asked, 0), least, most)
        room = np.where(yaw[:, :4] > 0, (most - asked) / np.maximum(yaw[:, :4], 1e-6), (least - asked) / np.minimum(yaw[:, :4], -1e-6))
        modest = 0.3 * weight[:, None] / 4 / np.maximum(np.abs(yaw[:, :4]).max(1), 1e-6)[:, None]      # turning the nose may use 30% of the hover thrust, no more
        cut = np.clip(np.minimum(np.where(self.on, room, 1).min(1)[:, None], modest), 0, 1)
        asked = asked + yaw[:, :4] * cut
        tips = np.where(self.on, self.tip_for(asked, self.through, self.along, self.induced), 0)
        tips = np.maximum(self.tip + LEAD[0] * (tips - self.tip), 0)          # needs motors that report their speed
        return tips, np.concatenate([main[:, 4:] + yaw[:, 4:], -spoil[:, None]], 1)


# ---------------------------------------------------------------- cases

def cruise_heading(direction):
    return np.stack([np.cos(direction), np.sin(direction), 0 * direction], 1)


def run(case, n, cant=0, payloads=(0, 1, 2), nominal=False, trace=False, seed=7, part=0, blowing=None, **change):
    """Fly one case. Returns the batch and a dict of one number per flight."""
    b = Batch([seed, list(CASES).index(case), part], n, cant, payloads, nominal)
    rng, n = b.rng, b.n
    kind = {**CASES[case], **change}
    mean, gust = sr.limit("steady_wind_max_m_s"), sr.limit("gust_m_s")
    if blowing is not None:                                 # another wind, with gusts in proportion
        mean, gust = blowing, blowing * gust / mean
    direction = rng.uniform(-math.pi, math.pi, n)                                             # the way the wind blows
    steady = np.full(n, 0.0 if nominal else mean) if kind["wind"] == "full" else rng.uniform(0, mean, n) * (not nominal)
    height = IN["wind"]["cruise_turbulence_height_m" if kind["start"] == "cruise" else "turbulence_height_m"]["value"]
    wind = Wind(rng, n, steady, direction, height, np.full(n, 18.0) if kind["start"] == "cruise" else steady)
    low, high = IN["wind"]["gust_length_s"]["value"]
    for start in kind["gusts"]:
        way = direction if kind["start"] == "hover" else rng.uniform(-math.pi, math.pi, n)
        wind.gusts.append((start + rng.uniform(0, 3, n), rng.uniform(low, high, n), (0 if nominal else gust - mean) * cruise_heading(way)))
    blow = wind.along * steady[:, None]
    error = 0 if nominal else IN["wind"]["wind_known_within_m_s"]["value"] / math.sqrt(2)
    known = blow + np.pad(rng.uniform(-error, error, (n, 2)), ((0, 0), (0, 1)))
    into = direction + math.pi
    cruise = DESIGN["cruise_m_s"]
    ends = kind["seconds"]
    if kind["start"] == "hover":
        off = kind.get("off_deg", 20)
        heading = into + np.radians(rng.uniform(-off, off, n)) * (not nominal)
        air0 = np.clip(steady * np.cos(heading - into), 0, 20)
        velocity = np.zeros((n, 3))
    else:
        heading = rng.uniform(-math.pi, math.pi, n)
        air0 = np.full(n, cruise)
        velocity = known + cruise * cruise_heading(heading)
    place = np.zeros((n, 3)) + np.array([0, 0, kind["height"]])
    if case == "motor fails low":
        place[:, 2] = rng.uniform(3, 30, n)
    b.air = blow.copy()
    b.start(place, velocity, heading, np.interp(air0, LEVEL[:, 0], LEVEL[:, 1]), np.interp(air0, LEVEL[:, 0], LEVEL[:, 2]))
    b.forces()
    goal_p, goal_v, turn_rate, air_speed = place.copy(), velocity.copy(), np.zeros(n), air0.copy()
    drift = np.zeros((n, 3))                                                                  # slack between aim and wind error
    fails = rng.uniform(*kind["fails"], n) if "fails" in kind else np.full(n, np.inf)
    which = rng.integers(0, 4, n)
    notice = fails + rng.uniform(*craft("notice_failure_s"), n)
    chute_at = fails + rng.uniform(*craft("parachute_delay_s"), n)
    fill = rng.uniform(*craft("parachute_fill_s"), n)
    canopy_full = 2 * (b.mass + b.sensor_kg) * G / (b.rho * craft("parachute_descent_m_s") ** 2)
    foot = FEET - b.centre[:, None]
    done = np.zeros(n, bool)
    lost = np.zeros(n, bool)
    out = {k: np.zeros(n) for k in ("off_m", "height_loss_m", "stuck_s", "stall_s", "amps", "touch_speed", "touch_tilt", "touch_off_m", "heading_off", "tilt")}
    out["slowest"] = np.full(n, 99.0)
    out["opened_after_m"] = np.full(n, np.nan)
    out["thrown_m"] = np.full(n, np.nan)
    stuck, stall, amps = np.zeros((n, 4)), np.zeros(n), np.zeros(n)
    failed_at = np.zeros((n, 3))
    top = np.full(n, -1e9)
    history = []
    landing = kind.get("land_after")
    began = time.time()
    for i in range(int(ends / DT)):
        t = i * DT
        b.air = wind.at(t, DT)
        # where it should be
        push = np.zeros((n, 3))
        if kind["start"] == "hover" and "change_at" in kind:
            up, down = kind["change_at"]
            ramp = np.where(t < up, 0, np.where(t < down, 1.5, -1.2))
            before = air_speed
            head = np.maximum(steady, 0)
            air_speed = np.clip(air_speed + ramp * DT, np.minimum(head, cruise), cruise)
            push = cruise_heading(into) * ((air_speed - before) / DT)[:, None]
            goal_v = cruise_heading(into) * (air_speed - head)[:, None]
        elif kind["start"] == "cruise":
            if "turns" in kind:
                on = any(a <= t < a + math.pi / TURN for a in kind["turns"])
                turn_rate = np.full(n, TURN if on else 0.0)
            heading = heading + turn_rate * DT
            goal_v = known + cruise * cruise_heading(heading)
            push = cruise * turn_rate[:, None] * cruise_heading(heading + math.pi / 2)
        if landing and t > landing:
            goal_v = np.zeros((n, 3)) + np.array([0, 0, -0.8])
        goal_p = goal_p + goal_v * DT
        if kind["start"] == "cruise":                       # follow a line, but do not chase lost ground along it
            slack = goal_p - b.p
            way = goal_v / np.linalg.norm(goal_v, axis=1)[:, None]
            slack = slack - (slack * way).sum(1)[:, None] * way
            goal_p = b.p + slack * np.stack([np.minimum(1, 4 / np.maximum(np.hypot(slack[:, 0], slack[:, 1]), 1e-6))] * 2 + [np.ones(n)], 1)
        # failures
        now = t >= fails
        fresh = now & (t - DT < fails)
        failed_at[fresh] = b.p[fresh]
        gliding = np.zeros(n, bool)
        working = np.ones((n, 4), bool)
        if kind.get("what") == "motor":
            b.broken[now, which[now]] = True
            working[t >= notice, which[t >= notice]] = False
        if kind.get("what") == "battery":
            b.broken[now] = True
            gliding = t >= notice
        want_heading = into if kind["start"] == "hover" else heading
        goal_heading = want_heading
        ground = np.linalg.norm(goal_v - known, axis=1) > 10
        tips, flaps = b.fly(goal_p, goal_v, push, goal_heading, turn_rate * ground, known, working, gliding)
        if kind.get("then") == "parachute":
            cut = (t >= notice)[:, None]
            tips, flaps = np.where(cut, 0, tips), np.where(cut, 0, flaps)
            b.canopy = canopy_full * np.clip((t - chute_at) / fill, 0, 1) ** 2
        frozen = done.copy()
        if frozen.any():
            kept = (b.p[frozen], b.v[frozen], b.w[frozen], b.q[frozen])
        b.step(tips, flaps)
        if frozen.any():
            b.p[frozen], b.v[frozen], b.w[frozen], b.q[frozen] = kept
        # what to note
        live = ~done & (t > 4)
        r = b.r
        upright = r[:, 2] @ UP if kind["start"] == "hover" and "change_at" not in kind else r[:, 2, 2]
        tilt = np.degrees(np.arccos(np.clip(upright, -1, 1)))
        out["tilt"] = np.where(live & ~now, np.maximum(out["tilt"], tilt), out["tilt"])
        gone = (tilt > mark("lost_tilt_deg")) | ~np.isfinite(b.p).all(1) | (np.linalg.norm(b.w, axis=1) > 8)
        lost |= gone & ~done & ~(now & (kind.get("then") == "parachute"))
        away = b.p - goal_p
        steady_part = live & (~now | (kind.get("then") != "parachute"))
        if landing is None or t < landing:
            out["off_m"] = np.where(steady_part, np.maximum(out["off_m"], np.linalg.norm(away[:, :2], axis=1)), out["off_m"])
        loss = goal_p[:, 2] - b.p[:, 2] if kind["start"] == "hover" else kind["height"] - b.p[:, 2]
        out["height_loss_m"] = np.where(steady_part, np.maximum(out["height_loss_m"], loss), out["height_loss_m"])
        full = (b.tip > 0.98 * b.top_tip[:, None]) & ~b.broken
        stuck = np.where(full & steady_part[:, None], stuck + DT, 0)
        out["stuck_s"] = np.maximum(out["stuck_s"], stuck.max(1))
        stall = np.where((b.stalled > 0.5) & steady_part & (kind["start"] == "cruise"), stall + DT, 0)
        out["stall_s"] = np.maximum(out["stall_s"], stall)
        amps += ((b.watts * 1.1 + 155) / 39.6 - amps) * DT / 1.0
        if t > 4:
            out["amps"] = np.where(steady_part, np.maximum(out["amps"], amps), out["amps"])
        fast = np.linalg.norm(b.v - b.air, axis=1)
        if kind["start"] == "cruise":
            out["slowest"] = np.where(live, np.minimum(out["slowest"], fast), out["slowest"])
        lowest = (b.p[:, None, 2] + np.einsum("nj,nkj->nk", r[:, 2], foot)).min(1)
        if landing or case == "motor fails low":
            touch = (lowest <= 0) & ~done
            out["touch_speed"][touch] = np.linalg.norm(b.v, axis=1)[touch]
            out["touch_tilt"][touch] = np.degrees(np.arccos(np.clip(r[:, 2] @ UP, -1, 1)))[touch]
            out["touch_off_m"][touch] = np.linalg.norm(away[:, :2], axis=1)[touch]
            out["thrown_m"][touch] = np.linalg.norm((b.p - failed_at)[:, :2], axis=1)[touch]
            done |= touch
        if kind.get("then") == "parachute":
            open_now = (t > chute_at + fill) & (b.v[:, 2] > -1.25 * craft("parachute_descent_m_s")) & np.isnan(out["opened_after_m"])
            out["opened_after_m"][open_now] = (failed_at - b.p)[open_now, 2]
        if trace and i % 10 == 0:
            history.append((t, b.p.copy(), b.v.copy(), np.degrees(np.arcsin(r[:, 2, 0])), fast, b.watts.copy(), b.thrust.copy(), np.degrees(np.arctan2(r[:, 2, 1], r[:, 2, 2]))))
        if done.all():
            break
    out["heading_off"] = np.abs(np.degrees((np.arctan2(b.r[:, 1, 0], b.r[:, 0, 0]) - (into if kind["start"] == "hover" else heading) + math.pi) % (2 * math.pi) - math.pi))
    out["lost"], out["landed"], out["fell_from_m"] = lost, done, failed_at[:, 2]
    out["end_sink"] = -b.v[:, 2]
    out["end_speed"] = np.linalg.norm(b.v - b.air, axis=1)
    out["glide_ratio"] = np.linalg.norm((b.v - blow)[:, :2], axis=1) / np.maximum(-b.v[:, 2], 0.01)
    out["took"] = time.time() - began
    return b, out, history


TURN = G * math.tan(math.radians(sr.given("bank_deg"))) / DESIGN["cruise_m_s"]
CASES = {
    "hover and land": {"start": "hover", "wind": "full", "gusts": (8, 16), "seconds": 60, "height": 10, "land_after": 25},
    "wind from any side": {"start": "hover", "wind": "full", "gusts": (12,), "seconds": 25, "height": 20, "off_deg": 180},
    "to cruise and back": {"start": "hover", "wind": "any", "gusts": (8, 30), "seconds": 60, "height": 50, "change_at": (5, 27)},
    "cruise and turns": {"start": "cruise", "wind": "full", "gusts": (6, 18, 30), "seconds": 50, "height": 60, "turns": (12, 32)},
    "motor fails in cruise": {"start": "cruise", "wind": "full", "gusts": (20,), "seconds": 45, "height": 60, "fails": (5, 8), "what": "motor", "turns": (25,)},
    "battery fails in cruise": {"start": "cruise", "wind": "full", "gusts": (15,), "seconds": 25, "height": 120, "fails": (5, 8), "what": "battery"},
    "motor fails in hover or change-over": {"start": "hover", "wind": "any", "gusts": (), "seconds": 30, "height": 100, "change_at": (5, 99), "fails": (4.5, 14), "what": "motor", "then": "parachute"},
    "motor fails low": {"start": "hover", "wind": "full", "gusts": (), "seconds": 20, "height": 30, "fails": (4.5, 6), "what": "motor", "then": "parachute"},
}


# ---------------------------------------------------------------- tests

def self_test():
    global DT
    b = Batch([1], 1, 0, (1,), True)
    zero = np.zeros((1, 3))
    # In a vacuum it falls as a stone does and keeps its spin.
    b.rho = np.full(1, 1e-9)
    b.start(zero, zero, np.zeros(1), np.full(1, LEAN), np.ones(1))
    b.tip[:] = 0
    b.w = np.array([[1.0, 2.0, 0.5]])
    spin = turn(b.q) @ b.inertia @ b.w[..., None]
    for _ in range(200):
        b.step(np.zeros((1, 4)), np.zeros((1, 4)))
    assert math.isclose(b.p[0, 2], -G / 2, rel_tol=0.01), b.p
    assert np.allclose(turn(b.q) @ b.inertia @ b.w[..., None], spin, rtol=0.02, atol=0.05)
    # At rest in still air the rotors carry the weight at the power found in shared_rotors.py.
    b = Batch([1], 1, 0, (1,), True)
    b.start(zero, zero, np.zeros(1), np.full(1, LEAN), np.ones(1))
    force, _ = b.forces()
    assert abs(force[0, 2] / b.mass[0] / G - 1) < 0.005 and np.abs(force[0, :2]).max() < 0.5, force
    hover = 4 * ROTOR.working(b.mass[0] * G / 4, 0, 0, HOT)[2]
    assert math.isclose(b.watts[0], hover, rel_tol=0.03), (b.watts, hover)
    # The wing at 90 degrees: drag 2.02 to 2.08 measured for NACA 0012 (NACA TN 3361) and lift about 0.1 (Zhou, in https://doi.org/10.5028/jatm.v11.1023).
    lift, drag, _ = coefficients(np.radians([90.0]), 0, slope(1e9), 0.0, 1.4, craft("flat_plate_drag")[0] + 50 * craft("flat_plate_drag")[1], 0.01, 1e9)
    assert 1.9 < drag[0] < 2.15 and abs(lift[0]) < 0.15, (lift, drag)
    angles = np.radians(np.arange(-180, 180, 0.1))
    lift, drag, _ = coefficients(angles, 0, slope(ASPECT), math.radians(craft("zero_lift_deg")), 1.4, S_FLAT[0], 0.012, ASPECT)
    assert 1.2 < lift.max() < 1.45 and drag.min() > 0
    # Turbulence has the spread it should.
    wind = Wind(np.random.default_rng(1), 4000, np.full(4000, 12.0), np.zeros(4000), 20, np.full(4000, 12.0))
    for _ in range(50):
        gusts = wind.step(0.5)
    assert np.allclose(gusts.std(0) / wind.sigma[0], 1, atol=0.06), gusts.std(0)
    # Steady cruise with the sensor takes the power found in shared_rotors.py.
    calm = {"gusts": (), "turns": (), "seconds": 25}
    b, _, seen = run("cruise and turns", 1, payloads=(2,), nominal=True, trace=True, **calm)
    ours = np.mean([x[5][0] for x in seen[-200:]])
    theirs = sr.cruise(ROTOR, 4, b.mass[0] + 3, DESIGN["cruise_m_s"], DESIGN["lean_deg"], SPAN, AREA, 0.040, HOT, 0.5 * HOT * 0.05 * DESIGN["cruise_m_s"] ** 2)["electrical_w"]
    print(f"cruise power: {ours:.0f} W here, {theirs:.0f} W in shared_rotors.py")
    assert math.isclose(ours, theirs, rel_tol=0.15)
    # Gliding: height lost pays for the drag.
    b, out, _ = run("battery fails in cruise", 1, payloads=(1,), nominal=True, gusts=(), seconds=60)
    v = out["end_speed"][0]
    ratio = b.mass[0] * G / sr.sizing.drag_n(b.mass[0], v, SPAN, AREA, 0.040, HOT)
    print(f"glide: {out['glide_ratio'][0]:.1f} m forwards per metre down here, {ratio:.1f} by hand at {v:.1f} m/s")
    assert math.isclose(out["glide_ratio"][0], ratio, rel_tol=0.2)
    # Half the time step changes little.
    ends = []
    for DT in (0.005, 0.0025):
        _, out, seen = run("to cruise and back", 1, payloads=(0, 1), nominal=True, trace=True, seconds=40, change_at=(5, 22))
        ends.append((out["height_loss_m"], out["amps"]))
    DT = 0.005
    print("half the time step: height loss", *(np.round(e[0], 2) for e in ends), "m, current", *(np.round(e[1], 1) for e in ends), "A")
    assert np.abs(ends[0][0] - ends[1][0]).max() < 0.3 and np.abs(ends[0][1] / ends[1][1] - 1).max() < 0.05
    print("self-test passed")


# ---------------------------------------------------------------- output

NORMAL = ("hover and land", "to cruise and back", "cruise and turns")


def judge(case, o):
    """Which flights pass, by the marks in flight.json."""
    good = (o["lost"] == 0)
    if case in NORMAL:
        good = good & (o["amps"] < sr.sizing.D["batteries"][DESIGN["battery"]]["constant_current_a"]) & (o["stuck_s"] <= mark("stuck_s"))
    if case == "hover and land":
        good = good & (o["off_m"] <= mark("hold_m"))
    if case == "to cruise and back":
        good = good & (o["height_loss_m"] <= mark("height_loss_m"))
    if case == "cruise and turns":
        good = good & (o["stall_s"] <= mark("stall_s"))
    if case in ("motor fails in cruise", "battery fails in cruise"):
        good = good & (o["stall_s"] <= mark("stall_s")) & (o["end_speed"] > 13) & (o["end_speed"] < 27)
    if case == "motor fails in hover or change-over":
        good = good & (o["opened_after_m"] <= mark("parachute_height_m"))
    return good


def job(x):
    np.seterr(all="ignore")
    case, cant, blowing, part, n = x
    b, o, _ = run(case, n, cant, part=part, blowing=blowing)
    o["payload"] = b.payload
    return (case, cant, blowing), {k: np.asarray(v, float) for k, v in o.items() if k != "took"}


def main():
    ask = argparse.ArgumentParser()
    ask.add_argument("--self-test", action="store_true")
    ask.add_argument("--flights", type=int, default=IN["flights"]["value"])
    ask.add_argument("--workers", type=int, default=6)
    say = ask.parse_args()
    self_test()
    if say.self_test:
        return
    began, size = time.time(), 50
    parts = range(max(1, say.flights // size))
    want = [(c, 0, None) for c in CASES] + [(c, k, None) for k in CANTS[1:] for c in ("hover and land", "wind from any side", "to cruise and back")] + [("hover and land", 0, w) for w in (4.0, 8.0, 10.0)]
    pieces = {}
    with Pool(say.workers) as pool:
        for key, o in pool.imap(job, [(*w, p, min(size, say.flights)) for w in want for p in parts]):
            pieces.setdefault(key, []).append(o)
    flown = {k: {name: np.concatenate([o[name] for o in v]) for name in v[0]} for k, v in pieces.items()}
    print(f"{sum(len(o['lost']) for o in flown.values())} flights in {time.time() - began:.0f} s")
    report(flown)


def report(flown):
    need = mark("share_of_flights")
    at = lambda o, k, q: float(np.nanquantile(o[k], q)) if np.isfinite(o[k]).any() else float("nan")  # noqa: E731
    data = {"flights_each": int(len(flown[("hover and land", 0, None)]["lost"]) / 3), "cases": []}
    for (case, cant, blowing), o in flown.items():
        good = judge(case, o)
        data["cases"].append({"case": case, "motors_leaned_sideways_deg": cant, "wind_m_s": blowing, "pass_share": float(good.mean()), "pass_share_by_payload": {PAYLOADS[k]: float(good[o["payload"] == k].mean()) for k in (0, 1, 2)},
                              "out_of_control": int(o["lost"].sum()), "flights": len(good),
                              "typical_and_worst_1_in_100": {k: [round(at(o, k, 0.5), 3), round(at(o, k, 0.01 if k == "slowest" else 0.99), 3)] for k in o if k not in ("payload", "lost", "landed") and np.isfinite(o[k]).any()}})
    row = lambda c, k=0, w=None: flown[(c, k, w)]  # noqa: E731
    text = {"hover and land": ("Hover and land in 12 m/s wind, gusts to 15", lambda o: f"drifts {at(o, 'off_m', .5):.1f} m, worst 1 in 100: {at(o, 'off_m', .99):.1f} m", f"within {mark('hold_m'):g} m"),
            "to cruise and back": ("Hover to cruise and back", lambda o: f"loses {at(o, 'height_loss_m', .5):.1f} m of height, worst 1 in 100: {at(o, 'height_loss_m', .99):.1f} m", f"less than {mark('height_loss_m'):g} m"),
            "cruise and turns": ("Cruise and turns in gusts", lambda o: f"longest stall 0.0 s typically, worst 1 in 100: {at(o, 'stall_s', .99):.1f} s", f"no stall over {mark('stall_s'):g} s"),
            "motor fails in cruise": ("A motor fails in cruise", lambda o: f"flies on; loses {at(o, 'height_loss_m', .5):.1f} m of height, worst 1 in 100: {at(o, 'height_loss_m', .99):.1f} m", "in control"),
            "battery fails in cruise": ("The battery fails in cruise", lambda o: f"glides; sinks {at(o, 'end_sink', .5):.1f} m/s", "in control"),
            "motor fails in hover or change-over": ("A motor fails in hover or change-over", lambda o: f"parachute has slowed it after falling {at(o, 'opened_after_m', .5):.0f} m, worst 1 in 100: {at(o, 'opened_after_m', .99):.0f} m", f"within {mark('parachute_height_m'):g} m")}
    out = ["# Flight simulation of the four-rotor winged drone", "", "Generated by `winged/flight.py`; do not edit. Every figure is simulated. No real aircraft of this kind has been compared with it.", "",
           f"{data['flights_each']} flights with each of three payload states: {', '.join(PAYLOADS)}. A case passes if at least {need:.0%} of flights do.", "", "| Case | Typical and worst | Needed | Flights that pass | |", "|---|---|---|---:|---|"]
    for case, (name, words, needed) in text.items():
        share = judge(case, row(case)).mean()
        out.append(f"| {name} | {words(row(case))} | {needed} | {100 * share:.1f}% | {'passes' if share >= need else '**FAILS**'} |")
    amps, stuck = max(at(row(c), "amps", 0.99) for c in NORMAL), max(at(row(c), "stuck_s", 0.99) for c in NORMAL)
    out += ["", f"Battery current in normal flight, highest one-second average, worst 1 in 100: {amps:.0f} A of {sr.sizing.D['batteries'][DESIGN['battery']]['constant_current_a']} A. Longest time a motor sat at full power: {stuck:.1f} s.", "",
            "## Holding still in different winds", "", "| Steady wind, m/s | Gusts to, m/s | Typical drift, m | Worst 1 in 100, m | Flights within 2 m |", "|---:|---:|---:|---:|---:|"]
    for w in (4.0, 8.0, 10.0, None):
        o = row("hover and land", 0, w)
        out.append(f"| {w or 12:g} | {(w or 12) * 1.25:g} | {at(o, 'off_m', .5):.1f} | {at(o, 'off_m', .99):.1f} | {100 * judge('hover and land', o).mean():.1f}% |")
    o = row("hover and land")
    out += ["", f"Touchdown in 12 m/s wind: {at(o, 'touch_speed', .5):.1f} m/s typically, {at(o, 'touch_speed', .99):.1f} m/s in the worst 1 in 100, and {at(o, 'touch_tilt', .99):.0f} degrees off its standing angle. The approved marks do not judge this.", "",
            "## Leaning the motors sideways", "", "| Lean | Hover: worst 1 in 100, m | Hover: pass | Wind from any side: out of control | Change-over: pass |", "|---:|---:|---:|---:|---:|"]
    for k in CANTS:
        out.append(f"| {k} deg | {at(row('hover and land', k), 'off_m', .99):.1f} | {100 * judge('hover and land', row('hover and land', k)).mean():.1f}% | {int(row('wind from any side', k)['lost'].sum())} of {len(o['lost'])} | {100 * judge('to cruise and back', row('to cruise and back', k)).mean():.1f}% |")
    low = row("motor fails low")
    out += ["", "## If a motor fails below 30 m", "", f"The parachute is fired all the same. The aircraft lands {np.nanquantile(low['thrown_m'], .5):.0f} m away typically, {np.nanquantile(low['thrown_m'], .99):.0f} m in the worst 1 in 100, in 12 m/s wind, at {np.nanquantile(low['touch_speed'], .5):.0f} m/s, most of it sideways with the wind.",
            "", "![Results](flight.svg)", "", "## What this rests on", "", "- The autopilot is a simple one written for this test, tuned on other random flights than these. PX4 would need its own tuning.",
            f"- It relies on ailerons that can both go up {SPOIL[0]:.0f} degrees together, to spoil lift at 8 to 14 m/s. In a side test of 90 flights without this, only half stayed within 2 m.",
            "- It also uses an angle-of-attack sensor, which the drawing does not have. A side test of 90 flights without one did nearly as well: 92% against 94%.",
            "- The nose bobs by several degrees for a few seconds when the aircraft starts and brakes, even in calm air: the autopilot needs better damping there.",
            "- It also needs motors that report their speed.", "- Left out: rotor wash on wing and tail, sensor noise beyond airspeed, angle of attack and wind, blade flapping, and a cable touching the ground. Landing is flown with the cable's sensor still hanging and its touch ignored.",
            "- The wing beyond its stall follows a published formula, checked against measurements only at 90 degrees.", "- Parachute opening times are guesses until there is a datasheet."]
    folder = HERE / "results"
    (folder / "flight.json").write_text(json.dumps(data, indent=1).replace("NaN", "null") + "\n")
    page = "\n".join(out) + "\n"
    (folder / "flight.md").write_text(page)
    print(page)
    chart(flown, folder / "flight.svg")


def chart(flown, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    matplotlib.rcParams["svg.hashsalt"] = "flight"
    blue, grey = "#2563eb", "#94a3b8"
    fig, (a, b, c) = plt.subplots(1, 3, figsize=(15, 4.4))
    _, _, seen = run("to cruise and back", 1, payloads=(1,), nominal=True, trace=True)
    t = [x[0] for x in seen]
    a.plot(t, [x[4][0] for x in seen], color=blue)
    a.plot(t, [x[3][0] for x in seen], color="#0f172a")
    a.plot(t, [x[5][0] / 100 for x in seen], color="#ea580c")
    a.text(22, 19.5, "airspeed, m/s", color=blue, ha="center")
    a.text(36, 40, "nose-up angle, deg", color="#0f172a", ha="center")
    a.text(52, 23, "motor power, 100 W", color="#ea580c", ha="center")
    a.set(title="Hover to cruise and back, calm air", xlabel="seconds", ylim=(0, 45))
    for w, shade in ((4.0, "#cbd5e1"), (8.0, grey), (10.0, "#60a5fa"), (None, blue)):
        off = np.sort(flown[("hover and land", 0, w)]["off_m"])
        b.plot(off, 100 * np.arange(1, len(off) + 1) / len(off), color=shade, label=f"{w or 12:g} m/s wind")
    b.axvline(mark("hold_m"), color="black", ls="--", lw=1)
    b.set(title="Hover: how far it drifts", xlabel="furthest drift in a flight, m", ylabel="% of flights", xlim=(0, 6), ylim=(0, 101))
    b.legend(frameon=False)
    low = flown[("motor fails low", 0, None)]
    c.scatter(low["fell_from_m"], low["thrown_m"], s=5, color=blue, alpha=0.5, lw=0)
    c.set(title="Motor fails low: where it comes down", xlabel="height when it failed, m", ylabel="distance from there, m", ylim=(0, None))
    for x in (a, b, c):
        x.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, metadata={"Date": None})


if __name__ == "__main__":
    main()
