#!/usr/bin/env bash
# Archiso profiledef template for Mudos OS builds (merged by builds/build-iso.sh).
# Placeholders @PROFILE@ and @VERSION@ are expanded at build time.
iso_name="mudos-@PROFILE@"
iso_label="MUDOS_@LABEL@"
iso_publisher="Mudos Project <https://github.com/CleanShirtUK/mudos>"
iso_application="Mudos OS (@PROFILE@) Live Installer"
iso_version="@VERSION@"
install_dir="arch"
buildmodes=('iso')
bootmodes=(
    'bios.syslinux'
    'uefi.systemd-boot'
)
arch="x86_64"
pacman_conf="pacman.conf"
airootfs_image_type="squashfs"
airootfs_image_tool_options=('-comp' 'zstd' '-Xcompression-level' '15' '-b' '1M')
bootstrap_tarball_compression=('zstd' '-c' '-T0' '--auto-threads=logical' '--long' '-19')
file_permissions=(
    ["/etc/shadow"]="0:0:400"
    ["/root"]="0:0:750"
    ["/usr/local/bin/mudos-live-installer"]="0:0:755"
    ["/usr/lib/mudos/mudos-seed-apply"]="0:0:755"
    ["/usr/lib/mudos/mudos-installer-ui"]="0:0:755"
    ["/usr/lib/mudos/mudos-installer-session"]="0:0:755"
)
