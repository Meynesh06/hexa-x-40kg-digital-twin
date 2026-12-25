# OpenFOAM Fairing Virtual Wind Tunnel (Rev 4 E-Glass Fairing @ 35 m/s)
```bash
cp ../../../colab_g4_sim_bundle/meshes_rev4/fairing_rev4.stl constant/triSurface/
blockMesh && snappyHexMesh -overwrite && simpleFoam
```
