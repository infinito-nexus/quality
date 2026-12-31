# Online checks

A dead link and a deleted image look fine in a file; only a request shows them. `quality check --online`, with `--all`, `--staged` or `--base REF`, sends those requests for three rules ([requirement 017](../requirements/rules/017-generic-checks-from-core.md), wave 2):

| Rule | Asks | Finding |
| --- | --- | --- |
| `clean.unreachable-url` | the server of each literal URL in a tracked text file | 404, 410, or a host without a DNS entry |
| `version.image-missing` | the registry of each pinned image, `.quality/pins.yml` included | the registry does not serve the tag or digest |
| `version.image-pin-class` | the registry of each image pinned by a digest without a tag | the registry publishes a version tag |

- **No verdict is no finding**: without `--online`, without a network and behind a proxy each rule is `not_covered`. So is a host that times out or answers 401, 403, 429 or 5xx, with the reason and the number of its links or images. The DNS counts as reachable once one of the `canaries` in the rule answers.
- **A change answers for what it adds**: `--staged` and `--base` leave out every target that the files of the change held before.
- **What counts as a link**: a URL that starts with `http://` or `https://` and is written out in full. One with a placeholder, a pattern or a private host in it is no link. An escaped spelling such as `https:\/\/` and an IPv6 address are not read.
- **Waivers**: `.qualityignore.yml` and a nocheck keep a target from being asked for. One for `clean.unreachable-url` or `version.image-missing`, or for the whole group `clean` or `version`, is never called unused, because a check without requests cannot know.
- **A digest that is meant**: mark it with the `waiver` marker of `.quality/pins.yml`. Any other waiver of `version.image-pin-class` counts as unused there, because without `--online` the rule finds nothing in a digest. The marker does not hide an image that is gone: `version.image-missing` still asks for it.
- **The files choose the addresses, so they are not trusted**: only http and https on ports 80 and 443, only public addresses, none of this machine or its own IPv6 network. The address is checked on the connection itself and again after each of at most five redirects. No token, cookie, `.netrc` or user name of yours leaves. A link whose query names a secret, such as `token` or `X-Amz-Signature` (`secrets` in the rule), is not sent but `not_covered`; a secret in the path of a link cannot be told apart and is sent. A registry gets the anonymous token that the token service it names hands to anybody. One request at a time goes to a host, HEAD first, and only status and headers are read, apart from the token and the tag list of a registry.
- **Bounds**: the `online` settings of each rule in `rules/clean.yml` and `rules/version.yml` limit the time per request, and the time and the number of requests per rule, and the size of an answer. What a bound cuts off is `not_covered`, with the count. The requests also end 30 seconds before the [time limit](check.md#time-limit) of the whole check.
- **Behind a proxy**: when one of `HTTP_PROXY`, `HTTPS_PROXY` or `ALL_PROXY` is set, nothing is asked. The proxy would look up the name itself, so nothing could check which address a request reaches.
- **What a host learns**: the address of the machine, as with any request, and which link or image was asked for. So the flag is off unless it is given. Before the first link or image of a rule, the hosts of its `canaries`, such as github.com or registry-1.docker.io, are asked in turn until one answers, even when no file names them; that request names no link or image.
- **Code scanning**: `--sarif` refuses `--online`. An upload replaces the earlier results, so the next one that gets no answer would close the alert of a dead link.
- **Hosted scan**: it never sends these requests. Only the command line sets the flag, no file of the repository and no variable, and its scan container has no network.

## What leaves your machine

No command sends a file of your repository away, with one exception: `quality bots apply --apply` writes the bot files it made into your own repository on GitHub. What each command asks from others:

| Command | Asks | Sends |
| --- | --- | --- |
| `quality check` with `--staged`, `--base` or `--all` | nobody; when no database is there, it runs `quality db update` once, unless you give `--no-db-update` | nothing |
| `quality check --online` | the server of each link, the registry of each image | the address of the link, the name of the image |
| `quality check --github` | the API of GitHub | the name of the repository, of its branches, settings and accounts, and your token |
| `quality db update` | the places that serve the databases | nothing about your repository |
| `quality db update --licenses <repository>` | api.deps.dev, a service of Google, for PyPI, npm, crates.io, Go, Maven and NuGet; repo.packagist.org; rubygems.org | name and version of each pinned package, a private one included |
| `quality image` | nobody, it reads images docker already holds; without a database as `quality check` | nothing |
| `quality bots apply` | the API of GitHub | as `--github`; with `--apply` also settings, labels and the bot files, as a pull request |

Three ways to use quality take your code somewhere else by their nature: the [workflows](../ci/workflows.md) run on the machines of GitHub, the [hosted scan](../service/hosted.md) on the server that offers it, and a [skill](../setup/skills.md) hands what it reads to the model your agent uses.
