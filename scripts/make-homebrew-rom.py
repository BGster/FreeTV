#!/usr/bin/env python3
"""Generate the FreeTV homebrew NES demo ROM (freetv-homebrew.nes).

The ROM is written from scratch in this repository (iNES mapper 0, 16 KiB PRG +
8 KiB CHR, hand-assembled 6502) and is therefore free of third-party copyright:
it can be bundled and run legally. It renders a colourful striped background on
a blue backdrop and lets player 1 move a diamond sprite with the d-pad; the A
button cycles the backdrop colour so input is visibly acked on screen.

Usage: make-homebrew-rom.py <output.nes>
"""
from __future__ import annotations

import sys

PPUCTRL = 0x2000
PPUMASK = 0x2001
PPUSTATUS = 0x2002
OAMADDR = 0x2003
PPUSCROLL = 0x2005
PPUADDR = 0x2006
PPUDATA = 0x2007
OAMDMA = 0x4014
JOY1 = 0x4016
OAM = 0x0200
VAR_JOY = 0x10
VAR_HUE = 0x12


class Asm:
    """Minimal two-pass 6502 emitter with branch labels and data patches."""

    def __init__(self, org: int) -> None:
        self.org = org
        self.chunks: list[tuple[bytes, list[tuple[int, str]]]] = []
        self.labels: dict[str, int] = {}
        self.pc = org

    def label(self, name: str) -> None:
        self.labels[name] = self.pc

    def byte(self, *values: int) -> None:
        self.chunks.append((bytes(values), []))
        self.pc += len(values)

    def _ref(self, label: str, size: int, offset: int) -> None:
        self.chunks.append((bytes(size), [(offset, label)]))
        self.pc += size

    # -- branches (relative) --
    def _branch(self, opcode: int, label: str) -> None:
        self.byte(opcode)
        self._ref(label, 1, 0)

    def beq(self, label: str) -> None:
        self._branch(0xF0, label)

    def bne(self, label: str) -> None:
        self._branch(0xD0, label)

    def bcc(self, label: str) -> None:
        self._branch(0x90, label)

    def bcs(self, label: str) -> None:
        self._branch(0xB0, label)

    def bpl(self, label: str) -> None:
        self._branch(0x10, label)

    def jmp(self, label: str) -> None:
        self.byte(0x4C)
        self._ref(label, 2, 0)

    # -- implied / accumulator --
    def imp(self, opcode: int) -> None:
        self.byte(opcode)

    def rti(self) -> None:
        self.imp(0x40)

    # -- immediate --
    def lda_imm(self, value: int) -> None:
        self.byte(0xA9, value & 0xFF)

    def ldx_imm(self, value: int) -> None:
        self.byte(0xA2, value & 0xFF)

    def ldy_imm(self, value: int) -> None:
        self.byte(0xA0, value & 0xFF)

    def and_imm(self, value: int) -> None:
        self.byte(0x29, value & 0xFF)

    def adc_imm(self, value: int) -> None:
        self.byte(0x69, value & 0xFF)

    def sbc_imm(self, value: int) -> None:
        self.byte(0xE9, value & 0xFF)

    def cmp_imm(self, value: int) -> None:
        self.byte(0xC9, value & 0xFF)

    def cpx_imm(self, value: int) -> None:
        self.byte(0xE0, value & 0xFF)

    def cpy_imm(self, value: int) -> None:
        self.byte(0xC0, value & 0xFF)

    # -- zero page --
    def lda_zp(self, address: int) -> None:
        self.byte(0xA5, address & 0xFF)

    def sta_zp(self, address: int) -> None:
        self.byte(0x85, address & 0xFF)

    def inc_zp(self, address: int) -> None:
        self.byte(0xE6, address & 0xFF)

    def rol_zp(self, address: int) -> None:
        self.byte(0x26, address & 0xFF)

    def ror_zp(self, address: int) -> None:
        self.byte(0x66, address & 0xFF)

    # -- absolute --
    def _abs(self, opcode: int, target: int | str, offset: int = 0) -> None:
        self.byte(opcode)
        if isinstance(target, str):
            self._ref(target, 2, offset)
        else:
            self.byte((target & 0xFF), ((target >> 8) & 0xFF))

    def sta_abs(self, target: int | str) -> None:
        self._abs(0x8D, target)

    def stx_abs(self, target: int) -> None:
        self._abs(0x8E, target)

    def lda_abs(self, target: int) -> None:
        self._abs(0xAD, target)

    def bit_abs(self, target: int) -> None:
        self._abs(0x2C, target)

    def sta_abs_x(self, target: int) -> None:
        self._abs(0x9D, target)

    def lda_abs_x(self, target: str) -> None:
        self._abs(0xBD, target, offset=0)


    def resolve_bytes(self) -> bytes:
        """Second pass: patch label references and return the flat code image."""
        out = bytearray()
        cursor = self.org
        for chunk, refs in self.chunks:
            data = bytearray(chunk)
            for offset, label in refs:
                if label not in self.labels:
                    raise ValueError(f"undefined label: {label}")
                target = self.labels[label]
                if len(data) == 1:
                    rel = target - (cursor + offset + 1)
                    if not -128 <= rel <= 127:
                        raise ValueError(f"branch out of range: {label} ({rel})")
                    data[offset] = rel & 0xFF
                else:
                    data[offset] = target & 0xFF
                    data[offset + 1] = (target >> 8) & 0xFF
            out.extend(data)
            cursor += len(data)
        return bytes(out)


PPU_WARMUP_NOTE = "PPU needs two vblank waits before writes are safe"


def build_prg() -> bytes:
    a = Asm(0x8000)

    # ---- reset ----
    a.label("reset")
    a.imp(0x78)  # SEI
    a.imp(0xD8)  # CLD
    a.ldx_imm(0x40)
    a.stx_abs(0x4017)  # disable APU frame IRQ
    a.ldx_imm(0xFF)
    a.imp(0x9A)  # TXS
    a.imp(0xE8)  # INX -> X=0
    a.stx_abs(PPUCTRL)
    a.stx_abs(PPUMASK)
    a.stx_abs(0x4010)
    a.label("w1")
    a.bit_abs(PPUSTATUS)
    a.bpl("w1")
    a.lda_imm(0x00)
    a.ldx_imm(0x00)
    a.label("clr")
    for page in range(0x8):
        a.sta_abs_x(page << 8)
    a.imp(0xE8)  # INX
    a.bne("clr")
    a.label("w2")
    a.bit_abs(PPUSTATUS)
    a.bpl("w2")

    # load 32-byte palette
    a.lda_imm(0x3F)
    a.sta_abs(PPUADDR)
    a.lda_imm(0x00)
    a.sta_abs(PPUADDR)
    a.ldx_imm(0x00)
    a.label("pal")
    a.lda_abs_x("_palette")
    a.sta_abs(PPUDATA)
    a.imp(0xE8)  # INX
    a.cpx_imm(32)
    a.bne("pal")

    # nametable $2000: 960 tiles, alternating tile 1 (solid) / tile 2 (stripes)
    a.lda_imm(0x20)
    a.sta_abs(PPUADDR)
    a.lda_imm(0x00)
    a.sta_abs(PPUADDR)
    a.ldy_imm(0x00)
    a.label("nt_outer")
    a.ldx_imm(0x00)
    a.label("nt_inner")
    a.imp(0x8A)  # TXA
    a.and_imm(0x01)
    a.imp(0x18)  # CLC
    a.adc_imm(0x01)  # tile 1 or 2
    a.sta_abs(PPUDATA)
    a.imp(0xE8)  # INX
    a.cpx_imm(0xF0)  # 240 per band
    a.bne("nt_inner")
    a.imp(0xC8)  # INY
    a.cpy_imm(0x04)
    a.bne("nt_outer")
    # attributes at $23C0: 64 bytes of palette 0 (loop of 256 zeroes also fills
    # the start of nametable 1, which is never displayed)
    a.lda_imm(0x00)
    a.ldx_imm(0x00)
    a.label("attr")
    a.sta_abs(PPUDATA)
    a.imp(0xE8)  # INX
    a.bne("attr")
    # top two rows: 64 blank tiles so the backdrop colour (cycled by A) stays
    # visible even with the nestopia core's default 8-line overscan cropping
    a.lda_imm(0x20)
    a.sta_abs(PPUADDR)
    a.lda_imm(0x00)
    a.sta_abs(PPUADDR)
    a.ldx_imm(0x40)
    a.label("toprow")
    a.lda_imm(0x00)
    a.sta_abs(PPUDATA)
    a.imp(0xCA)  # DEX
    a.bne("toprow")

    # OAM shadow: park every sprite offscreen, then enable sprite 0
    a.lda_imm(0xF0)
    a.ldx_imm(0x00)
    a.label("oam")
    a.sta_abs_x(OAM)
    a.imp(0xE8)  # INX
    a.bne("oam")
    a.lda_imm(100)
    a.sta_abs(OAM + 0)
    a.lda_imm(0x04)
    a.sta_abs(OAM + 1)
    a.lda_imm(0x00)
    a.sta_abs(OAM + 2)
    a.lda_imm(120)
    a.sta_abs(OAM + 3)

    # scroll 0,0; NMI on; rendering on
    a.lda_imm(0x00)
    a.sta_abs(PPUSCROLL)
    a.sta_abs(PPUSCROLL)
    a.lda_imm(0x80)
    a.sta_abs(PPUCTRL)
    a.lda_imm(0x1E)
    a.sta_abs(PPUMASK)
    a.label("main")
    a.jmp("main")

    # ---- NMI ----
    a.label("nmi")
    a.imp(0x48)  # PHA
    a.imp(0x8A)  # TXA
    a.imp(0x48)  # PHA
    a.imp(0x98)  # TYA
    a.imp(0x48)  # PHA
    a.lda_imm(0x00)
    a.sta_abs(OAMADDR)
    a.lda_imm(0x02)
    a.sta_abs(OAMDMA)
    # read controller into VAR_JOY (one byte, 8 shifts)
    a.lda_imm(0x01)
    a.sta_abs(JOY1)
    a.lda_imm(0x00)
    a.sta_abs(JOY1)
    a.ldx_imm(0x08)
    a.label("joy")
    a.lda_abs(JOY1)
    a.imp(0x4A)  # LSR A
    a.ror_zp(VAR_JOY)  # first read (A) lands at bit0 … Right at bit7
    a.imp(0xCA)  # DEX
    a.bne("joy")
    # Right (bit7)
    a.lda_zp(VAR_JOY)
    a.and_imm(0x80)
    a.beq("no_right")
    a.lda_zp(OAM + 3)
    a.imp(0x18)  # CLC
    a.adc_imm(0x03)
    a.cmp_imm(0xF0)
    a.bcc("right_ok")
    a.lda_imm(0xF0)
    a.label("right_ok")
    a.sta_abs(OAM + 3)
    a.label("no_right")
    # Left (bit6)
    a.lda_zp(VAR_JOY)
    a.and_imm(0x40)
    a.beq("no_left")
    a.lda_zp(OAM + 3)
    a.imp(0x38)  # SEC
    a.sbc_imm(0x03)
    a.cmp_imm(0x08)
    a.bcs("left_ok")
    a.lda_imm(0x08)
    a.label("left_ok")
    a.sta_abs(OAM + 3)
    a.label("no_left")
    # Down (bit5)
    a.lda_zp(VAR_JOY)
    a.and_imm(0x20)
    a.beq("no_down")
    a.lda_zp(OAM + 0)
    a.imp(0x18)
    a.adc_imm(0x03)
    a.cmp_imm(0xDF)
    a.bcc("down_ok")
    a.lda_imm(0xDF)
    a.label("down_ok")
    a.sta_abs(OAM + 0)
    a.label("no_down")
    # Up (bit4)
    a.lda_zp(VAR_JOY)
    a.and_imm(0x10)
    a.beq("no_up")
    a.lda_zp(OAM + 0)
    a.imp(0x38)
    a.sbc_imm(0x03)
    a.cmp_imm(0x10)
    a.bcs("up_ok")
    a.lda_imm(0x10)
    a.label("up_ok")
    a.sta_abs(OAM + 0)
    a.label("no_up")
    # A (bit0): cycle backdrop colour
    a.lda_zp(VAR_JOY)
    a.and_imm(0x01)
    a.beq("no_a")
    a.inc_zp(VAR_HUE)
    a.lda_zp(VAR_HUE)
    a.and_imm(0x07)
    a.imp(0xAA)  # TAX
    a.lda_abs_x("_bgcolors")
    # write backdrop colour at PPU $3F00
    a.lda_imm(0x3F)
    a.sta_abs(PPUADDR)
    a.lda_imm(0x00)
    a.sta_abs(PPUADDR)
    a.lda_abs_x("_bgcolors")
    a.sta_abs(PPUDATA)
    a.lda_imm(0x20)
    a.sta_abs(PPUADDR)
    a.lda_imm(0x00)
    a.sta_abs(PPUADDR)
    a.label("no_a")
    # restore scroll each frame
    a.lda_imm(0x00)
    a.sta_abs(PPUSCROLL)
    a.sta_abs(PPUSCROLL)
    a.imp(0x68)  # PLA
    a.imp(0xA8)  # TAY
    a.imp(0x68)  # PLA
    a.imp(0xAA)  # TAX
    a.imp(0x68)  # PLA
    a.imp(0x40)  # RTI

    # ---- IRQ ----
    a.label("irq")
    a.rti()

    a.label("_palette")
    a.byte(
        0x0F, 0x30, 0x26, 0x16,  # BG 0: backdrop, white, pink, red
        0x0F, 0x2A, 0x27, 0x30,  # BG 1
        0x0F, 0x1C, 0x2C, 0x31,  # BG 2
        0x0F, 0x11, 0x21, 0x30,  # BG 3
        0x0F, 0x16, 0x30, 0x27,  # Sprite 0: red diamond, white core, orange rim
        0x0F, 0x30, 0x27, 0x16,
        0x0F, 0x30, 0x27, 0x16,
        0x0F, 0x30, 0x27, 0x16,
    )
    a.label("_bgcolors")
    a.byte(0x11, 0x16, 0x1A, 0x21, 0x2A, 0x27, 0x1C, 0x30)

    out = a.resolve_bytes()
    if len(out) > 0x4000:
        raise ValueError("PRG overflow")
    prg = bytearray(b"\x00" * 0x4000)
    prg[0 : len(out)] = out
    nmi = a.labels["nmi"]
    reset = a.labels["reset"]
    irq = a.labels["irq"]
    prg[0x3FFA] = nmi & 0xFF
    prg[0x3FFB] = (nmi >> 8) & 0xFF
    prg[0x3FFC] = reset & 0xFF
    prg[0x3FFD] = (reset >> 8) & 0xFF
    prg[0x3FFE] = irq & 0xFF
    prg[0x3FFF] = (irq >> 8) & 0xFF
    return bytes(prg)


def build_chr() -> bytes:
    def tile(plane0: list[int], plane1: list[int]) -> bytes:
        return bytes(plane0 + plane1)

    blank = tile([0] * 8, [0] * 8)
    solid1 = tile([0xFF] * 8, [0] * 8)
    stripes = tile([0xFF] * 8, [0xAA] * 8)
    diamond = tile([0x18, 0x3C, 0x7E, 0xFF, 0xFF, 0x7E, 0x3C, 0x18], [0] * 8)
    sprite = tile(
        [0x00, 0x18, 0x3C, 0x7E, 0x7E, 0x3C, 0x18, 0x00],
        [0x00, 0x18, 0x24, 0x42, 0x42, 0x24, 0x18, 0x00],
    )
    solid3 = tile([0xFF] * 8, [0xFF] * 8)
    first = [blank, solid1, stripes, diamond, sprite, solid3]
    return b"".join(first) + b"\x00" * (16 * (512 - len(first)))


def build_rom() -> bytes:
    header = bytearray(16)
    header[0:4] = b"NES\x1a"
    header[4] = 1  # 16 KiB PRG
    header[5] = 1  # 8 KiB CHR
    header[6] = 0x01  # mapper 0, vertical mirroring
    return bytes(header) + build_prg() + build_chr()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    rom = build_rom()
    assert len(rom) == 16 + 16384 + 8192
    try:
        with open(argv[1], "wb") as handle:
            handle.write(rom)
    except OSError as error:
        print(f"cannot write {argv[1]}: {error}", file=sys.stderr)
        return 1
    print(f"wrote {argv[1]} ({len(rom)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
