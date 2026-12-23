from tests.integration.support import report, rule_ids, rules_without_pending

EVAL = "security.eval-exec"
IGNORE = ".qualityignore.yml"
EVAL_LINE = "X = eval(input())\n"


def feature_with(target, ignore_on_main: str | None, ignore_on_feature: str) -> None:
    target.write("a.py", "x = 1\n")
    if ignore_on_main is not None:
        target.write(IGNORE, ignore_on_main)
    target.commit()
    target.git("checkout", "-q", "-b", "feature/x")
    target.write("a.py", EVAL_LINE)
    target.write(IGNORE, ignore_on_feature)
    target.commit()


def test_a_full_scan_with_waivers_from_the_base_keeps_a_hard_finding_the_change_waives_itself(target, tmp_path):
    feature_with(target, None, f"- rule: {EVAL}\n  paths: [a.py]\n  reason: self exempted\n")
    rules = str(rules_without_pending(tmp_path / "rules"))
    assert EVAL not in rule_ids(target.check("--all", "--rules", rules, "--json"))
    result = target.check("--all", "--rules", rules, "--waivers-from", "main", "--json")
    assert result.returncode == 1
    assert EVAL in rule_ids(result)
    assert report(result)["ignored"] == []


def test_a_full_scan_with_waivers_from_the_base_honours_a_waiver_the_base_holds(target, tmp_path):
    reviewed = f"- rule: {EVAL}\n  paths: [a.py]\n  reason: reviewed on main\n"
    feature_with(target, reviewed, f"- rule: {EVAL}\n  paths: [b.py]\n  reason: moved\n{reviewed}")
    rules = str(rules_without_pending(tmp_path / "rules"))
    result = target.check("--all", "--rules", rules, "--waivers-from", "main", "--json")
    assert result.returncode == 0, result.stderr
    assert [entry["reason"] for entry in report(result)["ignored"]] == ["reviewed on main"]


def test_waivers_from_needs_a_full_scan(target):
    target.write("a.py", "x = 1\n")
    target.commit()
    result = target.check("--staged", "--waivers-from", "main")
    assert result.returncode == 2
    assert "--waivers-from needs --all" in result.stderr
