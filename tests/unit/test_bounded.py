import os
import resource
import subprocess

import pytest

from quality.process import Unfinished, bound, run_bounded, started

WANTED = 100_000
NO_RESOURCE = 99


def test_a_process_within_its_limits_gives_its_whole_output(tmp_path):
    done = run_bounded(["head", "-c", str(WANTED), "/dev/zero"], str(tmp_path), dict(os.environ), 60, {resource.RLIMIT_FSIZE: WANTED})
    assert (done.code, len(done.stdout)) == (0, WANTED)
    assert list(tmp_path.iterdir()) == []


def test_a_process_past_its_limits_is_ended(tmp_path):
    with pytest.raises(Unfinished):
        run_bounded(["yes"], str(tmp_path), dict(os.environ), 60, {resource.RLIMIT_FSIZE: WANTED})


def test_a_limit_nobody_can_set_leaves_no_process_behind(tmp_path):
    proc = started(["sleep", "60"], str(tmp_path), dict(os.environ), (subprocess.DEVNULL, subprocess.DEVNULL, subprocess.DEVNULL))
    with pytest.raises(ValueError):
        bound(proc, {NO_RESOURCE: 1})
    assert proc.returncode is not None
