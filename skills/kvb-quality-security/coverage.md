# Coverage of a security.py scan

The score counts only files medusa scans; its types, exclusions and limits
come from its source.

- `not covered`: a type medusa never scans (`*.j2`, `Makefile`) or a file
  pattern it skips (`*.min.js`, `*.map`), a file that configures a linter
  (`.bandit`, `.shellcheckrc`), or a changed file that could not be read.
  Review them by hand. A file the change takes out of git but leaves on disk
  is scanned, an ignored one too.
- `not followed`: a changed link, submodule or nested repository. It leaves
  the score alone; look at where it points.
- `security: linters <names>` or `no linter found` on stderr: the linters
  medusa could start. It finds `bandit`, `gitleaks`, `hadolint`, `semgrep`
  and `shellcheck` only, none inside the repository; its other rules need no
  linter. semgrep loads its rules from the network, without metrics.
- `did not report a file with a known fault`: before the scan each linter gets
  a small file of `faults/`. One that reports nothing there, such as semgrep
  without a way to its rules, counts as missing and does not run.
- MEDUSA drops findings by the words in the path it scans. The copy lies
  below `TMPDIR`, so keep words such as `test` or `docs` out of that path.
- `run incomplete`: a scanner passed `--timeout` or the run `--deadline`,
  mostly on a loaded CPU or a long file. A plain `PER_SCANNER_TIMEOUT` number
  counts as ignoring `MEDUSA_SCANNER_TIMEOUT`, even if read elsewhere.
- `never covers`: a rerun does not help; the file stays over medusa's limit
  or out of its scan.
- On exit 4 keep the quotes of the hand value (zsh expands a bare `~100`) and
  pass the criticals you found as `--critical`.
- shellcheck's `SC1091` never counts: it only says that a sourced file was not
  followed. Read a file the change starts to source by hand.
