# ComfyUI without its web page.
#   comfy_model checkpoints Comfy-Org/flux1-schnell flux1-schnell-fp8.safetensors
#   python $RECIPES/comfyui_run.py workflow_api.json [--set 6.text="a red car"] [--count 4]
# The workflow must be exported in API format.
# min_vram: 15
COMFY=/content/ComfyUI
if [ ! -d "$COMFY" ]; then
  git clone -q --depth 1 https://github.com/Comfy-Org/ComfyUI "$COMFY"
  # Colab already has a matching CUDA build of torch; do not replace it.
  grep -vE '^torch(vision|audio)?([^a-z]|$)' "$COMFY/requirements.txt" > /tmp/r.txt
  pip install -q -r /tmp/r.txt huggingface_hub
fi
comfy_model() { hf download "$2" "$3" --local-dir "$COMFY/models/$1" >/dev/null && echo "model $3"; }
comfy_node() { git clone -q --depth 1 "$1" "$COMFY/custom_nodes/$(basename "$1" .git)"
  local r="$COMFY/custom_nodes/$(basename "$1" .git)/requirements.txt"; [ ! -f "$r" ] || pip install -q -r "$r"; }
recipe_default() { python "$RECIPES/comfyui_run.py" --check; }
