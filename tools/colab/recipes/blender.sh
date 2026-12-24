# Blender Cycles on the GPU.  blender_render scene.blend FIRST LAST [CUDA|OPTIX]
# min_vram: 8
BLENDER_VERSION=${BLENDER_VERSION:-4.5.3}
if [ ! -x /content/blender/blender ]; then
  (apt-get -qq update && apt-get -qq install -y xz-utils libxi6 libxxf86vm1 libxfixes3 libxrender1 libgl1 libegl1 libxkbcommon0 libsm6) >/dev/null
  curl -fsSL "https://download.blender.org/release/Blender${BLENDER_VERSION%.*}/blender-${BLENDER_VERSION}-linux-x64.tar.xz" -o /tmp/b.tar.xz
  mkdir -p /content/blender && tar xf /tmp/b.tar.xz -C /content/blender --strip-components=1 && rm /tmp/b.tar.xz
fi
export PATH=/content/blender:$PATH
# Frames go to $OUT one by one, so an interrupted animation keeps every finished frame.
blender_render() {
  blender -b "$1" -E CYCLES -o "$OUT/frame_####" -F PNG -x 1 -s "$2" -e "$3" -a -- --cycles-device "${4:-OPTIX}"
}
recipe_default() { blender --version; }
