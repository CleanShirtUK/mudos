#!/usr/bin/env bash
# Binaries compiled when the image is built (the shell, its Discord helper and
# RetroArch's console build), so an install need not compile them on the
# console. Each one is good only beside the libraries it was built against:
#   prebuilt.sh record BIN...   print "package version" for each package that
#                               owns a library BIN links to directly; fails if
#                               one is not a package's (a library the image
#                               would not install)
#   prebuilt.sh check FILE      succeed only if every package FILE lists is
#                               installed at that version
# install.sh compiles as before whenever check fails.
set -euo pipefail
cmd=${1:?usage: $0 record BIN... | check FILE}; shift
case $cmd in
record)
    for bin in "$@"; do
        while read -r soname path; do
            # The Discord SDK's library comes with the source, not a package.
            [[ $soname == libdiscord_partner_sdk.so ]] && continue
            [[ -n $path && -e $path ]] || { echo "$bin: $soname not found" >&2; exit 1; }
            pacman -Qqo "$path" 2>/dev/null || { echo "$bin: $path is no package's" >&2; exit 1; }
        done < <(
            needed=$(readelf -d "$bin" | sed -n 's/.*(NEEDED).*\[\(.*\)\]/\1/p')
            for so in $needed; do
                printf '%s %s\n' "$so" "$(ldd "$bin" | awk -v so="$so" '$1 == so && $2 == "=>" {print $3}')"
            done)
    done | sort -u | xargs -r pacman -Q
    ;;
check)
    file=${1:?}
    [[ -s $file ]] || exit 1
    while read -r pkg version; do
        [[ $(pacman -Q "$pkg" 2>/dev/null) == "$pkg $version" ]] || { echo "prebuilt: $pkg is not $version" >&2; exit 1; }
    done < "$file"
    ;;
*) echo "unknown command $cmd" >&2; exit 2 ;;
esac
