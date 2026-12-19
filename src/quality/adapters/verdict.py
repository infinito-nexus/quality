from quality import QualityError
from quality.ruledata import require


def check_result(adapter, tool: str, result, settings: dict, command) -> None:
    """
    Args:
        adapter: The tool's adapter module.
        tool: Tool name from tools.yml.
        result: The finished run.
        settings: The tool's entry in tools.yml.
        command: The command that ran.

    Raises:
        QualityError: The adapter's `refuse` hook refuses the exit code and
            output, the exit code is undocumented, stderr fails the tool, or
            stderr names a file the tool could not parse.
    """
    if hasattr(adapter, "refuse"):
        adapter.refuse(result, settings, command)
    documented = require(settings, "exit_codes", f"tools.yml {tool}")
    if result.code not in documented:
        raise QualityError(f"{tool} exited with undocumented code {result.code}")
    if settings.get("stderr_fails") and result.stderr:
        raise QualityError(f"{tool} reported an error while exiting {result.code}")
    if any(marker.encode() in result.stderr for marker in settings.get("parse_errors", [])):
        raise QualityError(f"{tool} could not parse a file, so it stays unchecked")
