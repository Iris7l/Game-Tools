#!/usr/bin/env bash
# Sign in without a local browser. Credentials stay in this container, never in the repository.
#   login.sh grok              prints a URL and code; the user approves in their own browser
#   login.sh colab             prints Google's official URL; the user signs in and gets a code
#   login.sh colab-code CODE   finishes the Colab sign-in with that code
#   login.sh status
set -euo pipefail
umask 077
D=${LOGIN_DIR:-$HOME/.config/login}; mkdir -p "$D"
GROK=$(command -v grok || echo "$HOME/.grok/bin/grok")
wait_for() { for _ in $(seq 40); do grep -q "$1" "$2" 2>/dev/null && return 0; sleep 0.5; done; cat "$2"; return 1; }
case "${1:-}" in
  grok)
    env -u XAI_API_KEY setsid nohup "$GROK" login --device-auth </dev/null >"$D/grok.out" 2>&1 &
    wait_for "Waiting for authorization" "$D/grok.out"; cat "$D/grok.out" ;;
  colab)
    rm -f "$D/colab.in" "$D/colab.out"; mkfifo "$D/colab.in"
    setsid nohup sh -c 'timeout 3600 colab sessions <"$1/colab.in" >"$1/colab.out" 2>&1' _ "$D" >/dev/null 2>&1 &
    setsid nohup sh -c 'exec sleep 3600 >"$1/colab.in"' _ "$D" >/dev/null 2>&1 &
    wait_for "Enter the authorization code" "$D/colab.out"; grep -o 'https://accounts.google.com[^ ]*' "$D/colab.out" ;;
  colab-code)
    printf '%s\n' "${2:?code}" >"$D/colab.in"; sleep 8
    # The transcript holds the one-time sign-in URL; it has no further use.
    rm -f "$D/colab.in" "$D/colab.out"; colab usage </dev/null ;;
  status)
    [ -f "${GROK_HOME:-$HOME/.grok}/auth.json" ] && echo "grok: signed in" || echo "grok: not signed in"
    # Ask the service; never read the credential file here.
    timeout 60 colab usage </dev/null 2>/dev/null | grep -q balance && echo "colab: signed in" || echo "colab: not signed in" ;;
  *) sed -n 2,7p "$0"; exit 1 ;;
esac
