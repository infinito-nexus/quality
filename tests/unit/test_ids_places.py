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
    ],
)
def test_instruction_ids_name_the_ids_of_an_owner_context(line, expected):
    assert [number for _, number in instruction_ids([line])] == expected


def test_a_continued_instruction_maps_each_id_to_its_own_line():
    lines = ["RUN groupadd -g 10001 app \\", "# the user", "  && useradd -u 10002 app \\", "  && chown 10001 /srv"]
    [(rows, parts)] = instructions(lines)
    assert [(rows[index], number) for index, number in instruction_ids(parts)] == [(1, 10001), (3, 10002), (4, 10001)]
