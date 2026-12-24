#!/usr/bin/env python3
"""Local stand-in for the colab CLI: 'VMs' are entries in a JSON file, code runs on this machine.
Faults are switched on with FAKE_* variables."""
import json, os, pathlib, shutil, subprocess, sys
D = pathlib.Path(os.environ["FAKE_DIR"])
F = D / "vms.json"
vms = json.loads(F.read_text()) if F.exists() else {}
cmd, args = sys.argv[1], sys.argv[2:]
opt = lambda k: args[args.index(k) + 1] if k in args else None
save = lambda: F.write_text(json.dumps(vms))
name = opt("-s")
RATE = {"T4": 1.2, "L4": 1.8, None: 0.1}


def once(flag):
    """True the first N times, N being the value of the variable."""
    n = int(os.environ.get(flag, 0))
    c = D / flag
    used = int(c.read_text()) if c.exists() else 0
    c.write_text(str(used + 1))
    return used < n


def fail(m):
    sys.exit(f"[colab] {m}")


with open(D / "calls.log", "a") as f:
    f.write(f"{cmd} {' '.join(args)}\n")
if cmd == "usage":
    print(f"Current balance: {os.environ.get('FAKE_BALANCE', '200.00')} compute units\n"
          f"Usage rate: {sum(RATE.get(v['gpu'], 9) for v in vms.values()):.2f}/hr\nActive assignments: {len(vms)}")
elif cmd == "sessions":
    for e, v in vms.items():
        print(f"[{v['name']}] {e} | Hardware: {v['gpu']} | Shape: STANDARD | Variant: GPU")
elif cmd == "new":
    gpu = opt("--gpu")
    if gpu in os.environ.get("FAKE_NO_GPU", "").split(","):
        fail("Backend rejected accelerator")
    ghost = once("FAKE_GHOST")
    vms[f"gpu-{gpu}-{len(vms)}x"] = {"name": "?" if ghost else name, "gpu": gpu}
    save()
    if ghost:
        fail("Allocation request timed out")
elif cmd == "stop":
    if once("FAKE_STOP_FAIL"):
        fail("HTTP 503")
    vms = {e: v for e, v in vms.items() if name not in (e, v["name"])}
    save()
else:
    if name not in [v["name"] for v in vms.values()]:
        fail("Session not found")
    if cmd == "exec":
        code = sys.stdin.read()
        if os.environ.get("FAKE_DEAD_ON") and os.environ["FAKE_DEAD_ON"] in code:
            fail("connection lost")
        sys.exit(subprocess.run([sys.executable, "-c", code]).returncode)
    if cmd == "upload":
        shutil.copy(args[2], args[3])
    if cmd == "download":
        shutil.copy(args[2], args[3])
        if once("FAKE_CORRUPT"):
            open(args[3], "ab").write(b"x")
