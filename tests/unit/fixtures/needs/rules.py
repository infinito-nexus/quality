import sys
import time

from tests.integration.support import shared_rules

print(shared_rules(()), flush=True)
time.sleep(float(sys.argv[1]))
