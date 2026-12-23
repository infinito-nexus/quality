# kvb-quality-audit

Release security audit of [requirement 011](../../docs/requirements/audit/011-release-security-audit.md).

## Attribution

`upstream/` is the `skills/security-audit` directory of
[cloudflare/security-audit-skill](https://github.com/cloudflare/security-audit-skill)
at commit `c1c8a8c1471069fb0e188eeaff69b8e8db6564a8`, unchanged, under the MIT
licence in `upstream/LICENSE`, which names the copyright holder. `lock.json` holds
the sha256 of every file; `scripts/audit.py` refuses to run when one differs.

## The medusa that counts

`medusa` in `lock.json` names the one release of
[medusa-security](https://pypi.org/project/medusa-security/) an audit takes its
report from. The operator installs it with `pipx install medusa-security==<version>`
(`--force` over another one). To move to a new release, install it, read what
changed, and write its version and the output of this command into `lock.json`,
run in the `medusa` folder of its `site-packages`:

```bash
find . -type f -not -path '*/__pycache__/*' -printf '%P\n' | LC_ALL=C sort | xargs -d '\n' sha256sum | sha256sum
```

The digest covers medusa's own package, not the Python and the libraries it
runs with. The first line of the `medusa` found on `PATH` names that Python, so
all three stay as safe as the account that owns them.
