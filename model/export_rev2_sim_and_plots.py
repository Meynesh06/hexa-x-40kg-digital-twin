#!/usr/bin/env python3
"""
Rev 2 Phase 4: Preserve Rev 1 sim backups, export updated Gazebo Harmonic SDF,
india_monsoon_gust.sdf world with gz-sim-wind-effects-system, updated PX4 params
(incl. EKF2 wind/drag fusion & 3.50 V/cell conservative landing cutoff), and
generate plot_6_wind_gust_loads.svg & plot_7_rev2_upgrade_trade.svg.

Pure Python 3 stdlib (zero external dependencies).
"""

from __future__ import annotations

import csv
import json
import math
import shutil
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "outputs"
SIM_DIR = ROOT / "sim"
MODEL_DIR = SIM_DIR / "hexa_x_10kg_india"
WORLD_DIR = SIM_DIR / "worlds"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_plots as gp  # reuse SVG plotting primitives


def export_sim_files(trade: dict, rev1: dict) -> None:
    winner = next(c for c in trade["configs"] if c["config_id"] == trade["winner_config_id"])
    px = rev1["px4_gazebo_params"]
    inert = winner["inertia_loaded"]

    # Preserve Rev 1 files before overwriting
    if (MODEL_DIR / "model.sdf").exists() and not (MODEL_DIR / "model_rev1.sdf").exists():
        shutil.copy2(MODEL_DIR / "model.sdf", MODEL_DIR / "model_rev1.sdf")
    if (SIM_DIR / "hexa_x_10kg_india.params").exists() and not (SIM_DIR / "hexa_x_10kg_india_rev1.params").exists():
        shutil.copy2(SIM_DIR / "hexa_x_10kg_india.params", SIM_DIR / "hexa_x_10kg_india_rev1.params")

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    WORLD_DIR.mkdir(parents=True, exist_ok=True)

    r_arm = px["arm_radius_m"]
    cad_meta_path = ROOT / "cad" / "assembly_metadata.json"
    if cad_meta_path.exists():
        cad_meta = json.loads(cad_meta_path.read_text(encoding="utf-8"))
        z_prop = float(cad_meta["geometry_mm"]["z_prop_mm"]) * 1e-3  # +0.1540 m (FLU)
    else:
        z_prop = px["prop_z_offset_m"]
    r_prop = 0.5 * px["prop_diam_m"]
    prop_mass = rev1["mass_breakdown_kg"]["props_6x_g30x105"] / 6.0
    base_mass = inert["total_mass_kg"] - 6.0 * prop_mass
    ixx, iyy, izz = inert["ixx_kg_m2"], inert["iyy_kg_m2"], inert["izz_kg_m2"]
    cg_x, cg_y, cg_z = inert["cg_m"]

    # (rotor_idx, azimuth_deg_FLU, spin_true_FLU, arm_label, cad_px4_6001_label)
    rotors = [
        (0,   30.0, "cw",  "Front-Left",  "M3_FrontLeft"),
        (1, -150.0, "ccw", "Back-Right",  "M4_BackRight"),
        (2,   90.0, "ccw", "Left",        "M2_Left"),
        (3,  -90.0, "cw",  "Right",       "M1_Right"),
        (4,  150.0, "cw",  "Back-Left",   "M6_BackLeft"),
        (5,  -30.0, "ccw", "Front-Right", "M5_FrontRight"),
    ]

    visual_arms = []
    rotor_blocks = []
    plugin_blocks = []
    for idx, ang_d, spin, *_ in rotors:
        ang = math.radians(ang_d)
        px_m = r_arm * math.cos(ang)
        py_m = r_arm * math.sin(ang)
        mid_x, mid_y = 0.5 * px_m, 0.5 * py_m
        color = "0.1 0.55 0.95 0.85" if spin == "ccw" else "0.95 0.45 0.1 0.85"

        visual_arms.append(
            f"""      <visual name="arm_{idx}_visual">
        <pose>{mid_x:.4f} {mid_y:.4f} 0.04 0 1.570796 {ang:.5f}</pose>
        <geometry><cylinder><radius>0.025</radius><length>{r_arm:.4f}</length></cylinder></geometry>
        <material><ambient>0.10 0.12 0.15 1</ambient><diffuse>0.14 0.17 0.21 1</diffuse></material>
      </visual>
      <visual name="motor_{idx}_visual">
        <pose>{px_m:.4f} {py_m:.4f} {z_prop - 0.03:.4f} 0 0 0</pose>
        <geometry><cylinder><radius>0.046</radius><length>0.043</length></cylinder></geometry>
        <material><ambient>0.2 0.2 0.22 1</ambient><diffuse>0.25 0.25 0.28 1</diffuse></material>
      </visual>"""
        )

        izz_prop = (1.0 / 12.0) * prop_mass * (px["prop_diam_m"] ** 2)
        rotor_blocks.append(
            f"""    <link name="rotor_{idx}">
      <pose>{px_m:.4f} {py_m:.4f} {z_prop:.4f} 0 0 0</pose>
      <enable_wind>true</enable_wind>
      <inertial>
        <mass>{prop_mass:.4f}</mass>
        <inertia>
          <ixx>0.0004</ixx><ixy>0</ixy><ixz>0</ixz>
          <iyy>{izz_prop:.6f}</iyy><iyz>0</iyz><izz>{izz_prop:.6f}</izz>
        </inertia>
      </inertial>
      <visual name="rotor_{idx}_blade">
        <geometry><box><size>{px['prop_diam_m']:.4f} 0.045 0.008</size></box></geometry>
        <material><ambient>{color}</ambient><diffuse>{color}</diffuse></material>
      </visual>
    </link>
    <joint name="rotor_{idx}_joint" type="revolute">
      <child>rotor_{idx}</child>
      <parent>base_link</parent>
      <axis>
        <xyz>0 0 1</xyz>
        <limit><lower>-1e16</lower><upper>1e16</upper></limit>
        <dynamics><spring_reference>0</spring_reference><spring_stiffness>0</spring_stiffness></dynamics>
      </axis>
    </joint>"""
        )

        plugin_blocks.append(
            f"""    <plugin filename="gz-sim-multicopter-motor-model-system" name="gz::sim::systems::MulticopterMotorModel">
      <jointName>rotor_{idx}_joint</jointName>
      <linkName>rotor_{idx}</linkName>
      <turningDirection>{spin}</turningDirection>
      <timeConstantUp>{px['timeConstantUp']:.4f}</timeConstantUp>
      <timeConstantDown>{px['timeConstantDown']:.4f}</timeConstantDown>
      <maxRotVelocity>{winner['max_rot_vel']:.3f}</maxRotVelocity>
      <motorConstant>{winner['motor_constant']:.6e}</motorConstant>
      <momentConstant>{winner['moment_constant']:.5f}</momentConstant>
      <commandSubTopic>command/motor_speed</commandSubTopic>
      <motorNumber>{idx}</motorNumber>
      <rotorDragCoefficient>{px['rotorDragCoefficient']:.6e}</rotorDragCoefficient>
      <rollingMomentCoefficient>{px['rollingMomentCoefficient']:.6e}</rollingMomentCoefficient>
      <motorSpeedPubTopic>motor_speed/{idx}</motorSpeedPubTopic>
      <rotorVelocitySlowdownSim>10</rotorVelocitySlowdownSim>
      <motorType>velocity</motorType>
    </plugin>"""
        )

    sdf_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<sdf version="1.9">
  <model name="hexa_x_10kg_india">
    <!-- Rev 2 Winner: {winner['label']} | 50x2.0 mm T800 UD arms (f_n = {winner['arm_fn_hz']} Hz) -->
    <pose>0 0 0.45 0 0 0</pose>
    <self_collide>false</self_collide>
    <static>false</static>
    <enable_wind>true</enable_wind>
    <link name="base_link">
      <enable_wind>true</enable_wind>
      <inertial>
        <pose>{cg_x:.4f} {cg_y:.4f} {cg_z:.4f} 0 0 0</pose>
        <mass>{base_mass:.4f}</mass>
        <inertia>
          <ixx>{ixx:.4f}</ixx><ixy>0</ixy><ixz>0</ixz>
          <iyy>{iyy:.4f}</iyy><iyz>0</iyz><izz>{izz:.4f}</izz>
        </inertia>
      </inertial>
      <collision name="base_collision">
        <pose>0 0 -0.10 0 0 0</pose>
        <geometry><box><size>0.60 0.60 0.68</size></box></geometry>
      </collision>
      <visual name="center_hub_visual">
        <pose>0 0 0.02 0 0 0</pose>
        <geometry><cylinder><radius>0.22</radius><length>0.14</length></cylinder></geometry>
        <material><ambient>0.15 0.16 0.18 1</ambient><diffuse>0.20 0.22 0.25 1</diffuse></material>
      </visual>
      <visual name="payload_visual">
        <pose>0 0 -0.23 0 0 0</pose>
        <geometry><box><size>0.30 0.30 0.25</size></box></geometry>
        <material><ambient>0.85 0.55 0.12 1</ambient><diffuse>0.90 0.60 0.15 1</diffuse></material>
      </visual>
{chr(10).join(visual_arms)}
      <sensor name="imu_sensor" type="imu">
        <always_on>1</always_on>
        <update_rate>{px['sim_update_rate_hz']}</update_rate>
        <pose>0 0 0.09 0 0 0</pose>
      </sensor>
      <sensor name="air_pressure_sensor" type="air_pressure">
        <always_on>1</always_on>
        <update_rate>50</update_rate>
      </sensor>
      <sensor name="navsat_sensor" type="navsat">
        <always_on>1</always_on>
        <update_rate>10</update_rate>
      </sensor>
    </link>
{chr(10).join(rotor_blocks)}
{chr(10).join(plugin_blocks)}
  </model>
</sdf>
"""
    if not (MODEL_DIR / "model_rev2_pre_cad.sdf").exists():
        (MODEL_DIR / "model.sdf").write_text(sdf_xml, encoding="utf-8")
    else:
        print("[SDF] Preserved CAD-updated model.sdf (managed by cad/update_sdf_and_report.py).")

    model_cfg = f"""<?xml version="1.0"?>
<model>
  <name>hexa_x_10kg_india</name>
  <version>2.0</version>
  <sdf version="1.9">model.sdf</sdf>
  <description>
    Rev 2 winning config: {winner['label']} (MTOW {winner['mtow_kg']} kg,
    50x2.0 mm T800 UD booms, 14S3P 33 Ah semi-solid, India DGCA/WPC compliant).
  </description>
</model>
"""
    (MODEL_DIR / "model.config").write_text(model_cfg, encoding="utf-8")

    # Gazebo Harmonic India monsoon gust world
    world_xml = """<?xml version="1.0" encoding="UTF-8"?>
<sdf version="1.9">
  <world name="india_monsoon_gust">
    <physics name="4ms" type="ode">
      <max_step_size>0.004</max_step_size>
      <real_time_factor>1.0</real_time_factor>
    </physics>

    <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
    <plugin filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/>
    <plugin filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>
    <plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors">
      <render_engine>ogre2</render_engine>
    </plugin>
    <plugin filename="gz-sim-imu-system" name="gz::sim::systems::Imu"/>
    <plugin filename="gz-sim-navsat-system" name="gz::sim::systems::NavSat"/>

    <!-- Baseline 12 m/s steady monsoon crosswind (X-East, Y-North, Z-Up) -->
    <wind>
      <linear_velocity>12.0 0.0 0.0</linear_velocity>
    </wind>

    <!-- Gazebo Harmonic Wind Effects System: 12 m/s base + 25% gust swing (to 15 m/s) + vertical turbulence -->
    <plugin filename="gz-sim-wind-effects-system" name="gz::sim::systems::WindEffects">
      <force_approximation_scaling_factor>0.42</force_approximation_scaling_factor>
      <horizontal>
        <magnitude>
          <time_for_rise>1.5</time_for_rise>
          <sin>
            <amplitude_percent>0.25</amplitude_percent>
            <period>6.0</period>
          </sin>
          <noise type="gaussian">
            <mean>0.0</mean>
            <stddev>1.8</stddev>
          </noise>
        </magnitude>
        <direction>
          <time_for_rise>5.0</time_for_rise>
          <sin>
            <amplitude>0.26</amplitude>
            <period>14.0</period>
          </sin>
          <noise type="gaussian">
            <mean>0.0</mean>
            <stddev>0.08</stddev>
          </noise>
        </direction>
      </horizontal>
      <vertical>
        <time_for_rise>1.5</time_for_rise>
        <noise type="gaussian">
          <mean>0.0</mean>
          <stddev>2.5</stddev>
        </noise>
      </vertical>
    </plugin>

    <light type="directional" name="sun">
      <cast_shadows>true</cast_shadows>
      <pose>0 0 20 0 0 0</pose>
      <diffuse>0.9 0.9 0.9 1</diffuse>
      <specular>0.2 0.2 0.2 1</specular>
      <direction>-0.5 0.1 -0.9</direction>
    </light>

    <model name="ground_plane">
      <static>true</static>
      <link name="link">
        <collision name="collision">
          <geometry><plane><normal>0 0 1</normal><size>400 400</size></plane></geometry>
        </collision>
        <visual name="visual">
          <geometry><plane><normal>0 0 1</normal><size>400 400</size></plane></geometry>
          <material><ambient>0.38 0.42 0.36 1</ambient><diffuse>0.42 0.46 0.40 1</diffuse></material>
        </visual>
      </link>
    </model>
  </world>
</sdf>
"""
    (WORLD_DIR / "india_monsoon_gust.sdf").write_text(world_xml, encoding="utf-8")

    # Updated PX4 params (Rev 2 winner: 14S3P, conservative 3.50 V/cell floor, EKF2 drag/wind fusion)
    lines = [
        f"# PX4 Autopilot parameters — hexa_x_10kg_india Rev 2 ({winner['config_id']})",
        "# Frame conversion: Gazebo/CAD FLU (x, y, z) -> PX4 FRD (x, -y, -z)",
        f"#   Prop plane: Z_FLU = +{z_prop:.4f} m -> CA_ROTOR0..5_PZ = {-z_prop:.4f} m | Yaw sign: +KM = CW, -KM = CCW",
        "# Motor Index Mapping (SDF/PX4 rotor_0..5 <-> physical arm <-> CAD SYS_AUTOSTART=6001 M1..M6):",
        "#   rotor_0 | Front-Left  | az= 30 deg FLU | M3_FrontLeft  | CW  | FRD=(+0.7621, -0.4400, -0.1540)",
        "#   rotor_1 | Back-Right  | az=210 deg FLU | M4_BackRight  | CCW | FRD=(-0.7621, +0.4400, -0.1540)",
        "#   rotor_2 | Left        | az= 90 deg FLU | M2_Left       | CCW | FRD=(+0.0000, -0.8800, -0.1540)",
        "#   rotor_3 | Right       | az=270 deg FLU | M1_Right      | CW  | FRD=(+0.0000, +0.8800, -0.1540)",
        "#   rotor_4 | Back-Left   | az=150 deg FLU | M6_BackLeft   | CW  | FRD=(-0.7621, -0.4400, -0.1540)",
        "#   rotor_5 | Front-Right | az=330 deg FLU | M5_FrontRight | CCW | FRD=(+0.7621, +0.4400, -0.1540)",
        f"SYS_AUTOSTART {px['SYS_AUTOSTART']}",
        "CA_AIRFRAME 0",
        "CA_ROTOR_COUNT 6",
        f"MPC_THR_HOVER {winner['mpc_thr_hover']:.4f}",
        "MPC_THR_MIN 0.12",
        "MPC_THR_MAX 0.90",
        "MPC_TILTMAX_AIR 30.0",
        "MPC_Z_VEL_MAX_UP 3.0",
        "MPC_Z_VEL_MAX_DN 2.0",
        "MPC_XY_CRUISE 12.0",
        # Battery: 14S3P 33 Ah (99 Ah), conservative 3.50 V/cell under-load landing floor
        f"BAT1_N_CELLS {winner['n_cells']}",
        "BAT1_CAPACITY 99000.0",
        "BAT1_V_CHARGED 4.20",
        "BAT1_V_EMPTY 3.50",
        f"BAT1_R_INTERNAL {winner['pack_ir_bank_ohm']:.4f}",
        # Trigger RTL at 28% SoC (~3.72 V/cell OCV) so 15 m/s return gusts remain >= 3.50 V/cell
        "BAT_LOW_THR 0.28",
        "BAT_CRIT_THR 0.20",
        "BAT_EMERGEN_THR 0.12",
        "COM_LOW_BAT_ACT 2",
        # EKF2 multirotor drag / wind estimation fusion (calibrated to k_H = 1.8e-4 & Cd*A_side = 0.42 m^2)
        "EKF2_DRAG_CTRL 1",
        "EKF2_BCOEF_X 97.2",
        "EKF2_BCOEF_Y 97.2",
        "EKF2_MCOEF 0.15",
        "EKF2_DRAG_NOISE 2.5",
        "GF_MAX_VER_DIST 120.0",
        "GF_ACTION 2",
    ]
    for idx, ang_d, spin, *_ in rotors:
        ang = math.radians(ang_d)
        px_frd = r_arm * math.cos(ang)
        py_frd = -r_arm * math.sin(ang)
        km = winner["moment_constant"] if spin == "cw" else -winner["moment_constant"]
        lines.append(f"CA_ROTOR{idx}_PX {px_frd:.4f}")
        lines.append(f"CA_ROTOR{idx}_PY {py_frd:.4f}")
        lines.append(f"CA_ROTOR{idx}_PZ {-z_prop:.4f}")
        lines.append(f"CA_ROTOR{idx}_KM {km:.5f}")
    lines.append("UXRCE_DDS_CFG 1000")
    lines.append("")
    (SIM_DIR / "hexa_x_10kg_india.params").write_text("\n".join(lines), encoding="utf-8")


def plot_6_wind_gust_loads() -> None:
    rows = gp.read_csv_rows("wind_gust_timeseries.csv")
    w, h = 1000, 620
    lines = gp.svg_header(
        w, h,
        "60 s Severe Dryden Turbulence + Discrete 1-Cosine Gusts (Bengaluru 920 m, 34°C EOD)",
        "MIL-HDBK-1797 (σ_w = 2.5 m/s) + 15 m/s horizontal gusts (12–13.5 s, 28–31 s) + ±5 m/s vertical gusts (42–43.5 s, 50–51.5 s)",
    )

    # Panel A (top-left): Upwind Motor Throttle %
    sx, sy = gp.draw_axes_panel(lines, 78, 86, 405, 195, 0, 60, 40, 120, "Time (s)", "Upwind Throttle (%)")
    lines.append(gp.polyline([(sx(float(r["time_s"])), sy(float(r["upwind_throttle_pct"]))) for r in rows], gp.RED, 1.9))
    lines.append(f'<line x1="78" y1="{sy(100):.1f}" x2="483" y2="{sy(100):.1f}" stroke="{gp.AXIS}" stroke-width="1.3" stroke-dasharray="5,4"/>')
    lines.append(f'<text x="86" y="{sy(100)-6:.1f}" font-size="10.5" font-weight="700" fill="{gp.AXIS}">100% Saturation Limit (Rev 1 saturates!)</text>')

    # Panel B (top-right): ESC Phase/Motor Current (A)
    sx2, sy2 = gp.draw_axes_panel(lines, 562, 86, 405, 195, 0, 60, 15, 45, "Time (s)", "Upwind Motor Current (A)")
    lines.append(gp.polyline([(sx2(float(r["time_s"])), sy2(float(r["esc_current_a"]))) for r in rows], gp.BLUE, 1.9))
    lines.append(f'<text x="572" y="106" font-size="10.5" fill="{gp.MUTED}">Peak within 80A cont / 120A burst ESC rating</text>')

    # Panel C (bottom-left): Cell Terminal Voltage Sag (V)
    sx3, sy3 = gp.draw_axes_panel(lines, 78, 355, 405, 195, 0, 60, 3.25, 3.70, "Time (s)", "Cell Terminal Voltage (V)", yfmt="{:.2f}")
    lines.append(gp.polyline([(sx3(float(r["time_s"])), sy3(float(r["v_cell_load_v"]))) for r in rows], gp.TEAL, 1.9))
    lines.append(f'<line x1="78" y1="{sy3(3.50):.1f}" x2="483" y2="{sy3(3.50):.1f}" stroke="{gp.AMBER}" stroke-width="1.3" stroke-dasharray="5,4"/>')
    lines.append(f'<text x="86" y="{sy3(3.50)-5:.1f}" font-size="10" font-weight="700" fill="{gp.AMBER}">3.50 V/cell conservative floor</text>')
    lines.append(f'<line x1="78" y1="{sy3(3.30):.1f}" x2="483" y2="{sy3(3.30):.1f}" stroke="{gp.RED}" stroke-width="1.3" stroke-dasharray="4,3"/>')
    lines.append(f'<text x="86" y="{sy3(3.30)+12:.1f}" font-size="10" font-weight="700" fill="{gp.RED}">3.30 V/cell hard cutoff</text>')

    # Panel D (bottom-right): Arm Root Von Mises Stress (Rev 1 40x2 vs Rev 2 50x2)
    sx4, sy4 = gp.draw_axes_panel(lines, 562, 355, 405, 195, 0, 60, 0, 55, "Time (s)", "Arm Root Von Mises (MPa)")
    lines.append(gp.polyline([(sx4(float(r["time_s"])), sy4(float(r["arm_vm_40x2_mpa"]))) for r in rows], gp.AMBER, 1.9))
    lines.append(gp.polyline([(sx4(float(r["time_s"])), sy4(float(r["arm_vm_50x2_mpa"]))) for r in rows], gp.GREEN, 1.9))
    lines.append(f'<rect x="760" y="366" width="196" height="48" rx="5" fill="#fff" stroke="{gp.GRID}"/>')
    lines.append(f'<line x1="770" y1="382" x2="794" y2="382" stroke="{gp.AMBER}" stroke-width="2.2"/>')
    lines.append(f'<text x="800" y="386" font-size="10.5" fill="{gp.TEXT}">Rev 1: 40×2.0 mm T700</text>')
    lines.append(f'<line x1="770" y1="400" x2="794" y2="400" stroke="{gp.GREEN}" stroke-width="2.2"/>')
    lines.append(f'<text x="800" y="404" font-size="10.5" fill="{gp.TEXT}">Rev 2: 50×2.0 mm T800 (−38%)</text>')

    lines.append("</svg>")
    (OUT_DIR / "plot_6_wind_gust_loads.svg").write_text("\n".join(lines), encoding="utf-8")


def plot_7_rev2_upgrade_trade(trade: dict) -> None:
    cfgs = trade["configs"]
    short_names = ["Cfg 0\n(Rev 1)", "Cfg 1\n(12S KV120)", "Cfg 2 ★\n(14S+T800)", "Cfg 3\n(Derate)"]
    colors = [gp.SLATE, gp.AMBER, gp.GREEN, gp.BLUE]

    metrics = [
        ("Hover Endurance 80% DoD (min)", "endurance_80dod_3_30v_min", 60.0, 45.0, "Target ≥ 45"),
        ("Bengaluru EOD TWR (ratio)", "twr_eod_blr", 2.6, 1.60, "Target ≥ 1.60"),
        ("Bengaluru 4-Motor OMO TWR", "omo4_eod_blr", 1.8, 1.00, "Target ≥ 1.00"),
        ("Arm 1st Bending Mode f_n (Hz)", "arm_fn_hz", 65.0, 50.0, "Target > 50"),
    ]

    w, h = 1000, 540
    lines = gp.svg_header(
        w, h,
        "Rev 2 Upgrade Trade Study: Configs 0–3 Against Acceptance Gates",
        f"Selected Winner: {trade['winner_label']}  |  Only configuration passing ALL endurance, hot/high TWR, OMO, gust-saturation & modal gates",
    )

    positions = [(64, 92), (534, 92), (64, 314), (534, 314)]
    pw, ph = 415, 160
    for (title, key, ymax, target, tlbl), (x0, y0) in zip(metrics, positions):
        lines.append(f'<text x="{x0}" y="{y0 - 8}" font-size="12.5" font-weight="700" fill="{gp.TEXT}">{escape(title)}</text>')
        lines.append(f'<rect x="{x0}" y="{y0}" width="{pw}" height="{ph}" fill="{gp.PANEL}" stroke="{gp.GRID}"/>')
        # target line
        yt = y0 + ph - (target / ymax) * ph
        lines.append(f'<line x1="{x0}" y1="{yt:.1f}" x2="{x0 + pw}" y2="{yt:.1f}" stroke="{gp.RED}" stroke-width="1.4" stroke-dasharray="5,4"/>')
        lines.append(f'<text x="{x0 + pw - 6}" y="{yt - 5:.1f}" font-size="9.5" font-weight="700" fill="{gp.RED}" text-anchor="end">{escape(tlbl)}</text>')
        bw = 62
        gap = (pw - 4 * bw) / 5
        for i, (c, col, lbl) in enumerate(zip(cfgs, colors, short_names)):
            val = float(c[key])
            bh = min(ph - 4, (val / ymax) * ph)
            bx = x0 + gap + i * (bw + gap)
            by = y0 + ph - bh
            lines.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw}" height="{bh:.1f}" rx="4" fill="{col}"/>')
            lines.append(f'<text x="{bx + bw/2:.1f}" y="{by - 5:.1f}" font-size="11" font-weight="700" fill="{gp.TEXT}" text-anchor="middle">{val:.2f}</text>')
            top_l = lbl.split("\n")[0]
            bot_l = lbl.split("\n")[1]
            lines.append(f'<text x="{bx + bw/2:.1f}" y="{y0 + ph + 14}" font-size="10" font-weight="600" fill="{gp.TEXT}" text-anchor="middle">{escape(top_l)}</text>')
            lines.append(f'<text x="{bx + bw/2:.1f}" y="{y0 + ph + 26}" font-size="9.5" fill="{gp.MUTED}" text-anchor="middle">{escape(bot_l)}</text>')

    lines.append("</svg>")
    (OUT_DIR / "plot_7_rev2_upgrade_trade.svg").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    trade = json.loads((OUT_DIR / "rev2_trade_results.json").read_text(encoding="utf-8"))
    rev1 = json.loads((OUT_DIR / "model_results.json").read_text(encoding="utf-8"))
    export_sim_files(trade, rev1)
    plot_6_wind_gust_loads()
    plot_7_rev2_upgrade_trade(trade)
    print("Exported Rev 2 SDF, india_monsoon_gust.sdf, PX4 params, and 2 new SVG plots.")


if __name__ == "__main__":
    main()
