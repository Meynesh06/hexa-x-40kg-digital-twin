# OpenFOAM Rotor MRF → cyclicAMI Case (Rev 4 `30×10.5` Blade)
Local Docker/OpenFOAM is unavailable in this sandbox; run on any Linux/Docker OpenFOAM v2312+ host:
```bash
cp ../../../colab_g4_sim_bundle/meshes_rev4/prop_30in_ccw_rev4.stl constant/triSurface/
blockMesh && snappyHexMesh -overwrite && simpleFoam
```
