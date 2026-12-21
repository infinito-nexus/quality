import pytest

from quality.adapters.textpresence import Tests
from tests.unit.support import def_lines, flagged_by

PATH = "tests/test_mounts.py"
GUARD = "    if not mounts:\n        return ['no bind mount']\n"
MODULE = (
    "import posixpath\nimport re\nfrom pathlib import Path\n\n"
    "ROOT = Path(__file__).resolve().parents[1]\n"
    "MOUNT = re.compile(r'source=(\\S+),target=(\\S+)')\n\n\n"
    "def findings(text, files):\n"
    "    mounts = MOUNT.findall(text)\n"
    "{guard}"
    "{body}\n\n\n"
    "def test_every_mount_is_a_packed_directory_at_its_own_path():\n"
    "    files = [path.relative_to(ROOT).as_posix() for path in ROOT.rglob('*')]\n"
    "    assert findings((ROOT / 'Dockerfile').read_text(), files) == []\n"
)
RELATIONS = {
    "item against a path joined from captures": (
        "    source, target = mounts[0]\n"
        "    root = target.removesuffix('/' + source)\n"
        "    return [s for s, t in mounts if t != posixpath.join(root, s)]"
    ),
    "item against the listed files": "    return [s for s, _ in mounts if not any(p.startswith(f'{s}/') for p in files)]",
}


@pytest.mark.parametrize("relation", sorted(RELATIONS))
def test_relations_between_the_captures_of_a_match_list_are_not_reported(relation):
    source = MODULE.format(guard="", body=RELATIONS[relation])
    assert flagged_by(Tests, PATH, {PATH: source}) == []


@pytest.mark.parametrize("relation", sorted(RELATIONS))
def test_a_finding_for_a_text_without_any_match_is_reported(relation):
    source = MODULE.format(guard=GUARD, body=RELATIONS[relation])
    assert flagged_by(Tests, PATH, {PATH: source}) == def_lines(source)
