#!/usr/bin/env python3
"""Run one GPU job on Google Colab and always release the GPU afterwards.

  colab_job.py run NAME --recipe blender --upload scene.blend \\
      --cmd 'blender_render scene.blend 1 1' --max-units 1 --max-minutes 30
  colab_job.py status | usage | rescue NAME | cleanup

What `run` does: check the balance, take the cheapest GPU with enough memory, upload, install the
recipe, run the command detached on the VM, follow its log, copy new files from $OUT every few
minutes, then copy the rest and release the VM. Errors, Ctrl-C and SIGTERM take the same exit path.
If this process is killed outright, `rescue NAME` saves the results and releases the VM; a watchdog
on the VM also tries to release it when the job has ended and nobody has been in touch for 20 minutes.

It only spends compute units the account already has. It never opens `colab pay`.
"""
import argparse, base64, fcntl, hashlib, json, os, pathlib, re, shlex, signal, subprocess, sys, tarfile
import tempfile, time

HERE = pathlib.Path(__file__).resolve().parent
RECIPES = HERE / "recipes"
STATE = pathlib.Path(os.environ.get("COLAB_JOBS_STATE", pathlib.Path.home() / ".local/state/colab-jobs"))
COLAB = os.environ.get("COLAB_BIN", "colab")
# (name, usable GB, compute units per hour). Google publishes no rate table: T4 was measured
# here on 2026-12-24, the rest are third-party figures. They only decide the order. The real rate is read after allocation.
GPUS = [("T4", 15, 1.32), ("L4", 22, 1.8), ("A100", 40, 5.4), ("G4", 95, 8.8), ("H100", 80, 15.0)]
PREMIUM = {"A100", "G4", "H100"}
JOB = os.environ.get("COLAB_JOB_REMOTE", "/content/job")
PART = 24 * 1024 * 1024
MARK = "@@JOB@@"


class JobError(Exception):
    pass


class Stop(BaseException):
    """Raised by SIGINT/SIGTERM/SIGHUP so that cleanup runs."""


def log(msg):
    print(f"[job {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def colab(*args, stdin=None, timeout=300, check=True):
    # Own process group: Ctrl-C reaches this script only, never a half-finished colab call.
    try:
        p = subprocess.run([COLAB, *map(str, args)], input=stdin, stdin=None if stdin else subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=timeout, start_new_session=True)
    except subprocess.TimeoutExpired:
        raise JobError(f"colab {args[0]} timed out after {timeout}s") from None
    except FileNotFoundError:
        raise JobError("colab CLI missing: run tools/setup.sh") from None
    if "Enter the authorization code" in p.stdout + p.stderr:
        raise JobError("not signed in to Colab: see 'Colab sign-in' in tools/README.md")
    if check and p.returncode:
        raise JobError(f"colab {args[0]} failed: {(p.stderr + p.stdout)[-800:].strip()}")
    return p


def usage():
    out = colab("usage", timeout=90).stdout
    m = re.search(r"balance:\s*([\d.]+).*?rate:\s*([\d.]+)", out, re.S)
    if not m:
        raise JobError(f"cannot read colab usage: {out[-300:]}")
    return float(m[1]), float(m[2])


def sessions():
    """{endpoint: local name or '?'}"""
    return {m[2]: m[1] for m in re.finditer(r"^\[([^\]]+)\] (\S+) \|", colab("sessions", timeout=90).stdout, re.M)}


def remote(name, code, timeout=180, **values):
    """Run Python on the VM and return the JSON value it assigns to `result`."""
    head = "".join(f"{k} = {v!r}\n" for k, v in {"JOB": JOB, **values}.items())
    src = ("def _job():\n    import json, os, subprocess, sys, time, glob, hashlib, shutil, tarfile\n"
           + "".join("    " + ln + "\n" for ln in code.strip("\n").splitlines()) + "    return result\n"
           + f"import json as _j\nprint({MARK!r} + _j.dumps(_job()) + {MARK!r}, flush=True)\n")
    out = colab("exec", "-s", name, "--timeout", timeout, stdin=head + src, timeout=timeout + 90).stdout
    parts = out.split(MARK)
    if len(parts) < 3:
        raise JobError(f"no answer from the VM: {out[-500:]}")
    return json.loads(parts[1])


def retry(fn, tries=3, wait=10):
    for i in range(tries):
        try:
            return fn()
        except JobError as e:
            if i == tries - 1:
                raise
            log(f"retrying after: {str(e)[:200]}")
            time.sleep(wait * (i + 1))


def recipe_meta(name):
    f = RECIPES / f"{name}.sh"
    if not f.exists():
        raise JobError(f"unknown recipe {name}; have: {', '.join(p.stem for p in sorted(RECIPES.glob('*.sh')))}")
    return dict(re.findall(r"^# (min_vram|high_mem): *(\S+)", f.read_text(), re.M))


def candidates(need, only, allow_premium):
    if only and only != "auto":
        want = only.upper()
        if want == "NONE":
            return [(None, 0, 0.1)]
        hit = [g for g in GPUS if g[0] == want]
        if not hit:
            raise JobError(f"--gpu must be auto, none or one of {[g[0] for g in GPUS]}")
        if hit[0][1] < need:
            raise JobError(f"{want} has {hit[0][1]} GB, the job needs {need} GB")
    else:
        hit = sorted((g for g in GPUS if g[1] >= need), key=lambda g: g[2])
    if not allow_premium:
        blocked = [g[0] for g in hit if g[0] in PREMIUM]
        hit = [g for g in hit if g[0] not in PREMIUM]
        if not hit:
            raise JobError(f"needs {need} GB, i.e. {blocked}. Ask the user, then add --allow-premium")
    return hit


# ---------------------------------------------------------------- state

def state_path(name):
    return STATE / f"{name}.json"


def save_state(st):
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = state_path(st["name"]).with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1))
    tmp.replace(state_path(st["name"]))


# ---------------------------------------------------------------- VM lifecycle

def allocate(st, options, high_mem):
    for gpu, _, _ in options:
        before = set(sessions())
        log(f"requesting {gpu or 'CPU'}")
        st["phase"] = "allocating"
        save_state(st)
        args = ["new", "-s", st["name"]] + (["--gpu", gpu] if gpu else []) + (["--high-mem"] if high_mem else [])
        try:
            colab(*args, timeout=420)
            ok = True
        except JobError as e:
            ok = False
            log(f"{gpu} not available: {str(e)[:300]}")
        # A request that failed or timed out here may still have created a VM on the server.
        new = {e: n for e, n in retry(sessions).items() if e not in before}
        mine = [e for e, n in new.items() if n == st["name"]]
        if ok and mine:
            st.update(gpu=gpu or "CPU", endpoint=mine[0], phase="allocated")
            save_state(st)
            return
        for e in new:
            log(f"releasing a VM left over from the failed request: {e}")
            colab("stop", "-s", e, check=False)
    raise JobError("no suitable GPU is free now; try later. A dearer one needs --allow-premium and the user's yes")


def release(st):
    """Release the VM and confirm it on the server."""
    for i in range(5):
        try:
            for target in (st["name"], st.get("endpoint")):
                if not target:
                    continue
                colab("stop", "-s", target, check=False, timeout=120)
                live = sessions()
                if st.get("endpoint") not in live and st["name"] not in live.values():
                    st["phase"] = "released"
                    save_state(st)
                    log("GPU released (confirmed with colab sessions)")
                    return True
        except JobError as e:
            log(f"release attempt {i + 1}: {str(e)[:200]}")
        time.sleep(5 * (i + 1))
    log(f"!!! COULD NOT CONFIRM THE RELEASE of {st['name']}. Run: colab_job.py cleanup")
    return False


# ---------------------------------------------------------------- transfers

def upload(st, paths, main_sh):
    with tempfile.TemporaryDirectory() as td:
        tgz = pathlib.Path(td, "in.tgz")
        with tarfile.open(tgz, "w:gz", compresslevel=1) as t:
            for p in paths:
                p = pathlib.Path(p).resolve()
                t.add(p, arcname=p.name)
            for f in RECIPES.iterdir():
                if f.is_file():
                    t.add(f, arcname=f"_recipes/{f.name}")
            m = pathlib.Path(td, "main.sh")
            m.write_text(main_sh)
            t.add(m, arcname="_main.sh")
        data = tgz.read_bytes()
        log(f"uploading {len(data) / 1e6:.1f} MB")
        retry(lambda: remote(st["name"], """
for d in ("in", "out", "xfer"):
    os.makedirs(f"{JOB}/{d}", exist_ok=True)
result = 1"""))
        n = 0
        for n, off in enumerate(range(0, len(data), PART)):
            part = pathlib.Path(td, "part")
            part.write_bytes(data[off:off + PART])
            retry(lambda: colab("upload", "-s", st["name"], part, f"{JOB}/xfer/in.{n:04d}", timeout=900))
        retry(lambda: remote(st["name"], """
h = hashlib.sha256()
with open(f"{JOB}/xfer/in.tgz", "wb") as w:
    for i in range(N):
        b = open(f"{JOB}/xfer/in.{i:04d}", "rb").read()
        h.update(b); w.write(b)
assert h.hexdigest() == SHA, "upload checksum mismatch"
with tarfile.open(f"{JOB}/xfer/in.tgz") as t:
    t.extractall(f"{JOB}/in", filter="data")
shutil.rmtree(f"{JOB}/xfer"); os.makedirs(f"{JOB}/xfer")
result = 1""", N=n + 1, SHA=hashlib.sha256(data).hexdigest(), timeout=600))


def sync(st, final=False):
    """Copy files under $OUT that are new or changed since the last sync, plus the log."""
    files = remote(st["name"], """
result = {}
for root, _, names in os.walk(f"{JOB}/out"):
    for n in names:
        p = os.path.join(root, n)
        s = os.stat(p)
        if FINAL or time.time() - s.st_mtime > 5:
            result[os.path.relpath(p, f"{JOB}/out")] = [s.st_size, s.st_mtime_ns]
""", FINAL=final)
    todo = sorted((f for f, sig in files.items() if st["synced"].get(f) != sig), key=lambda f: files[f][0])
    dest = pathlib.Path(st["dest"])
    dest.mkdir(parents=True, exist_ok=True)
    # Small groups: a transfer that breaks loses one group, not everything.
    while todo:
        group, size = [], 0
        while todo and (not group or size + files[todo[0]][0] <= PART * 4) and len(group) < 500:
            size += files[todo[0]][0]
            group.append(todo.pop(0))
        fetch(st, group, dest)
        st["synced"].update({f: files[f] for f in group})
        save_state(st)
        log(f"saved {len(group)} file(s), {size / 1e6:.1f} MB -> {dest}")


def fetch(st, group, dest):
    # The list goes base64 encoded: IPython must never expand characters in file names.
    listing = base64.b64encode(json.dumps(group).encode()).decode()
    sums = retry(lambda: remote(st["name"], """
import base64
shutil.rmtree(f"{JOB}/xfer", ignore_errors=True); os.makedirs(f"{JOB}/xfer")
with tarfile.open(f"{JOB}/xfer/o.tar", "w") as t:
    for f in json.loads(base64.b64decode(LIST)):
        t.add(f"{JOB}/out/{f}", arcname=f)
result = []
with open(f"{JOB}/xfer/o.tar", "rb") as r:
    while b := r.read(PART):
        open(f"{JOB}/xfer/o.{len(result):04d}", "wb").write(b)
        result.append(hashlib.sha256(b).hexdigest())
os.remove(f"{JOB}/xfer/o.tar")
""", LIST=listing, PART=PART, timeout=900))
    with tempfile.TemporaryDirectory(dir=dest) as td:
        tar = pathlib.Path(td, "o.tar")
        with open(tar, "wb") as w:
            for i, want in enumerate(sums):
                part = pathlib.Path(td, "part")

                def get():
                    colab("download", "-s", st["name"], f"{JOB}/xfer/o.{i:04d}", part, timeout=900)
                    if hashlib.sha256(part.read_bytes()).hexdigest() != want:
                        raise JobError("download checksum mismatch")
                retry(get)
                w.write(part.read_bytes())
        with tarfile.open(tar) as t:
            t.extractall(dest, filter="data")


# ---------------------------------------------------------------- job

WATCHDOG = """import os, sys, time
job, grace = sys.argv[1], int(sys.argv[2])
while True:
    time.sleep(min(30, grace))
    idle = time.time() - os.stat(job + "/heartbeat").st_mtime
    if os.path.exists(job + "/exit_code") and idle > grace:
        from google.colab import runtime
        runtime.unassign()
        break
"""

# Files are passed in as values: remote() indents this code, which would break text written inline.
LAUNCH = """
open(f"{JOB}/heartbeat", "w").close()
open(f"{JOB}/launch.sh", "w").write(SCRIPT)
open(f"{JOB}/dog.py", "w").write(DOG)
quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, start_new_session=True)
subprocess.Popen(["bash", f"{JOB}/launch.sh"], stderr=subprocess.DEVNULL, **quiet)
dog = subprocess.Popen([sys.executable, f"{JOB}/dog.py", JOB, str(GRACE)],
                       stderr=open(f"{JOB}/dog.log", "w"), **quiet)
time.sleep(1)
assert dog.poll() is None, "the watchdog did not start"
result = 1
"""


def launch_script(seconds):
    return f"""cd {JOB}/in
export OUT={JOB}/out RECIPES={JOB}/in/_recipes PYTHONUNBUFFERED=1
timeout --signal=TERM --kill-after=60 {seconds} bash _main.sh > {JOB}/log.txt 2>&1
echo $? > {JOB}/exit.tmp; mv {JOB}/exit.tmp {JOB}/exit_code
"""


POLL = '''
os.utime(f"{JOB}/heartbeat")
text = b""
if os.path.exists(f"{JOB}/log.txt"):
    with open(f"{JOB}/log.txt", "rb") as f:
        f.seek(OFFSET); text = f.read(60000)
code = open(f"{JOB}/exit_code").read().strip() if os.path.exists(f"{JOB}/exit_code") else None
result = [len(text), text.decode(errors="replace"), code]
'''


def follow(st, args):
    offset, last_sync, bad = 0, time.time(), 0
    logfile = open(pathlib.Path(st["dest"]) / "job.log", "w")
    hard_end = time.time() + args.max_minutes * 60 + 300
    while True:
        try:
            n, text, code = remote(st["name"], POLL, OFFSET=offset, timeout=60)
            bad = 0
        except JobError as e:
            bad += 1
            log(f"lost contact ({bad}/8): {str(e)[:200]}")
            if bad >= 8 or time.time() > hard_end:
                raise JobError("the VM stopped answering") from None
            time.sleep(min(15 * bad, 60))
            continue
        offset += n
        logfile.write(text)
        logfile.flush()
        sys.stdout.write(text)
        sys.stdout.flush()
        if n == 60000:
            continue
        if code is not None:
            return int(code)
        if time.time() > hard_end:
            raise JobError("time limit reached and the job did not stop by itself")
        if time.time() - last_sync > args.sync_every:
            try:
                sync(st)
            except JobError as e:
                log(f"periodic save failed, will try again: {str(e)[:200]}")
            last_sync = time.time()
        time.sleep(args.poll)


def finish(st):
    """Save first, then release. Release happens even if saving fails."""
    saved = True
    if st.get("phase") in ("running", "stopping"):
        try:
            st["phase"] = "stopping"
            save_state(st)
            retry(lambda: sync(st, final=True), tries=4, wait=10)
        except (JobError, OSError, tarfile.TarError) as e:
            saved = False
            log(f"!!! FINAL SAVE FAILED: {e}. Files saved earlier are in {st['dest']}")
    released = release(st) if st.get("phase") != "new" else True
    return saved, released


def run(a):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", a.name):
        raise JobError("NAME: lowercase letters, digits and dashes")
    meta = recipe_meta(a.recipe)
    need = a.min_vram if a.min_vram is not None else float(meta.get("min_vram", 0))
    options = candidates(need, a.gpu, a.allow_premium)
    for p in a.upload:
        if not os.path.exists(p):
            raise JobError(f"not found: {p}")
    STATE.mkdir(parents=True, exist_ok=True)
    lock = open(STATE / f"{a.name}.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise JobError(f"{a.name} is already running") from None
    if a.name in sessions().values():
        raise JobError(f"a VM named {a.name} exists: run `rescue {a.name}` first")
    balance, base_rate = usage()
    hours = a.max_minutes / 60
    worst = max(g[2] for g in options) * hours
    log(f"balance {balance:.2f} units; {'/'.join(str(g[0] or 'CPU') for g in options)}, "
        f"at most about {worst:.2f} units for {a.max_minutes} min")
    if min(g[2] for g in options) * hours > a.max_units:
        raise JobError(f"--max-units {a.max_units} is too low for {a.max_minutes} minutes")
    if balance - worst < a.reserve:
        raise JobError(f"would leave less than {a.reserve} units; shorten the job. Nothing is ever bought")
    if a.dry_run:
        return 0
    st = {"name": a.name, "dest": str(pathlib.Path(a.dest or f"colab_out/{a.name}").resolve()),
          "phase": "new", "synced": {}, "balance": balance, "started": time.time()}
    pathlib.Path(st["dest"]).mkdir(parents=True, exist_ok=True)
    save_state(st)

    def on_signal(sig, _):
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, signal.SIG_IGN)
        raise Stop(signal.Signals(sig).name)
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, on_signal)

    code, why = 1, None
    try:
        allocate(st, options, a.high_mem or meta.get("high_mem") == "yes")
        try:
            smi = retry(lambda: remote(st["name"], """
p = subprocess.run("nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader",
                   shell=True, capture_output=True, text=True)
result = p.stdout.strip() or "no GPU" """))
        except JobError as e:
            raise JobError(f"VM allocated but not reachable, check that the network allows "
                           f"*.colab.dev: {e}") from None
        rate = usage()[1] - base_rate
        log(f"got {smi}; {rate:.2f} units/hour")
        if rate * hours > a.max_units:
            raise JobError(f"the real rate would cost {rate * hours:.2f} units, over --max-units {a.max_units}")
        upload(st, a.upload, f"set -eo pipefail\nsource _recipes/{a.recipe}.sh\n{a.cmd or 'recipe_default'}\n")
        remote(st["name"], LAUNCH, DOG=WATCHDOG, SCRIPT=launch_script(int(a.max_minutes * 60)),
               GRACE=int(os.environ.get("COLAB_JOB_GRACE", 1200)))
        st["phase"] = "running"
        save_state(st)
        code = follow(st, a)
        log(f"job finished with exit code {code}" + (" (time limit)" if code == 124 else ""))
    except Stop as e:
        code, why = 130, f"interrupted by {e}"
    except JobError as e:
        why = str(e)
    finally:
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, signal.SIG_IGN)
        if why:
            log(f"stopping: {why}")
        saved, released = finish(st)
    try:
        log(f"used about {balance - usage()[0]:.2f} units (the balance can lag); results: {st['dest']}")
    except JobError:
        pass
    return code or (0 if saved and released else 1)


def rescue(a):
    if not state_path(a.name).exists():
        raise JobError(f"no record of {a.name}; `cleanup` lists VMs")
    lock = open(STATE / f"{a.name}.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise JobError(f"{a.name} still has a live controller; stop that process instead") from None
    st = json.loads(state_path(a.name).read_text())
    if a.name not in sessions().values() and st.get("endpoint") not in sessions():
        log("this VM is already gone")
        return 0
    if st["phase"] == "allocated":  # killed before the job started: nothing to save
        return 0 if release(st) else 1
    saved, released = finish(st)
    return 0 if saved and released else 1


def cleanup(a):
    live = sessions()
    if not live:
        log("no VM is running")
        return 0
    for endpoint, name in live.items():
        if a.stop in (name, endpoint, "all"):
            log(f"releasing {name} {endpoint}")
            colab("stop", "-s", endpoint if name == "?" else name, check=False)
        else:
            log(f"running: {name} {endpoint}  (release with: cleanup --stop {name if name != '?' else endpoint})")
    return 1 if a.stop and any(a.stop in (n, e, "all") for e, n in sessions().items()) else 0


def status(_):
    b, r = usage()
    print(f"balance {b:.2f} units, burning {r:.2f}/hour")
    for e, n in sessions().items():
        print(f"VM {n} {e}")
    for f in sorted(STATE.glob("*.json")):
        s = json.loads(f.read_text())
        print(f"job {s['name']}: {s['phase']} {s.get('gpu', '')} files={len(s['synced'])} -> {s['dest']}")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(required=True)
    r = sub.add_parser("run")
    r.add_argument("name")
    r.add_argument("--recipe", required=True)
    r.add_argument("--cmd", help="bash run on the VM in the upload folder; write results to $OUT")
    r.add_argument("--upload", action="append", default=[])
    r.add_argument("--dest", help="default: colab_out/NAME")
    r.add_argument("--gpu", default="auto", help="auto, none (CPU) or T4/L4/A100/G4/H100")
    r.add_argument("--min-vram", type=float, help="GB; default comes from the recipe")
    r.add_argument("--high-mem", action="store_true")
    r.add_argument("--allow-premium", action="store_true", help="A100/G4/H100, only after the user agreed")
    r.add_argument("--max-minutes", type=float, default=30)
    r.add_argument("--max-units", type=float, default=2)
    r.add_argument("--reserve", type=float, default=5, help="units that must stay in the account")
    r.add_argument("--sync-every", type=float, default=180, help="seconds")
    r.add_argument("--poll", type=float, default=15, help="seconds")
    r.add_argument("--dry-run", action="store_true")
    r.set_defaults(fn=run)
    s = sub.add_parser("rescue")
    s.add_argument("name")
    s.set_defaults(fn=rescue)
    s = sub.add_parser("cleanup")
    s.add_argument("--stop", help="NAME, endpoint or all")
    s.set_defaults(fn=cleanup)
    for n in ("status", "usage"):
        sub.add_parser(n).set_defaults(fn=status)
    a = p.parse_args()
    try:
        sys.exit(a.fn(a))
    except JobError as e:
        log(f"ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
