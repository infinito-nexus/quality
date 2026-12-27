from itertools import permutations

from quality.adapters.pymodules import Index
from quality.adapters.valuepinning import Pins
from tests.unit.support import Files

LINKS = 8
NEAR = "tests/test_near.py"
MIDDLE = "tests/test_middle.py"
DEEP = "tests/test_deep.py"
LINE = 8
RING = 5


def pinned(*links: int) -> str:
    tests = "".join(f"\n\ndef test_the_role_caps_three_through_{link}():\n    assert link_{link}(ROOT) == 3\n" for link in links)
    return f"from pathlib import Path\n\nfrom app.chain import {', '.join(f'link_{link}' for link in links)}\n\nROOT = Path(__file__).resolve().parents[1]\n{tests}"


def chain() -> str:
    calls = "".join(f"def link_{number}(root):\n    return link_{number + 1}(root)\n\n\n" for number in range(LINKS))
    return f"import json\n\n\n{calls}def link_{LINKS}(root):\n    return json.loads((root / 'caps.json').read_text())['web-app-a']\n"


FILES = {"app/chain.py": chain(), NEAR: pinned(LINKS), MIDDLE: pinned(LINKS - 3), DEEP: pinned(0)}


def test_a_file_is_judged_alike_whichever_files_were_read_before():
    found = []
    for order in permutations((NEAR, MIDDLE, DEEP)):
        program = Pins(Index(Files(FILES)))
        judged = {path: program.flagged(path) for path in order}
        found.append((order, judged))
    assert found == [(order, {NEAR: [LINE], MIDDLE: [LINE], DEEP: []}) for order, _ in found]


def test_a_test_is_judged_alike_wherever_it_stands_in_its_file():
    found = {}
    for order in permutations((LINKS, LINKS - 3, 0)):
        lines = Pins(Index(Files({"app/chain.py": chain(), NEAR: pinned(*order)}))).flagged(NEAR)
        found[order] = {order[(line - LINE) // 4] for line in lines}
    assert found == {order: {LINKS, LINKS - 3} for order in found}


def test_helpers_that_call_each_other_are_judged_alike_in_every_order():
    circle = (
        "import json\n\n\ndef link_0(root):\n    return link_1(root) or json.loads((root / 'caps.json').read_text())['web-app-a']\n\n\n"
        "def link_1(root):\n    return link_0(root)\n"
    )
    files = {"app/chain.py": circle, NEAR: pinned(0), DEEP: pinned(1)}
    for order in permutations((NEAR, DEEP)):
        program = Pins(Index(Files(files)))
        assert {path: program.flagged(path) for path in order} == {NEAR: [LINE], DEEP: [LINE]}


def asserting(name: str) -> str:
    return f"    assert {name} == 3\n"


def test_a_constant_of_a_module_is_judged_alike_in_every_order():
    caps = "import json\nfrom pathlib import Path\n\n\ndef load(root):\n    return json.loads((root / 'caps.json').read_text())['web-app-a']\n\n\nCAPS = load(Path(__file__).parent)\n"
    head = "from pathlib import Path\n\nfrom app.caps import CAPS, load\n\nROOT = Path(__file__).resolve().parents[1]\n"
    called, held = f"\n\ndef test_called():\n{asserting('load(ROOT)')}", f"\n\ndef test_held():\n{asserting('CAPS')}"
    files = {"app/caps.py": caps, NEAR: head + called, DEEP: head + held, MIDDLE: head + held + called}
    for order in permutations((NEAR, DEEP, MIDDLE)):
        program = Pins(Index(Files(files)))
        assert {path: program.flagged(path) for path in order} == {NEAR: [LINE], DEEP: [LINE], MIDDLE: [LINE, LINE + 4]}


def test_modules_whose_constants_need_each_other_are_judged_alike_and_in_time():
    numbers = range(RING)
    files = {
        f"app/part_{number}.py": "import json\nfrom pathlib import Path\n\n"
        + "".join(f"from app.part_{other} import VALUE_{other}, load_{other}\n" for other in numbers if other != number)
        + f"\n\ndef load_{number}(root):\n    return json.loads((root / 'caps.json').read_text())['a'] or "
        + " or ".join(f"load_{other}(root) or VALUE_{other}" for other in numbers if other != number)
        + f"\n\n\nVALUE_{number} = load_{number}(Path(__file__).parent)\n"
        for number in numbers
    }
    tests = {f"tests/test_{number}.py": f"from app.part_{number} import VALUE_{number}\n\n\ndef test_value():\n{asserting(f'VALUE_{number}')}" for number in numbers}
    found = []
    for order in (list(tests), list(reversed(tests))):
        program = Pins(Index(Files({**files, **tests})))
        found.append({path: program.flagged(path) for path in order})
    assert found == [dict.fromkeys(tests, [4])] * 2


def test_a_file_judged_twice_keeps_its_findings():
    program = Pins(Index(Files(FILES)))
    assert [program.flagged(path) for path in (MIDDLE, DEEP, MIDDLE, DEEP)] == [[LINE], [], [LINE], []]
