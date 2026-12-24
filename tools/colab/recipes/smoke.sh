# Smallest GPU check, installs nothing.
# min_vram: 0
recipe_default() {
  nvidia-smi
  python3 - <<'PY'
import json, os, time, torch
x = torch.randn(4096, 4096, device="cuda"); t = time.time(); (x @ x).sum().item()
r = {"gpu": torch.cuda.get_device_name(0), "torch": torch.__version__, "matmul_s": round(time.time() - t, 3)}
json.dump(r, open(os.environ["OUT"] + "/smoke.json", "w")); print(r)
PY
}
