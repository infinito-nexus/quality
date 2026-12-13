# Commit table, message block and pull request table

Every layout prints the same values; gate and exit code stay:

- `--commit-table <repo>`: `📁 Worktree: <top level>`, `🌿 Branch: <branch>`
  and `📊 Diff stat: <n> files +<a>/-<d>` of the staged change above the
  block. Every commit block is this table; after the commit,
  `--commit <sha>` shows that commit's diff stat and a `🔖 Commit: <sha>`
  line.
- `--message-block`: the block alone, and a row in the score journal.
  Every commit message carries it as its own paragraph right before the
  trailers, passed as one `-m` argument, so the approval prompt and git
  history show the values; git keeps it byte for byte.
- `--pr-table [--commits <base>..<head>]`: the block as a markdown table
  for a pull request body, `| Metric | Value | Meaning |`, one row per
  value, its meaning from `labels.json`, the gate last and the notes below
  the table; no journal row. With `--commits` and more than one commit in
  that range of the current directory's repository, a second table follows:
  per commit its short sha, subject, fix, break, security, legal,
  architecture, branch and history from the last block of its message, `-` where it has none.
  Every pull request body carries it, scored for the whole branch.

On a skill change add `--value <n:n|?>`, the quotient of the 💰 line (`?`
while it has no value): a `💰 Value` line after `🛡️ Security`. It changes
neither score nor gate.
