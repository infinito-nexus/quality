import os
import resource

import pytest

from quality import QualityError
from quality.process import run_bounded

WANTED = 100_000


def test_a_process_within_its_limits_gives_its_whole_output(tmp_path):
    done = run_bounded(["head", "-c", str(WANTED), "/dev/zero"], str(tmp_path), dict(os.environ), 60, {resource.RLIMIT_FSIZE: WANTED})
    assert (done.code, len(done.stdout)) == (0, WANTED)
    assert list(tmp_path.iterdir()) == []


def test_a_process_past_its_limits_is_ended(tmp_path):
    with pytest.raises(QualityError):
        run_bounded(["yes"], str(tmp_path), dict(os.environ), 60, {resource.RLIMIT_FSIZE: WANTED})
