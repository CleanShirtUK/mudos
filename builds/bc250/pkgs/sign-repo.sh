#!/usr/bin/env bash
# Sign an already built BC-250 repository using the release key in this GnuPG
# keyring. The signed files can be copied back to the publishing machine.
set -euo pipefail

if [[ $# != 3 || ! $1 =~ ^[[:xdigit:]]{40}$ ]]; then
    echo "Usage: $0 FULL_KEY_FINGERPRINT UNSIGNED_PACKAGE_DIRECTORY NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi
fingerprint=${1^^}
source_dir=$(realpath "$2")
output_dir=$(realpath -m "$3")
[[ -d "$source_dir" && ! -e "$output_dir" ]] || { echo "Use an existing package directory and a new output directory." >&2; exit 2; }
shopt -s nullglob
packages=()
for name in umr cyan-skillfish-governor-smu; do
    candidates=()
    for file in "$source_dir/$name"-*.pkg.tar.zst; do
        [[ $(pacman -Qqp "$file") == "$name" ]] && candidates+=("$file")
    done
    if (( ${#candidates[@]} != 1 )); then
        echo "Put exactly one built $name package in the input directory." >&2
        exit 2
    fi
    packages+=("${candidates[0]}")
done

mkdir -p "$(dirname "$output_dir")"
stage=$(mktemp -d "$(dirname "$output_dir")/.mudos-bc250-signed.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT
(
    cd "$stage"
    for package in "${packages[@]}"; do
        cp -- "$package" .
        filename=${package##*/}
        gpg --local-user "$fingerprint" --detach-sign -- "$filename"
    done
    repo-add --sign --key "$fingerprint" mudos-bc250.db.tar.gz ./*.pkg.tar.zst
    # The release host does not serve symlinks. Keep the names pacman uses.
    for file in mudos-bc250.{db,db.sig,files,files.sig}; do
        cp -L -- "$file" "$file.real"
        mv -f -- "$file.real" "$file"
    done
    gpg --armor --export "$fingerprint" > mudos-bc250.asc
    [[ -s mudos-bc250.asc ]]
    for file in *.pkg.tar.zst mudos-bc250.db mudos-bc250.files; do
        gpg --verify "$file.sig" "$file"
    done
)
mv -T -- "$stage" "$output_dir"
