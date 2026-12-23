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
