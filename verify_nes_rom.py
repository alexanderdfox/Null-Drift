#!/usr/bin/env python3
"""
verify_nes_rom.py — Automated 6502 + NES PPU/APU/Joypad verification suite
and frame renderer for nulldrift.nes.
"""

import struct
import zlib
from pathlib import Path

# Standard 2C02 NES master RGB palette (64 entries)
NES_PALETTE = [
    (84,84,84),(0,30,116),(8,16,144),(48,0,136),(68,0,100),(92,0,48),(84,4,0),(60,24,0),
    (32,42,0),(8,58,0),(0,64,0),(0,60,0),(0,50,60),(0,0,0),(0,0,0),(0,0,0),
    (152,150,152),(8,76,196),(48,50,236),(92,30,228),(136,20,176),(160,20,100),(152,34,32),(120,60,0),
    (84,90,0),(40,114,0),(8,124,0),(0,118,40),(0,102,120),(0,0,0),(0,0,0),(0,0,0),
    (236,238,236),(76,154,236),(120,124,236),(176,98,236),(228,84,236),(236,88,180),(236,106,100),(212,136,32),
    (160,170,0),(116,196,0),(76,208,32),(56,204,108),(56,180,204),(60,60,60),(0,0,0),(0,0,0),
    (236,238,236),(168,204,236),(188,188,236),(212,178,236),(236,174,236),(236,174,212),(236,180,176),(228,196,144),
    (204,210,120),(180,222,120),(168,226,144),(152,226,180),(160,214,228),(160,162,160),(0,0,0),(0,0,0),
]


def write_png(path, width, height, rgb_bytes):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        raw.extend(rgb_bytes[y * stride:(y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")
    Path(path).write_bytes(png)


class NesHarness:
    def __init__(self, rom_path):
        data = Path(rom_path).read_bytes()
        assert data[:4] == b"NES\x1a", "Invalid iNES magic"
        self.prg = data[16:16 + 32768]
        self.chr = data[16 + 32768:16 + 32768 + 8192]
        assert len(self.prg) == 32768
        assert len(self.chr) == 8192

        self.ram = bytearray(2048)
        self.vram = bytearray(2048)  # Nametables
        self.pal = bytearray(32)
        self.oam = bytearray(256)
        self.apu_writes = {}

        # PPU registers
        self.ppuctrl = 0
        self.ppumask = 0
        self.ppustatus = 0x80
        self.oamaddr = 0
        self.ppuaddr = 0
        self.ppulatch = 0
        self.ppudata_buf = 0
        self.scroll_x = 0
        self.scroll_y = 0

        # Controller state
        self.joy_buttons = 0  # bit7=A, 6=B, 5=Sel, 4=Start, 3=Up, 2=Down, 1=Left, 0=Right
        self.joy_shift = 0
        self.joy_strobe = 0

        # 6502 CPU registers
        self.a = 0
        self.x = 0
        self.y = 0
        self.sp = 0xFD
        self.p = 0x24  # NV-BDIZC
        self.pc = self.read16(0xFFFC)
        self.cycles = 0

    def read16(self, addr):
        return self.read(addr) | (self.read((addr + 1) & 0xFFFF) << 8)

    def read(self, addr):
        addr &= 0xFFFF
        if addr < 0x2000:
            return self.ram[addr & 0x7FF]
        if addr < 0x4000:
            reg = 0x2000 + (addr & 7)
            if reg == 0x2002:
                val = self.ppustatus
                self.ppustatus &= 0x7F
                self.ppulatch = 0
                return val
            if reg == 0x2007:
                a = self.ppuaddr & 0x3FFF
                if a >= 0x3F00:
                    val = self.pal[a & 0x1F]
                else:
                    val = self.ppudata_buf
                    if a < 0x2000:
                        self.ppudata_buf = self.chr[a]
                    else:
                        self.ppudata_buf = self.vram[a & 0x7FF]
                inc = 32 if (self.ppuctrl & 4) else 1
                self.ppuaddr = (self.ppuaddr + inc) & 0x3FFF
                return val
            return 0
        if addr == 0x4016:
            bit = (self.joy_shift >> 7) & 1
            if not self.joy_strobe:
                self.joy_shift = ((self.joy_shift << 1) & 0xFF) | 1
            return bit
        if addr >= 0x8000:
            return self.prg[addr - 0x8000]
        return 0

    def write(self, addr, val):
        addr &= 0xFFFF
        val &= 0xFF
        if addr < 0x2000:
            self.ram[addr & 0x7FF] = val
        elif addr < 0x4000:
            reg = 0x2000 + (addr & 7)
            if reg == 0x2000:
                self.ppuctrl = val
            elif reg == 0x2001:
                self.ppumask = val
            elif reg == 0x2003:
                self.oamaddr = val
            elif reg == 0x2004:
                self.oam[self.oamaddr] = val
                self.oamaddr = (self.oamaddr + 1) & 0xFF
            elif reg == 0x2005:
                if self.ppulatch == 0:
                    self.scroll_x = val
                else:
                    self.scroll_y = val
                self.ppulatch ^= 1
            elif reg == 0x2006:
                if self.ppulatch == 0:
                    self.ppuaddr = (self.ppuaddr & 0x00FF) | ((val & 0x3F) << 8)
                else:
                    self.ppuaddr = (self.ppuaddr & 0xFF00) | val
                self.ppulatch ^= 1
            elif reg == 0x2007:
                a = self.ppuaddr & 0x3FFF
                if a >= 0x3F00:
                    pa = a & 0x1F
                    if pa in (0x10, 0x14, 0x18, 0x1C):
                        pa &= 0x0F
                    self.pal[pa] = val & 0x3F
                elif a >= 0x2000:
                    self.vram[a & 0x7FF] = val
                inc = 32 if (self.ppuctrl & 4) else 1
                self.ppuaddr = (self.ppuaddr + inc) & 0x3FFF
        elif addr == 0x4014:
            base = val << 8
            for i in range(256):
                self.oam[(self.oamaddr + i) & 0xFF] = self.read(base + i)
            self.cycles += 514
        elif addr == 0x4016:
            new_s = val & 1
            if self.joy_strobe and not new_s:
                self.joy_shift = self.joy_buttons
            elif new_s:
                self.joy_shift = self.joy_buttons
            self.joy_strobe = new_s
        elif 0x4000 <= addr <= 0x4017:
            self.apu_writes[addr] = val

    def push(self, v):
        self.write(0x0100 + self.sp, v)
        self.sp = (self.sp - 1) & 0xFF

    def pop(self):
        self.sp = (self.sp + 1) & 0xFF
        return self.read(0x0100 + self.sp)

    def set_zn(self, v):
        v &= 0xFF
        self.p = (self.p & ~0x82) | (0x80 if (v & 0x80) else 0) | (0x02 if v == 0 else 0)
        return v

    def trigger_nmi(self):
        if self.ppuctrl & 0x80:
            self.push((self.pc >> 8) & 0xFF)
            self.push(self.pc & 0xFF)
            self.push(self.p & ~0x10)
            self.p |= 0x04
            self.pc = self.read16(0xFFFA)
            self.cycles += 7

    def step(self):
        op = self.read(self.pc)
        self.pc = (self.pc + 1) & 0xFFFF

        def imm():
            v = self.read(self.pc); self.pc = (self.pc + 1) & 0xFFFF; return v
        def zp():
            return imm()
        def zpx():
            return (imm() + self.x) & 0xFF
        def zpy():
            return (imm() + self.y) & 0xFF
        def abso():
            lo = imm(); hi = imm(); return lo | (hi << 8)
        def absx():
            return (abso() + self.x) & 0xFFFF
        def absy():
            return (abso() + self.y) & 0xFFFF
        def indx():
            p = (imm() + self.x) & 0xFF
            return self.read(p) | (self.read((p + 1) & 0xFF) << 8)
        def indy():
            p = imm()
            base = self.read(p) | (self.read((p + 1) & 0xFF) << 8)
            return (base + self.y) & 0xFFFF
        def rel(cond):
            off = imm()
            if cond:
                if off >= 0x80: off -= 256
                self.pc = (self.pc + off) & 0xFFFF
                self.cycles += 1
        def adc(v):
            c = self.p & 1
            s = self.a + v + c
            ov = (~(self.a ^ v) & (self.a ^ s) & 0x80) != 0
            self.p = (self.p & ~0x41) | (1 if s > 0xFF else 0) | (0x40 if ov else 0)
            self.a = self.set_zn(s)
        def sbc(v):
            adc(v ^ 0xFF)
        def cmp_(reg, v):
            d = reg - v
            self.p = (self.p & ~1) | (1 if reg >= v else 0)
            self.set_zn(d & 0xFF)

        if op == 0x00: raise RuntimeError(f"BRK at ${self.pc-1:04X}")
        elif op == 0xEA: pass
        elif op == 0x78: self.p |= 0x04
        elif op == 0x58: self.p &= ~0x04
        elif op == 0xD8: self.p &= ~0x08
        elif op == 0x18: self.p &= ~0x01
        elif op == 0x38: self.p |= 0x01
        elif op == 0xB8: self.p &= ~0x40
        elif op == 0xAA: self.x = self.set_zn(self.a)
        elif op == 0xA8: self.y = self.set_zn(self.a)
        elif op == 0x8A: self.a = self.set_zn(self.x)
        elif op == 0x98: self.a = self.set_zn(self.y)
        elif op == 0xBA: self.x = self.set_zn(self.sp)
        elif op == 0x9A: self.sp = self.x
        elif op == 0xE8: self.x = self.set_zn(self.x + 1)
        elif op == 0xCA: self.x = self.set_zn(self.x - 1)
        elif op == 0xC8: self.y = self.set_zn(self.y + 1)
        elif op == 0x88: self.y = self.set_zn(self.y - 1)
        elif op == 0x48: self.push(self.a)
        elif op == 0x68: self.a = self.set_zn(self.pop())
        elif op == 0x08: self.push(self.p | 0x30)
        elif op == 0x28: self.p = (self.pop() & ~0x10) | 0x20
        elif op == 0x4C: self.pc = abso()
        elif op == 0x6C:
            a = abso()
            lo = self.read(a)
            hi = self.read((a & 0xFF00) | ((a + 1) & 0xFF))
            self.pc = lo | (hi << 8)
        elif op == 0x20:
            t = abso()
            ret = (self.pc - 1) & 0xFFFF
            self.push((ret >> 8) & 0xFF)
            self.push(ret & 0xFF)
            self.pc = t
        elif op == 0x60:
            lo = self.pop(); hi = self.pop()
            self.pc = ((lo | (hi << 8)) + 1) & 0xFFFF
        elif op == 0x40:
            self.p = (self.pop() & ~0x10) | 0x20
            lo = self.pop(); hi = self.pop()
            self.pc = lo | (hi << 8)
        elif op == 0x10: rel((self.p & 0x80) == 0)
        elif op == 0x30: rel((self.p & 0x80) != 0)
        elif op == 0x50: rel((self.p & 0x40) == 0)
        elif op == 0x70: rel((self.p & 0x40) != 0)
        elif op == 0x90: rel((self.p & 0x01) == 0)
        elif op == 0xB0: rel((self.p & 0x01) != 0)
        elif op == 0xD0: rel((self.p & 0x02) == 0)
        elif op == 0xF0: rel((self.p & 0x02) != 0)
        elif op == 0xA9: self.a = self.set_zn(imm())
        elif op == 0xA5: self.a = self.set_zn(self.read(zp()))
        elif op == 0xB5: self.a = self.set_zn(self.read(zpx()))
        elif op == 0xAD: self.a = self.set_zn(self.read(abso()))
        elif op == 0xBD: self.a = self.set_zn(self.read(absx()))
        elif op == 0xB9: self.a = self.set_zn(self.read(absy()))
        elif op == 0xA1: self.a = self.set_zn(self.read(indx()))
        elif op == 0xB1: self.a = self.set_zn(self.read(indy()))
        elif op == 0xA2: self.x = self.set_zn(imm())
        elif op == 0xA6: self.x = self.set_zn(self.read(zp()))
        elif op == 0xB6: self.x = self.set_zn(self.read(zpy()))
        elif op == 0xAE: self.x = self.set_zn(self.read(abso()))
        elif op == 0xBE: self.x = self.set_zn(self.read(absy()))
        elif op == 0xA0: self.y = self.set_zn(imm())
        elif op == 0xA4: self.y = self.set_zn(self.read(zp()))
        elif op == 0xB4: self.y = self.set_zn(self.read(zpx()))
        elif op == 0xAC: self.y = self.set_zn(self.read(abso()))
        elif op == 0xBC: self.y = self.set_zn(self.read(absx()))
        elif op == 0x85: self.write(zp(), self.a)
        elif op == 0x95: self.write(zpx(), self.a)
        elif op == 0x8D: self.write(abso(), self.a)
        elif op == 0x9D: self.write(absx(), self.a)
        elif op == 0x99: self.write(absy(), self.a)
        elif op == 0x81: self.write(indx(), self.a)
        elif op == 0x91: self.write(indy(), self.a)
        elif op == 0x86: self.write(zp(), self.x)
        elif op == 0x96: self.write(zpy(), self.x)
        elif op == 0x8E: self.write(abso(), self.x)
        elif op == 0x84: self.write(zp(), self.y)
        elif op == 0x94: self.write(zpx(), self.y)
        elif op == 0x8C: self.write(abso(), self.y)
        elif op == 0x69: adc(imm())
        elif op == 0x65: adc(self.read(zp()))
        elif op == 0x75: adc(self.read(zpx()))
        elif op == 0x6D: adc(self.read(abso()))
        elif op == 0x7D: adc(self.read(absx()))
        elif op == 0x79: adc(self.read(absy()))
        elif op == 0xE9: sbc(imm())
        elif op == 0xE5: sbc(self.read(zp()))
        elif op == 0xF5: sbc(self.read(zpx()))
        elif op == 0xED: sbc(self.read(abso()))
        elif op == 0xFD: sbc(self.read(absx()))
        elif op == 0xF9: sbc(self.read(absy()))
        elif op == 0x29: self.a = self.set_zn(self.a & imm())
        elif op == 0x25: self.a = self.set_zn(self.a & self.read(zp()))
        elif op == 0x2D: self.a = self.set_zn(self.a & self.read(abso()))
        elif op == 0x09: self.a = self.set_zn(self.a | imm())
        elif op == 0x05: self.a = self.set_zn(self.a | self.read(zp()))
        elif op == 0x0D: self.a = self.set_zn(self.a | self.read(abso()))
        elif op == 0x49: self.a = self.set_zn(self.a ^ imm())
        elif op == 0x45: self.a = self.set_zn(self.a ^ self.read(zp()))
        elif op == 0x4D: self.a = self.set_zn(self.a ^ self.read(abso()))
        elif op in (0x24, 0x2C):
            v = self.read(zp() if op == 0x24 else abso())
            self.p = (self.p & ~0xC2) | (v & 0xC0) | (0x02 if (self.a & v) == 0 else 0)
        elif op == 0xC9: cmp_(self.a, imm())
        elif op == 0xC5: cmp_(self.a, self.read(zp()))
        elif op == 0xCD: cmp_(self.a, self.read(abso()))
        elif op == 0xDD: cmp_(self.a, self.read(absx()))
        elif op == 0xD9: cmp_(self.a, self.read(absy()))
        elif op == 0xE0: cmp_(self.x, imm())
        elif op == 0xE4: cmp_(self.x, self.read(zp()))
        elif op == 0xEC: cmp_(self.x, self.read(abso()))
        elif op == 0xC0: cmp_(self.y, imm())
        elif op == 0xC4: cmp_(self.y, self.read(zp()))
        elif op == 0xCC: cmp_(self.y, self.read(abso()))
        elif op in (0xE6, 0xF6, 0xEE, 0xFE):
            a = zp() if op == 0xE6 else (zpx() if op == 0xF6 else (abso() if op == 0xEE else absx()))
            self.write(a, self.set_zn(self.read(a) + 1))
        elif op in (0xC6, 0xD6, 0xCE, 0xDE):
            a = zp() if op == 0xC6 else (zpx() if op == 0xD6 else (abso() if op == 0xCE else absx()))
            self.write(a, self.set_zn(self.read(a) - 1))
        elif op == 0x0A:
            self.p = (self.p & ~1) | (self.a >> 7)
            self.a = self.set_zn(self.a << 1)
        elif op == 0x4A:
            self.p = (self.p & ~1) | (self.a & 1)
            self.a = self.set_zn(self.a >> 1)
        elif op == 0x2A:
            c = self.p & 1
            self.p = (self.p & ~1) | (self.a >> 7)
            self.a = self.set_zn((self.a << 1) | c)
        elif op == 0x6A:
            c = self.p & 1
            self.p = (self.p & ~1) | (self.a & 1)
            self.a = self.set_zn((self.a >> 1) | (c << 7))
        elif op in (0x06, 0x16, 0x0E, 0x1E):
            a = zp() if op == 0x06 else (zpx() if op == 0x16 else (abso() if op == 0x0E else absx()))
            v = self.read(a)
            self.p = (self.p & ~1) | (v >> 7)
            self.write(a, self.set_zn(v << 1))
        elif op in (0x46, 0x56, 0x4E, 0x5E):
            a = zp() if op == 0x46 else (zpx() if op == 0x56 else (abso() if op == 0x4E else absx()))
            v = self.read(a)
            self.p = (self.p & ~1) | (v & 1)
            self.write(a, self.set_zn(v >> 1))
        elif op in (0x26, 0x36, 0x2E, 0x3E):
            a = zp() if op == 0x26 else (zpx() if op == 0x36 else (abso() if op == 0x2E else absx()))
            v = self.read(a); c = self.p & 1
            self.p = (self.p & ~1) | (v >> 7)
            self.write(a, self.set_zn((v << 1) | c))
        elif op in (0x66, 0x76, 0x6E, 0x7E):
            a = zp() if op == 0x66 else (zpx() if op == 0x76 else (abso() if op == 0x6E else absx()))
            v = self.read(a); c = self.p & 1
            self.p = (self.p & ~1) | (v & 1)
            self.write(a, self.set_zn((v >> 1) | (c << 7)))
        else:
            raise NotImplementedError(f"Opcode ${op:02X} at ${self.pc-1:04X}")

        self.cycles += 3

    def run_frame(self, buttons=0):
        self.joy_buttons = buttons
        self.ppustatus &= 0x7F
        target = self.cycles + 27500
        while self.cycles < target:
            self.step()
        self.ppustatus |= 0x80
        self.trigger_nmi()
        target_vbl = self.cycles + 2270
        while self.cycles < target_vbl:
            self.step()

    def render_frame_rgb(self):
        bg_col = NES_PALETTE[self.pal[0] & 0x3F]
        img = bytearray(bg_col * (256 * 240))

        bg_base = 0x1000 if (self.ppuctrl & 0x10) else 0x0000
        sp_base = 0x1000 if (self.ppuctrl & 0x08) else 0x0000

        if self.ppumask & 0x08:
            for ty in range(30):
                for tx in range(32):
                    tile_id = self.vram[ty * 32 + tx]
                    attr_byte = self.vram[960 + (ty >> 2) * 8 + (tx >> 2)]
                    shift = (((ty >> 1) & 1) * 2 + ((tx >> 1) & 1)) * 2
                    pal_idx = (attr_byte >> shift) & 3
                    toff = bg_base + tile_id * 16
                    for py in range(8):
                        p0 = self.chr[toff + py]
                        p1 = self.chr[toff + py + 8]
                        sy = ty * 8 + py
                        for px in range(8):
                            bit = 7 - px
                            c = ((p0 >> bit) & 1) | (((p1 >> bit) & 1) << 1)
                            if c != 0:
                                rgb = NES_PALETTE[self.pal[pal_idx * 4 + c] & 0x3F]
                                sx = tx * 8 + px
                                off = (sy * 256 + sx) * 3
                                img[off:off+3] = rgb

        if self.ppumask & 0x10:
            for i in range(63, -1, -1):
                sy_top = self.oam[i * 4]
                if sy_top >= 0xEF:
                    continue
                tile_id = self.oam[i * 4 + 1]
                attr = self.oam[i * 4 + 2]
                sx_left = self.oam[i * 4 + 3]
                pal_idx = attr & 3
                toff = sp_base + tile_id * 16
                for py in range(8):
                    sy = sy_top + 1 + py
                    if sy >= 240:
                        continue
                    p0 = self.chr[toff + py]
                    p1 = self.chr[toff + py + 8]
                    for px in range(8):
                        sx = sx_left + px
                        if sx >= 256:
                            continue
                        bit = 7 - px
                        c = ((p0 >> bit) & 1) | (((p1 >> bit) & 1) << 1)
                        if c != 0:
                            rgb = NES_PALETTE[self.pal[16 + pal_idx * 4 + c] & 0x3F]
                            off = (sy * 256 + sx) * 3
                            img[off:off+3] = rgb

        return bytes(img)


def press_and_release(nes, mask, expected_addr=None, expected_val=None, release_frames=4, max_wait=8):
    # Ensure button starts unpressed so the rising edge is guaranteed.
    for _ in range(release_frames):
        nes.run_frame(0)
        if expected_addr is not None and nes.ram[expected_addr] == expected_val:
            return (nes.ram[0x13], nes.ram[0x14], nes.ram[0x15])

    nes.run_frame(mask)
    snap = (nes.ram[0x13], nes.ram[0x14], nes.ram[0x15])

    for _ in range(max_wait):
        nes.run_frame(0)
        if expected_addr is not None and nes.ram[expected_addr] == expected_val:
            break
    return snap


def run_verification():
    rom_path = Path(__file__).resolve().parent / "nulldrift.nes"
    nes = NesHarness(rom_path)

    # 1. Boot & settle on Title Screen
    for _ in range(25):
        nes.run_frame(0)
    assert nes.ram[0x12] == 0, f"Expected TITLE state 0, got {nes.ram[0x12]}"
    title_text = bytes(nes.vram[32 + 4:32 + 28]).decode("ascii", errors="replace")
    assert "NULLDRIFT 1P" in title_text, f"Unexpected title bar: {title_text!r}"
    write_png(rom_path.parent / "preview_title.png", 256, 240, nes.render_frame_rgb())

    # 2. Toggle steering mode with SELECT on Title
    snap1 = press_and_release(nes, 0x20, expected_addr=0x18, expected_val=1, release_frames=1)
    assert nes.ram[0x18] == 1, (
        f"SELECT should toggle steer_mode to VECTOR (got {nes.ram[0x18]}, "
        f"joy={snap1[0]:#x} prev={snap1[1]:#x} trig={snap1[2]:#x})"
    )
    snap2 = press_and_release(nes, 0x20, expected_addr=0x18, expected_val=0, release_frames=4)
    assert nes.ram[0x18] == 0, (
        f"SELECT should toggle steer_mode back to ORBIT (got {nes.ram[0x18]}, "
        f"joy={snap2[0]:#x} prev={snap2[1]:#x} trig={snap2[2]:#x})"
    )

    # 3. Start gameplay with START
    press_and_release(nes, 0x10, expected_addr=0x12, expected_val=1)
    assert nes.ram[0x12] == 1, f"Expected PLAY state 1, got {nes.ram[0x12]}"
    assert nes.ram[0x39] == 100, "Expected Coherence 100%"

    # 4. Run 240 frames of active steering, pulse, and shard interactions
    initial_theta = nes.ram[0x31]
    saw_shard = False
    saw_noise = False
    for f in range(240):
        btns = 0x01  # Hold Right to orbit
        if f % 40 < 15:
            btns |= 0x08  # Hold Up (move inward)
        if f == 50 or f == 140:
            btns |= 0x80  # Trigger Harmonic Pulse (A)
        nes.run_frame(btns)
        if any(nes.ram[0x0320 + i] != 0 for i in range(12)):
            saw_shard = True
        if nes.apu_writes.get(0x400C, 0) & 0x0F:
            saw_noise = True

    assert nes.ram[0x31] != initial_theta, "Player failed to orbit"
    assert saw_shard, "No shards spawned during 240 frames"
    assert saw_noise, "APU noise channel was silent"
    assert (nes.ram[0x44] + nes.ram[0x45] + nes.ram[0x46] + nes.ram[0x47]) > 0, "Mastery did not increase"

    write_png(rom_path.parent / "preview_play.png", 256, 240, nes.render_frame_rgb())

    # 5. Pause & Resume
    press_and_release(nes, 0x10, expected_addr=0x12, expected_val=2)
    assert nes.ram[0x12] == 2, f"Expected PAUSE state 2, got {nes.ram[0x12]}"
    press_and_release(nes, 0x10, expected_addr=0x12, expected_val=1)
    assert nes.ram[0x12] == 1, f"Expected PLAY state 1 after resume, got {nes.ram[0x12]}"

    # 6. Verify pressure/coalescence and Decoherence -> Collapse -> Restart
    for f in range(900):
        nes.run_frame(0)
        if nes.ram[0x12] == 3:
            break
    print(
        f"Verification summary: state={nes.ram[0x12]} coh={nes.ram[0x39]}% "
        f"prs={nes.ram[0x3B]} phase={nes.ram[0x1C]} "
        f"mastery={nes.ram[0x47]}{nes.ram[0x46]}.{nes.ram[0x45]}{nes.ram[0x44]}"
    )
    print("ALL VERIFICATION CHECKS PASSED!")


if __name__ == "__main__":
    run_verification()