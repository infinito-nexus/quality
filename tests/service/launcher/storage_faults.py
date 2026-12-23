import errno
import os

CREATE = ("link", "mkdir")
CHANGE = (*CREATE, "chmod", "ftruncate", "rename", "unlink", "utime")


class Stopped(BaseException):
    pass


def ahead(hook, change):
    def watched(*args, **options):
        hook()
        return change(*args, **options)

    return watched


def watch(monkeypatch, launcher, names, hook):
    """
    Args:
        monkeypatch: Undoes the patches when its test or context ends.
        launcher: The launcher module, whose open() with a mode creates a file.
        names: Functions of os that hook runs ahead of.
        hook: Called without arguments ahead of each such call and of each created file.
    """
    os_open = os.open

    def opened(path, *mode, **options):
        if mode:
            hook()
        return open(path, *mode, **options)

    def os_opened(path, flags, *mode, **options):
        if flags & os.O_CREAT:
            hook()
        return os_open(path, flags, *mode, **options)

    for name in names:
        monkeypatch.setattr(os, name, ahead(hook, getattr(os, name)))
    monkeypatch.setattr(launcher, "open", opened, raising=False)
    monkeypatch.setattr(os, "open", os_opened)


def stop_after(monkeypatch, launcher, number):
    """
    Args:
        monkeypatch: Undoes the patches when its test or context ends.
        launcher: The launcher module.
        number: Changes of the state directory that still happen; the next one and all after it raise Stopped, as after a kill no handler runs either.
    """
    done = []

    def step():
        if len(done) >= number:
            raise Stopped
        done.append(None)

    watch(monkeypatch, launcher, CHANGE, step)


def bound_names(monkeypatch, launcher, state, most):
    """
    Args:
        monkeypatch: Undoes the patches when its test or context ends.
        launcher: The launcher module.
        state: The state directory; on its tmpfs every name in it costs an inode, a hard link too.
        most: Names state may hold; creating one more fails with ENOSPC.
    """

    def need_inode():
        if sum(1 for _path in state.rglob("*")) >= most:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    watch(monkeypatch, launcher, CREATE, need_inode)
