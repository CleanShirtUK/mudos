/*
 * Mudos core unlock: an EFI application run before the bootloader that turns
 * on the BC-250's two spare CPU cores (6c/12t -> 8c/16t), with a way back.
 *
 * The unlock is rw-r-r-0644's (bc250-core-unlock, MIT): queue 3 message 0x98
 * writes 0xFF over the core presence mask (SMN 0x5A870), which normally reads
 * 0x77; a warm reset then brings all eight cores up. A full power-off clears
 * it, which is why this runs at every start. Unlike bc250-efi-core-unlock
 * (Hexxeh, MIT), whose approach of running first in BootOrder this follows,
 * it uses no SMU exploit and patches no SMU firmware (those are BIOS 3 only),
 * and it keeps the original's refusal of a mask other than 0x77 (a different
 * mask suggests cores disabled because they are faulty).
 *
 * The way back is a firmware variable, MudosCoreUnlock-d17920d8-2d4e-4722-
 * 8b62-dba098fc304d, written by bc250-cores in Linux and by this program:
 *   byte 0  mode   0 off, 1 trial, 2 on
 *   byte 1  state  0 confirmed (or nothing tried), 1 an eight-core start is
 *                  waiting to be confirmed, 2 the last one never was: this
 *                  start stayed at six and Mudos shows recovery, 3 refused
 *                  (the mask was not 0x77), 4 the unlock failed
 *   byte 2  the mask as last read
 * Linux confirms a start (state 1 -> 0) once the console has run two minutes
 * (mode on) or the guided test passed (trial). A start that hangs or crashes
 * leaves state 1; the player turns the console off; at the next start this
 * program finds state 1, skips the unlock and sets 2, and Mudos shows the
 * recovery screen (reset to stock, or try again). It never loops: nothing is
 * tried again until the player chooses.
 *
 * Every path returns EFI_SUCCESS (or resets): the firmware then starts the
 * next BootOrder entry, the bootloader.
 *
 * Build: make (clang + lld). Headers: yoppeh/efi (MIT), in efi/.
 */
#include <efi.h>

#ifndef EFI_ERROR
#define EFI_ERROR(status) (((UINT64)(status) & 0x8000000000000000ULL) != 0)
#endif

#define MASK_REG 0x0005A870u
#define Q3_CMD 0x03B10A20u
#define Q3_RSP 0x03B10A80u
#define Q3_ARG 0x03B10A88u
#define MSG_WRITE_FF 0x98u
#define STOCK_MASK 0x77u

#define VAR_ATTRS 0x7u /* non-volatile, boot service, runtime access */

enum { MODE_OFF = 0, MODE_TRIAL = 1, MODE_ON = 2 };
enum { ST_OK = 0, ST_PENDING = 1, ST_FELL_BACK = 2, ST_REFUSED = 3, ST_FAILED = 4 };

static EFI_GUID VAR_GUID = {0xd17920d8, 0x2d4e, 0x4722, {0x8b, 0x62, 0xdb, 0xa0, 0x98, 0xfc, 0x30, 0x4d}};
static CHAR16 VAR_NAME[] = L"MudosCoreUnlock";

/* The SMN index/data pair in the host bridge's config space (0:0.0, 0xB8/0xBC). */
static inline void outl_(unsigned short port, unsigned int val) {
    __asm__ __volatile__("outl %0, %1" : : "a"(val), "Nd"(port));
}
static inline unsigned int inl_(unsigned short port) {
    unsigned int val;
    __asm__ __volatile__("inl %1, %0" : "=a"(val) : "Nd"(port));
    return val;
}
static unsigned int smn_rd(unsigned int reg) {
    outl_(0xCF8, 0x80000000u | 0xB8);
    outl_(0xCFC, reg);
    outl_(0xCF8, 0x80000000u | 0xBC);
    return inl_(0xCFC);
}
static void smn_wr(unsigned int reg, unsigned int val) {
    outl_(0xCF8, 0x80000000u | 0xB8);
    outl_(0xCFC, reg);
    outl_(0xCF8, 0x80000000u | 0xBC);
    outl_(0xCFC, val);
}

static int done(unsigned int st) {
    return st == 0x01 || st == 0xFF || st == 0xFE || st == 0xFD || st == 0xFC;
}

/* As bc250-unlock-cores.py's send(): wait for the queue, clear the response,
 * two argument words, the message; then wait (5 s each, at most). */
static int q3_send(EFI_SYSTEM_TABLE *st, unsigned int msg, unsigned int arg) {
    int n;
    for (n = 0; n < 2500 && !done(smn_rd(Q3_RSP)); n++) st->BootServices->Stall(2000);
    smn_wr(Q3_RSP, 0);
    smn_wr(Q3_ARG, arg);
    smn_wr(Q3_ARG + 4, 0);
    smn_wr(Q3_CMD, msg);
    for (n = 0; n < 2500; n++) {
        unsigned int r = smn_rd(Q3_RSP);
        if (done(r)) return (int)r;
        st->BootServices->Stall(2000);
    }
    return -1;
}

static void say(EFI_SYSTEM_TABLE *st, CHAR16 *text) {
    st->ConOut->OutputString(st->ConOut, text);
    st->BootServices->Stall(3000000);
}

static EFI_STATUS save(EFI_SYSTEM_TABLE *st, UINT8 *v) {
    return st->RuntimeServices->SetVariable(VAR_NAME, &VAR_GUID, VAR_ATTRS, 3, v);
}

EFI_STATUS efi_main(EFI_HANDLE image, EFI_SYSTEM_TABLE *st) {
    (void)image;
    UINT8 v[3] = {0, 0, 0};
    UINT32 attrs = 0;
    UINTN size = sizeof(v);
    if (EFI_ERROR(st->RuntimeServices->GetVariable(VAR_NAME, &VAR_GUID, &attrs, &size, v)) || size < 2)
        return EFI_SUCCESS;                     /* never set up: start as usual */
    if (v[0] == MODE_OFF)
        return EFI_SUCCESS;

    unsigned int mask = smn_rd(MASK_REG) & 0xFFu;
    v[2] = (UINT8)mask;
    if (mask == 0xFFu)
        return EFI_SUCCESS;                     /* already on: the reset below, or a warm restart */

    if (v[1] == ST_PENDING) {                   /* the last eight-core start never finished */
        v[1] = ST_FELL_BACK;
        save(st, v);
        return EFI_SUCCESS;
    }
    if (v[1] != ST_OK)                          /* fell back, refused or failed: the player decides */
        return EFI_SUCCESS;
    if (mask != STOCK_MASK) {
        v[1] = ST_REFUSED;
        save(st, v);
        return EFI_SUCCESS;
    }

    v[1] = ST_PENDING;                          /* recorded before anything is changed */
    if (EFI_ERROR(save(st, v)))
        return EFI_SUCCESS;                     /* no record, no unlock */
    int r = q3_send(st, MSG_WRITE_FF, MASK_REG);
    if (r != 0x01 || (smn_rd(MASK_REG) & 0xFFu) != 0xFFu) {
        v[1] = ST_FAILED;
        v[2] = (UINT8)(smn_rd(MASK_REG) & 0xFFu);
        save(st, v);
        say(st, L"Mudos: the spare CPU cores could not be turned on. Starting with six.\r\n");
        return EFI_SUCCESS;
    }
    st->RuntimeServices->ResetSystem(EfiResetWarm, EFI_SUCCESS, 0, (void *)0);
    for (;;) __asm__ __volatile__("hlt");
}
