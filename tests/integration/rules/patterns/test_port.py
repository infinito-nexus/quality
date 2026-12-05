from tests.integration.support import report

PORT_RULE = ("--rule", "clean.duplicate-port")
EXPOSED = "FROM busybox:1.37\nEXPOSE 8080\n"
LINKED = "URL = http://localhost:8080/health\n"


def port_findings(target, files: dict) -> list:
    for path, text in files.items():
        target.write(path, text)
    target.commit()
    document = report(target.check("--all", "--json", *PORT_RULE))
    return sorted((item["path"], item["line"]) for item in document["findings"])


def test_a_port_defined_in_an_env_file_is_a_finding_everywhere_else(target):
    files = {"app.env": "PORT=8080\n", "Dockerfile": EXPOSED, "Makefile": LINKED}
    assert port_findings(target, files) == [("Dockerfile", 2), ("Makefile", 1)]


def test_a_port_without_an_env_definition_is_a_finding_in_every_file(target):
    files = {"Dockerfile": EXPOSED, "Makefile": LINKED}
    assert port_findings(target, files) == [("Dockerfile", 2), ("Makefile", 1)]


def test_a_port_in_one_file_or_only_in_env_files_is_no_finding(target):
    files = {"Dockerfile": EXPOSED + "HEALTHCHECK CMD wget -qO- http://127.0.0.1:8080/\n", "a.env": "PORT=9000\n", "b.env": "PORT=9000\n"}
    assert port_findings(target, files) == []


def test_a_line_naming_several_repeated_ports_is_one_finding(target):
    files = {"Dockerfile": "FROM busybox:1.37\nEXPOSE 8080 9090\n", "Makefile": "URLS = http://localhost:8080 http://localhost:9090\n"}
    assert port_findings(target, files) == [("Dockerfile", 2), ("Makefile", 1)]


def test_a_comment_naming_the_port_is_no_place(target):
    files = {"Dockerfile": EXPOSED, "Makefile": "# see http://localhost:8080\n"}
    assert port_findings(target, files) == []
