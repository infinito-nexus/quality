import pytest

from tests.integration.support import text_presence_in

HELD = ("role.yml", "a.html", "b.html", "roles/role.yml", "roles/10-play.yml", "out.txt", "version")
HEAD = (
    "#!/bin/bash\n"
    'ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"\n'
    "TOP=$(git rev-parse --show-toplevel)\n"
    'ROLE="$ROOT/role.yml"\n'
    "PAGES=(a.html b.html)\n"
    "FILES=$(find roles -name '*.yml')\n"
    "EVERY='roles/*.yml'\n"
    "OUT=$(mktemp)\n"
    "BUILT=$(jq . version)\n"
    "VERSION=$(cat version)\n"
    "TEXT=$(cat role.yml)\n"
    "PLANTED=$(cat role.yml)\n"
    'PLANTED="$PLANTED debug"\n'
    "FOUND=()\n"
    "mapfile -t FOUND < <(git ls-files)\n"
    "GROWN=()\n"
    'GROWN+=("$(git ls-files)")\n'
    "PLACED=(role.yml)\n"
    'PLACED[1]="$(git ls-files)"\n'
)
FORMS = {
    "negated": "! grep -q 'debug' FILE",
    "negated_or_fail": "! grep -q 'debug' FILE || fail 'debug left'",
    "negated_or_block": "! grep -Eq 'debug|trace' FILE || { echo left; return 1; }",
    "negated_long_option": "! grep --quiet -e debug FILE",
    "negated_fixed": "! fgrep -q debug FILE",
    "negated_redirect": "! grep -q debug < FILE",
    "negated_silent": "! grep debug FILE >/dev/null 2>&1",
    "negated_pipe": "! cat FILE | grep -q debug",
    "files_without_match": "grep -L debug FILE",
    "files_without_match_long": "grep --files-without-match debug FILE",
    "and_fail": "grep -q debug FILE && fail 'debug left'",
    "and_exit": "grep -q debug FILE && exit 1",
    "and_block": "grep -q debug FILE && { echo left >&2; return 1; }",
    "and_subshell": "grep -q debug FILE && ( echo left; exit 1 )",
    "if_exit": "if grep -q debug FILE; then\n    echo left\n    exit 1\n  fi",
    "if_fail": "if grep -q debug FILE; then fail 'debug left'; fi",
    "if_pipe": "if cat FILE | grep -q debug; then return 1; fi",
    "unequal_glob": "[[ $(cat FILE) != *debug* ]]",
    "unequal_quoted_glob": '[[ "$(cat FILE)" != *"debug"* ]] || fail left',
    "unequal_redirect": '[[ "$(<FILE)" != *debug* ]]',
    "not_equal_glob": "[[ ! $(cat FILE) == *debug* ]]",
    "not_match": '[[ ! "$(cat FILE)" =~ debug ]]',
    "negated_test": "! [[ $(cat FILE) == *debug* ]]",
    "test_and_fail": "[[ $(cat FILE) == *debug* ]] && fail left",
    "if_test": "if [[ $(cat FILE) =~ debug ]]; then exit 1; fi",
    "empty": '[ -z "$(grep debug FILE)" ]',
    "count_zero": '[ "$(grep -c debug FILE)" -eq 0 ]',
    "assert_not_contains": 'assertNotContains "$(cat FILE)" debug',
    "assert_null": 'assertNull "debug left" "$(grep debug FILE)"',
}
NAMED = {
    "constant_path": '! grep -q debug "$ROLE"',
    "path_below_the_repository": '! grep -q debug "$TOP/roles/role.yml"',
    "local_path": 'local file=role.yml; ! grep -q debug "${file}"',
    "loop_over_named_files": 'for page in a.html b.html; do ! grep -q imprint "$page" || fail "$page"; done',
    "loop_over_a_named_list": 'for page in "${PAGES[@]}"; do ! grep -q imprint "$page" || fail "$page"; done',
    "loop_over_texts": 'for word in debug token; do ! grep -q "$word" role.yml || fail "$word"; done',
    "text_in_a_constant": "[[ $TEXT != *debug* ]]",
    "text_in_a_local": 'local text; text="$(cat role.yml)"; ! grep -q debug <<<"$text"',
    "text_through_echo": 'echo "$TEXT" | grep -q debug && fail left',
    "piped_with_output_silenced": "! cat role.yml | grep debug >/dev/null",
    "pattern_is_a_system_path": "! grep -q /etc/shadow role.yml",
    "one_text_without_the_other": "if grep -q debug role.yml && ! grep -q become role.yml; then fail left; fi",
    "path_in_parts": 'local folder="$ROOT/roles"; ! grep -q debug "${folder}/role.yml"',
    "folder_entered": '( cd "$ROOT" && ! grep -q debug role.yml ) || fail left',
    "folder_above_entered": 'cd "$(dirname "$0")/.."; ! grep -q debug role.yml',
    "beside_a_presence": "grep -q become role.yml || fail missing; ! grep -q debug role.yml",
    "text_in_an_option": "! grep --regexp=debug role.yml",
    "quoted_text_in_an_option": "! grep --regexp='debug' role.yml",
    "text_of_a_constant_in_an_option": 'local word=debug; ! grep --regexp="$word" role.yml',
    "text_behind_a_quoted_option": "! grep '-e' debug role.yml",
    "text_behind_quoted_flags": "! grep '-qe' debug role.yml",
    "text_attached_to_a_quoted_option": "! grep '-edebug' role.yml",
    "text_of_a_constant_attached_to_an_option": 'local word=debug; ! grep "-e$word" role.yml',
    "text_attached_to_an_option": "! grep -eLOG role.yml",
    "quoted_text_attached_to_an_option": "! grep -e'debug' role.yml",
    "text_quoted_with_one_dash": "! grep -q '-x' role.yml",
    "text_quoted_with_two_dashes": "! grep -q '--debug' role.yml",
    "text_that_looks_like_an_option": "! grep -e '-x' role.yml",
    "text_that_looks_like_an_option_behind_the_last": "! grep -q -- '-x' role.yml",
    "two_absences": "! grep -q debug role.yml && ! grep -q trace role.yml",
}
CLEAN = {
    "text_of_a_program_in_an_option": 'local word="$(date)"; ! grep --regexp="$word" role.yml',
    "text_in_an_option_without_a_file": "! grep --regexp=role.yml",
    "lines_without_a_text_by_a_quoted_option": "! grep '-v' debug role.yml",
    "parses": "[ \"$(yq .become role.yml)\" = true ]; ! grep -q debug role.yml",
    "only_a_text_that_must_be_there": "grep -q become role.yml || exit 1; [[ $(cat role.yml) == *become* ]]",
    "only_a_text_that_must_be_there_or_fail": "if ! grep -q become role.yml; then fail missing; fi",
    "only_a_text_that_must_be_there_or_returns": "if grep -q become role.yml; then return 0; fi; fail missing",
    "folder_a_build_makes": "cd dist; ! grep -q debug role.yml",
    "folder_a_build_makes_in_a_subshell": '( cd "$ROOT/dist" && ! grep -q debug role.yml ) || fail left',
    "folder_at_the_root": "cd /srv/app; ! grep -q debug role.yml",
    "file_a_build_makes": "! grep -q debug dist/role.yml",
    "file_at_the_root": "! grep -q debug /roles/role.yml",
    "file_at_the_root_in_a_constant": 'local root=/roles; ! grep -q debug "$root/role.yml"',
    "file_a_build_makes_in_a_constant": 'local dist="$ROOT/dist"; ! grep -q debug "$dist/role.yml"',
    "runs": "./deploy.sh; ! grep -q debug role.yml",
    "output": "! ./deploy.sh | grep -q debug",
    "output_and_fail": "./deploy.sh | grep -q debug && fail left",
    "output_in_a_test": "[[ $(./deploy.sh) != *debug* ]]",
    "output_in_a_constant": "[[ $BUILT != *debug* ]]",
    "written_by_the_test": "echo x > out.txt; ! grep -q debug out.txt",
    "scan_recursive": "! grep -rq debug roles",
    "scan_recursive_listing": "grep -RL debug roles",
    "scan_glob": "! grep -q debug roles/*.yml",
    "scan_glob_in_a_loop": 'for file in roles/*.yml; do ! grep -q debug "$file" || fail "$file"; done',
    "scan_glob_in_a_constant": "! grep -q debug $EVERY",
    "scan_of_found_files": "! grep -q debug $FILES",
    "scan_loop_over_found_files": 'for file in $FILES; do grep -q debug "$file" && fail "$file"; done',
    "scan_by_find": "find roles -name '*.yml' -exec grep -l debug {} + && fail left",
    "scan_with_long_option": "! grep --dereference-recursive -q debug roles",
    "scan_of_numbered_files": "! grep -q debug roles/[0-9][0-9]-play.yml",
    "scan_loop_over_a_folder_name": 'local folder=roles; for file in "$folder"/*.yml; do ! grep -q debug "$file" || fail "$file"; done',
    "scan_of_a_filled_list": 'for file in "${FOUND[@]}"; do ! grep -q debug "$file" || fail "$file"; done',
    "scan_of_a_growing_list": 'for file in "${GROWN[@]}"; do ! grep -q debug "$file" || fail "$file"; done',
    "scan_of_an_indexed_list": 'for file in "${PLACED[@]}"; do ! grep -q debug "$file" || fail "$file"; done',
    "scan_of_arguments": 'for file in "$@"; do ! grep -q debug "$file"; done',
    "scan_of_read_names": 'while read -r file; do ! grep -q debug "$file"; done < list.txt',
    "temporary_file": '! grep -q debug "$OUT"',
    "system_file": "! grep -q 'PermitRootLogin yes' /etc/ssh/sshd_config",
    "system_file_in_a_constant": 'local log=/var/log/syslog; ! grep -q debug "$log"',
    "path_read_from_a_file": 'local file; read -r file < list.txt; ! grep -q debug "$file"',
    "temporary_path": "! grep -q debug /tmp/out.txt",
    "temporary_name": '! grep -q debug "$TMPDIR/out.txt"',
    "path_from_the_caller": '! grep -q debug "$1"',
    "path_from_the_environment": '! grep -q debug "$REPORT"',
    "temporary_folder": 'cd "$OUT"; ! grep -q debug out.txt',
    "other_check": '! grep -q debug role.yml; assertEquals 12 "$(wc -l < role.yml)"',
    "other_check_of_the_file": "[ -f role.yml ]; ! grep -q debug role.yml",
    "planted_text": "[[ $PLANTED != *become* ]]",
    "text_of_another_file": '! grep -q "$(cat version)" role.yml',
    "value_of_another_file": '! grep -q "$VERSION" role.yml',
    "value_of_another_file_in_a_test": '[[ $TEXT != *"$VERSION"* ]]',
    "scan_beside_a_named_file": "! grep -q debug role.yml roles/*.yml",
    "patterns_of_another_file": "! grep -qf patterns.txt role.yml",
    "no_text": '[[ $TEXT != "" ]]',
    "lines_without_the_text": "! grep -qv debug role.yml",
    "wanted_or_exit": 'if [[ "$(cat role.yml)" != *become* ]]; then exit 1; fi',
    "wanted_match_or_exit": 'if [ -z "$(grep become role.yml)" ]; then exit 1; fi',
    "wanted_count_or_exit": 'if [ "$(grep -c become role.yml)" -eq 0 ]; then exit 1; fi',
    "wanted_exact_count_or_exit": 'if [ "$(grep -c become role.yml)" != 1 ]; then exit 1; fi',
    "wanted_count": '[ "$(grep -c become role.yml)" != 0 ]',
    "wanted_by_a_failing_list": "! grep -q become role.yml && exit 1",
}


def shell_test(body: str) -> str:
    return f"{HEAD}test_role() {{\n  {body}\n}}\n"


def bodies(value: str) -> dict:
    return {form: check.replace("FILE", value) for form, check in FORMS.items()}


@pytest.mark.parametrize("path", ["role.yml", '"$ROLE"'])
def test_a_shell_test_is_flagged_only_where_a_named_file_lacks_a_text(target, path):
    reported = {**bodies(path), **NAMED}
    clean = {**{f"{form}_of_output": body for form, body in bodies('"$OUT"').items()}, **CLEAN}
    line = HEAD.count("\n") + 1
    found = text_presence_in(target, {f"tests/{name}_test.sh": shell_test(body) for name, body in {**reported, **clean}.items()}, HELD)
    assert found == sorted((f"tests/{name}_test.sh", line) for name in reported)
