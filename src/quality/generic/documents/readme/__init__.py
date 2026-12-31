from quality.generic.documents.readme import calm, sections, welcome
from quality.generic.documents.update import from_release

JUDGES = {
    "readme-picture": welcome.pictureless,
    "readme-sentence": welcome.sentenceless,
    "readme-diagram": welcome.diagramless,
    "readme-diagram-size": welcome.crowded_diagrams,
    "readme-heading-emoji": sections.plain_headings,
    "readme-section-missing": sections.missing_sections,
    "readme-section-doubled": sections.doubled_sections,
    "readme-section-order": sections.unordered_sections,
    "readme-quick-start": sections.long_quick_starts,
    "readme-quick-start-reason": sections.unreasoned,
    "readme-licence-link": sections.unlinked_licences,
    "readme-licence-name": sections.other_licences,
    "readme-author": sections.nameless_authors,
    "readme-length": calm.oversized,
    "readme-paragraph": calm.long_texts,
    "readme-list": calm.unlisted,
    "readme-badge-count": calm.crowded_tops,
    "readme-badge-donation": calm.donations_on_top,
    "readme-badge-missing": calm.missing_badges,
}
BUILTINS = {name: from_release(judge) for name, judge in JUDGES.items()}
