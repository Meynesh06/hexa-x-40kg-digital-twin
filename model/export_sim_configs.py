#!/usr/bin/env python3
"""
Phase 4b: Export ready-to-use PX4 + Gazebo Harmonic + ROS 2 digital twin files
directly from converged ./outputs/model_results.json.

Generates:
  ./sim/hexa_x_10kg_india/model.config
  ./sim/hexa_x_10kg_india/model.sdf
  ./sim/hexa_x_10kg_india.params
  ./sim/ros2_uxrce_interface.json
"""

from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS_PATH = ROOT / "outputs" / "model_results.json"
SIM_DIR = ROOT / "sim"
MODEL_DIR = SIM_DIR / "hexa_x_10kg_india"


def main() -> None:
    res = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    px = res["px4_gazebo_params"]
    inert = res["inertia_loaded"]
    mb = res["mass_breakdown_kg"]

    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    r_arm = px["arm_radius_m"]
    z_prop = px["prop_z_offset_m"]
    r_prop = 0.5 * px["prop_diam_m"]
    pod_mass = (mb["motors_6x_p80_iii"] + mb["escs_6x_flame_80a"] + mb["props_6x_g30x105"]) / 6.0
    prop_mass = mb["props_6x_g30x105"] / 6.0
    base_mass = inert["total_mass_kg"] - 6.0 * prop_mass

    # PX4 standard Hexarotor X geometry (angles in FLU body frame: +x forward, +y left, +z up)
    # Alternating CW/CCW around perimeter to cancel yaw torque.
    rotors = [
        (0, 30.0, "ccw"),
        (1, -150.0, "cw"),
        (2, 90.0, "cw"),
        (3, -90.0, "ccw"),
        (4, 150.0, "ccw"),
        (5, -30.0, "cw"),
    ]

    # Note: approximate base inertia without subtracting tiny spinning blade mass offset
    ixx, iyy, izz = inert["ixx_kg_m2"], inert["iyy_kg_m2"], inert["izz_kg_m2"]
    cg_x, cg_y, cg_z = inert["cg_m"]

    rotor_blocks = []
    plugin_blocks = []
    visual_arms = []
    for idx, ang_d, spin in rotors:
        ang = math.radians(ang_d)
        px_m = r_arm * math.cos(ang)
        py_m = r_arm * math.sin(ang)
        mid_x = 0.5 * px_m
        mid_y = 0.5 * py_m
        color = "0.1 0.55 0.95 0.85" if spin == "ccw" else "0.95 0.45 0.1 0.85"

        visual_arms.append(
            f"""      <visual name="arm_{idx}_visual">
        <pose>{mid_x:.4f} {mid_y:.4f} 0.04 0 1.570796 {ang:.5f}</pose>
        <geometry><cylinder><radius>0.020</radius><length>{r_arm:.4f}</length></cylinder></geometry>
        <material><ambient>0.12 0.12 0.14 1</ambient><diffuse>0.15 0.15 0.18 1</diffuse></material>
      </visual>
      <visual name="motor_{idx}_visual">
        <pose>{px_m:.4f} {py_m:.4f} {z_prop - 0.03:.4f} 0 0 0</pose>
        <geometry><cylinder><radius>0.046</radius><length>0.043</length></cylinder></geometry>
        <material><ambient>0.2 0.2 0.22 1</ambient><diffuse>0.25 0.25 0.28 1</diffuse></material>
      </visual>"""
        )

        # Blade inertia around Z: (1/12) * m * L^2
        izz_prop = (1.0 / 12.0) * prop_mass * (px["prop_diam_m"] ** 2)
        rotor_blocks.append(
            f"""    <link name="rotor_{idx}">
      <pose>{px_m:.4f} {py_m:.4f} {z_prop:.4f} 0 0 0</pose>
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
      <visual name="rotor_{idx}_disk">
        <geometry><cylinder><radius>{r_prop:.4f}</radius><length>0.002</length></cylinder></geometry>
        <material><ambient>{color}</ambient><diffuse>0.3 0.3 0.35 0.18</diffuse></material>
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
      <maxRotVelocity>{px['maxRotVelocity']:.3f}</maxRotVelocity>
      <motorConstant>{px['motorConstant']:.6e}</motorConstant>
      <momentConstant>{px['momentConstant']:.5f}</momentConstant>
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
    <pose>0 0 0.45 0 0 0</pose>
    <self_collide>false</self_collide>
    <static>false</static>
    <link name="base_link">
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
    (MODEL_DIR / "model.sdf").write_text(sdf_xml, encoding="utf-8")

    model_config = """<?xml version="1.0"?>
<model>
  <name>hexa_x_10kg_india</name>
  <version>1.0</version>
  <sdf version="1.9">model.sdf</sdf>
  <description>
    India DGCA/WPC compliant 10 kg payload flat Hexa-X heavy-lift digital twin
    (6x T-Motor P80 III KV100 + G30x10.5, 12S3P 33 Ah semi-solid-state).
    Auto-generated from first-principles Python model outputs.
  </description>
</model>
"""
    (MODEL_DIR / "model.config").write_text(model_config, encoding="utf-8")

    # PX4 parameters file (Control Allocation v1.14+ / Gazebo Harmonic SITL)
    params_lines = [
        "# PX4 Autopilot parameters — hexa_x_10kg_india (auto-generated)",
        f"SYS_AUTOSTART {px['SYS_AUTOSTART']}",
        "CA_AIRFRAME 0",
        "CA_ROTOR_COUNT 6",
        f"MPC_THR_HOVER {px['MPC_THR_HOVER']:.4f}",
        f"MPC_THR_MIN {px['MPC_THR_MIN']:.2f}",
        f"MPC_THR_MAX {px['MPC_THR_MAX']:.2f}",
        f"MPC_TILTMAX_AIR {px['MPC_TILTMAX_AIR_DEG']:.1f}",
        "MPC_Z_VEL_MAX_UP 3.0",
        "MPC_Z_VEL_MAX_DN 2.0",
        "MPC_XY_CRUISE 12.0",
        f"BAT1_N_CELLS {px['BAT1_N_CELLS']}",
        f"BAT1_CAPACITY {px['BAT1_CAPACITY_MAH']}.0",
        f"BAT1_V_CHARGED {px['BAT1_V_CHARGED']:.2f}",
        f"BAT1_V_EMPTY {px['BAT1_V_EMPTY']:.2f}",
        f"BAT1_R_INTERNAL {px['BAT1_R_INTERNAL']:.4f}",
        "BAT_LOW_THR 0.25",
        "BAT_CRIT_THR 0.18",
        "BAT_EMERGEN_THR 0.12",
        "COM_LOW_BAT_ACT 2",
        "GF_MAX_VER_DIST 120.0",
        "GF_ACTION 2",
    ]
    # Note: PX4 FRD body frame (+x forward, +y right, +z down); flip y relative to Gazebo FLU!
    for idx, ang_d, spin in rotors:
        ang = math.radians(ang_d)
        px_frd = r_arm * math.cos(ang)
        py_frd = -r_arm * math.sin(ang)
        # Positive km in PX4 corresponds to CW rotor torque sign convention (verify in QGC Actuators tab!)
        km = px["momentConstant"] if spin == "ccw" else -px["momentConstant"]
        params_lines.append(f"CA_ROTOR{idx}_PX {px_frd:.4f}")
        params_lines.append(f"CA_ROTOR{idx}_PY {py_frd:.4f}")
        params_lines.append(f"CA_ROTOR{idx}_PZ {-z_prop:.4f}")
        params_lines.append(f"CA_ROTOR{idx}_KM {km:.5f}")
    params_lines.append(f"UXRCE_DDS_CFG 1000")
    params_lines.append("")
    (SIM_DIR / "hexa_x_10kg_india.params").write_text("\n".join(params_lines), encoding="utf-8")

    # ROS 2 uXRCE-DDS interface manifest
    ros2_cfg = {
        "vehicle": "hexa_x_10kg_india",
        "middleware": "uXRCE-DDS (Ethernet Cube Orange+ Carrier <-> Jetson Orin NX)",
        "target_rate_hz": px["ros2_uxrce_dds_hz"],
        "gazebo_step_hz": px["sim_update_rate_hz"],
        "frames": {
            "px4_body": "FRD",
            "px4_local": "NED",
            "ros2_body": "FLU (base_link)",
            "ros2_world": "ENU (map/odom)",
        },
        "subscribed_topics": [
            "/fmu/out/vehicle_odometry",
            "/fmu/out/vehicle_status",
            "/fmu/out/battery_status",
            "/fmu/out/vehicle_global_position",
            "/fmu/out/estimator_status_flags",
        ],
        "published_topics": [
            "/fmu/in/offboard_control_mode",
            "/fmu/in/trajectory_setpoint",
            "/fmu/in/vehicle_command",
        ],
        "note": "Sign conventions for CA_ROTOR*_KM and rotor turn directions must be verified in QGroundControl Actuators test prior to maiden hover.",
    }
    (SIM_DIR / "ros2_uxrce_interface.json").write_text(json.dumps(ros2_cfg, indent=2), encoding="utf-8")

    print(f"Exported simulation configs to {SIM_DIR}:")
    print("  - hexa_x_10kg_india/model.sdf")
    print("  - hexa_x_10kg_india/model.config")
    print("  - hexa_x_10kg_india.params")
    print("  - ros2_uxrce_interface.json")


if __name__ == "__main__":
    main()
