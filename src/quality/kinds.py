import re
from dataclasses import dataclass
from pathlib import PurePosixPath

VERSION_SUFFIX = re.compile(r"[0-9.]+$")
CODE_KIND = "code"
JINJA_KIND = "jinja"
TEMPLATE_KIND = "template"
JINJA_CODE = r"(?:\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|[^\"'])*?"
JINJA_TAG = re.compile(r"\{\{" + JINJA_CODE + r"\}\}|\{%" + JINJA_CODE + r"%\}|\{#.*?#\}", re.DOTALL)
LINE_CONTENT = re.compile(r"[^\r\n]")


def interpreter_name(word: str) -> str:
    return VERSION_SUFFIX.sub("", PurePosixPath(word.removeprefix("-S")).name)


def mask_jinja(text: str) -> str:
    """
    Args:
        text: Source of a Jinja template.

    Returns:
        The text with every expression, statement and comment tag blanked to
        spaces and its line breaks kept, so each character left keeps its
        offset, line and column. A quoted string in an expression or
        statement tag may hold its closing delimiter. An unclosed tag, or
        one with an unclosed string, stays as it is.
    """
    return JINJA_TAG.sub(lambda tag: LINE_CONTENT.sub(" ", tag.group()), text)


@dataclass(frozen=True, eq=False)
class KindMap:
    extensions: dict
    shebangs: dict
    globs: dict
    names: dict
    known: dict
    binary_names: list
    code: tuple
    markers: dict
    templates: tuple

    def kinds_of(self, path: str, first_line: bytes) -> frozenset:
        """
        Args:
            path: Path relative to the repository root.
            first_line: Start of the file, read only without a known extension.

        Returns:
            Every kind the file belongs to. Extensions, globs and names match
            case-insensitively. A name never claims a known extension:
            `Dockerfile.PY` is Python only, while globs always apply. A
            template suffix such as `.j2` adds its own kind and the kinds of
            the name without it: `deploy.sh.j2` is Jinja and shell.
        """
        found = set()
        for layer in self.layers(path):
            found |= {kind for kind, spec in self.globs.items() if spec.match_file(str(layer).lower())}
            found |= {kind for kind, stems in self.names.items() if self.named(str(layer), stems)}
            if self.suffix_kind(layer.suffix) is not None:
                found.add(self.suffix_kind(layer.suffix))
        kind = self.shebang_kind(first_line) if self.needs_first_line(path) else None
        if kind is not None:
            found.add(kind)
        return frozenset(found)

    def named(self, path: str, stems: list) -> bool:
        """
        Args:
            path: Path of a file; only its base name counts.
            stems: Lowercase names of one kind, such as dockerfile.

        Returns:
            True for a stem itself, `<x>.<stem>`, or `<stem>.<variant>` whose
            suffix names no kind and no known file type: `Dockerfile.prod`
            counts and `Dockerfile.png` or `Dockerfile.erb` does not.
        """
        name = PurePosixPath(path).name.lower()
        suffix = PurePosixPath(name).suffix
        known = suffix in self.extensions or any(suffix in listed for listed in self.known.values())
        return any(
            name == stem
            or name.endswith(f".{stem}")
            or (name.startswith(f"{stem}.") and not known)
            for stem in stems
        )

    def suffix_kind(self, suffix: str) -> str | None:
        """
        Args:
            suffix: File name suffix with its dot.

        Returns:
            Its kind, matched case-insensitively, or None.
        """
        return self.extensions.get(suffix.lower())

    def is_template(self, path: PurePosixPath) -> bool:
        return self.suffix_kind(path.suffix) in self.templates

    def parser_text(self, path: str, text: str) -> str:
        """
        Args:
            path: Path relative to the repository root.
            text: The file's decoded text.

        Returns:
            The text a builtin enforcer parses by the file's inner kind: a
            Jinja template's through mask_jinja, any other file's unchanged.
            External parsers such as hadolint never get a template; see
            parsed_kinds.
        """
        return mask_jinja(text) if self.suffix_kind(PurePosixPath(path).suffix) == JINJA_KIND else text

    def parsed_kinds(self, path: str, kinds: frozenset) -> frozenset:
        """
        Args:
            path: Path relative to the repository root.
            kinds: Every kind of the file.

        Returns:
            The kinds a parsing tool may bind: a template keeps only its
            template kinds.
        """
        if self.is_template(PurePosixPath(path)):
            return kinds & frozenset(self.templates)
        return kinds

    def layers(self, path: str) -> list:
        """
        Args:
            path: Path relative to the repository root.

        Returns:
            The path, then the path without each trailing template suffix.
        """
        current = PurePosixPath(path)
        found = [current]
        while self.is_template(current):
            current = current.with_suffix("")
            found.append(current)
        return found

    def shebang_kind(self, first_line: bytes) -> str | None:
        """
        Args:
            first_line: Start of the file.

        Returns:
            The kind of its interpreter. Every word after `env` counts.
        """
        if not first_line.startswith(b"#!"):
            return None
        names = [interpreter_name(w) for w in first_line[2:].decode("utf-8", "replace").split()]
        candidates = names[1:] if names[:1] == ["env"] else names[:1]
        return next((self.shebangs[name] for name in candidates if name in self.shebangs), None)

    def needs_first_line(self, path: str) -> bool:
        return self.suffix_kind(self.layers(path)[-1].suffix) is None

    def code_name(self, path: str) -> bool:
        """
        Args:
            path: Path of a file.

        Returns:
            True for a name without extension, other than a known binary name
            such as .DS_Store, for a code extension, and for a name of a kind
            such as Dockerfile.prod; a template counts by its name without the
            template suffix: `run.sh.j2` and `Dockerfile.prod.j2` count.
        """
        if PurePosixPath(path).name.lower() in self.binary_names:
            return False
        inner = str(self.layers(path)[-1])
        suffix = lower_suffix(inner)
        code = not suffix or self.suffix_kind(suffix) in self.code
        named = any(self.named(inner, stems) for stems in self.names.values())
        return code or suffix in self.known[CODE_KIND] or named


def lower_suffix(path: str) -> str:
    return PurePosixPath(path).suffix.lower()
