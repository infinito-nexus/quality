#!/usr/bin/env bash
target=${1:?name the branch to push}
usage() {
  cat <<END
usage: push <branch>
END
}
echo "$target" > .git/target
cat > .git/note <<END
kept for the next run
END
echo "the push failed;
run it again" >&2
>&2 echo "or ask for help"
read -r -p "Push now? " reply
printf '%s\n' "$reply"
{
  echo "nothing was pushed"
} >&2
echo >&2 "check the remote"
echo "no remote" > /dev/stderr
[ -n "$reply" ] || echo "use echo here"
