#!/usr/bin/env bash
# Instala las dependencias de las Lambdas (Python 3.13, arm64) en layers/build/python,
# descargando las wheels para Linux. No hace falta Docker.
set -euo pipefail
cd "$(dirname "$0")/.."

rm -rf layers/build
mkdir -p layers/build/python
python3 -m pip install -r requirements-lambda.txt \
  --target layers/build/python \
  --platform manylinux2014_aarch64 \
  --implementation cp \
  --python-version 3.13 \
  --only-binary=:all: \
  --quiet
echo "Layer lista en layers/build ($(du -sh layers/build | cut -f1))"
