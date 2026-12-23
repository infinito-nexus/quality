import shutil
from pathlib import Path

STUBS = Path(__file__).resolve().parent / "fixtures" / "stubs"


def install_stub(directory: Path, name: str, stub: str, behaviour: dict) -> Path:
    """
    Args:
        directory: Folder the stub goes into, created when missing.
        name: File name the stub is installed under, such as the tool it fakes.
        stub: Path of the stub program below STUBS, such as shell/tool.sh.
        behaviour: What the stub reads at run time, one file per key in the
            folder `<name>.stub` beside it, which a reinstall replaces;
            shell/tool.sh reads log, log_format (name, args or pwd), touch,
            stdout, cat, stderr, background, sleep, signal and exit.

    Returns:
        The installed, executable stub.
    """
    directory.mkdir(parents=True, exist_ok=True)
    installed = directory / name
    shutil.copyfile(STUBS / stub, installed)
    installed.chmod(0o755)
    data = directory / f"{name}.stub"
    shutil.rmtree(data, ignore_errors=True)
    data.mkdir()
    for key, value in behaviour.items():
        (data / key).write_text(str(value), encoding="utf-8")
    return installed
