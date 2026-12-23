import io
import os

from quality import repo

TEXT = b"same text\n"
OID = "a" * 40


def test_many_files_of_one_text_keep_two_files_open(tmp_path, monkeypatch):
    opened = []
    create = repo.create_exclusive

    def counted(path):
        opened.append(len(os.listdir("/proc/self/fd")))
        return create(path)

    monkeypatch.setattr(repo, "create_exclusive", counted)
    paths = [tmp_path / str(number) for number in range(20)]
    stream = io.BytesIO(f"{OID} blob {len(TEXT)}\n".encode() + TEXT + b"\nnext")
    repo.copy_one_blob(stream, OID, paths)
    assert {path.read_bytes() for path in paths} == {TEXT}
    assert stream.read() == b"next"
    assert max(opened) - min(opened) == 1
