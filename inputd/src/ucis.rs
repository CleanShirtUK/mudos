//! InputPlumber's unified gamepad (the Unified Controller Input Specification):
//! a UHID device that carries a pad's whole state in one 68-byte report, laid
//! out by a capability report read as feature report 1.

use std::fs::{File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::fd::{AsRawFd, RawFd};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};

pub const VENDOR: u16 = 0x1D50;
pub const PRODUCT: u16 = 0x616A;
const REPORT_SIZE: usize = 68;
const DATA_OFFSET: usize = 6;
const CAPABILITY_REPORT: u8 = 0x01;

/// Every digital input the engine knows, in a fixed order (bit index).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
#[repr(u8)]
pub enum Button {
    South, East, North, West,
    Select, Start, Guide, Quick, Quick2, Keyboard, Screenshot, Mute,
    DpadUp, DpadDown, DpadLeft, DpadRight,
    LeftBumper, RightBumper, LeftTrigger, RightTrigger,
    LeftStick, RightStick, LeftStickTouch, RightStickTouch,
    LeftPaddle1, LeftPaddle2, LeftPaddle3, RightPaddle1, RightPaddle2, RightPaddle3,
    LeftTop, RightTop,
    LeftPadClick, RightPadClick, CenterPadClick,
}

impl Button {
    pub const ALL: [Button; 35] = [
        Button::South, Button::East, Button::North, Button::West,
        Button::Select, Button::Start, Button::Guide, Button::Quick, Button::Quick2,
        Button::Keyboard, Button::Screenshot, Button::Mute,
        Button::DpadUp, Button::DpadDown, Button::DpadLeft, Button::DpadRight,
        Button::LeftBumper, Button::RightBumper, Button::LeftTrigger, Button::RightTrigger,
        Button::LeftStick, Button::RightStick, Button::LeftStickTouch, Button::RightStickTouch,
        Button::LeftPaddle1, Button::LeftPaddle2, Button::LeftPaddle3,
        Button::RightPaddle1, Button::RightPaddle2, Button::RightPaddle3,
        Button::LeftTop, Button::RightTop,
        Button::LeftPadClick, Button::RightPadClick, Button::CenterPadClick,
    ];

    /// The name the shell and layouts use.
    pub fn name(self) -> &'static str {
        match self {
            Button::South => "south", Button::East => "east", Button::North => "north", Button::West => "west",
            Button::Select => "select", Button::Start => "start", Button::Guide => "guide",
            Button::Quick => "quick", Button::Quick2 => "quick2", Button::Keyboard => "keyboard",
            Button::Screenshot => "screenshot", Button::Mute => "mute",
            Button::DpadUp => "up", Button::DpadDown => "down", Button::DpadLeft => "left", Button::DpadRight => "right",
            Button::LeftBumper => "lb", Button::RightBumper => "rb",
            Button::LeftTrigger => "lt_click", Button::RightTrigger => "rt_click",
            Button::LeftStick => "l3", Button::RightStick => "r3",
            Button::LeftStickTouch => "l3_touch", Button::RightStickTouch => "r3_touch",
            Button::LeftPaddle1 => "l4", Button::LeftPaddle2 => "l5", Button::LeftPaddle3 => "l6",
            Button::RightPaddle1 => "r4", Button::RightPaddle2 => "r5", Button::RightPaddle3 => "r6",
            Button::LeftTop => "lt_top", Button::RightTop => "rt_top",
            Button::LeftPadClick => "lpad_click", Button::RightPadClick => "rpad_click",
            Button::CenterPadClick => "cpad_click",
        }
    }

    fn from_capability(cap: u16) -> Option<Button> {
        Some(match cap {
            // InputPlumber names by Linux's codes: its "North" (0x133, BTN_X) is
            // the Xbox X, which sits west; 0x134 (BTN_Y) is Y, north.
            304 => Button::South, 305 => Button::East, 307 => Button::West, 308 => Button::North,
            314 => Button::Select, 315 => Button::Start, 316 => Button::Guide,
            294 => Button::Quick, 295 => Button::Quick2,
            772 => Button::Keyboard, 773 => Button::Screenshot, 774 => Button::Mute,
            544 => Button::DpadUp, 545 => Button::DpadDown, 546 => Button::DpadLeft, 547 => Button::DpadRight,
            310 => Button::LeftBumper, 311 => Button::RightBumper,
            312 => Button::LeftTrigger, 313 => Button::RightTrigger,
            317 => Button::LeftStick, 318 => Button::RightStick,
            781 => Button::LeftStickTouch, 782 => Button::RightStickTouch,
            775 => Button::LeftPaddle1, 776 => Button::LeftPaddle2, 777 => Button::LeftPaddle3,
            778 => Button::RightPaddle1, 779 => Button::RightPaddle2, 780 => Button::RightPaddle3,
            783 => Button::LeftTop, 784 => Button::RightTop,
            1795 => Button::LeftPadClick, 1797 => Button::RightPadClick, 1796 => Button::CenterPadClick,
            _ => return None,
        })
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Touch {
    pub touching: bool,
    /// 0.0 (left / top) to 1.0 (right / bottom).
    pub x: f32,
    pub y: f32,
}

/// One pad's whole state. Sticks are -1.0..1.0 with down and right positive,
/// triggers 0.0..1.0, gyro and accelerometer in the device's raw units.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct State {
    pub buttons: u64,
    pub left_stick: (f32, f32),
    pub right_stick: (f32, f32),
    pub left_trigger: f32,
    pub right_trigger: f32,
    pub gyro: [i16; 3],
    pub accel: [i16; 3],
    pub left_pad: Touch,
    pub right_pad: Touch,
    pub center_pad: Touch,
    /// Keyboard keys by evdev code (InputPlumber's keyboard capabilities are
    /// evdev codes), e.g. a handheld's volume keys.
    pub keys: [u64; 12],
    /// Mouse buttons, bit 0 = BTN_LEFT.
    pub mouse_buttons: u8,
}

impl State {
    pub fn key(&self, code: u16) -> bool {
        let i = code as usize;
        i < 768 && self.keys[i / 64] & (1u64 << (i % 64)) != 0
    }
    pub fn set_key(&mut self, code: u16, on: bool) {
        let i = code as usize;
        if i >= 768 {
            return;
        }
        if on { self.keys[i / 64] |= 1u64 << (i % 64) } else { self.keys[i / 64] &= !(1u64 << (i % 64)) }
    }
    pub fn pressed(&self, b: Button) -> bool {
        self.buttons & (1u64 << b as u8) != 0
    }
    pub fn set(&mut self, b: Button, on: bool) {
        if on {
            self.buttons |= 1u64 << b as u8;
        } else {
            self.buttons &= !(1u64 << b as u8);
        }
    }
}

#[derive(Clone, Copy, Debug)]
enum Field {
    Button(Button),
    Key(u16),
    Mouse(u8),
    LeftStick,
    RightStick,
    LeftTrigger,
    RightTrigger,
    Gyro,
    Accel,
    LeftPad,
    RightPad,
    CenterPad,
}

#[derive(Clone, Copy, Debug)]
struct Slot {
    field: Field,
    value_type: u8,
    bit: u16,
}

/// What a pad can report, and where in its report each value is.
#[derive(Clone, Debug, Default)]
pub struct Layout {
    slots: Vec<Slot>,
    pub has_gyro: bool,
    pub touchpads: u8,
    pub paddles: u8,
}

impl Layout {
    /// Parse a capability report: a 4-byte header (major, minor, type, count)
    /// then 5 bytes per capability (u16 id, u8 value type, u16 bit offset).
    pub fn parse(report: &[u8]) -> io::Result<Layout> {
        if report.len() < 4 || report[2] != CAPABILITY_REPORT {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "not a capability report"));
        }
        let count = report[3] as usize;
        let mut layout = Layout::default();
        for i in 0..count {
            let at = 4 + 5 * i;
            let Some(entry) = report.get(at..at + 5) else { break };
            let cap = u16::from_le_bytes([entry[0], entry[1]]);
            let value_type = entry[2];
            let bit = u16::from_le_bytes([entry[3], entry[4]]);
            let field = match cap {
                1024 => Field::LeftStick,
                1025 => Field::RightStick,
                1280 => Field::LeftTrigger,
                1281 => Field::RightTrigger,
                1536..=1538 => Field::Gyro,
                1552..=1554 => Field::Accel,
                1792 => Field::LeftPad,
                1793 => Field::CenterPad,
                1794 => Field::RightPad,
                0x110..=0x114 => Field::Mouse((cap - 0x110) as u8),
                _ => match Button::from_capability(cap) {
                    Some(b) => Field::Button(b),
                    None if (1..0x2ff).contains(&cap) => Field::Key(cap),
                    None => continue,
                },
            };
            match field {
                Field::Gyro => layout.has_gyro = true,
                Field::LeftPad | Field::RightPad | Field::CenterPad => layout.touchpads += 1,
                Field::Button(
                    Button::LeftPaddle1 | Button::LeftPaddle2 | Button::LeftPaddle3
                    | Button::RightPaddle1 | Button::RightPaddle2 | Button::RightPaddle3,
                ) => layout.paddles += 1,
                _ => {}
            }
            layout.slots.push(Slot { field, value_type, bit });
        }
        Ok(layout)
    }

    /// Decode an input report (68 bytes: 6 of header, then the data).
    pub fn decode(&self, report: &[u8]) -> Option<State> {
        let data = report.get(DATA_OFFSET..)?;
        let mut s = State::default();
        for slot in &self.slots {
            let byte = (slot.bit / 8) as usize;
            let shift = slot.bit % 8;
            match (slot.field, slot.value_type) {
                (Field::Button(b), 0x01) => s.set(b, data.get(byte)? >> shift & 1 != 0),
                (Field::Key(code), 0x01) => s.set_key(code, data.get(byte)? >> shift & 1 != 0),
                (Field::Mouse(n), 0x01) => {
                    if data.get(byte)? >> shift & 1 != 0 { s.mouse_buttons |= 1 << n }
                }
                (Field::LeftStick | Field::RightStick, 0x13) => {
                    let x = u16::from_le_bytes([*data.get(byte)?, *data.get(byte + 1)?]);
                    let y = u16::from_le_bytes([*data.get(byte + 2)?, *data.get(byte + 3)?]);
                    let v = (axis(x), axis(y));
                    if matches!(slot.field, Field::LeftStick) { s.left_stick = v } else { s.right_stick = v }
                }
                (Field::LeftTrigger | Field::RightTrigger, 0x02) => {
                    let v = *data.get(byte)? as f32 / 255.0;
                    if matches!(slot.field, Field::LeftTrigger) { s.left_trigger = v } else { s.right_trigger = v }
                }
                (Field::Gyro | Field::Accel, 0x27) => {
                    let mut v = [0i16; 3];
                    for (i, out) in v.iter_mut().enumerate() {
                        *out = i16::from_le_bytes([*data.get(byte + 2 * i)?, *data.get(byte + 2 * i + 1)?]);
                    }
                    if matches!(slot.field, Field::Gyro) { s.gyro = v } else { s.accel = v }
                }
                (Field::LeftPad | Field::RightPad | Field::CenterPad, 0x30) => {
                    let flags = *data.get(byte)?;
                    let x = u16::from_le_bytes([*data.get(byte + 2)?, *data.get(byte + 3)?]);
                    let y = u16::from_le_bytes([*data.get(byte + 4)?, *data.get(byte + 5)?]);
                    // Packed msb0: the 7-bit finger index, then "touching" in bit 0.
                    let t = Touch { touching: flags & 1 != 0, x: x as f32 / 65535.0, y: y as f32 / 65535.0 };
                    match slot.field {
                        Field::LeftPad => s.left_pad = t,
                        Field::RightPad => s.right_pad = t,
                        _ => s.center_pad = t,
                    }
                }
                _ => {}
            }
        }
        Some(s)
    }
}

fn axis(raw: u16) -> f32 {
    ((raw as f32 - 32768.0) / 32767.0).clamp(-1.0, 1.0)
}

/// An open unified gamepad.
pub struct Device {
    pub path: PathBuf,
    file: File,
    pub layout: Layout,
    /// Has any report carried data yet? An unpatched InputPlumber sends only
    /// all-zero reports (see builds/common/inputplumber/patches).
    pub seen_data: bool,
}

impl Device {
    pub fn open(path: &Path) -> io::Result<Device> {
        let file = OpenOptions::new()
            .read(true)
            .write(true)
            .custom_flags(libc::O_NONBLOCK | libc::O_CLOEXEC)
            .open(path)?;
        let mut buf = [0u8; 1280];
        buf[0] = CAPABILITY_REPORT;
        let n = unsafe { libc::ioctl(file.as_raw_fd(), hidiocgfeature(buf.len()), buf.as_mut_ptr()) };
        if n < 0 {
            return Err(io::Error::last_os_error());
        }
        let layout = Layout::parse(&buf[..n as usize])?;
        Ok(Device { path: path.to_owned(), file, layout, seen_data: false })
    }

    pub fn fd(&self) -> RawFd {
        self.file.as_raw_fd()
    }

    /// Read every report waiting; the newest state, if any arrived.
    pub fn read(&mut self) -> io::Result<Option<State>> {
        let mut latest = None;
        let mut buf = [0u8; 128];
        loop {
            match self.file.read(&mut buf) {
                Ok(0) => return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "device closed")),
                Ok(n) if n >= REPORT_SIZE => {
                    if buf[DATA_OFFSET..n].iter().any(|b| *b != 0) {
                        self.seen_data = true;
                    }
                    latest = self.layout.decode(&buf[..n]).or(latest);
                }
                Ok(_) => {}
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => return Ok(latest),
                Err(e) if e.kind() == io::ErrorKind::Interrupted => {}
                Err(e) => return Err(e),
            }
        }
    }

    /// Send a Steam Deck-format output command (haptics, rumble).
    pub fn send(&mut self, command: &[u8]) -> io::Result<()> {
        let mut out = Vec::with_capacity(65);
        out.push(0); // report number: the device has no report ids
        out.extend_from_slice(command);
        out.resize(65, 0);
        self.file.write_all(&out)
    }

    /// A trackpad pulse: side 0 right, 1 left, 2 both (the 0x8F layout).
    pub fn pulse(&mut self, side: u8, duration_us: u16, interval_us: u16, repeat: u16) -> io::Result<()> {
        let mut cmd = vec![0x8F, 8, side];
        cmd.extend_from_slice(&duration_us.to_le_bytes());
        cmd.extend_from_slice(&interval_us.to_le_bytes());
        cmd.extend_from_slice(&repeat.to_le_bytes());
        cmd.push(0);
        self.send(&cmd)
    }

    /// Rumble: strong (left) and weak (right) motor, 0 stops (the 0xEB layout).
    pub fn rumble(&mut self, strong: u16, weak: u16) -> io::Result<()> {
        let mut cmd = vec![0xEB, 9, 0, 0, 0];
        cmd.extend_from_slice(&strong.to_le_bytes());
        cmd.extend_from_slice(&weak.to_le_bytes());
        cmd.extend_from_slice(&[0, 0]);
        self.send(&cmd)
    }
}

const fn hidiocgfeature(len: usize) -> libc::c_ulong {
    // _IOC(_IOC_WRITE | _IOC_READ, 'H', 0x07, len)
    ((3u64 << 30) | ((len as u64) << 16) | ((b'H' as u64) << 8) | 0x07) as libc::c_ulong
}

/// The hidraw nodes of unified gamepads present now.
pub fn present() -> Vec<PathBuf> {
    let mut found = Vec::new();
    let Ok(entries) = std::fs::read_dir("/sys/class/hidraw") else { return found };
    for entry in entries.flatten() {
        let uevent = entry.path().join("device/uevent");
        let Ok(text) = std::fs::read_to_string(uevent) else { continue };
        let id = format!("HID_ID=0003:0000{VENDOR:04X}:0000{PRODUCT:04X}");
        if text.lines().any(|l| l == id) {
            found.push(Path::new("/dev").join(entry.file_name()));
        }
    }
    found.sort();
    found
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn x_is_west_and_y_is_north() {
        // The Deck's X arrives as InputPlumber's GamepadButtonNorth (0x133).
        assert_eq!(Button::from_capability(0x133), Some(Button::West));
        assert_eq!(Button::from_capability(0x134), Some(Button::North));
        assert_eq!(Button::West.name(), "west");
    }

    fn capability_report(caps: &[(u16, u8, u16)]) -> Vec<u8> {
        let mut r = vec![1, 0, CAPABILITY_REPORT, caps.len() as u8];
        for (cap, vt, bit) in caps {
            r.extend_from_slice(&cap.to_le_bytes());
            r.push(*vt);
            r.extend_from_slice(&bit.to_le_bytes());
        }
        r
    }

    #[test]
    fn decodes_buttons_sticks_triggers_gyro_and_trackpads() {
        let layout = Layout::parse(&capability_report(&[
            (1794, 0x30, 0),     // right pad, bytes 0..6
            (1536, 0x27, 48),    // gyro, bytes 6..12
            (1024, 0x13, 96),    // left stick, bytes 12..16
            (1280, 0x02, 128),   // left trigger, byte 16
            (304, 0x01, 136),    // south, byte 17 bit 0
            (778, 0x01, 139),    // right paddle 1, byte 17 bit 3
        ])).unwrap();
        assert!(layout.has_gyro);
        assert_eq!(layout.touchpads, 1);
        assert_eq!(layout.paddles, 1);
        let mut report = vec![1, 0, 2, 0, 1, 0];
        let mut data = vec![0u8; 62];
        data[0] = 1; // touching
        data[2..4].copy_from_slice(&65535u16.to_le_bytes());
        data[4..6].copy_from_slice(&0u16.to_le_bytes());
        data[6..8].copy_from_slice(&(-120i16).to_le_bytes());
        data[12..14].copy_from_slice(&65535u16.to_le_bytes());
        data[14..16].copy_from_slice(&32768u16.to_le_bytes());
        data[16] = 255;
        data[17] = 0b1001;
        report.extend(data);
        let s = layout.decode(&report).unwrap();
        assert!(s.right_pad.touching);
        assert_eq!(s.right_pad.x, 1.0);
        assert_eq!(s.gyro[0], -120);
        assert_eq!(s.left_stick, (1.0, 0.0));
        assert_eq!(s.left_trigger, 1.0);
        assert!(s.pressed(Button::South));
        assert!(s.pressed(Button::RightPaddle1));
        assert!(!s.pressed(Button::East));
    }

    #[test]
    fn rejects_other_reports() {
        assert!(Layout::parse(&[1, 0, 2, 0]).is_err());
    }
}
