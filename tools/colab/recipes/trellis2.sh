# TRELLIS.2 image -> textured GLB.   python $RECIPES/trellis2_run.py image.png [more.png]
# The project asks for at least 24 GB. A Colab L4 shows about 22 GB, so this needs A100 or G4,
# which are premium: try Tripo first and ask the user before running it.
# min_vram: 24
if [ ! -d /content/TRELLIS.2 ]; then
  git clone -q --depth 1 --recursive https://github.com/microsoft/TRELLIS.2 /content/TRELLIS.2
fi
cd /content/TRELLIS.2
set +e; . ./setup.sh --basic --flash-attn --nvdiffrast --nvdiffrec --cumesh --o-voxel --flexgemm; set -e
cd - >/dev/null
recipe_default() { python "$RECIPES/trellis2_run.py" --help; }
