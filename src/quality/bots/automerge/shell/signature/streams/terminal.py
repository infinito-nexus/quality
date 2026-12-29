PRINTS, ERRORS = "1", "2"
PRINTED = frozenset({"/dev/stdout", "/dev/fd/1", "/proc/self/fd/1"})
TERMINAL = PRINTED | {"/dev/stderr", "/dev/fd/2", "/proc/self/fd/2", "/dev/tty"}
NO_FILES = TERMINAL | {PRINTS, ERRORS, "/dev/null"}
AWAY = NO_FILES - PRINTED - {PRINTS}
