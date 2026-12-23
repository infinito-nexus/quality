"""
Args:
    medusa's own command line.

Returns:
    What the fake medusa beside this environment's interpreter does: this is
    the package entry `python -m medusa` starts.
"""

import runpy
import sys
from pathlib import Path

runpy.run_path(str(Path(sys.executable).with_name("medusa")), run_name="__main__")
