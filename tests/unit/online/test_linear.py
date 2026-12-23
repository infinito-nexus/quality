from quality.online.images import image_places
from quality.online.links import link_places
from tests.unit.deep.support import bound_of, snapshot_of
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

HOST = "site.dev"


def run_of(rule: str, places, root, path: str):
    """
    Args:
        rule: The rule.
        places: Its reader of places.
        root: Temporary directory.
        path: File the text of a run goes to.

    Returns:
        A function that writes a text and reads its places.
    """

    def run(text: str) -> None:
        assert places(bound_of(rule, "builtin", {path: ""}), snapshot_of(root, {path: text}))

    return run


def test_links_of_one_line_are_read_in_time_linear_in_the_line(tmp_path):
    run = run_of("clean.unreachable-url", link_places, tmp_path, "a.md")
    assert slowdowns(run, 2500, lambda size: "\N{PARTY POPPER}" + f" https://{HOST}/a" * size)[-1] < SLOWDOWN_LIMIT


def test_images_of_one_compose_file_are_read_in_time_linear_in_the_file(tmp_path):
    def build(size: int) -> str:
        return "services:\n" + "".join(f"  s{index}:\n    image: ghcr.io/team/app:{index}\n" for index in range(size))

    assert slowdowns(run_of("version.image-missing", image_places, tmp_path, "compose.yml"), 20, build)[-1] < SLOWDOWN_LIMIT
