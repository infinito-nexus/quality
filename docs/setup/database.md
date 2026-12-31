# Database

## Refresh timer for a shared database

Without `--db` the bundle lives in `$XDG_STATE_HOME/quality/db` (`~/.local/state/quality/db`), a directory cleanups of the cache do not wipe. When that place lies in the checked repository, `quality check` stops with exit 2, since a repository never brings the databases that judge it; a folder you name with `--db` is taken as it is. A bundle an older release left in `$XDG_CACHE_HOME/quality/db` (`~/.cache/quality/db`) is copied there once, verified against its digest, by the first command that opens the databases while the new location is empty; until then `--staged` reads its licence index in place, verified against the index's own digest; the old copy stays for older releases that still read it, and `rm -rf ~/.cache/quality/db` frees its space once none runs any more. When `quality check` or `quality image` finds no bundle at all, it runs `quality db update` once and goes on; when that fails (no network, a read-only sandbox), it stops with exit 2 and the same `run quality db update` message. A corrupt or stale bundle is never replaced that way. `--no-db-update` turns the update off for offline and hermetic runs, such as the hosted scan.

A bundle older than 5 days makes `quality check` warn on stderr with the date it expires and `quality db update`; at 7 days the check refuses it. On a host where several users or agents share one bundle, run the update daily from a systemd user timer. Sandboxed agents mount the bundle read-only and cannot refresh it themselves.

Keep the shared bundle one level below a directory, here `/srv/quality/db/bundle`, and give agents and containers the parent read-only, for example `- /srv/quality/db:/db:ro` with `--db /db/bundle`. An update swaps the bundle directory by a rename, so a mount of the bundle itself keeps the replaced copy. The timer and every agent name the same bundle with `--db`; without it, the update writes to the timer owner's `$XDG_STATE_HOME/quality/db` (default `~/.local/state/quality/db`, not the cache directory, which cleanups wipe). The update stages the new bundle in that parent, so the timer's owner needs write access to it: `sudo install -d -m 0755 -o "$USER" /srv/quality/db`.

`~/.config/systemd/user/quality-db-update.service`, with the absolute path that `command -v quality` prints; `UMask=0022` keeps the bundle readable for other users and containers, and a failed run, for example while a check holds the bundle, retries an hour later:

```ini
[Service]
Type=oneshot
UMask=0022
ExecStart=/usr/bin/flock /srv/quality/db/update.lock /usr/local/bin/quality db update --db /srv/quality/db/bundle
Restart=on-failure
RestartSec=1h
```

`~/.config/systemd/user/quality-db-update.timer`:

```ini
[Timer]
OnCalendar=daily
Persistent=true

[Install]
WantedBy=timers.target
```

Enable it with `systemctl --user enable --now quality-db-update.timer`, and run `loginctl enable-linger` once, so the user manager and its timer keep running while the timer's owner is logged out. Cron alternative, with the same absolute path: `0 3 * * * umask 022 && /usr/bin/flock /srv/quality/db/update.lock /usr/local/bin/quality db update --db /srv/quality/db/bundle`; cron does not retry, so after a run that a check blocked, run that command again once the check ends. Two updates of one bundle must not overlap, since the later one replaces the earlier one's bundle with the licence index it read at its start: run every manual update, `--licenses` included, under the same `flock /srv/quality/db/update.lock`.

## Kept answers of the licence scan

scancode, which serves `legal.foreign-origin` and `legal.foreign-copyright`, takes longer than all other tools together, so `quality check` keeps what it said about each file in `$XDG_CACHE_HOME/quality/scancode` (`~/.cache/quality/scancode`). A later check starts it only for the files it has no answer for, and not at all when it has them all ([requirement 032](../requirements/scan/032-fast-checks.md)).

- **What is kept**: per file the report of scancode: which of its licence rules matched on which lines, with the text of those rules, and the copyright lines, holders and authors it read, names and mail addresses included. The path of the file and the findings are not; the licence of the project, the waivers and the rules are applied anew in every check.
- **How long it counts**: for the same bytes, file name suffix, scancode with its rule data, options and calendar year. A file on which scancode timed out or may have stopped early is not kept, and the report names it as unchecked beside what was found in it.
- **When it is kept**: a first scan of many files reads them in parts of `part_files` of `rules/tools.yml` per worker, 500, and keeps the answers of each part before the next one starts. A check that is stopped, by its limit or by you, loses only the part it was in, and the next one goes on from there.
- **Who can read it**: only you. An entry that is damaged or belongs to another user counts as absent, and a folder inside the checked repository, or reached through it, is never used, so no repository brings answers of its own.
- **How large it gets**: every check that runs the licence scan cuts the store back to `store_mib` of `rules/tools.yml`, 256 MiB, also one that adds no answer; the answers nobody used for the longest time go first. You can remove the folder at any time.
- **How to go without it**: `--no-scan-store`, as the hosted scan does. scancode also reads every file, without a word about it, where the folder cannot be made, as in a read-only container, and where it or the `quality` folder above it is a link, belongs to another user or is writable by others.
