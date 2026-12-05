#!/usr/bin/env bash
cat <<'EOF' > f
a && b
EOF
make | cat
