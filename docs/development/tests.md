# Development

## Tests

Run them in the flake's dev shell, `nix develop`, which brings the bundled tools and the Python the tests need.

| Command | What it does |
| --- | --- |
| `make test-unit` | Tests of the program, the skills and the workflows on fixtures. |
| `make test-integration` | Runs `quality` with the real tools on temporary repositories and fetches the vulnerability databases once; `TEST_WORKERS=<n>` sets its parallel workers. |
| `make test-service`, `make test-egress`, `make test-live` | The web app, see [Hosted scan](../service/hosted.md). |
| `make test-distribution`, `make test-e2e`, `make test-e2e-signature` | What the flake builds, see [Distribution](#distribution). |
| `make test-rendered` | The comparison of rendered pages on a sample page, see [Distribution](#distribution). |

A test that needs something of the machine says so, and the need is checked by its use ([requirement 038](../requirements/repo/038-test-needs.md)): nix has to write into its store, gpg and ssh-keygen have to make a key, docker has to reach its daemon, a tool has to print its version, a host has to answer. Where it does not work, the test is skipped and names it, such as `needs nix: nix exits 1: error: cannot connect to socket at '/nix/var/nix/daemon-socket/socket'`, so a red test is a real failure. git, bash and coreutils are taken for granted.

- `TEST_NEEDS=fail`, which `tests.yml` and `update.yml` pass to every suite, turns each such skip into a failure (`--missing-need fail` of pytest), so CI is red when a tool gets lost. What CI goes without on purpose stays skipped and gives the reason that `OUTSIDE_CI` of `tests/unit/needs.py` holds. `make test-bench`, `test-distribution`, `test-e2e`, `test-egress`, `test-live` and `test-rendered` run with it unless told otherwise, so a missing nix, docker or browser fails there; a live stack that is down or full and a busy host are skipped.
- In a new test, `@pytest.mark.needs("nix")` names what is known beforehand, and `demand("nix")` of `tests/unit/needs.py` what a fixture finds out. A tool that `quality` misses during a run is named without a mark. `make test-unit` reports pytest's and unittest's own ways to skip.

## Distribution

| Command | What it does |
| --- | --- |
| `make test-distribution` | Builds `packages.default` and `packages.image`, then checks pins, notices, `quality doctor` and the image. |
| `make test-e2e QUALITY_E2E_SKILLS=<repo> QUALITY_E2E_PACKAGE_MANAGER=<repo> QUALITY_E2E_RUNTIME=<runtime>` | Builds both outputs and checks that the host binary and the image, run under that Docker runtime (core's `SANDBOX_RUNTIME`, such as `runsc`), print the same `quality doctor` output and report the same findings on both repositories; needs Docker and the test bundle `make test-integration` fetches. |
| `make test-e2e-signature QUALITY_E2E_CORE=<repo> QUALITY_E2E_QUALITY=<repo>` | Builds the host binary and runs the rule about signed merges on both repositories, once as they are and once with a workflow that merges unchecked; needs no Docker ([requirement 040](../requirements/repo/040-merge-signature.md)). |
| `make rendered RENDERED_BASE=<ref>` | Pictures, axe-core report and layout of the web app's pages at that ref, the nearest release tag such as `v1.2.3` by default, and in this checkout ([UX value](../rules/ux.md)); prints the ref and its commit, and fails when a page has a fault. |
| `make test-rendered` | Runs that check on a sample page with an uneven toolbar and an unlabelled button, and on the corrected page. |

## Benchmarks

The speed criteria of [requirement 001](../requirements/scan/001-language-agnostic-quality-check.md) and its recall bound on core run apart from `test-unit` and `test-integration`. The core checkout is only read.

| Command | What it does |
| --- | --- |
| `make test-bench QUALITY_CORE_DIR=<core> QUALITY_DB_DIR=<db>` | Times `quality --version` of the built `packages.default` against 0.15 s as the median of 9 runs and its `quality check --all` on core, deep tier included, against 600 s on 20 CPUs, both timings skipped with the measured load as the reason when 50 % or more of the CPUs are busy in the 5 s before or after them, and checks that `clean.default-value` finds every shell, Python and JavaScript default of `tests/bench/default-value-hits.json`, the hits of `defaults.py` of the kvb-code-clean skill that are default values, on the core commit named there, which `QUALITY_CORE_DIR` must hold. Needs `nix build .#default` of this tree and a fresh bundle of `quality db update`. |
