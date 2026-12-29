import sys

from tests.unit.needs import checked

print(repr(checked(sys.argv[1])), flush=True)
