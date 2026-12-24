"""One PNG per line of --prompts. Finished images are skipped, so a rerun continues."""
import argparse, os, pathlib, torch
from diffusers import AutoPipelineForText2Image, DiffusionPipeline

p = argparse.ArgumentParser()
p.add_argument("--model", default="stabilityai/stable-diffusion-xl-base-1.0")
p.add_argument("--prompts", required=True)
p.add_argument("--negative")
p.add_argument("--steps", type=int)
p.add_argument("--guidance", type=float)
p.add_argument("--width", type=int, default=1024)
p.add_argument("--height", type=int, default=1024)
p.add_argument("--seed", type=int, default=0)
p.add_argument("--offload", action="store_true", help="slower, for models larger than the GPU")
a = p.parse_args()
dtype = torch.bfloat16 if torch.cuda.is_bf16_supported(including_emulation=False) else torch.float16
try:
    pipe = AutoPipelineForText2Image.from_pretrained(a.model, torch_dtype=dtype)
except ValueError:  # model families that have no text-to-image auto mapping
    pipe = DiffusionPipeline.from_pretrained(a.model, torch_dtype=dtype)
pipe.enable_model_cpu_offload() if a.offload else pipe.to("cuda")
extra = {k: v for k, v in {"num_inference_steps": a.steps, "guidance_scale": a.guidance,
                           "negative_prompt": a.negative}.items() if v is not None}
for i, line in enumerate(x for x in pathlib.Path(a.prompts).read_text().splitlines() if x.strip()):
    f = pathlib.Path(os.environ["OUT"], f"{i:04d}.png")
    if not f.exists():
        g = torch.Generator("cpu").manual_seed(a.seed + i)
        pipe(prompt=line, width=a.width, height=a.height, generator=g, **extra).images[0].save(f)
        print(f, flush=True)
