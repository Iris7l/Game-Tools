# Stable Diffusion / SDXL / FLUX through diffusers.
#   python $RECIPES/diffusers_gen.py --model stabilityai/stable-diffusion-xl-base-1.0 --prompts prompts.txt
# min_vram: 15
pip install -q -U diffusers transformers accelerate sentencepiece protobuf safetensors
recipe_default() { python "$RECIPES/diffusers_gen.py" --help; }
