#!/usr/bin/env bash
# Upgrade the Mudos repository only when a reviewed public key and its full
# fingerprint have both been added to the source tree.
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "Usage: $0 PACMAN_CONF PACMAN_KEYRING" >&2
    exit 2
fi
key_dir=$(cd "$(dirname "$0")" && pwd)
key="$key_dir/mudos-bc250.asc"
pin="$key_dir/mudos-bc250.fingerprint"
if [[ ! -e "$key" && ! -e "$pin" ]]; then
    exit 0
fi
[[ -f "$key" && -f "$pin" ]] || { echo "The BC-250 public key and fingerprint must be supplied together." >&2; exit 2; }
fingerprint=$(tr -d '[:space:]' < "$pin")
fingerprint=${fingerprint^^}
[[ "$fingerprint" =~ ^[0-9A-F]{40}$ ]] || { echo "Invalid BC-250 signing fingerprint." >&2; exit 2; }
scratch=$(mktemp -d)
trap 'find "$scratch" -mindepth 1 -delete; rmdir "$scratch"' EXIT
actual=$(gpg --homedir "$scratch" --batch --no-options --with-colons --show-keys "$key" \
    | awk -F: '$1=="pub" { primary=1 } $1=="fpr" && primary { print $10; primary=0 }')
# Primary fingerprints only: an unrelated second key is rejected as well.
[[ "$actual" == "$fingerprint" ]] || { echo "The BC-250 public key does not match the source fingerprint." >&2; exit 2; }

# pacman-key uses its own keyring. Trust is installed before the matching
# required-signature configuration becomes visible.
pacman-key --gpgdir "$2" --init
pacman-key --gpgdir "$2" --add "$key"
pacman-key --gpgdir "$2" --lsign-key "$fingerprint"

python3 - "$1" <<'PY'
from pathlib import Path
import re
import sys
import os
import stat
import tempfile

conf = Path(sys.argv[1])
text = conf.read_text()
start = re.compile(r"^\[mudos-bc250\][ \t]*$", re.M)
matches = list(start.finditer(text))
if len(matches) != 1:
    raise SystemExit("Expected one [mudos-bc250] section in pacman.conf.")
begin = matches[0].start()
next_repo = re.search(r"^\[", text[matches[0].end():], re.M)
end = matches[0].end() + next_repo.start() if next_repo else len(text)
section = text[begin:end]
for name, value in (
    ("SigLevel", "Required TrustedOnly"),
    ("Server", "https://github.com/CleanShirtUK/mudos/releases/download/bc250-repo-signed"),
):
    section, count = re.subn(rf"^{name}\s*=.*$", f"{name} = {value}", section, flags=re.M)
    if count != 1:
        raise SystemExit(f"Expected one {name} in the [mudos-bc250] section.")
next_text = text[:begin] + section + text[end:]
conf = Path(sys.argv[1]).resolve()
st = conf.stat()
next_text = text[:begin] + section + text[end:]
tmp_path = None
try:
    with tempfile.NamedTemporaryFile("w", dir=conf.parent, prefix=".mudos-tmp.", delete=False) as tmp:
        tmp_path = tmp.name
        tmp.write(next_text)
        tmp.flush()
        os.fchmod(tmp.fileno(), stat.S_IMODE(st.st_mode))
        if os.geteuid() == 0:
            os.fchown(tmp.fileno(), st.st_uid, st.st_gid)
        os.fsync(tmp.fileno())
    os.replace(tmp_path, conf)
    tmp_path = None
    dir_fd = os.open(conf.parent, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)
finally:
    if tmp_path is not None:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
PY
