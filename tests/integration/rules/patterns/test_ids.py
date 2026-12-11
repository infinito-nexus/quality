from tests.integration.support import report

ID_RULE = ("--rule", "clean.duplicate-id")
LITERAL = (
    "FROM python:3.12-slim\n"
    "RUN pip install --no-cache-dir . \\\n"
    "  && groupadd --system --gid 10001 media-library \\\n"
    "  && useradd --system --uid 10001 --gid 10001 --no-create-home \\\n"
    "     --shell /usr/sbin/nologin media-library \\\n"
    "  && mkdir -p /data && chown 10001:10001 /data\n"
    "USER 10001:10001\n"
)
REFERENCED = (
    "FROM python:3.12-slim\n"
    "ARG APP_UID=10001\n"
    "ARG APP_GID=${APP_UID}\n"
    "RUN pip install --no-cache-dir . \\\n"
    '  && groupadd --system --gid "${APP_GID}" media-library \\\n'
    '  && useradd --system --uid "${APP_UID}" --gid "${APP_GID}" --no-create-home \\\n'
    "     --shell /usr/sbin/nologin media-library \\\n"
    '  && mkdir -p /data && chown "${APP_UID}:${APP_GID}" /data\n'
    "USER ${APP_UID}:${APP_GID}\n"
)


def id_findings(document: dict) -> list:
    return sorted((item["path"], item["line"]) for item in document["findings"])


def all_findings(target, files: dict) -> list:
    for path, text in files.items():
        target.write(path, text)
    target.commit()
    return id_findings(report(target.check("--all", "--json", *ID_RULE)))


def test_a_literal_id_repeated_in_one_dockerfile_is_a_finding_on_each_line(target):
    assert all_findings(target, {"Dockerfile": LITERAL}) == [("Dockerfile", 3), ("Dockerfile", 4), ("Dockerfile", 6), ("Dockerfile", 7)]


def test_an_id_defined_once_and_referenced_is_no_finding(target):
    assert all_findings(target, {"Dockerfile": REFERENCED}) == []


def test_reserved_ids_and_an_id_spelled_once_are_no_finding(target):
    files = {"Dockerfile": "FROM alpine:3.20\nUSER 0\nRUN chown 0:0 /srv\nRUN chown 65534:65534 /data\nUSER 65534:65534\nRUN adduser -D -u 10001 app\nUSER app\n"}
    assert all_findings(target, files) == []


def test_an_id_twice_on_one_line_and_in_copy_chown_is_a_finding(target):
    files = {
        "Containerfile": "FROM alpine:3.20\nRUN install -d -o '20002' -g '20002' /srv\n",
        "app.Dockerfile": "FROM alpine:3.20\nCOPY --chown=30003:30003 app /app\n",
        "Dockerfile.dev": "FROM alpine:3.20\nCOPY --chown=40004 app /app\nUSER 40004\n",
    }
    assert all_findings(target, files) == [("Containerfile", 2), ("Dockerfile.dev", 2), ("Dockerfile.dev", 3), ("app.Dockerfile", 2)]


def test_the_same_id_in_two_dockerfiles_is_no_finding(target):
    files = {"a.Dockerfile": "FROM alpine:3.20\nUSER 10001\n", "b.Dockerfile": "FROM alpine:3.20\nUSER 10001\n"}
    assert all_findings(target, files) == []


def test_only_the_dockerfiles_of_the_run_are_judged(target):
    target.write("Dockerfile", LITERAL)
    target.commit()
    target.write("Containerfile", "FROM alpine:3.20\nRUN addgroup -S -g 50005 app\nRUN adduser -S -u 50005 -G app app\n")
    target.stage()
    assert id_findings(report(target.check("--staged", "--json", *ID_RULE))) == [("Containerfile", 2), ("Containerfile", 3)]
