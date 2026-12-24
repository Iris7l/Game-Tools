"""Start ComfyUI, queue API-format workflows, wait for them, stop it. Results go straight to $OUT."""
import argparse, json, os, random, subprocess, sys, time, urllib.error, urllib.request

p = argparse.ArgumentParser()
p.add_argument("workflow", nargs="*")
p.add_argument("--set", action="append", default=[], help="NODE.INPUT=VALUE")
p.add_argument("--count", type=int, default=1, help="runs per workflow, each with new seeds")
p.add_argument("--check", action="store_true")
a = p.parse_args()
BASE = "http://127.0.0.1:8188"


def call(path, body=None):
    req = urllib.request.Request(BASE + path, json.dumps(body).encode() if body else None,
                                 {"Content-Type": "application/json"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        sys.exit(f"ComfyUI rejected the workflow: {e.read().decode()[:2000]}")


srv = subprocess.Popen([sys.executable, "main.py", "--listen", "127.0.0.1", "--port", "8188",
                        "--output-directory", os.environ["OUT"], "--input-directory", os.getcwd()],
                       cwd="/content/ComfyUI")
try:
    for _ in range(120):
        try:
            stats = call("/system_stats")
            break
        except (urllib.error.URLError, ConnectionError):
            if srv.poll() is not None:
                sys.exit("ComfyUI did not start")
            time.sleep(2)
    else:
        sys.exit("ComfyUI did not answer in 4 minutes")
    print("ComfyUI", stats["system"].get("comfyui_version"), [d["name"] for d in stats["devices"]], flush=True)
    for wf in a.workflow:
        for n in range(a.count):
            g = json.load(open(wf))
            for s in a.set:
                key, value = s.split("=", 1)
                node, field = key.split(".", 1)
                old = g[node]["inputs"][field]
                g[node]["inputs"][field] = type(old)(value) if isinstance(old, (int, float)) else value
            if n:
                for node in g.values():
                    for k in ("seed", "noise_seed"):
                        if isinstance(node["inputs"].get(k), int):
                            node["inputs"][k] = random.getrandbits(48)
            pid = call("/prompt", {"prompt": g})["prompt_id"]
            while not (h := call(f"/history/{pid}")):
                if srv.poll() is not None:
                    sys.exit("ComfyUI crashed, probably out of memory")
                time.sleep(2)
            st = h[pid]["status"]
            if st["status_str"] != "success":
                sys.exit(f"workflow failed: {json.dumps(st)[-2000:]}")
            print("done", wf, n + 1, flush=True)
finally:
    srv.terminate()
