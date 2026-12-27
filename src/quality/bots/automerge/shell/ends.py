from dataclasses import replace

TRUE, FALSE, LEFT, FAILED, RETURNED, REFUSED, JUMPED = (1 << bit for bit in range(7))
EITHER = TRUE | FALSE
SUCCEEDS = TRUE | LEFT | RETURNED | JUMPED
FAILS = FALSE | FAILED | REFUSED | JUMPED


def swapped(state: int) -> int:
    """
    Args:
        state: How a command can end, as a sum of the bits above.

    Returns:
        How it ends behind a `!`.
    """
    turned = (FALSE if state & TRUE else 0) | (TRUE if state & FALSE else 0)
    return state & ~EITHER | turned


def widen(scope, other) -> None:
    """
    Args:
        scope: A scope.
        other: One that may be there instead: what a variable holds and a
            function runs in it, they may in the first too.
    """
    for name in other.texts.keys() | scope.texts.keys():
        if name not in scope.texts or scope.texts[name] != other.held(name):
            scope.either(name, other.held(name))
    for name in other.functions.keys() | scope.functions.keys():
        known = scope.bodies(name)
        scope.functions[name] = known + tuple(body for body in other.bodies(name) if not any(body is each for each in known))


def joined(scopes: list):
    """
    Args:
        scopes: The scopes in which alternative ways through a script end.

    Returns:
        One scope for what follows them: a variable may hold what it holds in
        any of them, and only what is true in all of them is true.
    """
    first, *others = scopes
    if not others:
        return first
    found = first.copy()
    for scope in others:
        widen(found, scope)
    return replace(
        found,
        exported=frozenset.intersection(*(frozenset(scope.exported) for scope in scopes)),
        args=first.args if all(scope.args == first.args for scope in scopes) else None,
        strict=all(scope.strict for scope in scopes),
    )
