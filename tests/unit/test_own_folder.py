import os
import stat

import pytest

from tests.integration.support import own_folder

REFUSED = "is no folder of this user alone"


def test_a_missing_folder_is_made_for_this_user_alone_and_kept(tmp_path):
    made = own_folder(tmp_path / "own")
    (made / "file").write_text("kept", encoding="utf-8")
    assert stat.S_IMODE(made.stat().st_mode) == stat.S_IRWXU
    assert (own_folder(made) / "file").read_text(encoding="utf-8") == "kept"


def test_a_folder_that_hands_on_its_group_gives_a_folder_of_its_own(tmp_path):
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared").chmod(0o2755)
    made = own_folder(tmp_path / "shared" / "own")
    assert own_folder(made) == made


def test_a_folder_others_may_open_is_refused(tmp_path):
    (tmp_path / "wide").mkdir()
    (tmp_path / "wide").chmod(0o750)
    with pytest.raises(RuntimeError, match=REFUSED):
        own_folder(tmp_path / "wide")


def test_a_link_and_a_file_are_refused(tmp_path):
    own_folder(tmp_path / "own")
    (tmp_path / "link").symlink_to(tmp_path / "own")
    (tmp_path / "file").touch(mode=0o700)
    for name in ("link", "file"):
        with pytest.raises(RuntimeError, match=REFUSED):
            own_folder(tmp_path / name)


def test_a_folder_of_another_user_is_refused(tmp_path, monkeypatch):
    own_folder(tmp_path / "own")
    monkeypatch.setattr(os, "getuid", lambda: (tmp_path / "own").stat().st_uid + 1)
    with pytest.raises(RuntimeError, match=REFUSED):
        own_folder(tmp_path / "own")
