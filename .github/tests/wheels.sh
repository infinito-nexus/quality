#!/usr/bin/env bash
set -euo pipefail

venv="${RUNNER_TEMP}/wheels-venv"
wheels="${RUNNER_TEMP}/wheels"
python3 -m venv "${venv}"
"${venv}/bin/python" -m pip download --require-hashes --only-binary :all: --no-deps --no-input --disable-pip-version-check \
  -r scripts/requirements.txt -d "${wheels}"
echo "PIP_FIND_LINKS=${wheels}" >> "${GITHUB_ENV}"
