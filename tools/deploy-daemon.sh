#!/usr/bin/env bash
# Push a commit to dev, then put its daemon on a console: backup, idle check,
# swap, health check, roll back. Nothing reaches the console unless origin/dev
# holds the commit. Ask whoever is using the console first.
#   tools/deploy-daemon.sh root@mudos-handheld.local [commit]
set -euo pipefail
cd "$(dirname "$0")/.."
host=${1:?usage: tools/deploy-daemon.sh root@<console> [commit]}
commit=$(git rev-parse --verify "${2:-HEAD}^{commit}")

if ! git push origin "$commit:refs/heads/dev"; then
    echo "push failed: nothing deployed" >&2
    exit 1
fi
if [ "$(git ls-remote origin refs/heads/dev | cut -f1)" != "$commit" ]; then
    echo "origin/dev is not ${commit:0:8}: nothing deployed" >&2
    exit 1
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git archive "$commit" daemon/mudosd | tar x -C "$work"        # the commit, not the working tree
(cd "$work/daemon" && find . -type f -exec sha256sum {} + | LC_ALL=C sort -k2) > "$work/sums"

cat > "$work/remote.sh" <<'REMOTE'
set -u
D=$1; NAME=$2; L=/usr/lib/mudos; B=/root/mudos-backup-$NAME; new=
trap 'rm -rf "$D"; [ -z "$new" ] || rm -rf "$L/daemon.new"' EXIT
sums(){ (cd "$1" && find . -type f -not -path '*__pycache__*' -exec sha256sum {} + | LC_ALL=C sort -k2); }
ctl(){ runuser -u mudos -- env XDG_RUNTIME_DIR="/run/user/$(id -u mudos)" mudosctl "$@"; }
idle(){
    local run units p a
    run=$(ctl library.running) && [ "$run" = null ] || { echo "a game is running, or the daemon does not answer"; return 1; }
    units=$(systemctl --user -M mudos@ list-units --no-legend --plain 'mudos-game*')
    [ -z "$units" ] || { echo "busy: $units"; return 1; }
    for p in /proc/[0-9]*; do
        a=$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null) || continue
        case "${a,,}" in
            *upc.exe*|*ubisoftconnect.exe*|*battle.net.exe*|*wineserver*|*umu-run*|*mudos-game-wrapper*|*optima-cli*|*maxima-cli*)
                echo "busy: ${a:0:80}"; return 1;;
        esac
    done
}
sums "$D/daemon" | cmp -s - "$D/sums" || { echo "damaged on the way: nothing changed"; exit 1; }
[ ! -e "$B" ] || { echo "$B exists: nothing changed"; exit 1; }
idle || { echo "not idle: nothing changed"; exit 2; }
mkdir -m700 "$B" && cp -a "$L/daemon" "$B/" && cp -a "$L/bin/maxima-umu-run" "$B/" \
    && [ "$(sums "$B/daemon")" = "$(sums "$L/daemon")" ] || { echo "backup failed: nothing changed"; exit 1; }
echo "backup: $B"
new=1; rm -rf "$L/daemon.new"
cp -r "$D/daemon" "$L/daemon.new" && chown -R root:root "$L/daemon.new" && chmod -R u=rwX,go=rX "$L/daemon.new" \
    || { echo "copy failed: nothing changed"; exit 1; }
idle || { echo "not idle any more: nothing changed"; exit 2; }
mv "$L/daemon" "$L/daemon.old" && mv "$L/daemon.new" "$L/daemon" && systemctl --user -M mudos@ restart mudosd
ok=; for _ in $(seq 30); do sleep 1; ctl library.running >/dev/null 2>&1 && { ok=1; break; }; done
sleep 25
[ "$(systemctl --user -M mudos@ is-active mudosd)" = active ] || ok=
[ "$(systemctl --user -M mudos@ show -p NRestarts --value mudosd)" = 0 ] || ok=
sums "$L/daemon" | cmp -s - "$D/sums" || ok=
if [ -z "$ok" ]; then
    rm -rf "$L/daemon"; cp -a "$B/daemon" "$L/daemon"; rm -rf "$L/daemon.old"
    systemctl --user -M mudos@ restart mudosd
    echo "unhealthy: ROLLED BACK"; exit 3
fi
rm -rf "$L/daemon.old"; echo "deployed and healthy"
REMOTE

dir=/root/mudos-deploy-${commit:0:8}
ssh "$host" "rm -rf $dir && mkdir -m700 $dir"
scp -qr "$work/daemon" "$work/sums" "$work/remote.sh" "$host:$dir/"
ssh "$host" "bash $dir/remote.sh $dir $(date +%Y%m%d-%H%M%S)-${commit:0:8}"
