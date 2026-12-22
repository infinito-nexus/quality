import os

CHANGES = ("chmod", "ftruncate", "link", "mkdir", "rename", "unlink")


class Stopped(BaseException):
    pass


class StopBefore:
    def __init__(self, monkeypatch, launcher, number):
        """
        Args:
            monkeypatch: Patches undone when the launcher may start again.
            launcher: The launcher module, whose open() counts as a change when it creates a file.
            number: Changes of the state directory that still happen; the next one and all after it raise Stopped, as
                nothing runs after a kill, no handler either.
        """
        self.left = number
        self.seen = 0
        for name in CHANGES:
            monkeypatch.setattr(os, name, self.counted(getattr(os, name)))
        monkeypatch.setattr(launcher, "open", self.opened, raising=False)
        monkeypatch.setattr(os, "open", self.created(os.open))

    def step(self):
        if self.seen >= self.left:
            raise Stopped
        self.seen += 1

    def counted(self, change):
        def stoppable(*args, **options):
            self.step()
            return change(*args, **options)

        return stoppable

    def created(self, change):
        def stoppable(path, flags, *mode, **options):
            if flags & os.O_CREAT:
                self.step()
            return change(path, flags, *mode, **options)

        return stoppable

    def opened(self, path, *mode, **options):
        if mode:
            self.step()
        return open(path, *mode, **options)
