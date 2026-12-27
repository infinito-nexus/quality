GREPS = frozenset({"grep", "egrep", "fgrep", "rg"})
PRINTERS = frozenset({"echo", "printf"})
TEE = "tee"
LOOKING = GREPS | PRINTERS | {"cat", "head", "tail", "wc", "ls", "diff", "jq"}
