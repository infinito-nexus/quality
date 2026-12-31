<p align="center"><img src="https://raw.githubusercontent.com/infinito-nexus/quality/main/docs/look/guard.png" alt="Fino the beaver, in a blue cape, stands guard with a large blue shield" width="280"></p>

<h1 align="center">quality</h1>

<p align="center"><b>Finds the flaws in your repository before anybody else sees them, with one command for all its languages.</b></p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-blue" alt="Licence: MIT"></a>
  <a href="https://github.com/infinito-nexus/quality/actions/workflows/tests.yml"><img src="https://github.com/infinito-nexus/quality/actions/workflows/tests.yml/badge.svg?branch=main" alt="State of the tests"></a>
  <a href="CHANGELOG.md"><img src="https://img.shields.io/github/v/release/infinito-nexus/quality" alt="Newest release"></a>
  <a href="https://pypi.org/project/kvb-quality/"><img src="https://img.shields.io/pypi/v/kvb-quality" alt="Package on PyPI"></a>
</p>

---

## 👋 What is quality?

quality reads a whole repository or only what you changed. It names each flaw with its place and its rule, and it says what it could not check. It bundles well-known checkers such as Trivy, Semgrep and Ruff and adds rules of its own.

- 🔒 **Security**: secrets, known holes in packages and images, workflows that run the code of strangers.
- 🧹 **Clean code**: copies, functions that do too much, silent default values, dead links.
- ⚖️ **Law**: licences that do not fit together, and code that came from somewhere else.
- 🧪 **Tests**: tests that only look for a text or repeat a value.
- 📖 **Pages**: a README that welcomes, a changelog that says what an update means.

`quality check` judges on your machine, and your code stays there. Two options ask others and say so in their name: `--online` the servers behind your links, `--github` the API of GitHub. Each command stands under [what leaves your machine](docs/use/online.md#what-leaves-your-machine).

## 🚀 Quick start

You need Linux and [Nix](https://nixos.org/download/). Take the newest version from the [changelog](CHANGELOG.md) and put a `v` in front, such as `v2.0.0`, then run the check inside your repository:

```sh
nix --extra-experimental-features "nix-command flakes" profile install github:infinito-nexus/quality/<release-tag>
quality check --all
```

The first check also downloads the database of known holes. No Nix? The same program comes as an image, see [Setup](docs/setup/install.md).

## ⚙️ How does it work?

```mermaid
flowchart LR
    A["📁 Your repository"] --> B{"🔎 quality check"}
    R["📏 Rules"] --> B
    D["🗄️ Database of known holes"] --> B
    B --> T["🧰 Bundled tools"]
    T --> C{"🆕 New in this change?"}
    C -- "yes" --> F["🚩 Finding with its place"]
    C -- "no" --> G["✅ Green"]
```

A change only answers for the flaws it adds, so you can start in an old repository without repairing everything first.

## 🎯 What do I run when?

| You want to | Command |
| --- | --- |
| look at your next commit in seconds | `quality check --staged` |
| judge a branch against the main one | `quality check --base main` |
| see everything, old flaws included | `quality check --all` |
| scan an image docker already holds | `quality image <image>` |
| ask whether links and images still exist | `quality check --all --online` |

Exit code 0 means clean, 1 means findings, 2 means that the check could not finish.

## 🤖 In your pull requests

Call the workflow by the commit of a release, and Dependabot moves it to the next one:

```yaml
jobs:
  quality:
    permissions:
      actions: read
      contents: read
      security-events: write
    uses: infinito-nexus/quality/.github/workflows/quality.yml@<commit> # <release-tag>
```

It needs all three permissions. With fewer of them GitHub starts no job at all, and the pull request shows no failed check, only a missing one.

## 🙋 It reports something I want to keep

Write the reason beside it. A reason is asked for, and `--all` also reports one that no longer fits:

```python
time.sleep(5)  # nocheck: <rule-id> -- the device answers after five seconds
```

Whole files and folders, hard rules such as those on security, and the few rules that take no exception: [Waivers](docs/use/waivers.md).

## 📚 More

| Topic | Page |
| --- | --- |
| 🛠️ Install, image, dev stack | [Setup](docs/setup/install.md) |
| 🗄️ One database for many users | [Database](docs/setup/database.md) |
| ▶️ What each mode reads, time limit | [Check](docs/use/check.md) |
| 📦 Container images | [Image scan](docs/use/images.md) |
| 🎛️ Settings of a repository | [Settings files](docs/use/settings.md) |
| 📏 The rules and their pages | [Rules](docs/rules/README.md) |
| 🤖 Workflows, code scanning, bots | [In CI](docs/ci/workflows.md) |
| 🧠 Skills for an agent | [Agent skills](docs/setup/skills.md) |
| 🌐 The scan as a web page | [Hosted scan](docs/service/hosted.md) |
| 👩‍💻 Tests and builds of quality itself | [Development](docs/development/tests.md) |
| 🧭 Why it is as it is | [Requirements](docs/requirements/README.md) |
| 🛡️ You found a hole in quality | [Security policy](SECURITY.md) |

## 👥 Author

[Kevin Veen-Birkenbach](https://veen.world). The picture of Fino was made with AI.

## 📄 Licence

[MIT](LICENSE): use it, change it and pass it on, as long as its notice stays with it.
