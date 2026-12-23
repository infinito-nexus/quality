import gc
import time

CPU_FLOOR = 0.005
GROWTH = 16
ROUNDS = 5
SLOWDOWN_LIMIT = 3


def spent(call) -> float:
    started = time.process_time()
    call()
    return time.process_time() - started


def cpu_seconds(call) -> float:
    """
    Args:
        call: Function to run.

    Returns:
        The least CPU time of three runs.
    """
    return min(spent(call) for _ in range(3))


def slowdowns(run, size: int, build) -> list:
    """
    Args:
        run: Function of one input.
        size: Size of a small input.
        build: Function of a size, making the input.

    Returns:
        How many times as long one input of GROWTH times the size takes as
        GROWTH small ones, round by round until one is below SLOWDOWN_LIMIT:
        about 1 in linear time and GROWTH in quadratic time. The garbage
        collector is off meanwhile, since its passes take longer once an
        input outgrows the processor's cache, which depends on the host.
    """
    small, large = build(size), build(size * GROWTH)
    found = []
    gc.disable()
    try:
        for _ in range(ROUNDS):
            reference = spent(lambda: [run(small) for _ in range(GROWTH)])
            found.append(spent(lambda: run(large)) / max(reference, CPU_FLOOR))
            if found[-1] < SLOWDOWN_LIMIT:
                break
    finally:
        gc.enable()
    return found
