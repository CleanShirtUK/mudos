# mudos-coreunlock.efi: clang + lld, no libraries (efi/ is yoppeh/efi's headers).
# The built file is committed (the image build has no Windows-target linker);
# `make check` rebuilds it and fails if it differs from the committed one.
TARGET = mudos-coreunlock.efi
CFLAGS = -I efi -DEFI_PLATFORM=1 -target x86_64-unknown-windows -ffreestanding -fno-stack-protector \
         -mno-red-zone -mno-sse -nostdlib -O2 -Wall -Wextra -Werror
LDFLAGS = -fuse-ld=lld -Wl,-entry:efi_main -Wl,-subsystem:efi_application -Wl,/Brepro

$(TARGET): coreunlock.c
	clang $(CFLAGS) $(LDFLAGS) -o $@ $<

check: coreunlock.c
	clang $(CFLAGS) $(LDFLAGS) -o /tmp/mudos-coreunlock-check.efi $<
	cmp /tmp/mudos-coreunlock-check.efi $(TARGET)

.PHONY: check
