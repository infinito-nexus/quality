from pathlib import Path

from quality.export.render import DRIFT, WHERE, render
from quality.gate import code_hit
from quality.ruledata import load, require
from quality.scanning import from_snapshot


def export_files(settings: dict) -> dict:
    """
    Args:
        settings: Settings of the tool-config-drift builtin.

    Returns:
        Path relative to the repository root of each export's file to the
        export's name.
    """
    return {require(export, "file", WHERE): name for name, export in require(settings, "exports", WHERE).items()}


def tool_config_drift(item, snapshot, resources) -> list:
    """
    Args:
        item: Bound rule with its files; its settings hold every export.
        snapshot: Snapshot holding the files and the repository's
            `.quality/scanning.yml`.
        resources: The run's values; `rules_dir` gives the rule data whose
            limits the exports carry.

    Returns:
        One file-level finding per export file of this run whose content
        differs from `quality export <name>`; an export the scanning
        settings switch off is not compared. A builtin does not know its
        side, so a malformed scanning file reads as switching nothing off.
    """
    settings = item.binding.settings
    files = export_files(settings)
    present = [path for path in item.files if path in files]
    if not present:
        return []
    data = load(Path(require(resources, "rules_dir", "runtime")))
    scanning = from_snapshot(snapshot, False)
    hits = []
    for path in present:
        name = files[path]
        if scanning.disabled(name) is not None:
            continue
        if snapshot.data(path) != render(name, settings, data, scanning.docstring_style).encode("utf-8"):
            hits.append(code_hit(item.binding.rule, path, None, f"differs from quality export {name}", snapshot))
    return hits


BUILTINS = {DRIFT: tool_config_drift}
