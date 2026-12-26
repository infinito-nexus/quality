from pathlib import Path

from quality import ignorefile, scanning, suppress, waivers
from quality.adapters import astgrep, rg
from quality.architecture import contract
from quality.bots.agents import switch
from quality.declared import (
    conventions,
    defaults,
    document,
    limits,
    mapping_of,
    pinfile,
    ports,
)
from quality.legal.spdx import config
from quality.ruledata import load, locate
from quality.snapshot import Snapshot

DATA = load(locate(str(Path(__file__).resolve().parents[3] / "rules")))
LEGAL = ".quality/legal.yml"
STEPS = 1000


class Held:
    """
    Args:
        path: The only file of the snapshot.
        content: What it holds.
    """

    irregular = unchecked = ()

    def __init__(self, path: str, content: bytes):
        self.files = {path: None}
        self.content = content

    def data(self, _path: str) -> bytes:
        return self.content


COMMENT_SETTINGS = DATA.tool(waivers.AST_GREP)
PRAGMAS = {"declared_pragmas": True, "pattern_steps": STEPS}
BY_SNAPSHOT = {
    conventions.PATH: [lambda snapshot: document(snapshot, conventions.PATH)],
    defaults.PATH: [defaults.strict_entries],
    scanning.SCANNING_FILE: [lambda snapshot: scanning.from_snapshot(snapshot, True)],
    ignorefile.IGNORE_FILE: [Snapshot.ignore_data],
    suppress.DECLARATION_FILE: [
        lambda snapshot: astgrep.declared(COMMENT_SETTINGS, snapshot),
        lambda snapshot: rg.allowed_pragmas(PRAGMAS, snapshot, "a rule"),
        lambda snapshot: waivers.declared_directives(DATA, snapshot),
    ],
}
READERS = {
    contract.PATH: contract.parse,
    conventions.PATH: lambda data: conventions.silenced(mapping_of(data, conventions.PATH), ["convention.a", "convention.b"]),
    defaults.PATH: lambda data: defaults.scopes(defaults.strict_entries(Held(defaults.PATH, data)), 100),
    switch.PATH: switch.read_switch,
    limits.PATH: lambda data: limits.check_seconds(mapping_of(data, limits.PATH)),
    pinfile.PATH: lambda data: pinfile.parse(mapping_of(data, pinfile.PATH)),
    ports.PATH: lambda data: ports.port_sources(Held(ports.PATH, data), dict.fromkeys(ports.BOUNDS, 100)),
    LEGAL: lambda data: config(Held(LEGAL, data), LEGAL),
    scanning.SCANNING_FILE: scanning.parse,
    suppress.DECLARATION_FILE: lambda data: suppress.declaration(data, {"python", "bash"}, STEPS),
    ignorefile.IGNORE_FILE: lambda data: ignorefile.parse(data, DATA),
}
