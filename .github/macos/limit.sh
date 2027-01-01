#!/usr/bin/env bash
# Param: PYTHON_VERSION (required) - major and minor version of a Python in the tool cache of the runner
set -euo pipefail

venv="${RUNNER_TEMP}/limit-venv"
pythons=("${RUNNER_TOOL_CACHE}/Python/${PYTHON_VERSION}".*/"$(uname -m)"/bin/python3)
"${pythons[0]}" -m venv "${venv}"
"${venv}/bin/python" -m pip install --require-hashes --only-binary :all: --no-deps --no-input --disable-pip-version-check \
  -r scripts/requirements.txt -r tests/service/pytest.txt
"${venv}/bin/python" -m pytest --missing-need fail -v tests/unit/limit tests/integration/hardening/limit
