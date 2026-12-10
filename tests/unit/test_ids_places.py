import pytest

from quality.ids.places import instruction_ids, instructions


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("RUN groupadd --system --gid 10001 app", [10001]),
        ("RUN addgroup -S -g 10001 app", [10001]),
        ("RUN useradd -u 10001 -g 10002 app", [10001, 10002]),
        ("RUN adduser -D -u 10001 -G app app", [10001]),
        ("RUN /usr/sbin/useradd --uid=10001 app", [10001]),
        ("RUN usermod -u 10001 app && groupmod -g 10002 app", [10001, 10002]),
        ("RUN chown -R 10001:10002 /data", [10001, 10002]),
        ("RUN chown 10001: /data", [10001]),
        ("RUN chgrp 10002 /data", [10002]),
        ('RUN chown "10001:10001" /data', [10001, 10001]),
        ("RUN install -d -o 10001 -g 10002 -m 0755 /srv", [10001, 10002]),
        ("RUN install --owner=10001 --group=10002 a /srv/a", [10001, 10002]),
        ("COPY --chown=10001:10002 app /app", [10001, 10002]),
        ("ADD --chown=app:10002 app /app", [10002]),
        ("USER 10001:10002", [10001, 10002]),
        ('USER "10001"', [10001]),
        ("USER ${APP_UID}:${APP_GID}", []),
        ('RUN useradd --uid "$APP_UID" app', []),
        ("USER 0", []),
        ("RUN chown 0:0 /data", []),
        ("ARG APP_UID=10001", []),
        ("ENV APP_GID=10001", []),
        ("RUN apt-get install -y -o Dpkg::Options::=--force-confnew curl", []),
        ("RUN npm install -g 10001", []),
        ("RUN sort -u 10001", []),
        ("RUN chmod 10001 /data", []),
        ("RUN useradd -u10001 -g10002 app", [10001, 10002]),
        ("RUN install -o10001 -d /srv", [10001]),
        ('RUN ["useradd", "-u", "10001", "app"]', [10001]),
        ('RUN ["/bin/sh", "-c", "apt-get update && useradd -u 10001 app"]', [10001]),
        ('RUN ["bash", "-lc", "useradd -u 10001 app"]', [10001]),
        ('RUN ["sh", "-e", "-c", "useradd -u 10001 app"]', [10001]),
        ('RUN ["bash", "-o", "pipefail", "-c", "useradd -u 10001 app"]', [10001]),
        ('RUN ["useradd", "--comment", "note -u 10001", "app"]', []),
        ('RUN echo "x && useradd -u 10001 app"', []),
        ("RUN echo 'a; chown 10001 /srv' && chown 10002 /srv", [10002]),
        ("RUN echo --chown=10001", []),
        ('RUN ["sh", "-e", "-c", "useradd --comment \'note -u 10001\' app"]', []),
        ("RUN useradd --comment \"note -u 10001\" -u 10002 app", [10002]),
        ("RUN useradd -u '10001' app", [10001]),
        ('RUN ["useradd", "--comment", "it\'s", "-u", "10001", "app"]', [10001]),
        ("RUN useradd --comment it\\'s -u 10001 app", [10001]),
        ('RUN useradd --comment "say \\"-u 10001\\" here" app', []),
        ("RUN useradd --comment 'a\\' -u 10001 app", [10001]),
        ('RUN ["sh", "-e", "-c", "echo ok # ignored; useradd -u 10001 app"]', []),
        ("RUN echo ok # ignored; useradd -u 10001 app", []),
        ('RUN ["sh", "-c", "echo ok # it\'s ignored\\nuseradd -u 10001 app"]', [10001]),
        ("RUN useradd -u 10001 app # was -u 10002", [10001]),
        ("RUN echo a#b; useradd -u 10001 app", [10001]),
        ("RUN echo ok;# ignored; useradd -u 10001 app", []),
        ("RUN echo '# quoted'; useradd -u 10001 app", [10001]),
        ('RUN ["sh", "-c", "echo ok # note \\\\\\nuseradd -u 10001 app"]', [10001]),
        ("RUN useradd --comment a\\ #x -u 10001 app", [10001]),
        ("RUN echo a\\\\ #x; useradd -u 10001 app", []),
    ],
    ids=[
        "groupadd",
        "addgroup",
        "useradd",
        "busybox-adduser",
        "tool-path",
        "mod-tools",
        "chown-recursive",
        "chown-user-colon",
        "chgrp",
        "chown-quoted",
        "install-short",
        "install-long",
        "copy-chown",
        "add-chown-name",
        "user",
        "user-quoted",
        "user-references",
        "flag-reference",
        "user-root",
        "chown-root",
        "arg-definition",
        "env-definition",
        "apt-install",
        "npm-global",
        "other-tool-flag",
        "chmod-mode",
        "attached-short-flags",
        "install-attached-owner",
        "exec-form",
        "exec-form-shell",
        "exec-form-combined-flags",
        "exec-form-option-before-c",
        "exec-form-valued-option",
        "exec-form-argument-content",
        "quoted-operator",
        "quoted-separator",
        "run-chown-argument",
        "exec-form-shell-quoted-flag",
        "shell-form-quoted-flag",
        "quoted-flag-value",
        "exec-form-apostrophe",
        "escaped-apostrophe",
        "escaped-double-quote",
        "backslash-in-single-quotes",
        "exec-form-comment",
        "shell-form-comment",
        "comment-ends-at-newline",
        "comment-after-flags",
        "hash-inside-word",
        "comment-after-separator",
        "quoted-hash",
        "backslash-ends-no-comment",
        "escaped-space-before-hash",
        "escaped-backslash-before-hash",
    ],
)
def test_instruction_ids_name_the_ids_of_an_owner_context(line, expected):
    assert [number for _, number in instruction_ids([line])] == expected


def test_a_continued_instruction_maps_each_id_to_its_own_line():
    lines = ["RUN groupadd -g 10001 app \\", "# the user", "  && useradd -u 10002 app \\", "  && chown 10001 /srv"]
    [(rows, parts)] = instructions(lines)
    assert [(rows[index], number) for index, number in instruction_ids(parts)] == [(1, 10001), (3, 10002), (4, 10001)]


def test_a_deeply_nested_exec_array_falls_back_to_the_shell_form():
    assert instruction_ids(["RUN " + "[" * 100000 + " && useradd -u 10001 app"]) == [(0, 10001)]


def test_an_empty_line_keeps_a_continuation_open():
    [(rows, parts)] = instructions(["RUN useradd \\", "", "  -u 10001 app"])
    assert [(rows[index], number) for index, number in instruction_ids(parts)] == [(3, 10001)]


def test_continued_lines_join_without_a_separator():
    [(_, parts)] = instructions(["RUN useradd --uid=10\\", "001 app"])
    assert [number for _, number in instruction_ids(parts)] == [10001]


def test_the_body_of_a_copied_heredoc_is_no_instruction():
    lines = ["COPY <<EOF /example.Dockerfile", "USER 10001", "EOF", "USER 10002"]
    assert [rows for rows, _ in instructions(lines)] == [[1], [4]]


def test_an_indented_delimiter_ends_only_a_dash_heredoc():
    plain = ["COPY <<EOF /a", "  EOF", "USER 10001", "EOF", "USER 10002"]
    dashed = ["COPY <<-EOF /a", "\tEOF", "USER 10001"]
    assert [rows for rows, _ in instructions(plain)] == [[1], [5]]
    assert [rows for rows, _ in instructions(dashed)] == [[1], [3]]
