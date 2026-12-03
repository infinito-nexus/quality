import json
import re
from pathlib import Path

import jinja2
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = ROOT / "ansible" / "roles" / "web-app-cst-quality-check" / "templates" / "compose.yml.j2"
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:",
    "roles/sys-svc-container/templates/base.yml.j2": "base: included",
    "roles/sys-svc-container/templates/deploy.yml.j2": "deploy: included",
}
OPENS = {"compose_networks": "networks:"}
ROOT_USERS = {"0", "root"}
NETWORKS = {"networks", "container_networks"}
ATTACHMENTS = NETWORKS | {
    "volumes",
    "container_volumes",
    "volumes_from",
    "configs",
    "secrets",
    "ports",
    "container_ports",
    "environment",
    "tmpfs",
    "build",
    "extra_hosts",
    "container_extra_hosts",
}
SIZE = re.compile(r"(\d+)([kmg]?)b?", re.IGNORECASE)
POWERS = {"": 0, "k": 1, "m": 2, "g": 3}
ESCAPES = {"privileged", "cap_add", "devices", "device_cgroup_rules", "sysctls"}
NAMESPACES = {"network_mode", "pid", "ipc", "uts", "userns_mode", "cgroup"}
SHARED = re.compile(r"host|(?:container|service):.*")
CONFINEMENTS = {"seccomp", "apparmor", "label", "systempaths"}


def shared_namespaces(service: dict) -> list:
    """
    Returns:
        Each namespace key of the service that joins the host's or another
        container's namespace.
    """
    return [key for key in NAMESPACES if SHARED.fullmatch(str(service.get(key, "")))]


def unconfined(option) -> bool:
    """
    Args:
        option: One security_opt entry, such as seccomp=unconfined or
            label:disable.

    Returns:
        True where it switches a confinement off.
    """
    name, value = (re.split(r"[:=]", str(option), maxsplit=1) + [""])[:2]
    return name in CONFINEMENTS and value in {"unconfined", "disable"}


def size(value) -> int:
    """
    Args:
        value: A compose byte size, such as 16m or a bare count of bytes.

    Returns:
        Its bytes; 0 where it does not parse as one.
    """
    match = None if isinstance(value, bool) else SIZE.fullmatch(str(value))
    return int(match[1]) * 1024 ** POWERS[match[2].lower()] if match else 0


def count(value) -> int:
    """
    Returns:
        The value where it is an integer and no boolean, else 0.
    """
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


class Named(jinja2.ChainableUndefined):
    def __str__(self):
        return self._undefined_name


def lookup(name, *args, **_kwargs):
    if name in OPENS:
        return OPENS[name]
    return f"{name}: {json.dumps([str(arg) for arg in args])}"


def services() -> dict:
    """
    Returns:
        The template's services, rendered with each include and lookup as a
        key that names it and each undefined variable as its name.
    """
    environment = jinja2.Environment(loader=jinja2.DictLoader(INCLUDES), undefined=Named)
    environment.filters["bool"] = bool
    rendered = environment.from_string(COMPOSE.read_text(encoding="utf-8")).render(lookup=lookup)
    return yaml.safe_load(rendered)["services"]


def test_every_service_is_read_only_without_capabilities_privilege_gain_or_root():
    found = services()
    assert found
    for name, service in found.items():
        assert service["read_only"] is True, name
        assert service["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in service["security_opt"], name
        assert "user" not in service or service["user"].split(":")[0] not in ROOT_USERS, name


def test_no_service_gains_privilege_devices_or_a_shared_namespace():
    found = services()
    assert found
    for name, service in found.items():
        assert [key for key in service if key in ESCAPES] == [], name
        assert shared_namespaces(service) == [], name
        assert [option for option in service.get("security_opt", []) if unconfined(option)] == [], name


def test_every_service_without_a_network_of_its_own_has_none():
    for name, service in services().items():
        if not NETWORKS & service.keys():
            assert service.get("network_mode") == "none", name


def attachments(service: dict) -> list:
    return [key for key in service if key in ATTACHMENTS]


@pytest.mark.parametrize("key", ["volumes_from", "configs", "secrets"])
def test_a_service_borrowing_volumes_configs_or_secrets_holds_an_attachment(key):
    bare = {"user": "1000", "read_only": True}
    assert attachments(bare) == []
    assert attachments({**bare, key: ["other"]}) == [key]


def test_the_scan_anchor_holds_nothing_and_runs_bounded_as_a_user():
    scan = services()["scan"]
    assert attachments(scan) == []
    assert "user" in scan
    assert size(scan.get("mem_limit")) > 0
    assert count(scan.get("pids_limit")) > 0
