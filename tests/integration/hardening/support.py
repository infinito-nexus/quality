from pathlib import Path

from tests.integration.support import rule_for
from tests.unit.stubs import install_stub

F401 = rule_for("F401")


def plant_canary(directory: Path, name: str, marker) -> Path:
    """
    Args:
        directory: Folder the canary program goes into.
        name: File name of the canary.
        marker: File the canary creates once it runs.

    Returns:
        The executable canary.
    """
    return install_stub(directory, name, "shell/tool.sh", {"touch": marker})


def python_canary(marker) -> str:
    return f'import pathlib\n\npathlib.Path("{marker}").write_text("fired")\n'
