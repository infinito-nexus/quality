import json

SOURCE = "1.65.1"
STALE = "1.64.1"
LOCKFILE = "apps/web/package-lock.json"
COPIES = ("Makefile", "apps/test/playwright/Dockerfile", "env.example")
OUTPUT_IMAGE = "infinito-deployer-playwright:latest"
DERIVED_BUILD = (
    "#!/usr/bin/env bash\n"
    "set -euo pipefail\n"
    "version=\"$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))[\"packages\"]"
    "[\"node_modules/@playwright/test\"][\"version\"])' apps/web/package-lock.json)\"\n"
    'base="mcr.microsoft.com/playwright:v${version}-jammy"\n'
    'docker build --build-arg "PLAYWRIGHT_BASE=$base" -t "$PLAYWRIGHT_IMAGE" apps/test/playwright\n'
)
NODE = "20.11.1"
DUPLICATE_MAKEFILE = f"NODE_VERSION := {NODE}\n"
DUPLICATE_WORKFLOW = f"on: push\nenv:\n  NODE_VERSION: {NODE}\njobs: {{}}\n"
DUPLICATE_DOCUMENTS = {
    "CHANGELOG.md": f"NODE_VERSION: {NODE}\n",
    "package-lock.json": json.dumps({"NODE_VERSION": NODE}) + "\n",
}


def lockfile(version: str) -> str:
    packages = {"": {"name": "web"}, "node_modules/@playwright/test": {"version": version, "dev": True}}
    return json.dumps({"name": "web", "lockfileVersion": 3, "packages": packages}, indent=2) + "\n"


def literal_state(source: str, copy: str) -> dict:
    """
    Args:
        source: Version apps/web/package-lock.json installs @playwright/test at.
        copy: Version the Makefile, the Dockerfile ARG default and env.example
            spell in the Playwright image tag.

    Returns:
        gui's tree of 2026-11-29 as path to text, with the image tag in
        CHANGELOG.md too, which no rule reads.
    """
    image = f"mcr.microsoft.com/playwright:v{copy}-jammy"
    return {
        LOCKFILE: lockfile(source),
        "Makefile": f"PLAYWRIGHT_BASE  ?= {image}\nPLAYWRIGHT_IMAGE ?= {OUTPUT_IMAGE}\n",
        "apps/test/playwright/Dockerfile": f"ARG PLAYWRIGHT_BASE={image}\nFROM ${{PLAYWRIGHT_BASE}}\n",
        "env.example": f"INFINITO_E2E_PLAYWRIGHT_BASE_IMAGE={image}\nINFINITO_E2E_PLAYWRIGHT_IMAGE={OUTPUT_IMAGE}\n",
        "CHANGELOG.md": f"Playwright image {image}\n",
    }


def derived_state() -> dict:
    """
    Returns:
        gui's tree after its fix: scripts/e2e/playwright-build.sh computes the
        image tag from the lockfile, and no build file spells the version.
    """
    return {
        LOCKFILE: lockfile(SOURCE),
        "Makefile": f"PLAYWRIGHT_IMAGE ?= {OUTPUT_IMAGE}\ninstall-playwright-image:\n\tbash scripts/e2e/playwright-build.sh\n",
        "apps/test/playwright/Dockerfile": "ARG PLAYWRIGHT_BASE\nFROM ${PLAYWRIGHT_BASE}\n",
        "env.example": f"INFINITO_E2E_PLAYWRIGHT_IMAGE={OUTPUT_IMAGE}\n",
        "scripts/e2e/playwright-build.sh": DERIVED_BUILD,
    }


def duplicate_state(workflow: bool) -> dict:
    """
    Args:
        workflow: True adds the workflow that repeats the Makefile's literal.

    Returns:
        A tree whose Makefile pins NODE_VERSION, with CHANGELOG.md and a
        lockfile spelling the same literal.
    """
    tree = {"Makefile": DUPLICATE_MAKEFILE, **DUPLICATE_DOCUMENTS}
    if workflow:
        tree[".github/workflows/ci.yml"] = DUPLICATE_WORKFLOW
    return tree
