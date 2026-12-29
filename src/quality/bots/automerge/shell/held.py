import re
from collections import Counter
from dataclasses import dataclass, field, replace

from quality.bots.automerge.shell.signature.commits import HEAD
from quality.bots.automerge.shell.signature.trail import Trail
from quality.bots.automerge.shell.signature.verdict import unheeded
from quality.bots.automerge.shell.texts import (
    ACTOR,
    ACTOR_TEXT,
    ANY_OF,
    ENV_FILE,
    OUTPUT_FILE,
    REST,
    UNSURE,
    checked,
    compact,
)

READING_LIMIT = 8
UNDEFINED = ()
CONTEXTS = {
    "github.event.pull_request.head.sha": (HEAD,),
    "github.event.sender.login": (ACTOR,),
    "github.actor": (ACTOR,),
    "github.env": (ENV_FILE,),
    "github.output": (OUTPUT_FILE,),
}


@dataclass
class Held:
    """
    Args:
        operator: Matches text that names the operator.
        contexts: Context path of an expression to every text it may stand
            for.
        texts: Variable to every text it may hold, HEAD standing for the head
            commit of the labeled event and ACTOR for who set the label. Past
            READING_LIMIT they are one text behind ANY_OF.
        exported: The variables a program it starts sees too.
        functions: Shell function to every body it may have, UNDEFINED among
            them when it may have none.
        args: The arguments of the script or function, None when unknown.
        strict: True while the shell stops at a failing command.
        unsigned: The commit, as commits.fixed() names it, that GitHub is
            taken not to have verified; empty when nothing asks for that.
        asked: Gets each commit a script asks GitHub about, in this scope and
            in every one made of it.
        hiding: Gets each `trap` that can end a failed check well, as hide()
            names it and as `asked` is kept. With None no `trap` ends one
            well.
        followed: How often the text a function prints was looked for, as
            `asked` is kept.
        writes: How often a script wrote each file, in this scope and in
            every one made of it. What is in the file stands in the texts.
        trail: Gets what the commands of the script start on the way to a
            merge, in every scope made of this one.
        loose: The files that another command may write at any time or under
            another name, as `writes` is kept.
        vague: The files among the `writes` with a variable in their name, as
            `writes` is kept.
        action: Tells the use of a local action whose steps run apart from
            every other one, empty for the steps of the job.
        pinned: The variables that the step gives which uses the local action.
            Inside it they win over what a step writes to GITHUB_ENV.
    """

    operator: re.Pattern
    contexts: dict = field(default_factory=lambda: dict(CONTEXTS))
    texts: dict = field(default_factory=lambda: {"GITHUB_ACTOR": (ACTOR,)})
    exported: frozenset = frozenset({"GITHUB_ACTOR"})
    functions: dict = field(default_factory=dict)
    args: tuple | None = ()
    strict: bool = False
    unsigned: str = ""
    asked: set = field(default_factory=set, compare=False)
    hiding: set | None = field(default_factory=set, compare=False)
    followed: Counter = field(default_factory=Counter, compare=False)
    writes: Counter = field(default_factory=Counter, compare=False)
    loose: set = field(default_factory=set, compare=False)
    vague: set = field(default_factory=set, compare=False)
    trail: Trail = field(default_factory=Trail, compare=False)
    action: str = ""
    pinned: frozenset = frozenset()

    def copy(self) -> "Held":
        return replace(self, texts=dict(self.texts), functions=dict(self.functions))

    def context(self, path: str) -> tuple:
        """
        Args:
            path: The context path of an expression.

        Returns:
            Every text it may stand for, none when nobody knows. An output
            that a step followed to its end does not write is empty.
        """
        rest = f"{path.rpartition('.')[0]}.{REST}"
        return next((self.contexts[key] for key in (path, rest) if key in self.contexts), ())

    def unsure(self, texts: tuple) -> str:
        """
        Args:
            texts: The texts a value may be.

        Returns:
            All of them as one text in which nothing proves something, behind
            ANY_OF when there are several.
        """
        text = " ".join(texts if len(texts) == 1 else (ANY_OF, *texts))
        return compact(self.operator.sub(UNSURE, ACTOR_TEXT.sub(UNSURE, text.replace(HEAD, UNSURE))))

    def limited(self, texts) -> tuple:
        """
        Args:
            texts: The texts a value may be.

        Returns:
            Each of them once, or all of them as one past READING_LIMIT.
        """
        found = tuple(dict.fromkeys(texts))
        return found if len(found) <= READING_LIMIT else (self.unsure(found),)

    def held(self, name: str) -> tuple:
        """
        Returns:
            Every text the variable may hold, itself when nothing is known.
        """
        return self.texts[name] if name in self.texts else (f"${{{name}}}",)

    def bodies(self, name: str) -> tuple:
        return self.functions[name] if name in self.functions else (UNDEFINED,)

    def hold(self, name: str, texts) -> None:
        self.texts[name] = checked(self.limited(unheeded(texts)))

    def forget(self, name: str) -> None:
        self.texts.pop(name, None)

    def doubt(self, names) -> None:
        """
        Args:
            names: Variables that may hold something nobody can follow.
        """
        held = {name: self.texts[name] for name in names if name in self.texts}
        if self.unsigned:
            self.texts.update({name: self.limited((UNSURE, *texts)) for name, texts in held.items()})
        else:
            self.texts.update({name: (self.unsure((" ".join((UNSURE, *texts)),)),) for name, texts in held.items()})

    def either(self, name: str, others: tuple) -> None:
        """
        Args:
            name: A variable.
            others: Texts it may hold besides its own.
        """
        self.hold(name, self.held(name) + others)
