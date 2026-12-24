#!/usr/bin/env python3
"""Gemini API helper: ask / code / review / image (stdlib only).

The API key never appears here. In this cloud environment the network proxy adds
`x-goog-api-key` to requests for generativelanguage.googleapis.com.

The API is billed per use, separately from the Google AI Pro membership. Every call prints
an estimate first. Images, and text calls whose worst case is above FREE_PASS_USD, stop with
exit code 3 until the user has agreed and --approve-usd is passed with at least that amount.
"""
import argparse, base64, json, mimetypes, pathlib, re, sys, time, urllib.error, urllib.request

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200"
CHECKED = "2026-12-24"  # prices: https://aistudio.google.com/docs/pricing
# USD per 1M tokens (input, output incl. thinking), free tier available
TEXT = {
    "gemini-helium": (1.50, 7.50, True),     # default: fast, cheap, has a free tier
    "gemini-4-neon": (3.00, 15.00, False),
    "gemini-4-carbon": (4.00, 20.00, False), # strongest for hard engineering problems
}
# USD per output image by size
IMAGE = {
    "gemini-nano-banana-3": {"1K": .0336, "2K": .0504, "4K": .113, "8K": .3402},
    "gemini-3.1-flash-lite-image": {"1K": .0336},
    "gemini-3-pro-image": {"1K": .134, "2K": .134, "4K": .24},
}
FREE_PASS_USD = 0.05
SECRET = re.compile(r"(^|/)(\.env[^/]*|.*\.(pem|key|p12)|auth\.json|credentials[^/]*|keyring_pass\.cfg|id_(rsa|ed25519)[^/]*)$")
SYSTEM = {
    "ask": "Answer precisely. Say so when you are unsure.",
    "code": "You are a senior game developer. Return complete, runnable code. State assumptions "
            "briefly. Do not invent engine APIs; flag anything you could not verify.",
    "review": "You are a strict code reviewer. Report only real problems, most severe first, each with "
              "file:line, the concrete failure scenario and a fix. If you find none, say so.",
}


def die(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def gate(worst, approved, what, limit=FREE_PASS_USD):
    print(f"[gemini] {what}: at most about ${worst:.4f} (prices checked {CHECKED})", file=sys.stderr)
    if worst > limit and (approved is None or approved + 1e-9 < worst):
        die(f"[gemini] STOP: ask the user first, then rerun with --approve-usd {worst:.4f}", 3)


def post(body, timeout):
    req = urllib.request.Request(URL, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Api-Revision": "2026-05-20"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")[:1500]
            # Only statuses where nothing was generated are retried, so nothing is billed twice.
            if e.code in (429, 503) and attempt < 2:
                time.sleep(10 * (attempt + 1))
                continue
            die(f"[gemini] HTTP {e.code}: {text}")
        except (urllib.error.URLError, TimeoutError) as e:
            die(f"[gemini] network error, not retried because the request may have been billed: {e}")


def blocks(resp, kind):
    return [c for s in resp.get("steps", []) if s.get("type") == "model_output"
            for c in s.get("content", []) if c.get("type") == kind]


def read_files(paths):
    out = []
    for p in paths:
        if SECRET.search(pathlib.Path(p).resolve().as_posix()):
            die(f"[gemini] refusing to send a likely credential file: {p}")
        out.append(f"\n--- FILE {p} ---\n{pathlib.Path(p).read_text(errors='replace')}")
    return "".join(out)


def text_cmd(a):
    prompt = a.prompt if a.prompt != "-" else sys.stdin.read()
    prompt += read_files(a.file)
    pin, pout, free = TEXT[a.model]
    # Upper bound: a token is at least about 2 bytes of mixed code and Chinese text.
    worst = len(prompt.encode()) / 2 * pin / 1e6 + a.max_tokens * pout / 1e6
    gate(worst, a.approve_usd, f"{a.model} text" + (" (free tier exists for this model)" if free else ""))
    resp = post({"model": a.model, "store": False, "system_instruction": SYSTEM[a.cmd], "input": prompt,
                 "generation_config": {"thinking_level": a.thinking, "max_output_tokens": a.max_tokens}}, a.timeout)
    text = "".join(b.get("text", "") for b in blocks(resp, "text"))
    u = resp.get("usage", {})
    tin = u.get("total_input_tokens", 0)
    tout = u.get("total_output_tokens", 0) + u.get("total_thought_tokens", 0)
    print(f"[gemini] {resp.get('status')} in={tin} out={tout} cost<=${(tin*pin+tout*pout)/1e6:.5f}", file=sys.stderr)
    if a.out:
        pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.out).write_text(text)
    else:
        print(text)
    if resp.get("status") != "completed" or not text:
        die("[gemini] the answer is incomplete; raise --max-tokens or lower --thinking", 4)


def image_cmd(a):
    price = IMAGE[a.model].get(a.size) or die(f"[gemini] {a.model} supports {list(IMAGE[a.model])}")
    if a.transparent and a.model != "gemini-nano-banana-3":
        die("[gemini] --transparent needs gemini-nano-banana-3")
    # Image price plus an allowance for prompt, reference images and thinking text.
    gate(a.n * (price + 0.01), a.approve_usd, f"{a.n} x {a.model} {a.size}", limit=0)
    inp = [{"type": "text", "text": a.prompt}]
    for p in a.ref:
        inp.append({"type": "image", "mime_type": mimetypes.guess_type(p)[0] or "image/png",
                    "data": base64.b64encode(pathlib.Path(p).read_bytes()).decode()})
    fmt = {"type": "image", "aspect_ratio": a.aspect, "image_size": a.size, "mime_type": "image/png"}
    if a.transparent:
        fmt["background"] = "transparent"
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    for i in range(a.n):
        resp = post({"model": a.model, "store": False, "input": inp, "response_format": fmt}, a.timeout)
        imgs = blocks(resp, "image")
        if not imgs:
            die(f"[gemini] no image returned: {json.dumps(resp)[:600]}")
        dest = out if a.n == 1 else out.with_stem(f"{out.stem}_{i + 1}")
        dest.write_bytes(base64.b64decode(imgs[-1]["data"]))
        print(dest)


def models_cmd(a):
    with urllib.request.urlopen(MODELS_URL, timeout=60) as r:
        live = {m["name"].removeprefix("models/") for m in json.load(r)["models"]}
    for m in [*TEXT, *IMAGE]:
        print(("ok      " if m in live else "MISSING ") + m)
    if a.all:
        print("\n".join(sorted(live)))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in SYSTEM:
        s = sub.add_parser(name)
        s.add_argument("prompt", help="text, or - for stdin (e.g. git diff | gemini.py review -)")
        s.add_argument("-f", "--file", action="append", default=[])
        s.add_argument("-m", "--model", choices=TEXT, default="gemini-helium")
        s.add_argument("--thinking", choices=["low", "medium", "high"], default="medium")
        s.add_argument("--max-tokens", type=int, default=6000)
        s.add_argument("-o", "--out")
        s.set_defaults(fn=text_cmd)
    s = sub.add_parser("image")
    s.add_argument("prompt")
    s.add_argument("-o", "--out", required=True)
    s.add_argument("-m", "--model", choices=IMAGE, default="gemini-nano-banana-3")
    s.add_argument("--size", choices=["1K", "2K", "4K", "8K"], default="1K")
    s.add_argument("--aspect", default="1:1")
    s.add_argument("--ref", action="append", default=[], help="reference image to edit or follow")
    s.add_argument("--transparent", action="store_true")
    s.add_argument("-n", type=int, default=1)
    s.set_defaults(fn=image_cmd)
    for s in sub.choices.values():
        s.add_argument("--approve-usd", type=float, help="amount the user agreed to for this call")
        s.add_argument("--timeout", type=int, default=600)
    s = sub.add_parser("models", help="check that the model names above still exist (free)")
    s.add_argument("--all", action="store_true")
    s.set_defaults(fn=models_cmd)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
