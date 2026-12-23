from dataclasses import dataclass, replace

from quality.adapters import Collector
from quality.ruledata import BUILTIN, REFUSED_WAIVER, UNUSED_NOCHECK, RuleData

WAIVER_CHECKS = (UNUSED_NOCHECK, REFUSED_WAIVER)


@dataclass(frozen=True, eq=False)
class Compared(RuleData):
    """
    Args:
        whole: The rule data of the checked side, which `selected` narrows
            to the rules the gate compares.
    """

    whole: RuleData

    def bindings(self) -> dict:
        """
        Returns:
            Tool to the bindings a parent runs. An external tool that one
            compared rule binds keeps every binding it has on the checked
            side, so its command and its gaps stay those of a full run; the
            builtin checks run one by one, so only the compared ones stay.
        """
        kept = {tool: self.answering(tool, bindings) for tool, bindings in self.whole.bindings().items()}
        return {tool: bindings for tool, bindings in kept.items() if bindings}

    def answering(self, tool: str, bindings: list) -> list:
        compared = [binding for binding in bindings if self.runs(binding.rule)]
        return compared if tool == BUILTIN or not compared else bindings


def comparing(session, soft: list):
    """
    Args:
        session: The running check.
        soft: Head-side findings the gate compares with the parents.

    Returns:
        The session a parent is judged with. The gate compares findings of
        one rule only with findings of the same rule, so a rule without a
        finding in soft is left out there. A nocheck counts as unused only
        after every rule ran, so a finding of WAIVER_CHECKS keeps them all.
    """
    rules = {hit.rule.id: hit.rule for hit in soft}
    if any(rule.enforcer in WAIVER_CHECKS for rule in rules.values()):
        return session
    data = Compared(**{**vars(session.data), "selected": frozenset(rules), "whole": session.data})
    return replace(session, data=data, collector=Collector(data, session.collector.runtime))
