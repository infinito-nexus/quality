from quality.generic.documents.releases import archive, form, start
from quality.generic.documents.update import from_release

JUDGES = {
    "changelog-sentence": form.sentenceless,
    "changelog-group-form": form.unknown_groups,
    "changelog-group-doubled": form.doubled_groups,
    "changelog-group-empty": form.empty_groups,
    "changelog-group-order": form.unordered_groups,
    "changelog-points": form.crowded_entries,
    "changelog-jump": form.vague_jumps,
    "changelog-details-link": archive.unlinked_details,
    "changelog-details-lost": archive.lost_details,
    "changelog-people": form.peopleless,
    "changelog-person-link": form.unlinked_people,
    "changelog-length": archive.overlong,
    "changelog-release-lost": archive.lost_releases,
    "changelog-archive-list": archive.misnamed_archive,
    "changelog-start": start.unstarted,
    "changelog-start-raised": start.raised,
}
BUILTINS = {name: from_release(judge) for name, judge in JUDGES.items()}
