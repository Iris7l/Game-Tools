#!/usr/bin/env bash
# Install the Colab CLI and Grok Build in a fresh cloud session. Safe to run again.
set -euo pipefail
umask 077
command -v colab >/dev/null || uv tool install -q google-colab-cli --with keyrings.alt
# Cloud containers have no system keyring, so the Colab CLI would ask for sign-in on every command.
# Keep its token in a file that only this user can read, outside any repository.
mkdir -p ~/.config/python_keyring ~/.local/share/python_keyring ~/.config/colab-cli
chmod 700 ~/.config/python_keyring ~/.local/share/python_keyring ~/.config/colab-cli
[ -f ~/.config/python_keyring/keyringrc.cfg ] || printf '[backend]\ndefault-keyring=keyrings.alt.file.PlaintextKeyring\n' > ~/.config/python_keyring/keyringrc.cfg
if ! command -v grok >/dev/null && [ ! -x ~/.grok/bin/grok ]; then
  t=$(mktemp); curl -fsSL https://x.ai/cli/install.sh -o "$t"; bash "$t"; rm -f "$t"
fi
colab version
"$(command -v grok || echo ~/.grok/bin/grok)" --version
