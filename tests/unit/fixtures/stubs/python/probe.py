#!/usr/bin/env kvb-quality-python
import sys

import quality.agent.diff
import quality.agent.nofollow
import quality.agent.state
import quality.ruledata

print(quality.agent.diff.__name__, quality.agent.nofollow.__name__, quality.agent.state.__name__, quality.ruledata.__name__, file=sys.stderr)
print(sys.prefix)
