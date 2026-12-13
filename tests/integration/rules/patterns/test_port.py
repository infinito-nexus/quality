from tests.integration.support import report

PORT_RULE = ("--rule", "clean.duplicate-port")
EXPOSED = "FROM busybox:1.37\nEXPOSE 8080\n"
LINKED = "URL = http://localhost:8080/health\n"


SERVICES = {"meta/services.yml": "ports:\n  internal:\n    http: 8080\n", "Dockerfile": EXPOSED}
DECLARED = {".quality/ports.yml": "sources:\n  - meta/services.yml\n"}


def port_findings(target, files: dict) -> list:
    for path, text in files.items():
        target.write(path, text)
    target.commit()
    document = report(target.check("--all", "--json", *PORT_RULE))
    return sorted((item["path"], item["line"]) for item in document["findings"])


def test_a_declared_port_source_defines_the_port_every_other_file_repeats(target):
    assert port_findings(target, {**DECLARED, **SERVICES}) == [("Dockerfile", 2)]


def test_without_declared_sources_a_services_file_defines_no_port(target):
    assert port_findings(target, SERVICES) == []


def test_a_port_defined_in_an_env_file_is_a_finding_everywhere_else(target):
    files = {"app.env": "PORT=8080\n", "Dockerfile": EXPOSED, "Makefile": LINKED}
    assert port_findings(target, files) == [("Dockerfile", 2), ("Makefile", 1)]


def test_a_port_without_an_env_definition_is_a_finding_in_every_file(target):
    files = {"Dockerfile": EXPOSED, "Makefile": LINKED}
    assert port_findings(target, files) == [("Dockerfile", 2), ("Makefile", 1)]


def test_a_port_on_one_line_or_only_in_env_files_is_no_finding(target):
    files = {"Dockerfile": EXPOSED, "a.env": "PORT=9000\n", "b.env": "PORT=9000\n"}
    assert port_findings(target, files) == []


def test_a_port_on_several_lines_of_one_file_is_a_finding_on_each(target):
    healthcheck = "HEALTHCHECK CMD wget -qO- http://127.0.0.1:8080/\n"
    served = 'CMD ["serve", "--port", "8080"]\n'
    files = {"Dockerfile": EXPOSED + healthcheck + served}
    assert port_findings(target, files) == [("Dockerfile", 2), ("Dockerfile", 3), ("Dockerfile", 4)]


HEALTH = "healthcheck: http://127.0.0.1:8080/health\n"


def test_roles_of_one_repository_never_match_each_other(target):
    files = {"Dockerfile": EXPOSED, "roles/a/meta/services.yml": HEALTH, "roles/b/meta/services.yml": HEALTH}
    assert port_findings(target, files) == []


def test_the_files_of_one_role_match_each_other(target):
    files = {"roles/a/files/Dockerfile": EXPOSED, "roles/a/meta/services.yml": HEALTH, "roles/b/meta/services.yml": HEALTH}
    assert port_findings(target, files) == [("roles/a/files/Dockerfile", 2), ("roles/a/meta/services.yml", 1)]


def test_a_role_without_config_files_still_counts_as_a_role(target):
    files = {"Dockerfile": EXPOSED, "roles/a/meta/services.yml": HEALTH, "roles/b/tasks/main.yml": "- debug: msg=b\n"}
    assert port_findings(target, files) == []


def test_a_role_meta_main_is_no_config_file(target):
    files = {"Dockerfile": EXPOSED, "roles/app/meta/main.yml": "description: serves on port 8080\n"}
    assert port_findings(target, files) == []


def test_a_port_in_ansible_role_files_counts(target):
    files = {
        "Dockerfile": EXPOSED,
        "roles/app/meta/services.yml": "healthcheck: http://127.0.0.1:8080/health\n",
        "roles/app/templates/compose.yml.j2": "url: http://localhost:8080/\n",
        "roles/app/tasks/main.yml": "url: http://localhost:8080/\n",
    }
    assert port_findings(target, files) == [
        ("Dockerfile", 2),
        ("roles/app/meta/services.yml", 1),
        ("roles/app/templates/compose.yml.j2", 1),
    ]


def test_a_line_naming_several_repeated_ports_is_one_finding(target):
    files = {"Dockerfile": "FROM busybox:1.37\nEXPOSE 8080 9090\n", "Makefile": "URLS = http://localhost:8080 http://localhost:9090\n"}
    assert port_findings(target, files) == [("Dockerfile", 2), ("Makefile", 1)]


def test_a_comment_naming_the_port_is_no_place(target):
    files = {"Dockerfile": EXPOSED, "Makefile": "# see http://localhost:8080\n"}
    assert port_findings(target, files) == []


def test_a_declared_exclusion_keeps_env_files_as_port_definitions(target):
    files = {".quality/ports.yml": "sources:\n  - 'config/**'\n  - '!**/*.env'\n", "app.env": "PORT=8080\n", "Dockerfile": EXPOSED}
    assert port_findings(target, files) == [("Dockerfile", 2)]


def stopped(target, declaration: str) -> str:
    target.write("app.py", "x = 1\n")
    target.write(".quality/ports.yml", declaration)
    target.commit()
    result = target.check("--all", *PORT_RULE)
    assert result.returncode == 2
    return result.stderr


def test_a_malformed_declaration_stops_the_check_without_any_build_file(target):
    assert "sources must be a non-empty list" in stopped(target, "sources: []\n")


def test_a_declaration_repeating_a_key_stops_the_check(target):
    assert "duplicate key 'sources'" in stopped(target, "sources: [config/a.yml]\nsources: [config/b.yml]\n")
