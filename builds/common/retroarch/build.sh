#!/usr/bin/env bash
# Build the console variant beside the distribution's RetroArch.
set -euo pipefail

source_dir=$(cd "$(dirname "$0")" && pwd)
destination=${1:?destination required}
cache=${2:-/var/cache/mudos/retroarch}
version=1.22.2
checksum=245ef18c8fa8fbd9fbb5eb25cf43e17c6aace2f95c1ed99873cbd794012bb232
archive="$cache/RetroArch-$version.tar.gz"
codec=$(pkg-config --modversion libavcodec 2>/dev/null || true)
# No JACK or libsixel: a console's audio is PipeWire's, and an image's prebuilt
# copy (build-iso.sh / build-prebuilt.sh) must link nothing a console does not install.
options=(--prefix=/usr --enable-vulkan --enable-sdl2 --disable-qt --disable-jack --disable-sixel)
recipe=1        # one more when the steps below change what is built
revision=$(printf '%s\n' "$recipe" "${options[@]}" | cat - "$source_dir/"*.patch | sha256sum | cut -d' ' -f1)
# FFmpeg's major version is its libraries' soname: a newer minor one runs the
# same build, and must not recompile it.
stamp="$version $revision ${codec%%.*}"
# The same build under the stamp it had until December 2026 (this whole file's
# checksum and FFmpeg's full version): keep it, minutes of compiling saved.
if [[ $revision == 9c109cfe97276e0a2bf60164c227dec0c5cec58afc349f8e1b8f6b2034faf74f ]] &&
   read -r was_version was_revision was_codec 2>/dev/null < "$destination.build" &&
   [[ $was_version == "$version" && ${was_codec%%.*} == "${codec%%.*}" &&
      $was_revision == 21b1240644acbd8bd93fd551b4a08491e8fe3b215b4edf252178aca26d6db654 ]]; then
    printf '%s\n' "$stamp" > "$destination.build.new"
    sync "$destination.build.new"
    mv -f "$destination.build.new" "$destination.build"
fi
if [[ -x "$destination" && -f "$destination.build" && $(cat "$destination.build") == "$stamp" ]] &&
   "$destination" --version >/dev/null 2>&1; then
    exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$cache"
if ! printf '%s  %s\n' "$checksum" "$archive" | sha256sum --check --status; then
    curl --user-agent mudos -fsSL --retry 3 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 -o "$work/source.tar.gz" \
        "https://codeload.github.com/libretro/RetroArch/tar.gz/refs/tags/v$version"
    printf '%s  %s\n' "$checksum" "$work/source.tar.gz" | sha256sum --check
    install -m644 "$work/source.tar.gz" "$archive"
fi
tar -xzf "$archive" --strip-components=1 -C "$work"
cd "$work"
patch -p1 < "$source_dir/live-settings.patch"
if [[ ${codec%%.*} =~ ^[0-9]+$ ]] && (( ${codec%%.*} >= 63 )); then
    patch -p1 < "$source_dir/ffmpeg-9.patch"
fi
# Keep the frontend's own symbols private. In particular, a Vulkan core must
# be able to use its own shaders' compiler libraries when it is loaded.
printf '{ local: *; };\n' > "$work/exports.map"
LDFLAGS="${LDFLAGS:+$LDFLAGS }-Wl,--version-script=$work/exports.map" \
    ./configure "${options[@]}"
nice -n 10 make -j"${MUDOS_RETROARCH_JOBS:-2}"
install -Dm755 retroarch "$destination.new"
sync "$destination.new"     # or a power cut soon after leaves an empty one
mv -f "$destination.new" "$destination"
printf '%s\n' "$stamp" > "$destination.build"
