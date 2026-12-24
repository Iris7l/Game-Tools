import os, pathlib, sys
import cv2, numpy as np, onnxruntime
from rtmlib import Wholebody3d
if "CUDAExecutionProvider" not in onnxruntime.get_available_providers():
    sys.exit("onnxruntime cannot see the GPU")
model = Wholebody3d(mode="balanced", backend="onnxruntime", device="cuda")
for f in sys.argv[1:]:
    cap = cv2.VideoCapture(f)
    fps, k3, k2, sc = cap.get(cv2.CAP_PROP_FPS), [], [], []
    while (r := cap.read())[0]:
        kp3d, scores, _, kp2d = model(r[1])
        ok = len(kp3d) > 0
        i = int(np.argmax(scores.mean(axis=1))) if ok else 0  # the most clearly visible person
        for lst, v, d in ((k3, kp3d, 3), (k2, kp2d, 2)):
            lst.append(v[i] if ok else np.full((133, d), np.nan))
        sc.append(scores[i] if ok else np.zeros(133))
    if not k3:
        sys.exit(f"no frames could be read from {f}")
    out = pathlib.Path(os.environ["OUT"], pathlib.Path(f).stem + ".npz")
    np.savez_compressed(out, fps=fps, xyz=np.array(k3), xy=np.array(k2), score=np.array(sc))
    print(out, len(k3), "frames", flush=True)
