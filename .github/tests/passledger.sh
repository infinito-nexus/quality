#!/usr/bin/env bash
set -euo pipefail

venv="${RUNNER_TEMP}/passledger-venv"
bin="${RUNNER_TEMP}/passledger-bin"
python3 -m venv "${venv}"
"${venv}/bin/python" -m pip install --require-hashes --only-binary :all: --no-deps --no-input --disable-pip-version-check \
  -r "$(dirname "$0")/passledger.txt"
install -d "${bin}"
ln -s "${venv}/bin/passledger" "${bin}/passledger"
"${bin}/passledger" --help > /dev/null
echo "${bin}" >> "${GITHUB_PATH}"
