#!/usr/bin/env bash
# Binaries compiled when the image is built (the shell, its Discord helper and
# RetroArch's console build), so an install need not compile them on the
# console. Each one is good only beside libraries it can run with:
#   prebuilt.sh record BIN...   print "package version" for each package that
#                               owns a library BIN links to directly; fails if
#                               one is not a package's (a library the image
#                               would not install)
#   prebuilt.sh check FILE      succeed only if the programs beside FILE run
#                               with what is installed here: Qt's packages at
#                               the very versions in FILE (the shell uses Qt's
#                               private API, which changes without a new
#                               soname), and for everything else the loader
#                               finds each library, symbol and symbol version.
#                               Other packages may be newer: exact versions of
#                               all of them made an image a day old compile
#                               everything on the player's PC.
#   prebuilt.sh check-bin FILE BIN...
#                               same package/Qt checks as check, then loads
#                               each named executable
#   prebuilt.sh loads BIN       that last part for one program
#   prebuilt.sh programs DIR    print the programs in DIR; fails if one is not
#                               executable (install.sh would compile it again)
# install.sh compiles as before whenever check fails.
set -euo pipefail
loads() {     # every library and symbol it wants is here
    local links bad sdk
    # The Discord helper's library is not installed yet: from the source.
    sdk=$(bash "$(dirname "${BASH_SOURCE[0]}")/../../shell/discord/find-sdk")
    links=$(LC_ALL=C LD_LIBRARY_PATH="${sdk:+$sdk/lib:}/usr/lib/mudos" ldd -r "$1" 2>&1) ||
        { echo "prebuilt: ${1##*/} can't be loaded here" >&2; return 1; }
    if bad=$(grep -m1 -E 'not found|undefined symbol|not defined in file' <<< "$links"); then
        echo "prebuilt: ${1##*/}: $bad" >&2; return 1
    fi
}
cmd=${1:?usage: $0 record BIN... | check FILE | check-bin FILE BIN... | loads BIN | programs DIR}; shift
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
        have=$(pacman -Q "$pkg" 2>/dev/null) || { echo "prebuilt: $pkg is not installed" >&2; exit 1; }
        [[ $pkg != qt6-* || $have == "$pkg $version" ]] || { echo "prebuilt: $pkg is not $version" >&2; exit 1; }
    done < "$file"
    dir=$(cd "$(dirname "$file")" && pwd)
    for bin in mudos-shell retroarch-mudos mudos-discord; do
        [[ -e $dir/$bin ]] || { [[ $bin == mudos-discord ]] && continue; echo "prebuilt: no $bin" >&2; exit 1; }
        loads "$dir/$bin" || exit 1
    done
    ;;
check-bin)
    file=${1:?}; shift
    [[ -s $file && $# -gt 0 ]] || exit 1
    while read -r pkg version; do
        have=$(pacman -Q "$pkg" 2>/dev/null) || { echo "prebuilt: $pkg is not installed" >&2; exit 1; }
        [[ $pkg != qt6-* || $have == "$pkg $version" ]] || { echo "prebuilt: $pkg is not $version" >&2; exit 1; }
    done < "$file"
    for bin in "$@"; do
        [[ -x $bin ]] || { echo "prebuilt: $bin is not executable" >&2; exit 1; }
        loads "$bin" || exit 1
    done
    ;;
loads) loads "${1:?}" ;;
programs)
    dir=${1:?}
    for bin in "$dir"/*; do
        [[ -f $bin && $(head -c4 "$bin" | tr -d '\0') == $'\x7fELF' ]] || continue
        [[ -x $bin ]] || { echo "prebuilt: $bin is not executable" >&2; exit 1; }
        printf '%s\n' "${bin##*/}"
    done
    ;;
*) echo "unknown command $cmd" >&2; exit 2 ;;
esac
