import argparse, os, pathlib, sys
os.environ["OPENCV_IO_ENABLE_OPENEXR"] = "1"
os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
p = argparse.ArgumentParser()
p.add_argument("images", nargs="+")
p.add_argument("--faces", type=int, default=200000)
p.add_argument("--texture", type=int, default=2048)
a = p.parse_args()
sys.path.insert(0, "/content/TRELLIS.2")
from PIL import Image
import o_voxel
from trellis2.pipelines import Trellis2ImageTo3DPipeline
pipe = Trellis2ImageTo3DPipeline.from_pretrained("microsoft/TRELLIS.2-4B")
pipe.cuda()
for f in a.images:
    m = pipe.run(Image.open(f))[0]
    m.simplify(16777216)
    glb = o_voxel.postprocess.to_glb(
        vertices=m.vertices, faces=m.faces, attr_volume=m.attrs, coords=m.coords, attr_layout=m.layout,
        voxel_size=m.voxel_size, aabb=[[-.5, -.5, -.5], [.5, .5, .5]], decimation_target=a.faces,
        texture_size=a.texture, remesh=True, remesh_band=1, remesh_project=0, verbose=True)
    out = pathlib.Path(os.environ["OUT"], pathlib.Path(f).stem + ".glb")
    glb.export(str(out), extension_webp=False)
    print(out, flush=True)
