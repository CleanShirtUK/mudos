//! The devices games see, made with /dev/uinput: one Xbox 360-style pad per
//! player (with rumble), and a mouse and a keyboard for layouts.

use std::ffi::CString;
use std::fs::{File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::fd::{AsRawFd, RawFd};
use std::os::unix::fs::OpenOptionsExt;

pub const EV_SYN: u16 = 0x00;
pub const EV_KEY: u16 = 0x01;
pub const EV_REL: u16 = 0x02;
pub const EV_ABS: u16 = 0x03;
const EV_FF: u16 = 0x15;
const EV_UINPUT: u16 = 0x0101;
const UI_FF_UPLOAD: u16 = 1;
const UI_FF_ERASE: u16 = 2;
const FF_RUMBLE: u16 = 0x50;

pub const BTN_SOUTH: u16 = 0x130;
pub const BTN_EAST: u16 = 0x131;
// Linux's names: BTN_X (0x133, also called BTN_NORTH) is the Xbox pad's X,
// the west button; BTN_Y (0x134, "BTN_WEST") its Y, the north one.
pub const BTN_X: u16 = 0x133;
pub const BTN_Y: u16 = 0x134;
pub const BTN_TL: u16 = 0x136;
pub const BTN_TR: u16 = 0x137;
pub const BTN_SELECT: u16 = 0x13a;
pub const BTN_START: u16 = 0x13b;
pub const BTN_MODE: u16 = 0x13c;
pub const BTN_THUMBL: u16 = 0x13d;
pub const BTN_THUMBR: u16 = 0x13e;
pub const ABS_X: u16 = 0x00;
pub const ABS_Y: u16 = 0x01;
pub const ABS_Z: u16 = 0x02;
pub const ABS_RX: u16 = 0x03;
pub const ABS_RY: u16 = 0x04;
pub const ABS_RZ: u16 = 0x05;
pub const ABS_HAT0X: u16 = 0x10;
pub const ABS_HAT0Y: u16 = 0x11;
pub const REL_X: u16 = 0x00;
pub const REL_Y: u16 = 0x01;
pub const REL_HWHEEL: u16 = 0x06;
pub const REL_WHEEL: u16 = 0x08;
pub const BTN_LEFT: u16 = 0x110;
pub const BTN_RIGHT: u16 = 0x111;
pub const BTN_MIDDLE: u16 = 0x112;
pub const BTN_SIDE: u16 = 0x113;
pub const BTN_EXTRA: u16 = 0x114;

const fn ioc(dir: u64, nr: u64, size: u64) -> libc::c_ulong {
    ((dir << 30) | (size << 16) | ((b'U' as u64) << 8) | nr) as libc::c_ulong
}
const UI_DEV_CREATE: libc::c_ulong = ioc(0, 1, 0);
const UI_DEV_DESTROY: libc::c_ulong = ioc(0, 2, 0);
const UI_DEV_SETUP: libc::c_ulong = ioc(1, 3, 92);
const UI_ABS_SETUP: libc::c_ulong = ioc(1, 4, 28);
const UI_SET_EVBIT: libc::c_ulong = ioc(1, 100, 4);
const UI_SET_KEYBIT: libc::c_ulong = ioc(1, 101, 4);
const UI_SET_RELBIT: libc::c_ulong = ioc(1, 102, 4);
const UI_SET_ABSBIT: libc::c_ulong = ioc(1, 103, 4);
const UI_SET_FFBIT: libc::c_ulong = ioc(1, 107, 4);
const UI_SET_PHYS: libc::c_ulong = ioc(1, 108, 8);
const UI_BEGIN_FF_UPLOAD: libc::c_ulong = ioc(3, 200, 104);
const UI_END_FF_UPLOAD: libc::c_ulong = ioc(1, 201, 104);
const UI_BEGIN_FF_ERASE: libc::c_ulong = ioc(3, 202, 12);
const UI_END_FF_ERASE: libc::c_ulong = ioc(1, 203, 12);

/// Phys prefix of every device the engine makes, so the shell's fallback and
/// diagnostics can tell them from real pads.
pub const PHYS_PREFIX: &str = "mudos-inputd";

struct Abs {
    code: u16,
    min: i32,
    max: i32,
    fuzz: i32,
    flat: i32,
}

struct Spec<'a> {
    name: &'a str,
    phys: String,
    vendor: u16,
    product: u16,
    keys: &'a [u16],
    rels: &'a [u16],
    abs: &'a [Abs],
    rumble: bool,
}

/// A uinput device. Writes go out as one frame per `frame` call.
pub struct Device {
    file: File,
    pending: Vec<u8>,
}

fn check(r: libc::c_int) -> io::Result<()> {
    if r < 0 { Err(io::Error::last_os_error()) } else { Ok(()) }
}

impl Device {
    fn create(spec: Spec) -> io::Result<Device> {
        let file = OpenOptions::new()
            .read(true)
            .write(true)
            .custom_flags(libc::O_NONBLOCK | libc::O_CLOEXEC)
            .open("/dev/uinput")?;
        let fd = file.as_raw_fd();
        unsafe {
            let mut evbits = vec![EV_KEY];
            if !spec.rels.is_empty() { evbits.push(EV_REL) }
            if !spec.abs.is_empty() { evbits.push(EV_ABS) }
            if spec.rumble { evbits.push(EV_FF) }
            for ev in evbits {
                check(libc::ioctl(fd, UI_SET_EVBIT, ev as libc::c_int))?;
            }
            for k in spec.keys {
                check(libc::ioctl(fd, UI_SET_KEYBIT, *k as libc::c_int))?;
            }
            for r in spec.rels {
                check(libc::ioctl(fd, UI_SET_RELBIT, *r as libc::c_int))?;
            }
            for a in spec.abs {
                check(libc::ioctl(fd, UI_SET_ABSBIT, a.code as libc::c_int))?;
                let mut setup = [0u8; 28];
                setup[0..2].copy_from_slice(&a.code.to_ne_bytes());
                for (i, v) in [0, a.min, a.max, a.fuzz, a.flat, 0].iter().enumerate() {
                    setup[4 + 4 * i..8 + 4 * i].copy_from_slice(&v.to_ne_bytes());
                }
                check(libc::ioctl(fd, UI_ABS_SETUP, setup.as_ptr()))?;
            }
            if spec.rumble {
                check(libc::ioctl(fd, UI_SET_FFBIT, FF_RUMBLE as libc::c_int))?;
            }
            let phys = CString::new(spec.phys).unwrap_or_default();
            check(libc::ioctl(fd, UI_SET_PHYS, phys.as_ptr()))?;
            let mut setup = [0u8; 92];
            setup[0..2].copy_from_slice(&0x03u16.to_ne_bytes()); // BUS_USB
            setup[2..4].copy_from_slice(&spec.vendor.to_ne_bytes());
            setup[4..6].copy_from_slice(&spec.product.to_ne_bytes());
            setup[6..8].copy_from_slice(&0x0110u16.to_ne_bytes());
            let name = spec.name.as_bytes();
            setup[8..8 + name.len().min(79)].copy_from_slice(&name[..name.len().min(79)]);
            let effects: u32 = if spec.rumble { 16 } else { 0 };
            setup[88..92].copy_from_slice(&effects.to_ne_bytes());
            check(libc::ioctl(fd, UI_DEV_SETUP, setup.as_ptr()))?;
            check(libc::ioctl(fd, UI_DEV_CREATE))?;
        }
        Ok(Device { file, pending: Vec::with_capacity(24 * 32) })
    }

    pub fn fd(&self) -> RawFd {
        self.file.as_raw_fd()
    }

    pub fn event(&mut self, kind: u16, code: u16, value: i32) {
        self.pending.extend_from_slice(&[0u8; 16]); // timestamp: the kernel fills it
        self.pending.extend_from_slice(&kind.to_ne_bytes());
        self.pending.extend_from_slice(&code.to_ne_bytes());
        self.pending.extend_from_slice(&value.to_ne_bytes());
    }

    /// Send what `event` queued, ended by a SYN_REPORT.
    pub fn frame(&mut self) -> io::Result<()> {
        if self.pending.is_empty() {
            return Ok(());
        }
        self.event(EV_SYN, 0, 0);
        let out = std::mem::take(&mut self.pending);
        let r = self.file.write_all(&out);
        self.pending = out;
        self.pending.clear();
        r
    }
}

impl Drop for Device {
    fn drop(&mut self) {
        unsafe { libc::ioctl(self.file.as_raw_fd(), UI_DEV_DESTROY) };
    }
}

/// A rumble a game asked for: motor strengths 0..65535 and how long (0: until stopped).
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Rumble {
    pub strong: u16,
    pub weak: u16,
    pub length_ms: u16,
}

pub enum FfRequest {
    Play(Rumble),
    Stop,
}

/// The pad a game sees for one player.
pub struct Pad {
    pub dev: Device,
    effects: [Rumble; 16],
}

impl Pad {
    pub fn create(player: usize) -> io::Result<Pad> {
        let stick = |code| Abs { code, min: -32768, max: 32767, fuzz: 16, flat: 128 };
        let trigger = |code| Abs { code, min: 0, max: 255, fuzz: 0, flat: 0 };
        let hat = |code| Abs { code, min: -1, max: 1, fuzz: 0, flat: 0 };
        let dev = Device::create(Spec {
            // The Xbox 360 pad's identity: what every game, SDL and Proton know.
            name: "Microsoft X-Box 360 pad",
            phys: format!("{PHYS_PREFIX}/pad{player}"),
            vendor: 0x045e,
            product: 0x028e,
            keys: &[BTN_SOUTH, BTN_EAST, BTN_X, BTN_Y, BTN_TL, BTN_TR, BTN_SELECT, BTN_START,
                    BTN_MODE, BTN_THUMBL, BTN_THUMBR],
            rels: &[],
            abs: &[stick(ABS_X), stick(ABS_Y), stick(ABS_RX), stick(ABS_RY), trigger(ABS_Z), trigger(ABS_RZ),
                   hat(ABS_HAT0X), hat(ABS_HAT0Y)],
            rumble: true,
        })?;
        Ok(Pad { dev, effects: [Rumble::default(); 16] })
    }

    /// Handle the game's force-feedback traffic: effect uploads and erases are
    /// answered here; plays and stops are returned.
    pub fn force_feedback(&mut self) -> Vec<FfRequest> {
        let mut out = Vec::new();
        let mut buf = [0u8; 24 * 16];
        loop {
            let n = match self.dev.file.read(&mut buf) {
                Ok(n) if n > 0 => n,
                _ => return out,
            };
            for ev in buf[..n].chunks_exact(24) {
                let kind = u16::from_ne_bytes([ev[16], ev[17]]);
                let code = u16::from_ne_bytes([ev[18], ev[19]]);
                let value = i32::from_ne_bytes([ev[20], ev[21], ev[22], ev[23]]);
                match (kind, code) {
                    (EV_UINPUT, UI_FF_UPLOAD) => self.upload(value as u32),
                    (EV_UINPUT, UI_FF_ERASE) => self.erase(value as u32),
                    (EV_FF, id) if (id as usize) < self.effects.len() => {
                        out.push(if value > 0 { FfRequest::Play(self.effects[id as usize]) } else { FfRequest::Stop });
                    }
                    _ => {}
                }
            }
        }
    }

    fn upload(&mut self, request: u32) {
        let fd = self.dev.fd();
        let mut up = [0u8; 104];
        up[0..4].copy_from_slice(&request.to_ne_bytes());
        unsafe {
            if libc::ioctl(fd, UI_BEGIN_FF_UPLOAD, up.as_mut_ptr()) < 0 {
                return;
            }
        }
        // ff_effect at offset 8: type, id, direction, trigger(4), replay(length, delay), union at +16.
        let kind = u16::from_ne_bytes([up[8], up[9]]);
        let id = i16::from_ne_bytes([up[10], up[11]]);
        let length = u16::from_ne_bytes([up[18], up[19]]);
        let mut retval: i32 = 0;
        if kind == FF_RUMBLE && (0..16).contains(&id) {
            self.effects[id as usize] = Rumble {
                strong: u16::from_ne_bytes([up[24], up[25]]),
                weak: u16::from_ne_bytes([up[26], up[27]]),
                length_ms: length,
            };
        } else {
            retval = -libc::EINVAL;
        }
        up[4..8].copy_from_slice(&retval.to_ne_bytes());
        unsafe { libc::ioctl(fd, UI_END_FF_UPLOAD, up.as_ptr()) };
    }

    fn erase(&mut self, request: u32) {
        let fd = self.dev.fd();
        let mut er = [0u8; 12];
        er[0..4].copy_from_slice(&request.to_ne_bytes());
        unsafe {
            if libc::ioctl(fd, UI_BEGIN_FF_ERASE, er.as_mut_ptr()) < 0 {
                return;
            }
            let id = u32::from_ne_bytes([er[8], er[9], er[10], er[11]]) as usize;
            if id < self.effects.len() {
                self.effects[id] = Rumble::default();
            }
            er[4..8].copy_from_slice(&0i32.to_ne_bytes());
            libc::ioctl(fd, UI_END_FF_ERASE, er.as_ptr());
        }
    }
}

pub fn mouse() -> io::Result<Device> {
    Device::create(Spec {
        name: "Mudos Virtual Mouse",
        phys: format!("{PHYS_PREFIX}/mouse"),
        vendor: 0x1d50,
        product: 0x6170,
        keys: &[BTN_LEFT, BTN_RIGHT, BTN_MIDDLE, BTN_SIDE, BTN_EXTRA],
        rels: &[REL_X, REL_Y, REL_WHEEL, REL_HWHEEL],
        abs: &[],
        rumble: false,
    })
}

pub fn keyboard() -> io::Result<Device> {
    let keys: Vec<u16> = (1..=248).collect();
    Device::create(Spec {
        name: "Mudos Virtual Keyboard",
        phys: format!("{PHYS_PREFIX}/keyboard"),
        vendor: 0x1d50,
        product: 0x6171,
        keys: &keys,
        rels: &[],
        abs: &[],
        rumble: false,
    })
}
