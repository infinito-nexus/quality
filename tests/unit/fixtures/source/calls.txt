#!/usr/bin/env bash
cd "$(dirname "$0")/.." && make gone >log 2>&1
(cd /tmp/redis && make install)
make -C web gone
make --directory=web build
make -C "${CLONE_DIR}" gone
make -C "${REPO_ROOT}" gone deploy
sudo -E make -k -j 4 gone
nix develop --command make gone
scripts/entry.sh make gone
echo "make gone"
cat <<USAGE
make sure that make gone works
USAGE
apt-get install -y make gone
make deploy-"${stage}" "gone"
make deploy-allmode=fast
make -f other.mk gone
status="$(make gone)" version=$(make gone)
cd /srv/build
make gone
cd "${REPO_ROOT}/web"
make build
make deploy
