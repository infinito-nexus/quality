import json
import os
import pathlib
import shutil
import subprocess
import sys
import time


def nearest(folder, name):
    """
    Returns:
        The file name nearest to folder, upwards, else None.
    """
    return next((above / name for above in (folder, *folder.parents) if (above / name).exists()), None)


def configured(folder, name):
    """
    Returns:
        Whether the file nearest() finds switches rules off.
    """
    found = nearest(folder, name)
    return found is not None and "skip" in found.read_text()


def worded(word):
    """
    Returns:
        The word with TREE as the scanned folder, of NEAREST:<name> the file
        nearest() finds from there.
    """
    if word.startswith("NEAREST:"):
        return str(nearest(target, word.removeprefix("NEAREST:")))
    return word.replace("TREE", str(target))


def linter(name):
    """
    Returns:
        The program medusa would start for name: from the environment it
        takes for active, else from its own, else from PATH.
    """
    beside = pathlib.Path(os.environ.get("VIRTUAL_ENV") or sys.prefix, "bin", name)
    return str(beside) if os.access(beside, os.X_OK) else shutil.which(name)


args = sys.argv[1:]
here = pathlib.Path(__file__)
here.with_name("argv.json").write_text(json.dumps(args))
here.with_name("home.txt").write_text(os.environ["HOME"])
here.with_name("timeout.txt").write_text(os.environ.get("MEDUSA_SCANNER_TIMEOUT", "unset"))
if os.environ.get("MEDUSA_FAKE_CHILD"):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    here.with_name("child.txt").write_text(str(child.pid))
here.with_name("pid.txt").write_text(str(os.getpid()))
time.sleep(float(os.environ.get("MEDUSA_FAKE_SLEEP", "0")))
pathlib.Path(os.environ["HOME"], ".medusa").mkdir()
target, out = pathlib.Path(args[1]), pathlib.Path(args[args.index("-o") + 1])
out.mkdir(parents=True)
limit = int(os.environ.get("MEDUSA_FAKE_FILE_LIMIT", str(2 * 1024 * 1024)))
said = {}
for name, *words in json.loads(os.environ.get("MEDUSA_FAKE_LINTERS", "[]")):
    program = linter(name)
    if program:
        said[name] = subprocess.run([program, *map(worded, words)], capture_output=True, text=True, check=False).stdout
here.with_name("linters.json").write_text(json.dumps(said))
here.with_name("tree.json").write_text(json.dumps(sorted(str(p.relative_to(target)) for p in target.rglob("*") if p.is_file())))
here.with_name("tmpdir.txt").write_text(os.environ["TMPDIR"])
here.with_name("environment.json").write_text(json.dumps(dict(os.environ)))
findings, taken, counted = [], 0, 0
for path in sorted(p for p in target.rglob("*") if p.is_file()):
    if path.suffix.lower() not in (".py", ".json", ".js") and not path.name.startswith("Dockerfile"):
        continue
    if path.name == os.environ.get("MEDUSA_FAKE_LOSE") or any(p in str(path.relative_to(target)) for p in ("build", "env")):
        continue
    taken += 1
    if path.stat().st_size > limit:
        continue
    counted += path.read_bytes().count(b"\n") + 1
    if configured(pathlib.Path.cwd(), "medusa.yml") or configured(path.parent, ".bandit"):
        continue
    cut = int(os.environ.get("MEDUSA_FAKE_LINE_LIMIT", "50000"))
    for number, text in enumerate(path.read_text().split("\n")[:cut], 1):
        for severity in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"):
            if "MARK-" + severity in text:
                findings.append({
                    "severity": severity, "rule_id": "FAKE-" + severity, "file": str(path), "line": number,
                    "code": text,
                })
        if "MARK-FILE" in text:
            findings.append({"severity": "MEDIUM", "rule_id": "FAKE-FILE", "file": str(path), "line": None})
        if "MARK-BEYOND" in text:
            findings.append({"severity": "MEDIUM", "rule_id": "FAKE-FILE", "file": str(path), "line": 1000000})
        if "MARK-LINTER" in text:
            findings.append({"severity": "MEDIUM", "scanner": "AnsibleScanner", "rule_id": None, "code": "yaml-truthy", "file": str(path), "line": 0, "issue": f"{path}: {text} not in {target.parent}/home, which is {target.parent.name}/home"})
if not taken:
    print("No files found to scan")
    sys.exit(0)
report = {"findings": findings, "scan_summary": {"files_scanned": taken, "lines_scanned": counted}}
if os.environ.get("MEDUSA_FAKE_SHAPE") == "other":
    report = {"issues": findings}
if os.environ.get("MEDUSA_FAKE_SHAPE") == "nocounts":
    report = {"findings": findings, "scan_summary": {"files_scanned": taken}}
(out / "medusa-scan-20261104-120000.json").write_text(json.dumps(report))
sys.stdout.write(os.environ.get("MEDUSA_FAKE_STDOUT", "").replace("TREE", str(target)))
sys.exit(int(os.environ.get("MEDUSA_FAKE_EXIT", "0")))
