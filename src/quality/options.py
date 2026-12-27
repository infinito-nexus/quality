from dataclasses import dataclass


@dataclass(frozen=True)
class Options:
    mode: str
    ref: str | None
    rules: str | None
    db: str | None
    verbose: bool
    cwd: str
    threads: int | None
    selected: list | None
    update_missing: bool
    scan_store: bool
    visibility: str | None = None
    waivers: str | None = None
