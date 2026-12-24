import json
import os
import pathlib
import subprocess
import sys
import time

args = sys.argv[1:]
here = pathlib.Path(__file__)
here.with_name("argv.json").write_text(json.dumps(args))
here.with_name("home.txt").write_text(os.environ["HOME"])
here.with_name("timeout.txt").write_text(os.environ.get("MEDUSA_SCANNER_TIMEOUT", "unset"))
if os.environ.get("FAKE_MEDUSA_CHILD"):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    here.with_name("child.txt").write_text(str(child.pid))
here.with_name("pid.txt").write_text(str(os.getpid()))
time.sleep(float(os.environ.get("FAKE_MEDUSA_SLEEP", "0")))
pathlib.Path(os.environ["HOME"], ".medusa").mkdir()
target, out = pathlib.Path(args[1]), pathlib.Path(args[args.index("-o") + 1])
out.mkdir(parents=True)
limit = int(os.environ.get("FAKE_MEDUSA_FILE_LIMIT", str(2 * 1024 * 1024)))
findings, taken, counted = [], 0, 0
for path in sorted(p for p in target.rglob("*") if p.is_file()):
    if path.suffix.lower() not in (".py", ".json", ".js") and not path.name.startswith("Dockerfile"):
        continue
    if path.name == os.environ.get("FAKE_MEDUSA_LOSE") or any(p in str(path.relative_to(target)) for p in ("build", "env")):
        continue
    taken += 1
    if path.stat().st_size > limit:
        continue
    counted += path.read_bytes().count(b"\n") + 1
    cut = int(os.environ.get("FAKE_MEDUSA_LINE_LIMIT", "50000"))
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
if os.environ.get("FAKE_MEDUSA_SHAPE") == "other":
    report = {"issues": findings}
if os.environ.get("FAKE_MEDUSA_SHAPE") == "nocounts":
    report = {"findings": findings, "scan_summary": {"files_scanned": taken}}
(out / "medusa-scan-20261104-120000.json").write_text(json.dumps(report))
sys.stdout.write(os.environ.get("FAKE_MEDUSA_STDOUT", "").replace("TREE", str(target)))
sys.exit(int(os.environ.get("FAKE_MEDUSA_EXIT", "0")))
