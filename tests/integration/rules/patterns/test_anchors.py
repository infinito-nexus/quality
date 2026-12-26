import pytest

from tests.integration.support import findings_of_rule, quality, report

RULE = "clean.markdown-broken-link"
FLAGS = {"staged": ("--staged",), "base": ("--base", "main"), "all": ("--all",)}


def lost(target, mode: str) -> list:
    return findings_of_rule(target.check(*FLAGS[mode], "--json", "--rule", RULE), RULE)


def test_a_link_to_a_heading_its_file_does_not_hold_is_a_finding(target):
    target.write("docs/guide.md", "# Guide\n\n## Set up: the server\n")
    target.write("docs/README.md", "# Docs\n\n## Index\n")
    target.write(
        "README.md",
        "# Title\n\n[here](#title) and [gone](#titel)\n[a](docs/guide.md#set-up-the-server)\n[b](docs/guide.md#set-up)\n[c](docs/#index) [d](docs/#list)\n[code](run.py#L3) [part](run.py#main) [line](docs/guide.md#L3)\n",
    )
    target.write("run.py", "x = 1\n")
    target.stage()
    assert lost(target, "staged") == [("README.md", 3), ("README.md", 5), ("README.md", 6)]


@pytest.mark.parametrize("mode", ["staged", "base"])
def test_a_reworded_heading_names_the_link_it_breaks_in_an_untouched_file(target, mode):
    target.write("guide.md", "# Guide\n\n## Set up\n\n## Use\n")
    target.write("README.md", "# Title\n\n[old](guide.md#gone)\n[a](guide.md#set-up)\n[b](guide.md#use)\n")
    target.start_feature(mode)
    target.write("guide.md", "# Guide\n\n## Install\n\n## Use\n")
    target.advance(mode)
    assert lost(target, mode) == [("README.md", 4)]


def test_a_dead_link_of_an_agent_guide_is_a_finding(target):
    target.write("docs/guide.md", "# Guide\n")
    target.write("AGENTS.md", "# Agents\n\n[a](docs/guide.md)\n[b](docs/gone.md)\n")
    target.stage()
    assert lost(target, "staged") == [("AGENTS.md", 4)]


def test_no_second_rule_reports_the_dead_link_of_an_agent_guide(target):
    def reported(link: str) -> set:
        target.write("AGENTS.md", f"# Agents\n\n{part}\n\n[a]({link})\n")
        target.stage()
        return {(item["rule"], item["path"], item["line"]) for item in report(target.check("--staged", "--json"))["findings"]}

    part = quality(target.path, "export", "agents").stdout.rstrip("\n")
    target.write(".quality/agents.yml", "")
    target.write("docs/guide.md", "# Guide\n")
    line = part.count("\n") + 5
    assert reported("docs/gone.md") - reported("docs/guide.md") == {(RULE, "AGENTS.md", line)}


def test_a_heading_only_a_template_knows_is_not_looked_up(target):
    target.write("a/README.md", "# A\n")
    target.write("b/GUIDE.md", "# {{ title }}\n")
    target.write("c/GUIDE.md", "# C\n")
    target.write("templates/README.md.j2", "# {{ title }}\n\n## Quick Setup\n")
    target.write("README.md", "# T\n\n[a](a/README.md#quick-setup)\n[b](b/GUIDE.md#anything)\n[c](c/GUIDE.md#quick-setup)\n")
    target.commit()
    assert lost(target, "all") == [("README.md", 5)]


def test_a_nocheck_on_its_line_waives_a_lost_heading(target):
    target.write("README.md", f"# T\n\n[a](#gone) <!-- nocheck: {RULE} -- the site build adds this section -->\n[b](#gone)\n")
    target.stage()
    assert lost(target, "staged") == [("README.md", 4)]


def test_a_heading_is_found_behind_a_byte_order_mark_and_an_unread_file_is_not_judged(target):
    target.write("bom.md", "\ufeff# Title\n\n[a](#title)\n[b](#gone)\n")
    (target.path / "wide.md").write_text("# Wide\n", encoding="utf-16")
    (target.path / "link.md").symlink_to("wide.md")
    target.write("README.md", "# T\n\n[a](wide.md#wide)\n[b](wide.md#gone)\n[c](link.md#wide)\n[d](link.md#gone)\n")
    target.stage()
    assert lost(target, "staged") == [("README.md", 4), ("bom.md", 4)]
