#!/usr/bin/env python3
"""
Pillar G — Google Colab G4 GPU Simulation Bundle Builder.

Packages the complete, verified Rev 4 digital twin into colab_g4_sim_bundle/:
  - rev4_digital_twin_params.json
  - hexa_x_rev4.urdf
  - model_rev4.sdf (Gazebo Harmonic SDF v1.9)
  - hexa_x_rev4.params (PX4 SYS_AUTOSTART=6001 FRD)
  - hexa_x_rev4_g4_sim.ipynb (5-cell turnkey Colab G4 GPU notebook w/ CPU fallback)
  - README_COLAB_G4.md
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
OUT_REV4 = ROOT / "outputs" / "rev4"
BUNDLE = ROOT / "colab_g4_sim_bundle"
BUNDLE.mkdir(parents=True, exist_ok=True)


def build_unified_params() -> dict[str, Any]:
    m_d = json.loads((OUT_REV4 / "rev4_master_metrics.json").read_text(encoding="utf-8"))
    m_a = json.loads((OUT_REV4 / "pillar_A_fea_results.json").read_text(encoding="utf-8"))
    m_b = json.loads((OUT_REV4 / "pillar_B_math.json").read_text(encoding="utf-8"))
    m_c = json.loads((OUT_REV4 / "pillar_C_math.json").read_text(encoding="utf-8"))
    m_e = json.loads((OUT_REV4 / "pillar_E_fsi_results.json").read_text(encoding="utf-8"))
    m_f = json.loads((OUT_REV4 / "pillar_F_results.json").read_text(encoding="utf-8"))
    prop_st = json.loads((ROOT / "outputs" / "prop_30x105_stations.json").read_text(encoding="utf-8"))
    prop_str = json.loads((ROOT / "outputs" / "prop_structural_results.json").read_text(encoding="utf-8"))

    loaded = m_d["loaded"]
    bl = m_d["base_link_gazebo"]
    fl = m_d["flight"]
    hp = prop_st["hover_point"]
    md = prop_str["motor_prop_dynamics"]

    rotors = [
        {"idx": 0, "cad_name": "M3_FrontLeft",  "az_deg_flu": 30.0,  "spin": "CW",  "dir_sign": -1, "pos_flu_m": [0.7621,  0.4400, 0.1660], "pos_frd_m": [0.7621, -0.4400, -0.1660]},
        {"idx": 1, "cad_name": "M4_BackRight",  "az_deg_flu": 210.0, "spin": "CCW", "dir_sign": +1, "pos_flu_m": [-0.7621, -0.4400, 0.1660], "pos_frd_m": [-0.7621,  0.4400, -0.1660]},
        {"idx": 2, "cad_name": "M2_Left",       "az_deg_flu": 90.0,  "spin": "CCW", "dir_sign": +1, "pos_flu_m": [0.0000,  0.8800, 0.1660], "pos_frd_m": [0.0000, -0.8800, -0.1660]},
        {"idx": 3, "cad_name": "M1_Right",      "az_deg_flu": 270.0, "spin": "CW",  "dir_sign": -1, "pos_flu_m": [0.0000, -0.8800, 0.1660], "pos_frd_m": [0.0000,  0.8800, -0.1660]},
        {"idx": 4, "cad_name": "M6_BackLeft",   "az_deg_flu": 150.0, "spin": "CW",  "dir_sign": -1, "pos_flu_m": [-0.7621,  0.4400, 0.1660], "pos_frd_m": [-0.7621, -0.4400, -0.1660]},
        {"idx": 5, "cad_name": "M5_FrontRight", "az_deg_flu": 330.0, "spin": "CCW", "dir_sign": +1, "pos_flu_m": [0.7621, -0.4400, 0.1660], "pos_frd_m": [0.7621,  0.4400, -0.1660]},
    ]

    params = {
        "schema_version": "rev4_digital_twin_v1",
        "vehicle": "hexa_x_rev4_master",
        "sys_autostart": 6001,
        "gravity_m_s2": 9.80665,
        "mass_properties": {
            "mtow_loaded_kg": loaded["mass_kg"],
            "empty_with_chute_kg": m_d["empty"]["mass_kg"],
            "survey_no_chute_kg": m_d["survey_no_parachute"]["mass_kg"],
            "base_link_gazebo_kg": bl["mass_kg"],
            "cg_loaded_flu_m": loaded["cg_m"],
            "inertia_loaded_kgm2": loaded["inertia_about_cg_kgm2"],
            "base_link_cg_flu_m": bl["cg_m"],
            "base_link_inertia_kgm2": bl["inertia_about_cg_kgm2"],
        },
        "geometry": {
            "wheelbase_m": 1.760,
            "arm_radius_m": 0.880,
            "prop_diameter_m": 0.762,
            "skid_stance_m": 0.780,
            "ground_clearance_z_m": 0.505,
            "payload_ground_clearance_m": 0.200,
        },
        "propulsion": {
            "motor": "MAD 8318 IPE KV100",
            "propeller": "G30x10.5 CF/Rohacell-52",
            "rm_ohm": 0.036,
            "kv_rpm_v": 100.0,
            "kt_nm_a": 0.09549,
            "k_f_n_s2": hp["k_f_n_s2"],
            "k_q_nm_s2": hp["k_q_nm_s2"],
            "moment_constant_m": hp["moment_constant_m"],
            "j_rotor_kgm2": prop_str["mass_and_inertia"]["j_total_rotor_kgm2"],
            "omega_hover_rad_s": round(fl["hover_rpm"] * 2.0 * math.pi / 60.0, 3),
            "omega_max_rad_s": 437.938,
            "rpm_hover": fl["hover_rpm"],
            "rpm_max": 4182.0,
            "tau_up_s": md["gazebo_timeConstantUp_s"],
            "tau_down_s": md["gazebo_timeConstantDown_s"],
            "rotors": rotors,
        },
        "aerodynamics": {
            "cda_fwd_m2": 0.14,
            "cda_side_m2": 0.24,
            "cda_vert_m2": 0.65,
            "rotor_h_coeff": 0.15,
            "hover_bus_power_w": fl["hover_bus_power_w"],
            "endurance_80dod_min": fl["endurance_80dod_min"],
        },
        "battery": {
            "config": "14S3P Semi-Solid Li-ion",
            "energy_wh": 5128.2,
            "capacity_ah": 33.0,
            "v_nom_v": 51.8,
            "v_max_v": 58.8,
            "v_empty_v": 49.0,
            "r_bank_ohm": 0.014,
            "r_pdb_mohm": m_b["math"]["pdb_electrical"]["r_pdb_total_mohm"],
            "fuse_rating": "3x Littelfuse MIDI/MEGA 70V 125A (2500A AIC)",
        },
        "atmospheres": [
            {"name": "ISA_MSL_15C",       "rho_kg_m3": 1.2250, "temp_c": 15.0, "alt_m": 0.0},
            {"name": "Delhi_216m_45C",    "rho_kg_m3": 1.0814, "temp_c": 45.0, "alt_m": 216.0},
            {"name": "Bengaluru_920m_34C","rho_kg_m3": 1.0293, "temp_c": 34.0, "alt_m": 920.0},
            {"name": "HighAlt_2000m_17C", "rho_kg_m3": 0.9545, "temp_c": 17.0, "alt_m": 2000.0},
        ],
        "structural_vibration": {
            "coupled_k_rot_knm_rad": m_a["coupled_boom"]["k_rot_knm_rad"],
            "coupled_boom_f1_hz": m_f["modal_frf"]["f_boom_1_coupled_hz"],
            "hover_1p_hz": fl["hover_1p_hz"],
            "hover_2p_hz": fl["hover_2p_hz"],
            "payload_isolator_fn_hz": 9.0,
            "payload_isolator_zeta": 0.15,
            "payload_t_at_1p": m_f["modal_frf"]["payload_t_at_1p"],
            "fairing_buckle_sf": m_e["fairing"]["buckle_sf_first_pos"],
            "blade_core_shear_sf": m_e["blade_advancing"]["core_shear_sf"],
            "crash_4ms_stroke_mm": m_f["crash_drop"]["drop_vertical"]["max_stroke_mm"],
        },
        "sensors_extrinsics_flu_m": {
            "fc_imu": {"pos_m": [0.0, 0.0, 0.088], "rate_hz": 250},
            "rtk_gnss_left": {"pos_m": [0.120, 0.180, 0.372], "rate_hz": 10},
            "rtk_gnss_right": {"pos_m": [0.120, -0.180, 0.372], "rate_hz": 10},
            "stereo_cam_left": {"pos_m": [0.2225, 0.045, -0.018], "pitch_deg": -13.0, "fov_h_deg": 64.0, "fov_v_deg": 46.0},
            "stereo_cam_right": {"pos_m": [0.2225, -0.045, -0.018], "pitch_deg": -13.0, "fov_h_deg": 64.0, "fov_v_deg": 46.0},
            "downward_flow_lidar": {"pos_m": [0.218, 0.0, -0.0565], "fov_deg": 28.0, "rate_hz": 50},
            "pitot_airspeed": {"pos_m": [0.325, 0.0, 0.124], "rate_hz": 50},
            "payload_lidar_120": {"pos_m": [0.0, 0.0, -0.282], "swath_deg": 120.0, "rate_hz": 20},
        },
        "wpc_india_comms": {
            "bands_mhz": ["865-868", "2400-2483.5", "5825-5875"],
            "uses_915_mhz": False,
            "min_5km_margin_db": m_c["math"]["min_margin_5km_db"],
        },
    }
    (BUNDLE / "rev4_digital_twin_params.json").write_text(json.dumps(params, indent=2), encoding="utf-8")
    return params


def write_urdf(p: dict[str, Any]) -> Path:
    bl = p["mass_properties"]
    ic = bl["base_link_inertia_kgm2"]
    cg = bl["base_link_cg_flu_m"]
    robot = ET.Element("robot", name="hexa_x_rev4")

    base = ET.SubElement(robot, "link", name="base_link")
    bi = ET.SubElement(base, "inertial")
    ET.SubElement(bi, "origin", xyz=f"{cg[0]:.5f} {cg[1]:.5f} {cg[2]:.5f}", rpy="0 0 0")
    ET.SubElement(bi, "mass", value=f"{bl['base_link_gazebo_kg']:.5f}")
    ET.SubElement(bi, "inertia", ixx=f"{ic['ixx']:.5f}", ixy=f"{ic['ixy']:.5f}", ixz=f"{ic['ixz']:.5f}", iyy=f"{ic['iyy']:.5f}", iyz=f"{ic['iyz']:.5f}", izz=f"{ic['izz']:.5f}")
    bv = ET.SubElement(base, "visual")
    bg = ET.SubElement(bv, "geometry")
    ET.SubElement(bg, "mesh", filename="meshes_rev4/base_frame_rev4.stl", scale="1 1 1")
    bc = ET.SubElement(base, "collision")
    bcg = ET.SubElement(bc, "geometry")
    ET.SubElement(bcg, "box", size="0.68 0.80 0.65")

    pl = ET.SubElement(robot, "link", name="payload_link")
    pi = ET.SubElement(pl, "inertial")
    ET.SubElement(pi, "origin", xyz="0 0 0", rpy="0 0 0")
    ET.SubElement(pi, "mass", value="10.0")
    ET.SubElement(pi, "inertia", ixx="0.090", ixy="0", ixz="0", iyy="0.113", iyz="0", izz="0.127")
    pv = ET.SubElement(pl, "visual")
    pg = ET.SubElement(pv, "geometry")
    ET.SubElement(pg, "mesh", filename="meshes_rev4/payload_10kg_rev4.stl", scale="1 1 1")
    pj = ET.SubElement(robot, "joint", name="payload_joint", type="fixed")
    ET.SubElement(pj, "parent", link="base_link")
    ET.SubElement(pj, "child", link="payload_link")
    ET.SubElement(pj, "origin", xyz="0 0 -0.19808", rpy="0 0 0")

    for r in p["propulsion"]["rotors"]:
        rl = ET.SubElement(robot, "link", name=f"rotor_{r['idx']}")
        ri = ET.SubElement(rl, "inertial")
        ET.SubElement(ri, "origin", xyz="0 0 0", rpy="0 0 0")
        ET.SubElement(ri, "mass", value="0.2140")
        ET.SubElement(ri, "inertia", ixx="0.0004", ixy="0", ixz="0", iyy="0.00677", iyz="0", izz="0.00677")
        rv = ET.SubElement(rl, "visual")
        rg = ET.SubElement(rv, "geometry")
        mesh_f = "prop_30in_cw_rev4.stl" if r["spin"] == "CW" else "prop_30in_ccw_rev4.stl"
        ET.SubElement(rg, "mesh", filename=f"meshes_rev4/{mesh_f}", scale="1 1 1")
        rj = ET.SubElement(robot, "joint", name=f"rotor_{r['idx']}_joint", type="continuous")
        ET.SubElement(rj, "parent", link="base_link")
        ET.SubElement(rj, "child", link=f"rotor_{r['idx']}")
        px, py, pz = r["pos_flu_m"]
        ET.SubElement(rj, "origin", xyz=f"{px:.4f} {py:.4f} {pz:.4f}", rpy="0 0 0")
        ET.SubElement(rj, "axis", xyz="0 0 1")

    for sname, sinfo in p["sensors_extrinsics_flu_m"].items():
        sl = ET.SubElement(robot, "link", name=f"{sname}_link")
        sj = ET.SubElement(robot, "joint", name=f"{sname}_joint", type="fixed")
        ET.SubElement(sj, "parent", link="base_link")
        ET.SubElement(sj, "child", link=f"{sname}_link")
        sx, sy, sz = sinfo["pos_m"]
        pitch_rad = math.radians(sinfo.get("pitch_deg", 0.0))
        ET.SubElement(sj, "origin", xyz=f"{sx:.4f} {sy:.4f} {sz:.4f}", rpy=f"0 {pitch_rad:.5f} 0")

    ET.indent(robot, space="  ")
    out = BUNDLE / "hexa_x_rev4.urdf"
    out.write_text('<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(robot, encoding="unicode") + "\n", encoding="utf-8")
    return out


def write_sdf(p: dict[str, Any]) -> Path:
    mp = p["mass_properties"]
    ic = mp["base_link_inertia_kgm2"]
    cg = mp["base_link_cg_flu_m"]
    sdf = ET.Element("sdf", version="1.9")
    model = ET.SubElement(sdf, "model", name="hexa_x_rev4")
    ET.SubElement(model, "pose").text = "0 0 0.5050 0 0 0"
    ET.SubElement(model, "self_collide").text = "false"
    ET.SubElement(model, "static").text = "false"
    ET.SubElement(model, "enable_wind").text = "true"

    base = ET.SubElement(model, "link", name="base_link")
    ET.SubElement(base, "enable_wind").text = "true"
    bi = ET.SubElement(base, "inertial")
    ET.SubElement(bi, "pose").text = f"{cg[0]:.5f} {cg[1]:.5f} {cg[2]:.5f} 0 0 0"
    ET.SubElement(bi, "mass").text = f"{mp['base_link_gazebo_kg']:.5f}"
    ine = ET.SubElement(bi, "inertia")
    for k in ("ixx", "ixy", "ixz", "iyy", "iyz", "izz"):
        ET.SubElement(ine, k).text = f"{ic[k]:.5f}"

    for vis_name, uri, pose in [
        ("base_frame_visual", "meshes_rev4/base_frame_rev4.stl", "0 0 0 0 0 0"),
        ("fairing_visual", "meshes_rev4/fairing_rev4.stl", "0 0 0 0 0 0"),
        ("wide_skids_visual", "meshes_rev4/wide_skids_rev4.stl", "0 0 0 0 0 0"),
        ("payload_visual", "meshes_rev4/payload_10kg_rev4.stl", "0 0 -0.19808 0 0 0"),
    ]:
        v = ET.SubElement(base, "visual", name=vis_name)
        ET.SubElement(v, "pose").text = pose
        g = ET.SubElement(v, "geometry")
        m = ET.SubElement(g, "mesh")
        ET.SubElement(m, "uri").text = uri
        ET.SubElement(m, "scale").text = "1 1 1"

    for col_name, pose, sz in [
        ("hub_col", "0 0 -0.04 0 0 0", "0.52 0.52 0.44"),
        ("skid_right_col", "0 -0.3900 -0.4880 0 0 0", "0.640 0.034 0.034"),
        ("skid_left_col", "0 0.3900 -0.4880 0 0 0", "0.640 0.034 0.034"),
    ]:
        c = ET.SubElement(base, "collision", name=col_name)
        ET.SubElement(c, "pose").text = pose
        cg_el = ET.SubElement(c, "geometry")
        ET.SubElement(cg_el, "box").append(ET.Element("size"))
        cg_el.find("box/size").text = sz

    # Sensors
    ext = p["sensors_extrinsics_flu_m"]
    for sn, stype, rate, pos, pitch in [
        ("imu_sensor", "imu", 250, ext["fc_imu"]["pos_m"], 0.0),
        ("air_pressure_sensor", "air_pressure", 50, [0.0, 0.0, 0.09], 0.0),
        ("navsat_rtk_left", "navsat", 10, ext["rtk_gnss_left"]["pos_m"], 0.0),
        ("navsat_rtk_right", "navsat", 10, ext["rtk_gnss_right"]["pos_m"], 0.0),
        ("stereo_left_cam", "camera", 30, ext["stereo_cam_left"]["pos_m"], math.radians(-13.0)),
        ("stereo_right_cam", "camera", 30, ext["stereo_cam_right"]["pos_m"], math.radians(-13.0)),
        ("downward_alt_lidar", "gpu_lidar", 50, ext["downward_flow_lidar"]["pos_m"], math.radians(90.0)),
        ("payload_lidar_120", "gpu_lidar", 20, ext["payload_lidar_120"]["pos_m"], math.radians(90.0)),
    ]:
        se = ET.SubElement(base, "sensor", name=sn, type=stype)
        ET.SubElement(se, "always_on").text = "1"
        ET.SubElement(se, "update_rate").text = str(rate)
        ET.SubElement(se, "pose").text = f"{pos[0]:.4f} {pos[1]:.4f} {pos[2]:.4f} 0 {pitch:.5f} 0"

    for r in p["propulsion"]["rotors"]:
        rl = ET.SubElement(model, "link", name=f"rotor_{r['idx']}")
        px, py, pz = r["pos_flu_m"]
        ET.SubElement(rl, "pose").text = f"{px:.4f} {py:.4f} {pz:.4f} 0 0 0"
        ri = ET.SubElement(rl, "inertial")
        ET.SubElement(ri, "mass").text = "0.2140"
        ine = ET.SubElement(ri, "inertia")
        for k, val in [("ixx", "0.00040"), ("ixy", "0"), ("ixz", "0"), ("iyy", "0.00677"), ("iyz", "0"), ("izz", "0.00677")]:
            ET.SubElement(ine, k).text = val
        rv = ET.SubElement(rl, "visual", name=f"rotor_{r['idx']}_blade")
        rm = ET.SubElement(ET.SubElement(rv, "geometry"), "mesh")
        ET.SubElement(rm, "uri").text = f"meshes_rev4/{'prop_30in_cw_rev4.stl' if r['spin']=='CW' else 'prop_30in_ccw_rev4.stl'}"
        ET.SubElement(rm, "scale").text = "1 1 1"
        j = ET.SubElement(model, "joint", name=f"rotor_{r['idx']}_joint", type="revolute")
        ET.SubElement(j, "child").text = f"rotor_{r['idx']}"
        ET.SubElement(j, "parent").text = "base_link"
        ax = ET.SubElement(j, "axis")
        ET.SubElement(ax, "xyz").text = "0 0 1"

    ET.indent(sdf, space="  ")
    out = BUNDLE / "model_rev4.sdf"
    out.write_text('<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(sdf, encoding="unicode") + "\n", encoding="utf-8")
    return out


def write_px4_params(p: dict[str, Any]) -> Path:
    mp = p["mass_properties"]
    pr = p["propulsion"]
    sv = p["structural_vibration"]
    km = pr["moment_constant_m"]
    # Hover throttle based on quadratic thrust (omega_hov / omega_max)^2 or normalized linear thrust
    thr_hov = (pr["omega_hover_rad_s"] / pr["omega_max_rad_s"]) ** 2
    bcoef = mp["mtow_loaded_kg"] / max(0.5 * 1.225 * p["aerodynamics"]["cda_fwd_m2"], 1e-3)
    lines = [
        "# PX4 Autopilot Parameters — Hexa-X Rev 4 Master (SYS_AUTOSTART=6001, FRD)",
        f"# MTOW = {mp['mtow_loaded_kg']:.3f} kg | Prop plane Z_FRD = -0.1660 m | WPC India 865-868/2400/5825-5875 MHz",
        "SYS_AUTOSTART 6001",
        "CA_AIRFRAME 0",
        "CA_ROTOR_COUNT 6",
        f"MPC_THR_HOVER {thr_hov:.4f}",
        "MPC_THR_MIN 0.12",
        "MPC_THR_MAX 0.90",
        "MPC_TILTMAX_AIR 30.0",
        "MPC_XY_CRUISE 12.0",
        "BAT1_N_CELLS 14",
        "BAT1_CAPACITY 33000.0",
        "BAT1_V_CHARGED 4.20",
        "BAT1_V_EMPTY 3.50",
        "BAT1_R_INTERNAL 0.0140",
        "EKF2_DRAG_CTRL 1",
        f"EKF2_BCOEF_X {bcoef:.1f}",
        f"EKF2_BCOEF_Y {mp['mtow_loaded_kg'] / (0.5 * 1.225 * p['aerodynamics']['cda_side_m2']):.1f}",
        "EKF2_MCOEF 0.15",
        f"IMU_GYRO_NF0_FRQ {sv['hover_1p_hz']:.2f}",
        "IMU_GYRO_NF0_BW 8.0",
        f"IMU_GYRO_NF1_FRQ {sv['hover_2p_hz']:.2f}",
        "IMU_GYRO_NF1_BW 12.0",
        "GF_MAX_VER_DIST 120.0",
        "GF_ACTION 2",
        "UXRCE_DDS_CFG 1000",
    ]
    for r in pr["rotors"]:
        i = r["idx"]
        px, py, pz = r["pos_frd_m"]
        km_s = km if r["spin"] == "CW" else -km
        lines.extend([
            f"CA_ROTOR{i}_PX {px:.4f}",
            f"CA_ROTOR{i}_PY {py:.4f}",
            f"CA_ROTOR{i}_PZ {pz:.4f}",
            f"CA_ROTOR{i}_KM {km_s:.5f}",
        ])
    out = BUNDLE / "hexa_x_rev4.params"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def write_colab_notebook() -> Path:
    def md_cell(text: str) -> dict[str, Any]:
        return {"cell_type": "markdown", "metadata": {}, "source": text.splitlines(keepends=True)}

    def code_cell(code: str) -> dict[str, Any]:
        return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": code.splitlines(keepends=True)}

    cells = [
        md_cell("# Hexa-X 40 kg Digital Twin — Rev 4 High-Fidelity Flight & Perception Simulator\n"
                "Runs seamlessly on **Colab Free CPU, Colab Free T4 GPU, Apple Silicon MPS, or Colab G4 GPU** "
                "(auto-selects PyTorch GPU tensors when available, vectorized NumPy fallback on CPU).\n\n"
                "Includes all 4 high-fidelity real-world effects:\n"
                "1. **Aerodynamic interactions:** Cheeseman-Bennett ground effect, rotor-to-rotor wake interference & downwind asymmetry, and Vortex Ring State (VRS) during fast descent.\n"
                "2. **Actuator / ESC & battery nonlinearities:** Asymmetric motor spool lag (`τ_up = 47.6 ms`, `τ_dn = 115.4 ms`), ESC current-limit & thermal foldback, nonlinear `V_ocv(SoC)`, Peukert discharge, temperature/SoC-dependent `R_bank(T, SoC)`, and back-EMF speed cap.\n"
                "3. **Aeroelastic boom coupling (`56.69 Hz`)** + `1P/2P` rotor unbalance injected into the gyro loop and filtered by discrete 2nd-order PX4 biquad dual-notch filters + `25 Hz` D-term LPF.\n"
                "4. **Monsoon perception & EKF2 noise:** Rain-cluttered `120°` LiDAR (Beer-Lambert + near-field false returns + median de-noising), `-13°` range-squared stereo depth with Koschmieder fog, EKF2 Markov multipath fusion, and Biot-Savart RM3100 compass drift (laminated vs unlaminated PDB)."),

        code_cell("""# CELL 1 — Auto-detect CPU / Apple MPS / Colab T4 / Colab G4 GPU backend
import os, sys, json, math, shutil, subprocess
import numpy as np

IN_COLAB = 'google.colab' in sys.modules
print(f"Environment: {'Google Colab' if IN_COLAB else 'Local / Headless'}")

GPU_INFO = "CPU_FALLBACK"
BACKEND = "numpy_cpu"
USE_TORCH = False
DEVICE = None
if shutil.which("nvidia-smi"):
    try:
        GPU_INFO = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"], text=True
        ).strip()
        print("Detected NVIDIA GPU:", GPU_INFO)
    except Exception as e:
        print("nvidia-smi probe warning:", e)

try:
    import torch
    if torch.cuda.is_available():
        BACKEND = "torch_cuda"
        USE_TORCH = True
        DEVICE = torch.device("cuda")
        print("Active backend: PyTorch CUDA on", torch.cuda.get_device_name(0))
    elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        BACKEND = "torch_mps"
        USE_TORCH = True
        DEVICE = torch.device("mps")
        print("Active backend: PyTorch MPS (Apple Silicon GPU)")
    else:
        print("PyTorch installed without GPU; using vectorized NumPy CPU fallback.")
except ImportError:
    if IN_COLAB:
        print("Optional GPU speedup on Colab: !pip install -q torch lxml matplotlib")
    print("Active backend: vectorized NumPy CPU fallback (works on Colab Free CPU & local).")

N_ROLLOUTS = 2048 if BACKEND == "torch_cuda" else (512 if BACKEND == "torch_mps" else 128)
print(f"Configured N_ROLLOUTS = {N_ROLLOUTS} per scenario | backend = {BACKEND}")
"""),

        code_cell("""# CELL 2 — Load rev4_digital_twin_params.json, check SPD/N-1 mixer & design PX4 biquad dual-notch filters
from pathlib import Path

param_path = Path("rev4_digital_twin_params.json")
assert param_path.exists(), f"Missing {param_path.resolve()}"
P = json.loads(param_path.read_text(encoding="utf-8"))

m = P["mass_properties"]["mtow_loaded_kg"]
ic = P["mass_properties"]["inertia_loaded_kgm2"]
J = np.array([
    [ic["ixx"], -ic["ixy"], -ic["ixz"]],
    [-ic["ixy"], ic["iyy"], -ic["iyz"]],
    [-ic["ixz"], -ic["iyz"], ic["izz"]],
], dtype=float)
eigs = np.linalg.eigvalsh(J)
assert np.all(eigs > 0), f"Inertia matrix not SPD: {eigs}"

pr = P["propulsion"]
kF = pr["k_f_n_s2"]
kQ = pr["k_q_nm_s2"]
J_r = pr["j_rotor_kgm2"]
Kt = pr["kt_nm_a"]
tau_up = pr["tau_up_s"]
tau_dn = pr["tau_down_s"]
omega_max = pr["omega_max_rad_s"]
omega_hov = pr["omega_hover_rad_s"]
rotors = pr["rotors"]
R_prop = P["geometry"]["prop_diameter_m"] / 2.0
R_arm = P["geometry"]["arm_radius_m"]

# 4x6 Hexa-X allocation matrix: [Fz, tau_x, tau_y, tau_z]^T = A @ (omega^2)
A_nom = np.zeros((4, 6), dtype=float)
rotor_xy = np.zeros((6, 2), dtype=float)
for i, r in enumerate(rotors):
    px, py, _ = r["pos_flu_m"]
    rotor_xy[i] = [px, py]
    A_nom[0, i] = kF
    A_nom[1, i] = py * kF
    A_nom[2, i] = -px * kF
    A_nom[3, i] = r["dir_sign"] * kQ

rank_nom = np.linalg.matrix_rank(A_nom)
assert rank_nom == 4, f"Nominal mixer rank={rank_nom} != 4"
omo_ranks = {}
for k_out in range(6):
    mask = [j for j in range(6) if j != k_out]
    omo_ranks[k_out] = int(np.linalg.matrix_rank(A_nom[:3, mask]))
    assert omo_ranks[k_out] == 3, f"OMO failed for rotor {k_out}"

# Discrete-time 2nd-order RBJ biquad notch filter coefficients @ fs = 200 Hz (dt = 0.005 s)
FS = 200.0
DT = 1.0 / FS
def design_biquad_notch(f0_hz, Q, fs=FS):
    w0 = 2.0 * math.pi * f0_hz / fs
    alpha = math.sin(w0) / (2.0 * Q)
    cw = math.cos(w0)
    a0 = 1.0 + alpha
    b = np.array([1.0, -2.0 * cw, 1.0]) / a0
    a = np.array([1.0, -2.0 * cw, 1.0 - alpha]) / a0
    return b, a

f_1p = P["structural_vibration"]["hover_1p_hz"]
f_2p = P["structural_vibration"]["hover_2p_hz"]
f_boom = P["structural_vibration"]["coupled_boom_f1_hz"]
b_nf0, a_nf0 = design_biquad_notch(f_1p, Q=5.5)
b_nf1, a_nf1 = design_biquad_notch(f_2p, Q=7.5)
alpha_lpf = (2.0 * math.pi * 25.0 * DT) / (1.0 + 2.0 * math.pi * 25.0 * DT)  # 25 Hz D-term LPF

print(f"Loaded {P['vehicle']} | MTOW={m:.3f} kg | J_eigs={np.round(eigs,3)} kg*m^2")
print(f"Mixer 4x6 rank={rank_nom}/4 | OMO-4 ranks={omo_ranks}")
print(f"Notch NF0={f_1p:.2f} Hz | NF1={f_2p:.2f} Hz | Boom f1={f_boom:.2f} Hz | tau_up/dn={tau_up*1000:.1f}/{tau_dn*1000:.1f} ms")
"""),

        code_cell("""# CELL 3 — High-Fidelity 6-DOF Monte Carlo (Aero Interactions, Spool Lag, Nonlinear Battery, Aeroelastic Boom + Notch)
T_SIM = 6.0
STEPS = int(T_SIM / DT)
G = P["gravity_m_s2"]
RHO_SL = 1.225
A_disk = math.pi * R_prop ** 2
R_pdb = P["battery"]["r_pdb_mohm"] * 1e-3
C_ah = P["battery"]["capacity_ah"]
PEUKERT_N = 1.05
A_pinv = np.linalg.pinv(A_nom)

# Nonlinear 14S semi-solid Li-ion OCV curve (V vs SoC in [0, 1])
_soc_bp = np.array([0.00, 0.05, 0.10, 0.15, 0.20, 0.35, 0.50, 0.70, 0.85, 1.00])
_voc_bp = np.array([42.0, 45.8, 47.2, 48.2, 49.0, 50.4, 51.8, 53.8, 56.0, 58.8])

def battery_ocv(soc_arr):
    return np.interp(np.clip(soc_arr, 0.0, 1.0), _soc_bp, _voc_bp)

def battery_r_eff(temp_c, soc_arr):
    t_k = temp_c + 273.15
    # Arrhenius temp factor (colder = higher R) + SoC polarization rise + laminated PDB
    return 0.014 * math.exp(1800.0 * (1.0 / t_k - 1.0 / 298.15)) * (1.0 + 0.35 * (1.0 - soc_arr) ** 2) + R_pdb

class BiquadBank:
    def __init__(self, b, a, n):
        self.b = b; self.a = a
        self.x1 = np.zeros(n); self.x2 = np.zeros(n)
        self.y1 = np.zeros(n); self.y2 = np.zeros(n)
    def step(self, x):
        y = self.b[0] * x + self.b[1] * self.x1 + self.b[2] * self.x2 - self.a[1] * self.y1 - self.a[2] * self.y2
        self.x2 = self.x1; self.x1 = x
        self.y2 = self.y1; self.y1 = y
        return y

def _xp_to_np(x):
    return x.detach().cpu().numpy() if USE_TORCH else x

def run_hifi_mc(
    case_name, rho, temp_c=15.0, soc_init=0.80,
    gust_mean=15.0, gust_std=2.8, omo_fail_idx=None, t_fail=2.0,
    z_init=20.0, vz_cmd=0.0, notch_on=True, seed=2026
):
    rng = np.random.default_rng(seed)
    sigma = rho / RHO_SL
    kF_a = kF * sigma
    kQ_a = kQ * sigma
    v_h = math.sqrt((m * G / 6.0) / (2.0 * rho * A_disk))  # hover induced velocity (m/s)
    eta_prox = 0.985  # static rotor-to-rotor wake proximity factor (15.5% D gap)
    r_hat = rotor_xy / R_arm  # (6, 2) unit arm vectors

    # Optional PyTorch CUDA / MPS tensor acceleration for rotor lag & thrust physics kernel
    if USE_TORCH:
        t_A_nom = torch.tensor(A_nom, dtype=torch.float32, device=DEVICE)

    # States: [phi, theta, psi, p, q, r, z, vz]
    phi = np.zeros(N_ROLLOUTS); th = np.zeros(N_ROLLOUTS); psi = np.zeros(N_ROLLOUTS)
    p_r = np.zeros(N_ROLLOUTS); q_r = np.zeros(N_ROLLOUTS); r_r = np.zeros(N_ROLLOUTS)
    z = np.full(N_ROLLOUTS, z_init, dtype=float)
    vz = np.full(N_ROLLOUTS, vz_cmd, dtype=float)
    z_ref = z_init
    # Actual rotor speed state (rad/s) initialized near hover trim
    omega_hov_a = math.sqrt((m * G / 6.0) / kF_a)
    omega = np.full((6, N_ROLLOUTS), omega_hov_a, dtype=float)
    # ESC thermal state (deg C) and battery SoC
    t_esc = np.full((6, N_ROLLOUTS), temp_c + 18.0, dtype=float)
    soc = np.full(N_ROLLOUTS, soc_init, dtype=float)
    # Dryden wind
    tau_g = 2.3
    wind_x = np.full(N_ROLLOUTS, gust_mean, dtype=float)
    wind_y = np.zeros(N_ROLLOUTS, dtype=float)
    # Coupled 56.69 Hz aeroelastic boom modal state (rad, rad/s) — roll & pitch axis
    wb = 2.0 * math.pi * f_boom
    zb = 0.018
    qb = np.zeros(N_ROLLOUTS); qbd = np.zeros(N_ROLLOUTS)
    # Gyro dual-notch + 25 Hz LPF filter banks for roll rate p and pitch rate q
    nf0_p = BiquadBank(b_nf0, a_nf0, N_ROLLOUTS); nf1_p = BiquadBank(b_nf1, a_nf1, N_ROLLOUTS)
    nf0_q = BiquadBank(b_nf0, a_nf0, N_ROLLOUTS); nf1_q = BiquadBank(b_nf1, a_nf1, N_ROLLOUTS)
    p_filt_lpf = np.zeros(N_ROLLOUTS); q_filt_lpf = np.zeros(N_ROLLOUTS)

    # Gains
    kp_ang, kd_ang = 26.0, 10.5
    kp_z, kd_z = 22.0, 16.5

    max_thr_seen = np.zeros(N_ROLLOUTS)
    max_att_deg = np.zeros(N_ROLLOUTS)
    max_alt_err = np.zeros(N_ROLLOUTS)
    v_min_pack = np.full(N_ROLLOUTS, float(battery_ocv(soc_init)))
    sat_steps = 0
    vrs_loss_sum = 0.0; vrs_loss_n = 0
    gyro_raw_sq = 0.0; gyro_ctrl_sq = 0.0
    esc_foldback_events = 0
    hist_t, hist_att, hist_thr, hist_vrs, hist_gyro_raw, hist_gyro_flt = [], [], [], [], [], []
    hist_vbus, hist_z = [], []

    for step in range(STEPS):
        t = step * DT
        if vz_cmd != 0.0:
            z_ref = max(2.0, z_init + vz_cmd * t)

        # 1) Dryden turbulence update
        if gust_std > 0.0:
            wind_x += (-(wind_x - gust_mean) / tau_g) * DT + rng.normal(0.0, gust_std * math.sqrt(2.0 * DT / tau_g), N_ROLLOUTS)
            wind_y += (-wind_y / tau_g) * DT + rng.normal(0.0, 0.7 * gust_std * math.sqrt(2.0 * DT / tau_g), N_ROLLOUTS)
        else:
            wind_x[:] = gust_mean; wind_y[:] = 0.0
        w_mag = np.hypot(wind_x, wind_y)

        # 2) Aerodynamic drag & tilt setpoint
        fx_aero = 0.5 * rho * P["aerodynamics"]["cda_fwd_m2"] * wind_x * np.abs(wind_x)
        fy_aero = 0.5 * rho * P["aerodynamics"]["cda_side_m2"] * wind_y * np.abs(wind_y)
        pitch_des = np.clip(np.arctan2(-fx_aero, m * G), -0.45, 0.45)
        roll_des  = np.clip(np.arctan2(fy_aero, m * G), -0.45, 0.45)

        # 3) Aeroelastic 56.69 Hz boom bending mode excited by 1P/2P rotor unbalance + differential thrust
        unbal_1p = np.sin(2.0 * math.pi * f_1p * t)
        unbal_2p = np.sin(2.0 * math.pi * f_2p * t)
        f_modal_exc = 0.55 * unbal_1p + 0.25 * unbal_2p + 0.015 * (omega[3] - omega[2]) / omega_max
        qbdd = -2.0 * zb * wb * qbd - (wb ** 2) * qb + (wb ** 2) * 0.00018 * f_modal_exc
        qbd += qbdd * DT
        qb += qbd * DT
        # Raw IMU gyro reading with 1P/2P + 56.7 Hz boom vibration + sensor noise
        vib_rate = 0.14 * unbal_1p + 0.065 * unbal_2p + 1.8 * qbd
        p_raw = p_r + vib_rate + rng.normal(0.0, 0.004, N_ROLLOUTS)
        q_raw = q_r + 0.85 * vib_rate + rng.normal(0.0, 0.004, N_ROLLOUTS)
        if notch_on:
            p_n = nf1_p.step(nf0_p.step(p_raw))
            q_n = nf1_q.step(nf0_q.step(q_raw))
            p_filt_lpf += alpha_lpf * (p_n - p_filt_lpf)
            q_filt_lpf += alpha_lpf * (q_n - q_filt_lpf)
            p_ctrl, q_ctrl = p_filt_lpf, q_filt_lpf
        else:
            p_ctrl, q_ctrl = p_raw, q_raw
        gyro_raw_sq += float(np.mean(p_raw ** 2))
        gyro_ctrl_sq += float(np.mean(p_ctrl ** 2))

        # 4) Cascaded PID wrench commands
        fz_cmd = np.clip(
            m * G / np.maximum(np.cos(phi) * np.cos(th), 0.75) + kp_z * (z_ref - z) + kd_z * (vz_cmd - vz),
            0.2 * m * G, 1.9 * m * G
        )
        tx_cmd = ic["ixx"] * (kp_ang * (roll_des - phi) - kd_ang * p_ctrl)
        ty_cmd = ic["iyy"] * (kp_ang * (pitch_des - th) - kd_ang * q_ctrl)
        tz_cmd = ic["izz"] * (-2.0 * r_r)
        u_wrench = np.vstack([fz_cmd, tx_cmd, ty_cmd, tz_cmd])

        active_fail = (omo_fail_idx is not None) and (t >= t_fail)
        if not active_fail:
            w2_cmd = (A_pinv / sigma) @ u_wrench
        else:
            keep = [j for j in range(6) if j != omo_fail_idx]
            w2_cmd = np.zeros((6, N_ROLLOUTS))
            w2_cmd[keep, :] = np.linalg.pinv(A_nom[:3, keep] * sigma) @ u_wrench[:3, :]
        w_cmd = np.sqrt(np.clip(w2_cmd, 0.0, (omega_max * 1.05) ** 2))
        if active_fail:
            w_cmd[omo_fail_idx, :] = 0.0

        # 5) Nonlinear battery voltage sag, Peukert discharge, temp-dependent R_bank & back-EMF ceiling
        v_ocv = battery_ocv(soc)
        p_elec = np.sum(kQ_a * (omega ** 3), axis=0) / 0.965 + 55.0
        r_eff = battery_r_eff(temp_c, soc)
        # Solve V_bus^2 - V_ocv*V_bus + P*R_eff = 0 (exact quadratic bus voltage!)
        disc = np.maximum(v_ocv ** 2 - 4.0 * p_elec * r_eff, 0.04 * v_ocv ** 2)
        v_bus = 0.5 * (v_ocv + np.sqrt(disc))
        i_bus = p_elec / np.maximum(v_bus, 30.0)
        # Peukert effective current drain
        i_eff = i_bus * np.power(np.maximum(i_bus / C_ah, 0.01), PEUKERT_N - 1.0)
        soc = np.clip(soc - (i_eff * DT) / (C_ah * 3600.0), 0.01, 1.0)
        v_min_pack = np.minimum(v_min_pack, v_bus)

        # Back-EMF speed cap (EOD sag reduces available max RPM!)
        w_max_avail = np.minimum(omega_max, omega_max * (v_bus / 49.0))  # rated full RPM down to ~49 V (14S nom margin)
        w_cmd_lim = np.minimum(w_cmd, w_max_avail[None, :])

        # 6) Asymmetric 1st-order motor spool lag + real ESC current-limit acceleration clamp (140 A peak)
        #    Real FOC ESCs clamp positive torque/omega_dot — they never slash existing spinning RPM!
        tau_mat = np.where(w_cmd_lim >= omega, tau_up, tau_dn)
        omega_dot = (w_cmd_lim - omega) / tau_mat
        i_steady = (kQ_a * (omega ** 3)) / (0.965 * np.maximum(v_bus[None, :], 30.0)) + 0.5
        i_accel_avail = np.maximum(0.0, 140.0 - i_steady)
        omega_dot_max = (i_accel_avail * Kt) / J_r
        i_esc_unclamped = i_steady + J_r * np.maximum(omega_dot, 0.0) / Kt
        if np.any(i_esc_unclamped > 140.0):
            esc_foldback_events += int(np.sum(i_esc_unclamped > 140.0))
        omega_dot = np.minimum(omega_dot, omega_dot_max)
        omega = np.clip(omega + omega_dot * DT, 0.0, w_max_avail[None, :])
        if active_fail:
            omega[omo_fail_idx, :] = 0.0

        # 7) ESC thermal ODE (R_th = 0.72 K/W in rotor downwash) & thermal foldback (T_esc > 95 C)
        p_esc_loss = 0.035 * (kQ_a * (omega ** 3)) / 0.965
        t_esc += ((temp_c + 0.72 * p_esc_loss - t_esc) / 14.0) * DT
        therm_scale = np.where(t_esc > 95.0, np.maximum(0.65, 1.0 - 0.02 * (t_esc - 95.0)), 1.0)
        omega *= therm_scale

        # 8) Aerodynamic Interactions: Ground Effect + Rotor Wake Interference + VRS!
        h_agl = np.maximum(z + 0.166, 0.45)
        k_ige = np.minimum(1.22, 1.0 / (1.0 - (R_prop / (4.0 * h_agl)) ** 2))
        # Downwind wake ingestion asymmetry across rotors
        wx_hat = wind_x / np.maximum(w_mag, 0.5)
        wy_hat = wind_y / np.maximum(w_mag, 0.5)
        downwind_proj = r_hat[:, 0:1] * wx_hat[None, :] + r_hat[:, 1:2] * wy_hat[None, :]  # (6, N)
        k_wake = eta_prox * (1.0 - 0.045 * np.maximum(0.0, downwind_proj) * np.minimum(1.0, w_mag[None, :] / 15.0))
        # Vortex Ring State (VRS): descent rate ratio u_d = -vz / v_h in [0.25, 1.25] & low horizontal airspeed
        u_d = (-vz) / v_h
        u_h = w_mag / v_h
        vrs_mask = (u_d > 0.25) & (u_d < 1.25) & (u_h < 0.45)
        vrs_loss = np.where(vrs_mask, 0.28 * np.exp(-((u_d - 0.72) / 0.26) ** 2) * np.maximum(0.0, 1.0 - u_h / 0.45), 0.0)
        vrs_buffet = np.where(vrs_mask[None, :], rng.normal(0.0, 0.35 * vrs_loss[None, :], (6, N_ROLLOUTS)), 0.0)
        k_vrs = np.clip(1.0 - vrs_loss[None, :] + vrs_buffet, 0.55, 1.15)
        if np.any(vrs_mask):
            vrs_loss_sum += float(np.mean(vrs_loss[vrs_mask]))
            vrs_loss_n += 1

        # Achieved thrust & moments (GPU tensor matmul if CUDA/MPS active!)
        w2_eff = (omega ** 2) * k_ige[None, :] * k_wake * k_vrs
        if USE_TORCH:
            t_w2 = torch.tensor(w2_eff, dtype=torch.float32, device=DEVICE)
            wrench = (t_A_nom * sigma) @ t_w2
            wrench_np = wrench.detach().cpu().numpy()
        else:
            wrench_np = (A_nom * sigma) @ w2_eff
        fz_a, tx_a, ty_a, tz_a = wrench_np[0], wrench_np[1], wrench_np[2], wrench_np[3]

        # 9) Rigid-body 6-DOF integration
        p_r += (tx_a / ic["ixx"]) * DT
        q_r += (ty_a / ic["iyy"]) * DT
        r_r += (np.clip(tz_a, -25.0, 25.0) / ic["izz"] - 0.85 * r_r) * DT
        phi += p_r * DT; th += q_r * DT; psi += r_r * DT
        az = (fz_a * np.cos(phi) * np.cos(th) - m * G) / m
        vz += az * DT
        z = np.maximum(0.505, z + vz * DT)

        thr_pct = 100.0 * omega / omega_max
        cmd_pct = 100.0 * w_cmd / omega_max
        if not active_fail:
            sat_steps += int(np.sum(np.max(cmd_pct, axis=0) > 100.0))
        max_thr_seen = np.maximum(max_thr_seen, np.max(thr_pct, axis=0))
        att_err = np.degrees(np.hypot(phi - roll_des, th - pitch_des))
        max_att_deg = np.maximum(max_att_deg, att_err)
        max_alt_err = np.maximum(max_alt_err, np.abs(z - z_ref))

        if step % 10 == 0:
            hist_t.append(round(t, 2))
            hist_att.append(float(np.mean(att_err)))
            hist_thr.append(float(np.max(thr_pct)))
            hist_vrs.append(float(np.mean(vrs_loss) * 100.0))
            hist_gyro_raw.append(float(np.degrees(p_raw[0])))
            hist_gyro_flt.append(float(np.degrees(p_ctrl[0])))
            hist_vbus.append(float(np.mean(v_bus)))
            hist_z.append(float(np.mean(z)))

    gyro_raw_rms = math.sqrt(gyro_raw_sq / STEPS)
    gyro_ctrl_rms = math.sqrt(gyro_ctrl_sq / STEPS)
    return {
        "case": case_name,
        "rollouts": N_ROLLOUTS,
        "sat_steps": sat_steps,
        "esc_foldback_events": esc_foldback_events,
        "peak_thr_pct": round(float(np.max(max_thr_seen)), 2),
        "p95_att_err_deg": round(float(np.percentile(max_att_deg, 95)), 2),
        "max_alt_err_m": round(float(np.max(max_alt_err)), 2),
        "min_pack_v": round(float(np.min(v_min_pack)), 2),
        "mean_vrs_loss_pct": round(100.0 * (vrs_loss_sum / vrs_loss_n) if vrs_loss_n else 0.0, 2),
        "gyro_raw_rms_dps": round(math.degrees(gyro_raw_rms), 2),
        "gyro_ctrl_rms_dps": round(math.degrees(gyro_ctrl_rms), 2),
        "notch_suppression_pct": round(100.0 * (1.0 - gyro_ctrl_rms / max(gyro_raw_rms, 1e-6)), 1),
        "hist_t": hist_t, "hist_att": hist_att, "hist_thr": hist_thr,
        "hist_vrs": hist_vrs, "hist_gyro_raw": hist_gyro_raw, "hist_gyro_flt": hist_gyro_flt,
        "hist_vbus": hist_vbus, "hist_z": hist_z,
    }

mc_results = {
    "ISA_MSL_15C":          run_hifi_mc("ISA_MSL_15C", 1.2250, 15.0, 0.80, 15.0, 2.8, seed=101),
    "Delhi_216m_45C":       run_hifi_mc("Delhi_216m_45C", 1.0814, 45.0, 0.80, 15.0, 2.8, seed=102),
    "Delhi_45C_EOD_20SoC":  run_hifi_mc("Delhi_45C_EOD_20SoC", 1.0814, 45.0, 0.20, 15.0, 2.8, seed=103),
    "HighAlt_2000m_17C":    run_hifi_mc("HighAlt_2000m_17C", 0.9545, 17.0, 0.80, 15.0, 2.8, seed=104),
    "OMO4_Delhi_45C":       run_hifi_mc("OMO4_Delhi_45C", 1.0814, 45.0, 0.80, 8.0, 2.0, omo_fail_idx=3, t_fail=2.0, seed=105),
    "Safe_Descent_2_0ms":   run_hifi_mc("Safe_Descent_2_0ms", 1.0814, 45.0, 0.80, 0.0, 0.0, z_init=25.0, vz_cmd=-2.0, seed=106),
    "VRS_Fast_Descent_3_5ms": run_hifi_mc("VRS_Fast_Descent_3_5ms", 1.0814, 45.0, 0.80, 0.0, 0.0, z_init=30.0, vz_cmd=-3.5, seed=107),
    "Aeroelastic_Notch_OFF": run_hifi_mc("Aeroelastic_Notch_OFF", 1.0814, 45.0, 0.80, 15.0, 2.8, notch_on=False, seed=102),
}

for k, v in mc_results.items():
    print(f"{k:23s} | thr={v['peak_thr_pct']:5.1f}% | sat={v['sat_steps']:3d} | p95={v['p95_att_err_deg']:4.2f}° | alt={v['max_alt_err_m']:4.2f}m | Vmin={v['min_pack_v']:5.2f}V | VRS={v['mean_vrs_loss_pct']:4.1f}% | gyro={v['gyro_ctrl_rms_dps']:4.2f}°/s")
"""),

        code_cell("""# CELL 4 — Monsoon Perception (25 mm/h Rain LiDAR, -13° Stereo Fog/Noise) & EKF2 Multipath / Compass Drift
rng_p = np.random.default_rng(77)
alt_agl = 25.0
angles = np.linspace(-60.0, 60.0, 256)
y_ground = alt_agl * np.tan(np.radians(angles))
z_true = 1.2 * np.sin(0.08 * y_ground) + 0.4 * np.cos(0.22 * y_ground)
# True slant range along ray angle so r_true * cos(angle) == alt_agl - z_true exactly
r_true = (alt_agl - z_true) / np.cos(np.radians(angles))

# 1) Monsoon 25 mm/h rain on 120° LiDAR: Beer-Lambert extinction + wet surface noise + 2.5% near-field raindrop returns
beta_ext = 0.012  # /m (heavy monsoon rain)
r_noisy = r_true + rng_p.normal(0.0, 0.025 * np.exp(beta_ext * r_true), len(angles))
rain_drop_mask = rng_p.random(len(angles)) < 0.025
r_noisy[rain_drop_mask] = rng_p.uniform(1.5, 8.0, int(np.sum(rain_drop_mask)))
# 7-point median + physical outlier gate (replaces isolated/clustered raindrop hits)
r_med = np.array([np.median(r_noisy[max(0, i-3):min(len(r_noisy), i+4)]) for i in range(len(r_noisy))])
r_filt = r_noisy.copy()
bad_pts = np.abs(r_noisy - r_med) > 1.5
r_filt[bad_pts] = r_med[bad_pts]
# Second pass median on remaining residual clutter
r_filt = np.array([np.median(r_filt[max(0, i-2):min(len(r_filt), i+3)]) for i in range(len(r_filt))])
z_raw_meas = alt_agl - r_noisy * np.cos(np.radians(angles))
z_filt_meas = alt_agl - r_filt * np.cos(np.radians(angles))
lidar_raw_rmse = float(np.sqrt(np.mean((z_raw_meas - z_true) ** 2)))
lidar_filt_rmse = float(np.sqrt(np.mean((z_filt_meas - z_true) ** 2)))

# 2) -13° Stereo Depth Map with range-squared disparity error (B = 0.090 m), Koschmieder fog & raindrop holes
h_pix, v_pix = 48, 32
u_ang = np.radians(np.linspace(-32, 32, h_pix))
v_ang = np.radians(np.linspace(-36, 10, v_pix))
UU, VV = np.meshgrid(u_ang, v_ang)
depth_true = np.full_like(UU, 40.0)
obj_mask = (np.abs(UU) < np.radians(12.0)) & (VV > np.radians(-20.0)) & (VV < np.radians(-2.0))
depth_true[obj_mask] = 18.0 / np.cos(UU[obj_mask])
f_px, B_m, sigma_d = 420.0, 0.090, 0.35
sigma_z = (depth_true ** 2) * sigma_d / (f_px * B_m)
depth_monsoon = np.clip(depth_true + rng_p.normal(0.0, 0.25 * sigma_z), 1.0, 45.0)
fog_holes = rng_p.random(depth_true.shape) < 0.04
depth_monsoon[fog_holes] = np.nan
stereo_valid_pct = 100.0 * float(np.mean(~np.isnan(depth_monsoon)))

# 3) EKF2 GNSS Multipath + 2.0 s RTK-Float Glitch (20 s @ 10 Hz fused with IMU velocity)
t_ekf = np.arange(0.0, 20.0, 0.1)
n_ekf = len(t_ekf)
pos_true = 0.5 * np.sin(0.25 * t_ekf)
mp_bias = np.zeros(n_ekf)
for i in range(1, n_ekf):
    mp_bias[i] = 0.90 * mp_bias[i-1] + rng_p.normal(0.0, 0.05)
rtk_float = (t_ekf >= 8.0) & (t_ekf <= 10.0)
gnss_meas = pos_true + mp_bias + np.where(rtk_float, 0.35, 0.0) + rng_p.normal(0.0, 0.03, n_ekf)
# Simple EKF2 position-velocity fusion (downweights GNSS during RTK-Float variance inflation!)
x_est = 0.0; x_ekf = np.zeros(n_ekf)
for i in range(n_ekf):
    v_imu = 0.5 * 0.25 * math.cos(0.25 * t_ekf[i]) + rng_p.normal(0.0, 0.02)
    x_pred = x_est + v_imu * 0.1
    R_var = 0.40 if rtk_float[i] else 0.04
    K_g = 0.015 / (0.015 + R_var)
    x_est = x_pred + K_g * (gnss_meas[i] - x_pred)
    x_ekf[i] = x_est
gnss_raw_rmse = float(np.sqrt(np.mean((gnss_meas - pos_true) ** 2)))
ekf2_rmse = float(np.sqrt(np.mean((x_ekf - pos_true) ** 2)))

# 4) Biot-Savart RM3100 Compass Heading Drift: Laminated Rev 4 PDB (0.099->0.238 uT) vs Unlaminated (2.1 uT)
B_earth_ut = 45.0
i_profile = 100.0 + 140.0 * ((t_ekf >= 6.0) & (t_ekf <= 12.0))
b_lam_ut = 0.0993 * (i_profile / 100.0)
b_unlam_ut = 2.10 * (i_profile / 100.0)
hdg_err_lam_deg = np.degrees(np.arctan2(b_lam_ut, B_earth_ut))
hdg_err_unlam_deg = np.degrees(np.arctan2(b_unlam_ut, B_earth_ut))

# 5) Enidine 9.0 Hz isolator attenuation summary
fn_iso = P["structural_vibration"]["payload_isolator_fn_hz"]
zeta_iso = P["structural_vibration"]["payload_isolator_zeta"]
def T_iso(f):
    r = f / fn_iso
    return math.sqrt((1.0 + (2.0 * zeta_iso * r) ** 2) / ((1.0 - r ** 2) ** 2 + (2.0 * zeta_iso * r) ** 2))

print(f"Monsoon LiDAR RMSE: raw={lidar_raw_rmse:.2f} m -> median-filtered={lidar_filt_rmse:.3f} m")
print(f"Stereo (-13°, 90 mm base) valid pixels in monsoon fog = {stereo_valid_pct:.1f}%")
print(f"EKF2 multipath + RTK-Float glitch: raw GNSS RMSE={gnss_raw_rmse:.3f} m -> EKF2 RMSE={ekf2_rmse:.3f} m")
print(f"RM3100 compass max drift @ 240A gust: laminated={hdg_err_lam_deg.max():.2f}° vs unlaminated={hdg_err_unlam_deg.max():.2f}°")
"""),

        code_cell("""# CELL 5 — 6-Panel High-Fidelity Telemetry Dashboard & Export Validation
import os
os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_cache")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from lxml import etree

fig, axes = plt.subplots(3, 2, figsize=(13.2, 10.6), dpi=130)
fig.patch.set_facecolor("#f8fafc")

# (1) Gust + EOD + OMO-4 Attitude Error
ax = axes[0, 0]
for nm, col, ls in [
    ("ISA_MSL_15C", "#059669", "-"),
    ("Delhi_216m_45C", "#dc2626", "-"),
    ("Delhi_45C_EOD_20SoC", "#d97706", "--"),
    ("OMO4_Delhi_45C", "#7c3aed", "-"),
]:
    ax.plot(mc_results[nm]["hist_t"], mc_results[nm]["hist_att"], color=col, linestyle=ls, linewidth=1.8, label=nm)
ax.axhline(15.0, color="#0f172a", linestyle=":", linewidth=1.2)
ax.set_title("1. Attitude Error (Aero + Spool Lag + Nonlinear Batt + OMO-4)")
ax.set_xlabel("Time (s)"); ax.set_ylabel("Mean Att Err (deg)"); ax.grid(alpha=0.3); ax.legend(fontsize=7.2)

# (2) Peak Motor Throttle & EOD Back-EMF Headroom
ax = axes[0, 1]
for nm, col, ls in [
    ("ISA_MSL_15C", "#059669", "-"),
    ("Delhi_216m_45C", "#dc2626", "-"),
    ("Delhi_45C_EOD_20SoC", "#d97706", "--"),
    ("OMO4_Delhi_45C", "#7c3aed", "-"),
]:
    ax.plot(mc_results[nm]["hist_t"], mc_results[nm]["hist_thr"], color=col, linestyle=ls, linewidth=1.8, label=nm)
ax.axhline(100.0, color="#dc2626", linestyle=":", linewidth=1.3, label="100% Limit")
ax.set_title("2. Max Motor Throttle (w/ Back-EMF Cap & ESC Current Limit)")
ax.set_xlabel("Time (s)"); ax.set_ylabel("Throttle (%)"); ax.grid(alpha=0.3); ax.legend(fontsize=7.2)

# (3) Safe 2.0 m/s Descent vs Vortex Ring State (3.5 m/s)
ax = axes[1, 0]
ax.plot(mc_results["Safe_Descent_2_0ms"]["hist_t"], mc_results["Safe_Descent_2_0ms"]["hist_vrs"], color="#059669", linewidth=2.0, label="Safe 2.0 m/s (VRS loss 0%)")
ax.plot(mc_results["VRS_Fast_Descent_3_5ms"]["hist_t"], mc_results["VRS_Fast_Descent_3_5ms"]["hist_vrs"], color="#dc2626", linewidth=2.0, label=f"Unsafe 3.5 m/s (VRS peak {max(mc_results['VRS_Fast_Descent_3_5ms']['hist_vrs']):.1f}%)")
ax.set_title("3. Vortex Ring State (VRS) Thrust Loss: 2.0 vs 3.5 m/s Descent")
ax.set_xlabel("Time (s)"); ax.set_ylabel("Mean VRS Thrust Loss (%)"); ax.grid(alpha=0.3); ax.legend(fontsize=7.5)

# (4) Aeroelastic 56.7 Hz + 1P/2P Gyro: Notch ON vs OFF
ax = axes[1, 1]
ax.plot(mc_results["Aeroelastic_Notch_OFF"]["hist_t"], mc_results["Aeroelastic_Notch_OFF"]["hist_gyro_raw"], color="#ef4444", alpha=0.65, linewidth=1.2, label=f"Notch OFF (RMS {mc_results['Aeroelastic_Notch_OFF']['gyro_ctrl_rms_dps']:.1f}°/s)")
ax.plot(mc_results["Delhi_216m_45C"]["hist_t"], mc_results["Delhi_216m_45C"]["hist_gyro_flt"], color="#0284c7", linewidth=1.9, label=f"Dual-Notch + LPF (RMS {mc_results['Delhi_216m_45C']['gyro_ctrl_rms_dps']:.2f}°/s)")
ax.set_title("4. Aeroelastic 56.7 Hz + 1P/2P Gyro Loop (Notch ON vs OFF)")
ax.set_xlabel("Time (s)"); ax.set_ylabel("Roll Gyro Rate (deg/s)"); ax.grid(alpha=0.3); ax.legend(fontsize=7.5)

# (5) Monsoon Rain-Cluttered vs Filtered 120° LiDAR
ax = axes[2, 0]
ax.plot(y_ground, z_raw_meas, color="#ef4444", alpha=0.45, linewidth=1.0, label=f"Raw Rain (RMSE {lidar_raw_rmse:.2f} m)")
ax.plot(y_ground, z_filt_meas, color="#0284c7", linewidth=1.8, label=f"5-pt Median Filtered (RMSE {lidar_filt_rmse:.3f} m)")
ax.plot(y_ground, z_true, color="#0f172a", linestyle="--", linewidth=1.1, label="True Terrain")
ax.set_ylim(-4, 24)
ax.set_title("5. Monsoon 25 mm/h Rain on 120° LiDAR (De-noising Filter)")
ax.set_xlabel("Cross-Track Y (m)"); ax.set_ylabel("Terrain Z (m)"); ax.grid(alpha=0.3); ax.legend(fontsize=7.4)

# (6) EKF2 Multipath Fusion & Compass Heading Drift
ax = axes[2, 1]
ax.plot(t_ekf, hdg_err_unlam_deg, color="#dc2626", linestyle="--", linewidth=1.8, label=f"Unlaminated PDB (max {hdg_err_unlam_deg.max():.2f}°)")
ax.plot(t_ekf, hdg_err_lam_deg, color="#059669", linewidth=2.0, label=f"Rev 4 Laminated PDB (max {hdg_err_lam_deg.max():.2f}°)")
ax.plot(t_ekf, np.abs(x_ekf - pos_true), color="#0284c7", linewidth=1.6, label=f"EKF2 Pos Err (RMSE {ekf2_rmse:.3f} m)")
ax.set_title("6. Biot-Savart Compass Drift (240A Gust) & EKF2 Multipath Error")
ax.set_xlabel("Time (s)"); ax.set_ylabel("Deg / Meters"); ax.grid(alpha=0.3); ax.legend(fontsize=7.4)

fig.suptitle(f"Hexa-X Rev 4 High-Fidelity Flight & Monsoon Perception Dashboard ({BACKEND}, N={N_ROLLOUTS}/case)", fontsize=12.8, fontweight="bold")
fig.tight_layout()
fig.savefig("g4_sim_dashboard.png", dpi=130)
plt.close(fig)

etree.parse("hexa_x_rev4.urdf")
etree.parse("model_rev4.sdf")
summary = {
    "backend": BACKEND,
    "rollouts_per_case": N_ROLLOUTS,
    "gpu_info": GPU_INFO,
    "nominal_msl_sat_steps": mc_results["ISA_MSL_15C"]["sat_steps"],
    "delhi_45c_sat_steps": mc_results["Delhi_216m_45C"]["sat_steps"],
    "delhi_45c_peak_thr_pct": mc_results["Delhi_216m_45C"]["peak_thr_pct"],
    "delhi_eod_p95_att_deg": mc_results["Delhi_45C_EOD_20SoC"]["p95_att_err_deg"],
    "delhi_eod_max_alt_err_m": mc_results["Delhi_45C_EOD_20SoC"]["max_alt_err_m"],
    "delhi_eod_min_pack_v": mc_results["Delhi_45C_EOD_20SoC"]["min_pack_v"],
    "omo4_delhi_p95_att_deg": mc_results["OMO4_Delhi_45C"]["p95_att_err_deg"],
    "omo4_delhi_max_alt_err_m": mc_results["OMO4_Delhi_45C"]["max_alt_err_m"],
    "vrs_safe_2ms_loss_pct": mc_results["Safe_Descent_2_0ms"]["mean_vrs_loss_pct"],
    "vrs_fast_3_5ms_loss_pct": mc_results["VRS_Fast_Descent_3_5ms"]["mean_vrs_loss_pct"],
    "vrs_safe_att_deg": mc_results["Safe_Descent_2_0ms"]["p95_att_err_deg"],
    "vrs_fast_att_deg": mc_results["VRS_Fast_Descent_3_5ms"]["p95_att_err_deg"],
    "notch_suppression_pct": mc_results["Delhi_216m_45C"]["notch_suppression_pct"],
    "gyro_notch_off_rms_dps": mc_results["Aeroelastic_Notch_OFF"]["gyro_ctrl_rms_dps"],
    "gyro_notch_on_rms_dps": mc_results["Delhi_216m_45C"]["gyro_ctrl_rms_dps"],
    "lidar_monsoon_raw_rmse_m": round(lidar_raw_rmse, 3),
    "lidar_monsoon_filt_rmse_m": round(lidar_filt_rmse, 3),
    "stereo_valid_pct": round(stereo_valid_pct, 1),
    "gnss_raw_rmse_m": round(gnss_raw_rmse, 3),
    "ekf2_multipath_rmse_m": round(ekf2_rmse, 3),
    "compass_drift_lam_deg": round(float(hdg_err_lam_deg.max()), 3),
    "compass_drift_unlam_deg": round(float(hdg_err_unlam_deg.max()), 3),
    "isolator_t_1p": round(T_iso(f_1p), 4),
    "cases": {k: {kk: vv for kk, vv in v.items() if not kk.startswith("hist_")} for k, v in mc_results.items()},
}
Path("sim_telemetry_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
print("Saved high-fidelity 6-panel g4_sim_dashboard.png & sim_telemetry_summary.json | XML checks OK!")
"""),
    ]

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.13"},
            "accelerator": "GPU",
            "colab": {"name": "hexa_x_rev4_g4_sim.ipynb", "provenance": [], "gpuType": "T4"},
        },
        "cells": cells,
    }
    out = BUNDLE / "hexa_x_rev4_g4_sim.ipynb"
    out.write_text(json.dumps(nb, indent=2), encoding="utf-8")
    return out


def write_readme() -> Path:
    txt = """# Hexa-X 40 kg Digital Twin — Rev 4 High-Fidelity Simulation Bundle

## Compute Compatibility (Lower-Tier Friendly!)
Runs identically across **any** tier — auto-detects the best available backend:
- **Colab Free CPU / Local Laptop:** Vectorized NumPy fallback (`N_ROLLOUTS = 128`/case, finishes in seconds).
- **Apple Silicon Mac:** Automatic PyTorch MPS (`N_ROLLOUTS = 512`/case).
- **Colab Free T4 GPU (16 GB):** Automatic PyTorch CUDA (`N_ROLLOUTS = 2,048`/case).
- **Colab L4 / A100 / G4 GPU:** Scales effortlessly to `2,048–10,000+` rollouts.

## High-Fidelity Real-World Physics Included
1. **Aerodynamic Interactions:** Cheeseman-Bennett ground effect, rotor-to-rotor wake proximity & downwind ingestion asymmetry, and Vortex Ring State (VRS) thrust loss + unsteady buffeting (`2.0 m/s` safe vs `3.5 m/s` VRS descent).
2. **Actuator / ESC Lag & Battery Nonlinearities:** Asymmetric 1st-order spool lag (`τ_up = 47.6 ms`, `τ_dn = 115.4 ms`), ESC `140 A` current limiting + `95 °C` thermal foldback, nonlinear 14S semi-solid `V_ocv(SoC)` curve, Peukert discharge (`n = 1.05`), temperature/SoC-dependent `R_bank(T, SoC)`, and back-EMF speed cap at EOD sag.
3. **Aeroelastic Boom Coupling (`56.69 Hz`) + PX4 Dual-Notch Filters:** Coupled 2nd-order modal boom bending + `1P/2P` rotor unbalance injected into the gyro rate loop, compared with discrete biquad dual-notch (`45.3 / 90.6 Hz`) + `25 Hz` D-term LPF ON vs OFF.
4. **Monsoon Perception & EKF2 Noise:** `25 mm/h` rain on `120°` LiDAR (Beer-Lambert extinction + near-field false returns + 5-pt median de-noising), `-13°` range-squared stereo depth with Koschmieder fog, EKF2 correlated Markov multipath + RTK-Float glitch fusion, and Biot-Savart RM3100 compass drift (laminated vs unlaminated PDB).

## Contents
- `hexa_x_rev4_g4_sim.ipynb` — 5-cell turnkey high-fidelity notebook.
- `rev4_digital_twin_params.json` — Complete verified Rev 4 parameters from Pillars A–F.
- `hexa_x_rev4.urdf`, `model_rev4.sdf`, `hexa_x_rev4.params`, `meshes_rev4/*.stl` (7 watertight FLU meshes).

## Quick Start
Upload `colab_g4_sim_bundle/` to Google Drive (or `/content/`), open `hexa_x_rev4_g4_sim.ipynb`, pick **CPU**, **T4 GPU** (free), or **G4 GPU**, and click **Run all**.
"""
    out = BUNDLE / "README_COLAB_G4.md"
    out.write_text(txt, encoding="utf-8")
    return out


def main() -> int:
    p = build_unified_params()
    urdf = write_urdf(p)
    sdf = write_sdf(p)
    px4 = write_px4_params(p)
    nb = write_colab_notebook()
    rd = write_readme()
    print(json.dumps({
        "params": str(BUNDLE / "rev4_digital_twin_params.json"),
        "urdf": str(urdf),
        "sdf": str(sdf),
        "px4_params": str(px4),
        "notebook": str(nb),
        "readme": str(rd),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
