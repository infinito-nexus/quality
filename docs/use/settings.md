# Settings files

`.qualityignore.yml` and the files below `.quality/` tell quality what a repository wants. Quality also checks repositories of other people, so it reads these files as untrusted input ([requirement 036](../requirements/scan/036-settings-files.md)). What they may hold stands under [Code scanning](../ci/scanning.md), [Layer contracts](../rules/architecture.md), [Pins](../rules/pins.md#pins), [Conventions](../rules/conventions.md), [Waivers](waivers.md), [Agent repositories](../rules/agents.md#agent-repositories), [Version SPOT](../rules/pins.md#version-spot) and [Time limit](check.md#time-limit).

A settings file that quality cannot read stops the check with exit 2 and a sentence that names the file. `is not valid YAML` also stands for a repeated key, a list as a key and lists or mappings nested deeper than 100 levels. A link in place of a settings file is refused, and so is a NUL character (`"\0"`) in a text.

The limits below are checked before any tool runs, for `.qualityignore.yml` and every `.yml` file below `.quality/`, and no setting raises them. The sentence names the line where the part that is too large starts, except for the size and the `%` lines. Each key, text, number, list and mapping counts as one value. An alias (`*name`) counts as everything it stands for, and entries merged in with `<<` count too.

| Limit | At most |
| --- | --- |
| size of a file, and of the files below `.quality/` together | 524,288 bytes |
| entries of a mapping | 512 |
| keys and values of a file below `.quality/` | 2,000 |
| keys and values of `.qualityignore.yml` | 20,000 |
| characters of all texts of a file | 524,288 |
| length of a key or a number | 1,024 characters |
| directives, lines that start with `%` such as `%TAG` | 10 |
