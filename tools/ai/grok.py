#!/usr/bin/env python3
"""Grok through the official Grok Build CLI, on the user's membership only.

Never uses an xAI API key: XAI_API_KEY is removed from the environment and the command stops
unless `grok login --device-auth` has been completed. Only first-party grok-* models are allowed,
because third-party models are paid from extra credits instead of the included weekly usage.
"""
import argparse, json, os, pathlib, shutil, subprocess, sys, tempfile

HOME = pathlib.Path(os.environ.get("GROK_HOME", pathlib.Path.home() / ".grok"))
READ_ONLY = "read_file,grep,list_dir"
VIDEO_TOOLS = "image_gen,image_to_video,reference_to_video,read_file"


def die(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def grok_bin():
    b = shutil.which("grok") or str(HOME / "bin/grok")
    if not os.path.exists(b):
        die("[grok] CLI missing: run tools/setup.sh")
    if not (HOME / "auth.json").exists():
        die("[grok] not signed in: run `grok login --device-auth`, give the URL and code to the user", 2)
    return b


def run(args, cwd, timeout):
    env = {k: v for k, v in os.environ.items() if k not in ("XAI_API_KEY", "GROK_DEPLOYMENT_KEY")}
    p = subprocess.run([grok_bin(), "--no-memory", *args, "--output-format", "json"], cwd=cwd, env=env,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    try:
        data = json.loads(p.stdout)
    except ValueError:
        data = {}
    if p.returncode or data.get("type") == "error":
        die(f"[grok] failed ({p.returncode}): {data.get('message') or p.stderr[-1500:] or p.stdout[-1500:]}")
    print(f"[grok] {data.get('stopReason')} usage={json.dumps(data.get('usage', {}))}", file=sys.stderr)
    return data


def prompt_args(text):
    f = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
    f.write(text)
    f.close()
    return ["--prompt-file", f.name], f.name


def text_cmd(a):
    prompt = a.prompt if a.prompt != "-" else sys.stdin.read()
    if a.cmd == "review":
        prompt = ("Review the following strictly. Report only real problems, most severe first, with file:line, "
                  "a concrete failure scenario and a fix. Do not change any file.\n\n" + prompt)
    if a.model and not a.model.startswith("grok-"):
        die("[grok] only grok-* models are covered by the membership")
    extra, tmp = prompt_args(prompt)
    if a.model:
        extra += ["-m", a.model]
    if a.cmd == "code" and a.write:
        # Grok may edit files in --cwd and nothing else; no shell, so review its diff yourself.
        extra += ["--tools", READ_ONLY + ",search_replace", "--always-approve"]
    else:
        extra += ["--tools", READ_ONLY]
    try:
        print(run([*extra, "--max-turns", str(a.max_turns)], a.cwd, a.timeout).get("text", ""))
    finally:
        os.unlink(tmp)


def media(data, sub):
    """Files the CLI saved for this session under ~/.grok/sessions/**/<session id>/<images|videos>."""
    sid = data.get("sessionId") or die("[grok] no session id in the answer")
    return sorted(f for d in (HOME / "sessions").rglob(sid) for f in d.glob(f"{sub}/*") if f.is_file())


def media_cmd(a):
    out = pathlib.Path(a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    refs = [str(pathlib.Path(r).resolve(strict=True)) for r in a.ref]
    if a.cmd == "image":
        tool = "image_edit" if refs else "image_gen"
        text = (f"Call the {tool} tool exactly once with aspect_ratio {a.aspect}"
                + (f" and image {json.dumps(refs)}" if refs else "")
                + f". Pass the prompt verbatim, do not rewrite it. Then stop.\n\nPrompt: {a.prompt}")
        tools, sub = tool, "images"
    else:
        text = (f"Make one video of {a.duration} seconds, resolution_name {a.resolution}. "
                + (f"Animate this image with image_to_video: {refs[0]}. " if refs else
                   "First call image_gen once for the opening frame, then image_to_video once. ")
                + f"Do not make more than one video. Then stop.\n\nPrompt: {a.prompt}")
        tools, sub = VIDEO_TOOLS, "videos"
    extra, tmp = prompt_args(text)
    try:
        data = run([*extra, "--tools", tools, "--always-approve", "--max-turns", "6"], str(out.parent), a.timeout)
    finally:
        os.unlink(tmp)
    files = media(data, sub)
    if not files:
        die(f"[grok] nothing was generated: {data.get('text', '')[:800]}", 4)
    dest = out.with_suffix(files[-1].suffix)
    shutil.copy2(files[-1], dest)
    print(dest)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("ask", "code", "review"):
        s = sub.add_parser(name)
        s.add_argument("prompt", help="text, or - for stdin")
        s.add_argument("-m", "--model", help="default: the CLI's own default")
        s.add_argument("--cwd", default=".")
        s.add_argument("--max-turns", type=int, default=30)
        if name == "code":
            s.add_argument("--write", action="store_true", help="let Grok edit files in --cwd")
        s.set_defaults(fn=text_cmd, write=False)
    for name in ("image", "video"):
        s = sub.add_parser(name)
        s.add_argument("prompt")
        s.add_argument("-o", "--out", required=True)
        s.add_argument("--ref", action="append", default=[], help="image to edit or animate")
        s.add_argument("--aspect", default="1:1")
        s.add_argument("--duration", type=int, default=6)
        s.add_argument("--resolution", default="480p")
        s.set_defaults(fn=media_cmd)
    for s in sub.choices.values():
        s.add_argument("--timeout", type=int, default=1800)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
