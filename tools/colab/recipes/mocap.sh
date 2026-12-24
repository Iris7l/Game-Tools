# Whole-body 3D keypoints (body, hands, face) from a video.  python $RECIPES/mocap_run.py clip.mp4
# Gives keypoints per frame as .npz, not a rigged animation. MediaPipe on the CPU is free: try it first.
# min_vram: 8
pip install -q rtmlib onnxruntime-gpu opencv-python-headless
recipe_default() { python -c 'import onnxruntime as o; print(o.get_available_providers())'; }
