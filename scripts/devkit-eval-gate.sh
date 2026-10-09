#!/usr/bin/env bash
# Puerta de regresión (plan 08 WP-08.6): falla si baja la puntuación de las evaluaciones deterministas.
# Uso: scripts/devkit-eval-gate.sh [puntuación-mínima 0-1, por defecto 1.0]
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="cli-tools${PYTHONPATH:+:$PYTHONPATH}"
python3 -c "from devtools.cli import main; main()" eval run --min-score "${1:-1.0}"
