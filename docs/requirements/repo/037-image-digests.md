# 037 - Image Digests and Package Hashes

Status: proposal. The operator has confirmed no decision below.

## User Story

As the operator of the hosted scan, I want every base image and every Python package its images and their tests are built from to be named by its content, so that nobody can put another image or package behind a known tag or version without a change in this repository.

## Decisions (from the task of 2026-12-24, in its words; not confirmed)

1. **Tag and digest**: "keep the tag and add the digest behind it, name:tag@sha256:...". The tag tells people and Dependabot the version, the digest decides what is pulled.
2. **The digest of the index**: "Take the digest of the multi-platform index, never the one of a single platform", so the same line builds on linux/amd64 and linux/arm64.
3. **One place per image in a Dockerfile**: "The three python lines get one shared place, for example one named stage, so that an update changes one line." `service/web/Dockerfile` names python once, in the stage `base`.
4. **The docker image stood twice**: `service/dev/Dockerfile` and `service/compose.yml` "keep the same tag and digest". Replaced by decision 11.
5. **Hashes by a tool**: "a hash for every package, for each file pip may choose on linux/amd64 and linux/arm64, made by a tool and not by hand", in `service/web/requirements.txt` and `tests/service/requirements.txt`. "The Dockerfile installs with --require-hashes."
6. **Nothing gets newer**: "Versions stay as they are."

## Decisions of the agent (not confirmed)

7. **Every file of a release, not only the Linux ones**: the hash list of a package holds each file PyPI serves for the version, the source archive included. Dependabot writes the same list, so its update changes only what is new, and the tests also install on another Python than the one of the image. Rejected: a list cut down to two platforms, since the next Dependabot update would widen it again.
8. **Wheels only**: the web Dockerfile and the Makefile install with `--only-binary :all:`, as `scripts/install.sh` does. Without it pip does not stop at a wheel with a wrong hash: it takes the source archive the list also names and builds it with tools no hash covers. Rejected: leaving the source archives out of the list, since Dependabot writes them again.
9. **The test environment starts empty**: the Makefile creates it with `--clear`, because pip checks no hash of a package that is already there.
10. **Four more packages in the test file**: `iniconfig`, `pluggy`, `pygments` and `resolvelib` came along unnamed with pytest and ansible-core. With one hash in a file pip refuses every package without one, so they stand there now, at the versions pip chose on the day of this change. The rest of what ansible-core needs stands in the web file, so the test file installs only together with it. Rejected: naming those packages twice, since Dependabot could then move one of the two.
11. **One file takes the docker image from the other** (operator decision 02d11b8ddb8bfede, 2026-12-27): the `state` service of `service/compose.yml` runs the launcher image, which `make up` builds from `service/dev/Dockerfile` first, and never pulls it. Before, the image stood in both files and Dependabot raised them in two pull requests, each of them red alone. Rejected: one pull request for all images, since a major update stays alone ([requirement 014](014-repository-bot-baseline.md), decision 6).
12. **The nginx image of the dev stack keeps its tag alone**: no image of Quality is built from it, and the task names the other images one by one.
13. **Packages of Debian and Alpine stay as they are**: the task names images and Python packages, and the Dockerfiles give the reason why gettext and python3 carry no version.
14. **A deploy brings no newer base**: before, a build on a host could take whatever the tag named that day. Now a patch of Debian or Python arrives with a merged update, and the first one after a release also raises the image version in `ansible/roles/web-app-cst-quality-check/meta/services.yml`, as for every change of an image.

## Open questions

- Should `service/compose.yml` name the nginx image by digest too (decision 12)?

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 037 as a proposal"] --> P2["🔎 Digests read from the registry"]
    end
    P2 --> A1
    subgraph A["🧱 A · Images"]
        A1["🐳 Tag and digest in three Dockerfiles and compose.yml"] --> A2["🧾 Test finds a base image without a digest"]
        A2 --> A3{"🧪 Wrong digest stops the build?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["🐍 B · Packages"]
        B1["🔐 Hashes for both requirements files"] --> B2["📦 Both installs take hashed wheels only"]
        B2 --> B3{"🧪 Wrong hash stops the install?"}
        B3 -- "🔴 no: fix" --> B1
    end
    B3 -- "🟢 yes" --> E1["🏁 Review of the pull request"]
```

## Acceptance Criteria

### Images

- [x] Each `FROM` of `service/*/Dockerfile` that names an image of a registry names its tag and a digest, and a Dockerfile names each such image once.
- [x] `docker buildx imagetools inspect <name>:<tag>` shows an index or a manifest list for each of the three images, with the digest that stands in the file.
- [x] The docker image stands in `service/dev/Dockerfile` alone, and `quality check --all` needs no waiver of `version.duplicate-literal`.
- [ ] `make up` starts the stack with `state` on the launcher image. Open: `test_make_up_builds_each_image_the_dev_stack_never_pulls_before_it_starts` holds that make builds that image before the stack starts and that `state` never pulls it; nobody has run `make up` with docker since the change.
- [x] A `docker build` of each Dockerfile with one changed character in the digest stops.

### Packages

- [x] `pip download --require-hashes --only-binary :all: --python-version 3.15 --platform manylinux2014_<arch> --platform manylinux_2_28_<arch>` gets every package of `service/web/requirements.txt` for x86_64 and for aarch64.
- [x] The web image and the virtual environment of `make test-service` install from the hashed files alone.
- [x] An install stops when a package has no hash.
- [x] An install stops when the hash of a package's only wheel is wrong, and builds nothing from source.
- [x] When make creates the test environment again, a package somebody changed in it is replaced by the published one.
- [x] Apart from the four packages of decision 10 a diff of the `==` lines shows no change.

### Documentation

- [x] `docs/service/hosted.md` says in at most four sentences how an image and a package are updated by hand and what Dependabot updates.

### Tests

- Unit: every base image of `service/*/Dockerfile` carries a tag and a digest and stands there once, and so does each of these images that `service/compose.yml` names.
- Integration: the install lines of the Makefile and of the web Dockerfile run on an index of their own with a missing and with a wrong hash, and on an environment somebody changed.
- E2E: `make up` builds every image from its digest and the page answers.
