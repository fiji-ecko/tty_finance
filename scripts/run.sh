#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# NixOS: compiled wheels (greenlet, asyncpg) need libstdc++ from GCC.
if command -v nix >/dev/null 2>&1; then
    GCC_LIB="$(nix eval --raw nixpkgs#stdenv.cc.cc.lib 2>/dev/null || true)"
    if [[ -n "$GCC_LIB" && -d "$GCC_LIB/lib" ]]; then
        export LD_LIBRARY_PATH="$GCC_LIB/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    fi
fi

cd "$ROOT_DIR"
exec uv run "$@"
