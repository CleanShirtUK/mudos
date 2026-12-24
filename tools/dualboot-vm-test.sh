#!/usr/bin/env bash
# Disposable QEMU test of the live installer's "Install alongside" partitioning.
#
# No root needed on the host: boots the host's own kernel in KVM with the host
# filesystem shared read-only (9p) and a sparse 120 GiB scratch disk, then runs
# tools/dualboot_vm_check.py as root inside the VM. That script builds a fake
# existing system (EFI partition with sentinel boot files + Btrfs/ext4/NTFS with
# sentinel user files) and checks that installing Mudos alongside leaves it intact.
#
# Usage: tools/dualboot-vm-test.sh [A B C D R E F P U O X]   (scenario letters; default: all but X)
#
# X cuts the VM's power partway through an install alongside, for real: the VM
# restarts without a sync, and a second one goes on with the same disk.
# Needs: qemu-system-x86_64, /dev/kvm, gcc with static glibc, cpio, mkfs.btrfs,
# mkfs.fat. sgdisk (gptfdisk) and ntfsresize (ntfsprogs) are taken from PATH or
# extracted from pacman packages into the scratch directory.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KVER="$(uname -r)"
# Updated without a restart: the running kernel's files are gone, use a newer one.
[[ -r /usr/lib/modules/$KVER/vmlinuz ]] ||
    KVER=$(basename "$(dirname "$(ls -d /usr/lib/modules/*/vmlinuz | sort -V | tail -n1)")")
KERNEL="/usr/lib/modules/$KVER/vmlinuz"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/mudos-dualboot-vm.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
LOG="${MUDOS_DUALBOOT_LOG:-/tmp/mudos-dualboot-vm.log}"

[[ -r $KERNEL ]] || { echo "No readable kernel at $KERNEL" >&2; exit 2; }
[[ -w /dev/kvm ]] || { echo "/dev/kvm is not writable" >&2; exit 2; }

mkdir -p "$WORK/share/bin" "$WORK/share/lib" "$WORK/initrd/m" "$WORK/pkgs"

# Tools the live ISO has but a desktop may not.
need_pkg() {   # need_pkg <binary> <package>
    command -v "$1" >/dev/null && return 0
    local pkg url
    pkg=$(ls /var/cache/pacman/pkg/"$2"-[0-9]*.pkg.tar.zst 2>/dev/null | tail -n1 || true)
    if [[ -z $pkg ]]; then
        url=$(pacman -Sp "$2" 2>/dev/null | tail -n1)
        [[ $url == http* ]] || { echo "Cannot find package $2" >&2; exit 2; }
        pkg="$WORK/pkgs/$(basename "$url")"
        curl -sfL -o "$pkg" "$url"
    fi
    mkdir -p "$WORK/pkgs/$2"
    tar -C "$WORK/pkgs/$2" -xf "$pkg"
    [[ -d $WORK/pkgs/$2/usr/bin ]] && cp -a "$WORK/pkgs/$2/usr/bin/." "$WORK/share/bin/"
    [[ -d $WORK/pkgs/$2/usr/lib ]] && cp -a "$WORK/pkgs/$2/usr/lib/." "$WORK/share/lib/"
    return 0
}
need_pkg sgdisk gptfdisk
need_pkg ntfsresize libntfs-3g
need_pkg ntfsresize ntfsprogs

# PID 1: load 9p, mount the host read-only, chroot, run the check.
cat > "$WORK/init.c" <<'EOF'
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
static void load(const char *p) {
    int fd = open(p, O_RDONLY | O_CLOEXEC);
    if (fd < 0 || syscall(SYS_finit_module, fd, "", 4) != 0) perror(p);
    if (fd >= 0) close(fd);
}
int main(void) {
    mkdir("/proc", 0755); mkdir("/dev", 0755); mkdir("/root", 0755);
    mount("proc", "/proc", "proc", 0, NULL);
    mount("devtmpfs", "/dev", "devtmpfs", 0, NULL);
    load("/m/netfs.ko.zst"); load("/m/9pnet.ko.zst"); load("/m/9pnet_virtio.ko.zst"); load("/m/9p.ko.zst");
    if (mount("host", "/root", "9p", MS_RDONLY, "trans=virtio,version=9p2000.L,msize=262144") == 0) {
        mount("work", "/root/run", "9p", 0, "trans=virtio,version=9p2000.L,msize=262144");
        mount("proc", "/root/proc", "proc", 0, NULL);
        mount("sysfs", "/root/sys", "sysfs", 0, NULL);
        mount("devtmpfs", "/root/dev", "devtmpfs", 0, NULL);
        mount("tmpfs", "/root/mnt", "tmpfs", 0, NULL);
        mount("tmpfs", "/root/tmp", "tmpfs", 0, NULL);
        if (chroot("/root") == 0 && chdir("/") == 0) {
            pid_t pid = fork();
            if (pid == 0) {
                char *argv[] = {"/bin/sh", "/run/vm-run.sh", NULL};
                char *envp[] = {"PATH=/run/bin:/usr/bin:/usr/sbin", "HOME=/tmp", "LANG=C.UTF-8",
                                "LD_LIBRARY_PATH=/run/lib", "PYTHONDONTWRITEBYTECODE=1", NULL};
                execve(argv[0], argv, envp);
                _exit(127);
            }
            int st = 0;
            waitpid(pid, &st, 0);
            printf("VM-EXIT %d\n", WIFEXITED(st) ? WEXITSTATUS(st) : 255);
            fflush(stdout);
        }
    } else perror("mount host");
    sync();
    reboot(RB_POWER_OFF);
    return 0;
}
EOF
gcc -static -O2 -o "$WORK/initrd/init" "$WORK/init.c"
M="/usr/lib/modules/$KVER/kernel"
cp "$M/fs/netfs/netfs.ko.zst" "$M/net/9p/9pnet.ko.zst" "$M/net/9p/9pnet_virtio.ko.zst" "$M/fs/9p/9p.ko.zst" "$WORK/initrd/m/"
(cd "$WORK/initrd" && find . | cpio -o -H newc --quiet | gzip) > "$WORK/initrd.gz"

# boot <arguments for the check>: one VM, on the disk as the last one left it
boot() {
    printf 'export MUDOS_REPO=%q\nexec python3 %q %s\n' "$REPO" "$REPO/tools/dualboot_vm_check.py" "$*" \
        > "$WORK/share/vm-run.sh"
    timeout 5400 qemu-system-x86_64 -enable-kvm -cpu host -m 3072 -smp 2 -nographic -no-reboot \
    -kernel "$KERNEL" -initrd "$WORK/initrd.gz" -append "console=ttyS0 quiet panic=-1" \
    -fsdev local,id=h,path=/,security_model=none,readonly=on -device virtio-9p-pci,fsdev=h,mount_tag=host \
    -fsdev "local,id=w,path=$WORK/share,security_model=none" -device virtio-9p-pci,fsdev=w,mount_tag=work \
    -drive "file=$WORK/disk.img,if=virtio,format=raw,cache=unsafe" 2>&1 || true
}

echo "Running the dual-boot VM test (log: $LOG)…"
if [[ "$*" == X ]]; then
    : > "$LOG"
    for cut in 0 1 2 3 4 5 8 12 20; do
        for action in continue remove; do
            rm -f "$WORK/disk.img" "$WORK/share/cut.json"
            truncate -s 120G "$WORK/disk.img"
            boot cut $cut >> "$LOG"
            [[ -s $WORK/share/cut.json ]] || { echo "FAIL: cut $cut did not happen, see $LOG" >&2; exit 1; }
            boot after $action > "$WORK/after.log"
            cat "$WORK/after.log" >> "$LOG"
            tr -d '\r' < "$WORK/after.log" | grep '^RESULT' || { echo "FAIL: cut $cut, $action, see $LOG" >&2; exit 1; }
        done
    done
    echo "PASS: power cut and second start"
    exit 0
fi
truncate -s 120G "$WORK/disk.img"
boot "$@" > "$LOG"

sed -n '/^=== Summary ===/,/^VM-EXIT/p' "$LOG" | tr -d '\r'
grep -q '^VM-EXIT 0' "$LOG" || { echo "FAIL: see $LOG" >&2; exit 1; }
echo "PASS: dual-boot VM test"
