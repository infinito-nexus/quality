def called_with(monkeypatch, owner, name: str) -> list:
    """
    Args:
        monkeypatch: The test's monkeypatch.
        owner: Module or class that holds the function.
        name: Attribute that names it.

    Returns:
        The first argument of each call from now on, in order; the list grows
        with every call.
    """
    calls = []
    original = getattr(owner, name)

    def recording(first, *arguments, **named):
        calls.append(first)
        return original(first, *arguments, **named)

    monkeypatch.setattr(owner, name, recording)
    return calls
