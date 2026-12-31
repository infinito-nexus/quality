SHELL := /bin/bash
include service/web.env
export QUALITY_WEB_PORT QUALITY_WEB_ID
INSPECT_COMPOSE := docker compose -f service/compose.yml
WEB_SECRET := build/web-secret
DEV_CONFIG := build/dev-config.json
PRIVATE_LOG = { mkdir -p build; umask 077; tee build/$@.log; }
QUALITY_DEV_DB := $(or $(XDG_CACHE_HOME),$(HOME)/.cache)/quality-check/dev-db
QUALITY_DEV_PORT := 18098
export QUALITY_DEV_PORT
export QUALITY_DEV_DB_DIR = $(abspath $(QUALITY_DEV_DB))
VERIFY_APPS := web-app-keycloak,web-app-cst-quality-check
VERIFY_DISABLE :=
VERIFY_VARIANT := 0
SERVICE_VENV := .venv/service
TEST_WORKERS := 4
TEST_SHARD := 1/1
TEST_NEEDS := skip
FLAKE_RESULT := build/flake/result
RENDERED := build/rendered
RENDERED_SHELL := nix --extra-experimental-features "nix-command flakes" develop .\#rendered --command

.PHONY: install test-unit test-integration test-bench test-service test-egress test-distribution test-e2e test-e2e-signature test-live test-rendered rendered rendered-base explanations flake up down verify-test verify-compose verify-playwright

# Param: TEST_NEEDS - skip or fail: what a test ends as when its need, such as nix, does not work here
test-bench test-distribution test-e2e test-e2e-signature test-egress test-live test-rendered: TEST_NEEDS := fail

install:
	bash scripts/install.sh skills
	bash scripts/install.sh python

$(SERVICE_VENV)/bin/pytest: service/web/requirements.txt tests/service/requirements.txt tests/service/pytest.txt
	python3 -m venv --clear $(SERVICE_VENV)
	env -u PYTHONPATH $(SERVICE_VENV)/bin/pip install --quiet --require-hashes --only-binary :all: -r service/web/requirements.txt -r tests/service/requirements.txt
	touch $@

$(WEB_SECRET):
	@mkdir -p $(dir $@)
	@head -c 48 /dev/urandom | base64 > $@
	@chmod 0644 $@

down:
	$(INSPECT_COMPOSE) --profile image down -v

explanations:
	PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python3 -m quality.export.explained .

flake:
	nix --extra-experimental-features "nix-command flakes" build path:.#default path:.#image --out-link $(FLAKE_RESULT)

# Compares every page of the web app with an older state before a release: pictures, axe-core report, layout and the value for score.py --ux, under $(RENDERED)/result
# Param: RENDERED_BASE - commit or tag whose pages stand for before, as an argument of make; the nearest tag such as v1.2.3 by default
rendered: $(SERVICE_VENV)/bin/pytest rendered-base
	env -u PYTHONPATH $(SERVICE_VENV)/bin/python -B service/rendered/pages.py --tree $(RENDERED)/base --out $(RENDERED)/before --older
	env -u PYTHONPATH $(SERVICE_VENV)/bin/python -B service/rendered/pages.py --tree . --out $(RENDERED)/after
	$(RENDERED_SHELL) python3 -B service/rendered/check.py --before $(RENDERED)/before --after $(RENDERED)/after --out $(RENDERED)/result

# Unpacks the older state `make rendered` compares with, whole: a web app that lacks a folder of its own reads the one of this checkout
# Param: RENDERED_BASE - commit or tag to unpack, as an argument of make; the nearest tag such as v1.2.3 by default
rendered-base: export RENDERED_BASE = $(shell git describe --tags --abbrev=0 --match 'v[0-9]*.[0-9]*.[0-9]*' --exclude 'v*[!0-9.]*' --exclude '*.*.*.*' | grep -xE 'v[0-9]+[.][0-9]+[.][0-9]+')
rendered-base:
	@test -n "$$RENDERED_BASE" || { echo "RENDERED_BASE is required: no tag such as v1.2.3 leads to this commit" >&2; exit 2; }
	@commit="$$(git rev-parse --verify "$$RENDERED_BASE^{commit}")" && echo "rendered: before is $$RENDERED_BASE, commit $$commit"
	rm -rf $(RENDERED)
	mkdir -p $(RENDERED)/base
	git archive "$$RENDERED_BASE" | tar -x -C $(RENDERED)/base

# Measures recall and speed of the checks on core.
# Param: QUALITY_CORE_DIR (required) - core checkout the benchmarks read, never change; it must hold the core commit of tests/bench/default-value-hits.json
# Param: QUALITY_DB_DIR (required) - fresh bundle of `quality db update` for the deep tier
test-bench:
	@test -n "$(QUALITY_CORE_DIR)" || { echo "QUALITY_CORE_DIR is required" >&2; exit 2; }
	@test -n "$(QUALITY_DB_DIR)" || { echo "QUALITY_DB_DIR is required" >&2; exit 2; }
	QUALITY_CORE_DIR='$(QUALITY_CORE_DIR)' QUALITY_DB_DIR='$(QUALITY_DB_DIR)' \
		PYTHONDONTWRITEBYTECODE=1 python3 -m pytest --missing-need $(TEST_NEEDS) tests/bench tests/distribution/test_distribution.py::test_version_stays_within_its_budget -rs --durations=0

test-distribution: flake
	PYTHONDONTWRITEBYTECODE=1 python3 -m pytest --missing-need $(TEST_NEEDS) tests/distribution

# Compares the installed program with its image on real repositories.
# Param: QUALITY_E2E_SKILLS (required) - path or URL of the skills repository the test clones
# Param: QUALITY_E2E_PACKAGE_MANAGER (required) - path or URL of the package-manager repository the test clones
# Param: QUALITY_E2E_RUNTIME (required) - docker runtime the image runs under, core's SANDBOX_RUNTIME (runsc) on a sandbox host
test-e2e:
	@test -n "$(QUALITY_E2E_RUNTIME)" || { echo "QUALITY_E2E_RUNTIME is required: the docker runtime test-e2e runs the image under" >&2; exit 2; }
	$(MAKE) --no-print-directory flake
	QUALITY_E2E_BINARY=$(abspath $(FLAKE_RESULT))/bin/quality QUALITY_E2E_IMAGE=$(abspath $(FLAKE_RESULT))-1 \
		PYTHONDONTWRITEBYTECODE=1 python3 -m pytest --missing-need $(TEST_NEEDS) tests/e2e/test_host_vs_image.py

# Runs the rule about signed merges on two public repositories, without docker.
# Param: QUALITY_E2E_CORE (required) - path or URL of the core repository the test clones
# Param: QUALITY_E2E_QUALITY (required) - path or URL of the quality repository the test clones
test-e2e-signature:
	@test -n "$(QUALITY_E2E_CORE)" || { echo "QUALITY_E2E_CORE is required: the path or URL of the core repository" >&2; exit 2; }
	@test -n "$(QUALITY_E2E_QUALITY)" || { echo "QUALITY_E2E_QUALITY is required: the path or URL of the quality repository" >&2; exit 2; }
	$(MAKE) --no-print-directory flake
	QUALITY_E2E_BINARY=$(abspath $(FLAKE_RESULT))/bin/quality QUALITY_E2E_CORE='$(QUALITY_E2E_CORE)' QUALITY_E2E_QUALITY='$(QUALITY_E2E_QUALITY)' \
		PYTHONDONTWRITEBYTECODE=1 python3 -m pytest --missing-need $(TEST_NEEDS) tests/e2e/test_merge_signature.py -rs

# Fails without the running stack of `make up`: the tests join its images and fetch network
# Param: INFINITO_CORE_DIR (required) - core checkout whose container wrapper test_stage_flags runs the step flags through
# Param: EGRESS_RUNTIMES (required) - space-separated container runtimes, e.g. "runc sysbox-runc"; every launcher and test-proxy test runs once under each, and docker info must offer all of them
test-egress:
	@test -n "$(INFINITO_CORE_DIR)" || { echo "INFINITO_CORE_DIR is required" >&2; exit 2; }
	@test -n "$(EGRESS_RUNTIMES)" || { echo "EGRESS_RUNTIMES is required" >&2; exit 2; }
	EGRESS_RUNTIMES='$(EGRESS_RUNTIMES)' PYTHONDONTWRITEBYTECODE=1 python3 -m pytest --missing-need $(TEST_NEEDS) tests/egress -rs

# Runs the integration tests in parallel.
# Param: TEST_WORKERS - pytest-xdist workers; with each tool's parallel work capped at TOOL_THREADS of tests/integration/support.py, the run stays near this many cores on a shared host
# Param: TEST_SHARD - <index>/<count>, the part of the tests to run; tests.yml runs the parts side by side
test-integration:
	PYTHONDONTWRITEBYTECODE=1 python3 -m pytest --missing-need $(TEST_NEEDS) tests/integration tests/skills/integration -n $(TEST_WORKERS) --dist worksteal --shard $(TEST_SHARD)

# Tests the web app on the stack core deployed.
# Param: INFINITO_CORE_DIR (required) - core checkout whose stack `make verify-compose` deployed
# Param: QUALITY_LIVE_MEMBER (required) - Keycloak member the realm test signs in as
# Param: QUALITY_LIVE_MEMBER_PASSWORD_FILE (required) - file holding that member's password
test-live: $(SERVICE_VENV)/bin/pytest
	@test -n "$(INFINITO_CORE_DIR)" || { echo "INFINITO_CORE_DIR is required: the core checkout whose stack make verify-compose deployed" >&2; exit 2; }
	@test -n "$(QUALITY_LIVE_MEMBER)" || { echo "QUALITY_LIVE_MEMBER is required: the Keycloak member test_add_to_existing_realm signs in as" >&2; exit 2; }
	@test -n "$(QUALITY_LIVE_MEMBER_PASSWORD_FILE)" || { echo "QUALITY_LIVE_MEMBER_PASSWORD_FILE is required: the file holding that member's password" >&2; exit 2; }
	PYTHONDONTWRITEBYTECODE=1 $(SERVICE_VENV)/bin/python -m pytest --missing-need $(TEST_NEEDS) tests/e2e/test_live.py -rs

test-rendered:
	PYTHONDONTWRITEBYTECODE=1 $(RENDERED_SHELL) python3 -m pytest --missing-need $(TEST_NEEDS) tests/e2e/test_rendered.py

test-service: $(SERVICE_VENV)/bin/pytest
	env -u PYTHONPATH PATH="$(abspath $(SERVICE_VENV))/bin:$$PATH" PYTHONDONTWRITEBYTECODE=1 $(SERVICE_VENV)/bin/python -m pytest --missing-need $(TEST_NEEDS) tests/service

# Tests the program, the skills and the workflows on fixtures.
# Param: TEST_SHARD - <index>/<count>, the part of the tests to run, as for test-integration
test-unit:
	PYTHONDONTWRITEBYTECODE=1 python3 -m pytest --missing-need $(TEST_NEEDS) tests/unit tests/scanning tests/workflows tests/skills --ignore=tests/skills/integration --shard $(TEST_SHARD)

# Starts the web app and its scan steps on this machine.
# Param: QUALITY_DEV_DB - directory whose bundle/ every scan step of the stack mounts read-only at /db and whose manifest the launcher reads for the report header; the stack never updates it. Under the XDG cache by default, so one `quality db update --db <it>/bundle` serves every later stack
# Param: QUALITY_DEV_PORT - port on 127.0.0.1 the stack serves on; 18098 is the port this repository's docs name, and a host where another stack holds it passes a free one
up: $(WEB_SECRET)
	@test -f $(QUALITY_DEV_DB)/bundle/manifest.json || { echo "no vulnerability database at $(QUALITY_DEV_DB)/bundle: run quality db update --db $(QUALITY_DEV_DB)/bundle" >&2; exit 2; }
	python3 -c 'import json, sys; config = json.load(open(sys.argv[1])); config["database"]["dir"] = sys.argv[2]; config["public_url"] = sys.argv[3]; print(json.dumps(config))' service/dev/config.json $(QUALITY_DEV_DB_DIR) http://localhost:$(QUALITY_DEV_PORT) > $(DEV_CONFIG)
	$(INSPECT_COMPOSE) --profile image build
	$(INSPECT_COMPOSE) up -d --wait
	@echo "Inspection mode: http://localhost:$(QUALITY_DEV_PORT)/"

# Deploys this role through core's compose stack.
# Param: INFINITO_CORE_DIR (required) - core checkout with custom-role support (make roles-pull)
# Param: VERIFY_APPS - roles the deploy runs; Keycloak by default, because the role brings its own OIDC client
# Param: VERIFY_DISABLE - core services the deploy disables, empty by default so every dependent role deploys
# Param: VERIFY_VARIANT - variant round the deploy pins; 1 turns anonymous submissions off
verify-compose: verify-test
	set -o pipefail; VERIFY_APPS='$(VERIFY_APPS)' VERIFY_DISABLE='$(VERIFY_DISABLE)' VERIFY_VARIANT='$(VERIFY_VARIANT)' \
		bash service/verify/core.sh deploy 2>&1 | $(PRIVATE_LOG)

# Runs the role's browser tests on the deployed stack.
# Param: INFINITO_CORE_DIR (required) - core checkout whose stack verify-compose deployed
verify-playwright:
	@test -n "$(INFINITO_CORE_DIR)" || { echo "INFINITO_CORE_DIR is required" >&2; exit 2; }
	set -o pipefail; bash service/verify/core.sh playwright 2>&1 | $(PRIVATE_LOG)

# Runs core's tests for this role.
# Param: INFINITO_CORE_DIR (required) - core checkout with custom-role support (make roles-pull)
verify-test:
	@test -n "$(INFINITO_CORE_DIR)" || { echo "INFINITO_CORE_DIR is required" >&2; exit 2; }
	set -o pipefail; bash service/verify/core.sh test 2>&1 | $(PRIVATE_LOG)
