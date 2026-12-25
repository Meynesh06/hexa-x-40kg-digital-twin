# Hexa-X 40 kg Digital Twin — Rev 4 High-Fidelity Simulation Bundle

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
