#!/bin/bash
# Dê dois cliques neste arquivo para abrir a ferramenta de legendas.
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"

if ! command -v uv >/dev/null 2>&1; then
  echo "O programa 'uv' não foi encontrado. Instale com: brew install uv"
  read -r -n 1 -p "Aperte qualquer tecla para fechar..."
  exit 1
fi

exec uv run python -m legendas serve --open
