#!/usr/bin/env python3
"""
build_nulldrift_nes.py — Self-contained Python 6502 Assembler, CHR-ROM Generator,
and iNES (.nes) ROM Builder for NULLDRIFT 1P (NES Edition).

Produces: nulldrift.nes (NROM-256: 32KB PRG-ROM + 8KB CHR-ROM, Mapper 0)
Zero external dependencies — requires only Python 3.8+.
"""

import math
import os
import re
import struct
from pathlib import Path

# =============================================================================
# 1. TWO-PASS 6502 ASSEMBLER
# =============================================================================

OPCODES = {
    "ADC": {"imm": 0x69, "zp": 0x65, "zpx": 0x75, "abs": 0x6D, "absx": 0x7D, "absy": 0x79, "indx": 0x61, "indy": 0x71},
    "AND": {"imm": 0x29, "zp": 0x25, "zpx": 0x35, "abs": 0x2D, "absx": 0x3D, "absy": 0x39, "indx": 0x21, "indy": 0x31},
    "ASL": {"acc": 0x0A, "imp": 0x0A, "zp": 0x06, "zpx": 0x16, "abs": 0x0E, "absx": 0x1E},
    "BCC": {"rel": 0x90},
    "BCS": {"rel": 0xB0},
    "BEQ": {"rel": 0xF0},
    "BIT": {"zp": 0x24, "abs": 0x2C},
    "BMI": {"rel": 0x30},
    "BNE": {"rel": 0xD0},
    "BPL": {"rel": 0x10},
    "BRK": {"imp": 0x00},
    "BVC": {"rel": 0x50},
    "BVS": {"rel": 0x70},
    "CLC": {"imp": 0x18},
    "CLD": {"imp": 0xD8},
    "CLI": {"imp": 0x58},
    "CLV": {"imp": 0xB8},
    "CMP": {"imm": 0xC9, "zp": 0xC5, "zpx": 0xD5, "abs": 0xCD, "absx": 0xDD, "absy": 0xD9, "indx": 0xC1, "indy": 0xD1},
    "CPX": {"imm": 0xE0, "zp": 0xE4, "abs": 0xEC},
    "CPY": {"imm": 0xC0, "zp": 0xC4, "abs": 0xCC},
    "DEC": {"zp": 0xC6, "zpx": 0xD6, "abs": 0xCE, "absx": 0xDE},
    "DEX": {"imp": 0xCA},
    "DEY": {"imp": 0x88},
    "EOR": {"imm": 0x49, "zp": 0x45, "zpx": 0x55, "abs": 0x4D, "absx": 0x5D, "absy": 0x59, "indx": 0x41, "indy": 0x51},
    "INC": {"zp": 0xE6, "zpx": 0xF6, "abs": 0xEE, "absx": 0xFE},
    "INX": {"imp": 0xE8},
    "INY": {"imp": 0xC8},
    "JMP": {"abs": 0x4C, "ind": 0x6C},
    "JSR": {"abs": 0x20},
    "LDA": {"imm": 0xA9, "zp": 0xA5, "zpx": 0xB5, "abs": 0xAD, "absx": 0xBD, "absy": 0xB9, "indx": 0xA1, "indy": 0xB1},
    "LDX": {"imm": 0xA2, "zp": 0xA6, "zpy": 0xB6, "abs": 0xAE, "absy": 0xBE},
    "LDY": {"imm": 0xA0, "zp": 0xA4, "zpx": 0xB4, "abs": 0xAC, "absx": 0xBC},
    "LSR": {"acc": 0x4A, "imp": 0x4A, "zp": 0x46, "zpx": 0x56, "abs": 0x4E, "absx": 0x5E},
    "NOP": {"imp": 0xEA},
    "ORA": {"imm": 0x09, "zp": 0x05, "zpx": 0x15, "abs": 0x0D, "absx": 0x1D, "absy": 0x19, "indx": 0x01, "indy": 0x11},
    "PHA": {"imp": 0x48},
    "PHP": {"imp": 0x08},
    "PLA": {"imp": 0x68},
    "PLP": {"imp": 0x28},
    "ROL": {"acc": 0x2A, "imp": 0x2A, "zp": 0x26, "zpx": 0x36, "abs": 0x2E, "absx": 0x3E},
    "ROR": {"acc": 0x6A, "imp": 0x6A, "zp": 0x66, "zpx": 0x76, "abs": 0x6E, "absx": 0x7E},
    "RTI": {"imp": 0x40},
    "RTS": {"imp": 0x60},
    "SBC": {"imm": 0xE9, "zp": 0xE5, "zpx": 0xF5, "abs": 0xED, "absx": 0xFD, "absy": 0xF9, "indx": 0xE1, "indy": 0xF1},
    "SEC": {"imp": 0x38},
    "SED": {"imp": 0xF8},
    "SEI": {"imp": 0x78},
    "STA": {"zp": 0x85, "zpx": 0x95, "abs": 0x8D, "absx": 0x9D, "absy": 0x99, "indx": 0x81, "indy": 0x91},
    "STX": {"zp": 0x86, "zpy": 0x96, "abs": 0x8E},
    "STY": {"zp": 0x84, "zpx": 0x94, "abs": 0x8C},
    "TAX": {"imp": 0xAA},
    "TAY": {"imp": 0xA8},
    "TSX": {"imp": 0xBA},
    "TXA": {"imp": 0x8A},
    "TXS": {"imp": 0x9A},
    "TYA": {"imp": 0x98},
}

BRANCH_OPS = {"BCC", "BCS", "BEQ", "BMI", "BNE", "BPL", "BVC", "BVS"}
MODE_SIZES = {
    "imp": 1, "acc": 1,
    "imm": 2, "zp": 2, "zpx": 2, "zpy": 2, "indx": 2, "indy": 2, "rel": 2,
    "abs": 3, "absx": 3, "absy": 3, "ind": 3,
}


class AsmError(Exception):
    pass


class Assembler6502:
    """Clean two-pass 6502 assembler targeting fixed-base PRG-ROM ($8000-$FFFF)."""

    def __init__(self, base_addr=0x8000, size=0x8000):
        self.base_addr = base_addr
        self.size = size
        self.symbols = {}
        self.rom = bytearray([0xFF] * size)
        self.written = bytearray(size)
        self.raw_blocks = []  # (addr, bytes)

    def define(self, name, value):
        self.symbols[name] = value

    def _strip_comment(self, line):
        in_str = False
        for i, ch in enumerate(line):
            if ch == '"':
                in_str = not in_str
            elif ch == ';' and not in_str:
                return line[:i]
        return line

    def _eval_expr(self, expr, pass_num):
        expr = expr.strip()
        if not expr:
            raise AsmError("Empty expression")

        unary = None
        if expr[0] in ("<", ">"):
            unary = expr[0]
            expr = expr[1:].strip()

        # Tokenize +, -, *, <<, >>, |, & outside quotes
        # Simple safe evaluator: replace $hex, %bin, 'c', and symbol names
        tokens = re.findall(r"\$[0-9A-Fa-f]+|%[01]+|'[^']'|[A-Za-z_@][A-Za-z0-9_@.]*|[0-9]+|<<|>>|[+\-*/|&()]", expr)
        if "".join(tokens).replace(" ", "") != expr.replace(" ", ""):
            raise AsmError(f"Cannot parse expression: {expr}")

        py_parts = []
        unresolved = False
        for tok in tokens:
            if tok.startswith("$"):
                py_parts.append(str(int(tok[1:], 16)))
            elif tok.startswith("%"):
                py_parts.append(str(int(tok[1:], 2)))
            elif tok.startswith("'") and len(tok) == 3:
                py_parts.append(str(ord(tok[1])))
            elif tok[0].isdigit() or tok in ("+", "-", "*", "/", "|", "&", "<<", ">>", "(", ")"):
                py_parts.append("//" if tok == "/" else tok)
            else:
                if tok in self.symbols:
                    py_parts.append(str(self.symbols[tok]))
                elif pass_num == 1:
                    unresolved = True
                    py_parts.append("0x1000")
                else:
                    raise AsmError(f"Undefined symbol: {tok}")

        val = int(eval(" ".join(py_parts), {"__builtins__": None}, {}))
        if unary == "<":
            val = val & 0xFF
        elif unary == ">":
            val = (val >> 8) & 0xFF
        return val, unresolved

    def _parse_operand(self, mnem, op_str, pass_num):
        op_str = op_str.strip()
        if not op_str:
            return "imp", None, False
        if op_str.upper() == "A" and "acc" in OPCODES[mnem]:
            return "acc", None, False
        if mnem in BRANCH_OPS:
            val, unres = self._eval_expr(op_str, pass_num)
            return "rel", val, unres
        if op_str.startswith("#"):
            val, unres = self._eval_expr(op_str[1:], pass_num)
            return "imm", val, unres

        # Indirect modes: (expr,X), (expr),Y, (expr)
        m_indx = re.fullmatch(r"\((.+),\s*[Xx]\)", op_str)
        if m_indx:
            val, unres = self._eval_expr(m_indx.group(1), pass_num)
            return "indx", val, unres

        m_indy = re.fullmatch(r"\((.+)\),\s*[Yy]", op_str)
        if m_indy:
            val, unres = self._eval_expr(m_indy.group(1), pass_num)
            return "indy", val, unres

        m_ind = re.fullmatch(r"\((.+)\)", op_str)
        if m_ind:
            val, unres = self._eval_expr(m_ind.group(1), pass_num)
            return "ind", val, unres

        # Indexed: expr,X or expr,Y
        m_idx = re.fullmatch(r"(.+),\s*([XxYy])", op_str)
        if m_idx:
            val, unres = self._eval_expr(m_idx.group(1), pass_num)
            reg = m_idx.group(2).lower()
            zp_mode = "zp" + reg
            abs_mode = "abs" + reg
            if not unres and 0 <= val <= 0xFF and zp_mode in OPCODES[mnem]:
                return zp_mode, val, False
            if abs_mode in OPCODES[mnem]:
                return abs_mode, val, unres
            if zp_mode in OPCODES[mnem]:
                return zp_mode, val, unres
            raise AsmError(f"Unsupported addressing mode {op_str} for {mnem}")

        # Direct: zp vs abs
        val, unres = self._eval_expr(op_str, pass_num)
        if not unres and 0 <= val <= 0xFF and "zp" in OPCODES[mnem]:
            return "zp", val, False
        if "abs" in OPCODES[mnem]:
            return "abs", val, unres
        if "zp" in OPCODES[mnem]:
            return "zp", val, unres
        raise AsmError(f"Unsupported operand {op_str} for {mnem}")

    def _split_csv(self, s):
        parts = []
        cur = []
        in_str = False
        for ch in s:
            if ch == '"':
                in_str = not in_str
                cur.append(ch)
            elif ch == "," and not in_str:
                parts.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
        if cur:
            parts.append("".join(cur).strip())
        return parts

    def add_raw(self, addr, data):
        self.raw_blocks.append((addr, bytes(data)))

    def assemble(self, source):
        lines = source.splitlines()
        cur_scope = ""

        for pass_num in (1, 2):
            pc = self.base_addr
            cur_scope = ""
            for lineno, raw_line in enumerate(lines, 1):
                line = self._strip_comment(raw_line).strip()
                if not line:
                    continue

                # Constant assignment: NAME = EXPR
                m_eq = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", line)
                if m_eq:
                    name, expr = m_eq.group(1), m_eq.group(2)
                    val, unres = self._eval_expr(expr, pass_num)
                    if not unres or pass_num == 2:
                        self.symbols[name] = val
                    continue

                # Labels (may share line with instruction)
                while True:
                    m_lbl = re.match(r"^([A-Za-z_@][A-Za-z0-9_]*):\s*(.*)$", line)
                    if not m_lbl:
                        break
                    lbl = m_lbl.group(1)
                    if lbl.startswith("@"):
                        full_lbl = f"{cur_scope}.{lbl}"
                    else:
                        cur_scope = lbl
                        full_lbl = lbl
                    if pass_num == 1:
                        if full_lbl in self.symbols:
                            raise AsmError(f"Line {lineno}: duplicate label {full_lbl}")
                        self.symbols[full_lbl] = pc
                    line = m_lbl.group(2).strip()
                    if not line:
                        break

                if not line:
                    continue

                # Expand local @labels inside operands
                def _sub_local(m):
                    tok = m.group(0)
                    return f"{cur_scope}.{tok}" if tok.startswith("@") else tok

                # Only substitute @tokens outside quotes
                parts = re.split(r'("[^"]*")', line)
                for idx in range(0, len(parts), 2):
                    parts[idx] = re.sub(r"@[A-Za-z0-9_]+", _sub_local, parts[idx])
                line = "".join(parts)

                # Directives
                if line.startswith("."):
                    m_dir = re.match(r"^\.([A-Za-z]+)\s*(.*)$", line)
                    if not m_dir:
                        raise AsmError(f"Line {lineno}: bad directive: {line}")
                    dname = m_dir.group(1).lower()
                    darg = m_dir.group(2).strip()

                    if dname == "org":
                        pc, _ = self._eval_expr(darg, 2 if pass_num == 2 else 1)
                    elif dname == "byte":
                        items = self._split_csv(darg)
                        for it in items:
                            if it.startswith('"') and it.endswith('"'):
                                sbytes = it[1:-1].encode("ascii")
                                if pass_num == 2:
                                    self._emit_bytes(pc, sbytes, lineno)
                                pc += len(sbytes)
                            else:
                                val, _ = self._eval_expr(it, pass_num)
                                if pass_num == 2:
                                    self._emit_bytes(pc, [val & 0xFF], lineno)
                                pc += 1
                    elif dname == "word":
                        items = self._split_csv(darg)
                        for it in items:
                            val, _ = self._eval_expr(it, pass_num)
                            if pass_num == 2:
                                self._emit_bytes(pc, [val & 0xFF, (val >> 8) & 0xFF], lineno)
                            pc += 2
                    elif dname == "ascii":
                        if not (darg.startswith('"') and darg.endswith('"')):
                            raise AsmError(f"Line {lineno}: .ascii requires quoted string")
                        sbytes = darg[1:-1].encode("ascii")
                        if pass_num == 2:
                            self._emit_bytes(pc, sbytes, lineno)
                        pc += len(sbytes)
                    else:
                        raise AsmError(f"Line {lineno}: unknown directive .{dname}")
                    continue

                # Instruction
                m_inst = re.match(r"^([A-Za-z]{3})\s*(.*)$", line)
                if not m_inst:
                    raise AsmError(f"Line {lineno}: syntax error: {line}")
                mnem = m_inst.group(1).upper()
                op_str = m_inst.group(2).strip()
                if mnem not in OPCODES:
                    raise AsmError(f"Line {lineno}: unknown mnemonic {mnem}")

                try:
                    mode, val, _ = self._parse_operand(mnem, op_str, pass_num)
                except AsmError as e:
                    raise AsmError(f"Line {lineno}: {e}") from e

                if mode not in OPCODES[mnem]:
                    raise AsmError(f"Line {lineno}: mode {mode} invalid for {mnem}")

                opcode = OPCODES[mnem][mode]
                size = MODE_SIZES[mode]

                if pass_num == 2:
                    if size == 1:
                        self._emit_bytes(pc, [opcode], lineno)
                    elif size == 2:
                        if mode == "rel":
                            offset = val - (pc + 2)
                            if offset < -128 or offset > 127:
                                raise AsmError(f"Line {lineno}: branch out of range ({offset}) for {op_str}")
                            byte1 = offset & 0xFF
                        else:
                            byte1 = val & 0xFF
                        self._emit_bytes(pc, [opcode, byte1], lineno)
                    elif size == 3:
                        self._emit_bytes(pc, [opcode, val & 0xFF, (val >> 8) & 0xFF], lineno)

                pc += size

        # Apply raw data blocks (tables, static nametable, etc.)
        for addr, data in self.raw_blocks:
            self._emit_bytes(addr, data, 0)

        return bytes(self.rom)

    def _emit_bytes(self, addr, data, lineno):
        off = addr - self.base_addr
        if off < 0 or off + len(data) > self.size:
            raise AsmError(f"Line {lineno}: write out of ROM bounds at ${addr:04X}")
        for i in range(len(data)):
            if self.written[off + i]:
                raise AsmError(f"Line {lineno}: overlapping ROM write at ${addr + i:04X}")
            self.written[off + i] = 1
        self.rom[off:off + len(data)] = data


# =============================================================================
# 2. CHR-ROM GENERATOR (8KB: 256 BG TILES + 256 SPRITE TILES)
# =============================================================================

FONT_5X7 = {
    " ": ["00000", "00000", "00000", "00000", "00000", "00000", "00000"],
    "!": ["00100", "00100", "00100", "00100", "00100", "00000", "00100"],
    "%": ["11001", "11010", "00100", "00100", "01011", "10011", "00000"],
    "+": ["00000", "00100", "00100", "11111", "00100", "00100", "00000"],
    "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
    ".": ["00000", "00000", "00000", "00000", "00000", "01100", "01100"],
    "/": ["00001", "00010", "00100", "00100", "01000", "10000", "00000"],
    ":": ["00000", "01100", "01100", "00000", "01100", "01100", "00000"],
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00110", "01000", "10000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["01110", "10000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00001", "01110"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
    "C": ["01111", "10000", "10000", "10000", "10000", "10000", "01111"],
    "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "G": ["01111", "10000", "10000", "10111", "10001", "10001", "01110"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["01110", "00100", "00100", "00100", "00100", "00100", "01110"],
    "J": ["00111", "00010", "00010", "00010", "10010", "10010", "01100"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "U": ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
    "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    "W": ["10001", "10001", "10001", "10101", "10101", "11011", "10001"],
    "X": ["10001", "10001", "01010", "00100", "01010", "10001", "10001"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
    "Z": ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
    "[": ["01110", "01000", "01000", "01000", "01000", "01000", "01110"],
    "]": ["01110", "00010", "00010", "00010", "00010", "00010", "01110"],
    "_": ["00000", "00000", "00000", "00000", "00000", "00000", "11111"],
}

# Arena geometry constants (shared between Python table generator & 6502 code)
ARENA_CX = 124
ARENA_CY = 132
CENTER_TX = 15  # 15 * 8 + 4 = 124
CENTER_TY = 16  # 16 * 8 + 4 = 132

# 16 distinct ring tile offsets clockwise starting from East (angle 0)
RING_SECTOR_OFFSETS = [
    (+3,  0),  # 0: E
    (+3, +1),  # 1: ESE
    (+2, +2),  # 2: SE
    (+1, +3),  # 3: SSE
    ( 0, +3),  # 4: S
    (-1, +3),  # 5: SSW
    (-2, +2),  # 6: SW
    (-3, +1),  # 7: WSW
    (-3,  0),  # 8: W
    (-3, -1),  # 9: WNW
    (-2, -2),  # 10: NW
    (-1, -3),  # 11: NNW
    ( 0, -3),  # 12: N
    (+1, -3),  # 13: NNE
    (+2, -2),  # 14: NE
    (+3, -1),  # 15: ENE
]


def encode_tile(grid_8x8):
    """Convert an 8x8 list of color indices (0..3) to 16-byte NES 2bpp tile."""
    plane0 = bytearray(8)
    plane1 = bytearray(8)
    for y in range(8):
        b0 = 0
        b1 = 0
        row = grid_8x8[y]
        for x in range(8):
            c = row[x] & 3
            bit = 7 - x
            if c & 1:
                b0 |= (1 << bit)
            if c & 2:
                b1 |= (1 << bit)
        plane0[y] = b0
        plane1[y] = b1
    return bytes(plane0 + plane1)


def blank_grid():
    return [[0] * 8 for _ in range(8)]


def build_chr_and_nametable():
    """Generate 8KB CHR-ROM and the precomputed 960-byte + 64-byte Arena Nametable."""
    bg_tiles = [blank_grid() for _ in range(256)]
    sp_tiles = [blank_grid() for _ in range(256)]

    # --- BG $01..$04: Subtle star dots ---
    star_coords = [(1, 2, 1), (6, 5, 2), (2, 6, 1), (5, 1, 2)]
    for i, (sx, sy, col) in enumerate(star_coords):
        bg_tiles[1 + i][sy][sx] = col

    # --- BG $05..$0D: Progress bar tiles (0..8 px fill) ---
    for px_fill in range(9):
        g = blank_grid()
        for x in range(8):
            g[3][x] = 1
            g[4][x] = 1
        for x in range(px_fill):
            g[2][x] = 2
            g[3][x] = 3
            g[4][x] = 3
            g[5][x] = 2
        bg_tiles[5 + px_fill] = g

    # --- BG $0E: Subtle horizontal HUD divider ---
    g_div = blank_grid()
    for x in range(8):
        g_div[3][x] = 1 if (x % 2 == 0) else 0
    bg_tiles[0x0E] = g_div

    # --- BG $0F: Solid accent block (for logo / borders) ---
    g_sol = blank_grid()
    for y in range(8):
        for x in range(8):
            g_sol[y][x] = 2 if (x in (0, 7) or y in (0, 7)) else 3
    bg_tiles[0x0F] = g_sol

    # --- BG $20..$5F: ASCII Bitmap Font ---
    for ch, rows in FONT_5X7.items():
        code = ord(ch)
        if 0x20 <= code <= 0x5F:
            g = blank_grid()
            for y, rstr in enumerate(rows):
                for x, bit in enumerate(rstr):
                    if bit == "1":
                        g[y][x + 1] = 3
                        if y + 1 < 8:
                            # Subtle 1px drop shadow in color 1 for crisp CRT legibility
                            if g[y + 1][x + 1] == 0:
                                g[y + 1][x + 1] = 1
            bg_tiles[code] = g

    # --- BG $60..$74: Central Containment Core (5x5 minus 4 corners = 21 tiles) ---
    core_tile_map = {}
    next_core_idx = 0x60
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            if abs(dx) == 2 and abs(dy) == 2:
                continue  # Occupied by diagonal ring sectors
            tx = CENTER_TX + dx
            ty = CENTER_TY + dy
            g = blank_grid()
            for py in range(8):
                for px in range(8):
                    wx = tx * 8 + px + 0.5
                    wy = ty * 8 + py + 0.5
                    dist = math.hypot(wx - ARENA_CX, wy - ARENA_CY)
                    if 17.6 <= dist <= 19.3:
                        g[py][px] = 1  # Core containment rim (cyan dim)
                    elif 15.0 <= dist < 17.6:
                        g[py][px] = 1 if ((px + py) % 3 == 0) else 0
                    elif 6.0 <= dist < 10.0 and ((px ^ py) & 1 == 0):
                        g[py][px] = 1
                    elif dist < 4.5:
                        g[py][px] = 2 if dist > 2.2 else 3
            bg_tiles[next_core_idx] = g
            core_tile_map[(dx, dy)] = next_core_idx
            next_core_idx += 1

    # --- BG $80..$BF: 16 Sectors x 4 Coalescence Levels (64 tiles) ---
    for sec, (dx, dy) in enumerate(RING_SECTOR_OFFSETS):
        tx = CENTER_TX + dx
        ty = CENTER_TY + dy
        for lvl in range(4):
            g = blank_grid()
            # Inner guide radius ~23.5, walls expand outward/inward as lvl grows
            for py in range(8):
                for px in range(8):
                    wx = tx * 8 + px + 0.5
                    wy = ty * 8 + py + 0.5
                    dist = math.hypot(wx - ARENA_CX, wy - ARENA_CY)
                    if lvl == 0:
                        if 22.8 <= dist <= 24.1 and ((px + py) & 1 == 0):
                            g[py][px] = 1
                    elif lvl == 1:
                        if 22.0 <= dist <= 25.0:
                            g[py][px] = 2
                    elif lvl == 2:
                        if 21.0 <= dist <= 26.2:
                            g[py][px] = 3 if dist > 24.2 else 2
                    else:
                        if 19.8 <= dist <= 27.6:
                            g[py][px] = 3
            tile_id = 0x80 + (sec << 2) + lvl
            bg_tiles[tile_id] = g

    # --- BG $C0..$CF: 16 Quantized Guide Dots for Orbital Rings ---
    for q in range(16):
        qx = (q & 3) * 2 + 1
        qy = ((q >> 2) & 3) * 2 + 1
        g = blank_grid()
        g[qy][qx] = 1
        bg_tiles[0xC0 + q] = g

    # --- Build Static Arena Nametable (32x30 = 960 bytes) + Attributes (64 bytes) ---
    nametable = bytearray([0x00] * 960)
    attrs = bytearray([0x00] * 64)

    def set_bg_tile(tx, ty, tile_id):
        if 0 <= tx < 32 and 0 <= ty < 30:
            nametable[ty * 32 + tx] = tile_id

    def set_attr_tile(tx, ty, pal):
        bx = tx >> 2
        by = ty >> 2
        sub_x = (tx >> 1) & 1
        sub_y = (ty >> 1) & 1
        shift = (sub_y * 2 + sub_x) * 2
        idx = by * 8 + bx
        attrs[idx] = (attrs[idx] & ~(3 << shift)) | ((pal & 3) << shift)

    # Subtle stars in outer arena (rows 4..28)
    for ty in range(4, 29):
        for tx in range(1, 31):
            wx = tx * 8 + 4
            wy = ty * 8 + 4
            d = math.hypot(wx - ARENA_CX, wy - ARENA_CY)
            if d > 36 and ((tx * 37 + ty * 73) % 29 == 0):
                set_bg_tile(tx, ty, 1 + ((tx + ty) & 3))

    # Dotted circular orbital rings at R=30, R=51, R=72, R=93
    occupied = set()
    for (dx, dy) in core_tile_map:
        occupied.add((CENTER_TX + dx, CENTER_TY + dy))
    for (dx, dy) in RING_SECTOR_OFFSETS:
        occupied.add((CENTER_TX + dx, CENTER_TY + dy))

    for rad, step_deg in ((30, 12), (51, 9), (72, 7), (93, 6)):
        for deg in range(0, 360, step_deg):
            ang = math.radians(deg)
            px = int(round(ARENA_CX + rad * math.cos(ang)))
            py = int(round(ARENA_CY + rad * math.sin(ang)))
            tx = px >> 3
            ty = py >> 3
            if ty < 4 or ty > 28 or (tx, ty) in occupied:
                continue
            qx = (px & 7) >> 1
            qy = (py & 7) >> 1
            set_bg_tile(tx, ty, 0xC0 + (qy << 2) + qx)

    # Place Inner Core tiles (BG Pal 1)
    for (dx, dy), tile_id in core_tile_map.items():
        tx = CENTER_TX + dx
        ty = CENTER_TY + dy
        set_bg_tile(tx, ty, tile_id)
        set_attr_tile(tx, ty, 1)

    # Place 16-sector Ring tiles (level 0 initially, BG Pal 1)
    for sec, (dx, dy) in enumerate(RING_SECTOR_OFFSETS):
        tx = CENTER_TX + dx
        ty = CENTER_TY + dy
        set_bg_tile(tx, ty, 0x80 + (sec << 2) + 0)
        set_attr_tile(tx, ty, 1)

    # Ensure entire 7x7 core/ring region uses BG Pal 1 (black, cyan, amber, crimson!)
    for ty in range(CENTER_TY - 4, CENTER_TY + 5):
        for tx in range(CENTER_TX - 4, CENTER_TX + 5):
            set_attr_tile(tx, ty, 1)

    # HUD divider row 3 (y=24..31)
    for tx in range(32):
        set_bg_tile(tx, 3, 0x0E)

    # --- SPRITE PATTERN TABLE ($1000-$1FFF) ---
    # $01..$03: Player Core Node (3 frames)
    for frame in range(3):
        g = blank_grid()
        rad = 3.2 if frame == 0 else (2.7 if frame == 1 else 3.7)
        for y in range(8):
            for x in range(8):
                d = math.hypot(x - 3.5, y - 3.5)
                if d <= 1.6:
                    g[y][x] = 3
                elif d <= rad:
                    g[y][x] = 2
                elif frame == 2 and d <= 4.1:
                    g[y][x] = 1
        sp_tiles[1 + frame] = g

    # $04..$07: Waveform Ribbon Nodes
    ribbon_patterns = [
        [(3, 3, 3), (4, 3, 3), (3, 4, 2), (4, 4, 2), (2, 3, 1), (5, 4, 1)],
        [(3, 3, 2), (4, 4, 2), (3, 4, 3), (4, 3, 1)],
        [(3, 3, 2), (4, 3, 2), (3, 4, 1), (4, 4, 1)],
        [(3, 3, 1), (4, 4, 1), (3, 4, 2)],
    ]
    for idx, pts in enumerate(ribbon_patterns):
        g = blank_grid()
        for px, py, c in pts:
            g[py][px] = c
        sp_tiles[4 + idx] = g

    # $08..$17: 16 Rotated Drift Shards (tangent segment perpendicular to radial angle)
    # $18..$27: 16 Rotated Heavy Anchor Shards (thicker tangent bar)
    for sec in range(16):
        ang = sec * (2.0 * math.pi / 16.0)
        tang = ang + math.pi * 0.5
        tx_u = math.cos(tang)
        ty_u = math.sin(tang)
        rx_u = math.cos(ang)
        ry_u = math.sin(ang)

        g_drift = blank_grid()
        g_anchor = blank_grid()
        for step in range(-12, 13):
            t = step * 0.25
            for thick in (-1, 0, 1):
                px = int(round(3.5 + tx_u * t + rx_u * (thick * 0.7)))
                py = int(round(3.5 + ty_u * t + ry_u * (thick * 0.7)))
                if 0 <= px < 8 and 0 <= py < 8:
                    if abs(t) <= 2.4 and thick == 0:
                        g_drift[py][px] = 3 if abs(t) <= 1.2 else 2
                    elif abs(t) <= 2.7 and abs(thick) == 1 and g_drift[py][px] == 0:
                        g_drift[py][px] = 1

                    if abs(t) <= 3.1:
                        g_anchor[py][px] = 3 if thick == 0 else 2
        sp_tiles[0x08 + sec] = g_drift
        sp_tiles[0x18 + sec] = g_anchor

    # $28..$2B: Harmonic Echo Shards (4 shimmer frames)
    for f in range(4):
        g = blank_grid()
        g[3][3] = g[3][4] = g[4][3] = g[4][4] = 3
        if f in (0, 2):
            g[2][3] = g[2][4] = g[5][3] = g[5][4] = 2
            g[3][2] = g[4][2] = g[3][5] = g[4][5] = 2
        if f in (1, 2):
            g[1][3] = g[6][4] = g[3][1] = g[4][6] = 1
        sp_tiles[0x28 + f] = g

    # $2C..$2F: Dissolution Particles (4 shrink stages)
    part_shapes = [
        [(3, 3, 3), (4, 3, 2), (3, 4, 2), (4, 4, 3), (2, 3, 1), (5, 4, 1)],
        [(3, 3, 3), (4, 4, 2), (3, 4, 2), (4, 3, 1)],
        [(3, 3, 2), (4, 4, 1)],
        [(3, 3, 1)],
    ]
    for idx, pts in enumerate(part_shapes):
        g = blank_grid()
        for px, py, c in pts:
            g[py][px] = c
        sp_tiles[0x2C + idx] = g

    # $30..$3F: Harmonic Pulse Arcs / Shockwave Sparks
    for sec in range(16):
        ang = sec * (2.0 * math.pi / 16.0)
        tang = ang + math.pi * 0.5
        tx_u = math.cos(tang)
        ty_u = math.sin(tang)
        g = blank_grid()
        for step in range(-10, 11):
            t = step * 0.28
            px = int(round(3.5 + tx_u * t))
            py = int(round(3.5 + ty_u * t))
            if 0 <= px < 8 and 0 <= py < 8:
                g[py][px] = 3 if abs(t) < 1.5 else 2
        sp_tiles[0x30 + sec] = g

    chr_bytes = bytearray()
    for g in bg_tiles:
        chr_bytes.extend(encode_tile(g))
    for g in sp_tiles:
        chr_bytes.extend(encode_tile(g))
    assert len(chr_bytes) == 8192

    return bytes(chr_bytes), bytes(nametable), bytes(attrs)


# =============================================================================
# 3. LOOKUP TABLES FOR 6502 POLAR MATH & ARENA UPDATES
# =============================================================================

def build_tables():
    """Generate ROM lookup tables for fast 6502 trig, quarter-square multiply, and PPU ring."""
    # SIN and COS tables: signed magnitude + sign bit via separate tables for ultra-fast multiply
    # COS_ABS[256], SIN_ABS[256]: 0..127
    # COS_NEG[256], SIN_NEG[256]: 0 if >=0, 1 if <0
    cos_abs = bytearray(256)
    sin_abs = bytearray(256)
    cos_neg = bytearray(256)
    sin_neg = bytearray(256)
    sin_signed = bytearray(256)

    for i in range(256):
        ang = i * (2.0 * math.pi / 256.0)
        cv = int(round(math.cos(ang) * 127.0))
        sv = int(round(math.sin(ang) * 127.0))
        cos_neg[i] = 1 if cv < 0 else 0
        sin_neg[i] = 1 if sv < 0 else 0
        cos_abs[i] = abs(cv)
        sin_abs[i] = abs(sv)
        sin_signed[i] = sv & 0xFF

    # Quarter-square tables for (a + b)^2 / 4 and (a - b)^2 / 4, index 0..511
    # Since max r <= 112 and max |cos| <= 127, max(r + |cos|) <= 239 < 256!
    # So we only need 256-entry SQ_LO and SQ_HI tables!
    sq_lo = bytearray(256)
    sq_hi = bytearray(256)
    for i in range(256):
        q = (i * i) >> 2
        sq_lo[i] = q & 0xFF
        sq_hi[i] = (q >> 8) & 0xFF

    # PPU Nametable addresses ($2000 + ty*32 + tx) for the 16 ring sectors
    ring_ppu_lo = bytearray(16)
    ring_ppu_hi = bytearray(16)
    for sec, (dx, dy) in enumerate(RING_SECTOR_OFFSETS):
        tx = CENTER_TX + dx
        ty = CENTER_TY + dy
        addr = 0x2000 + ty * 32 + tx
        ring_ppu_lo[sec] = addr & 0xFF
        ring_ppu_hi[sec] = (addr >> 8) & 0xFF

    # 8-way D-Pad target angle for VECTOR mode
    # NES controller bits: Right=$01, Left=$02, Down=$04, Up=$08 (masked to $0F)
    # 0=East, 32=SE, 64=South, 96=SW, 128=West, 160=NW, 192=North, 224=NE
    dpad_angle = bytearray(16)
    dpad_valid = bytearray(16)
    dir_map = {
        0x01: 0,    # R -> E
        0x05: 32,   # R+D -> SE
        0x04: 64,   # D -> S
        0x06: 96,   # L+D -> SW
        0x02: 128,  # L -> W
        0x0A: 160,  # L+U -> NW
        0x08: 192,  # U -> N
        0x09: 224,  # R+U -> NE
    }
    for k, ang in dir_map.items():
        dpad_angle[k] = ang
        dpad_valid[k] = 1

    # Progress bar tile lookup (0..48 -> 6 tiles, or 0..32 -> 4 tiles)
    return {
        "COS_ABS": bytes(cos_abs),
        "SIN_ABS": bytes(sin_abs),
        "COS_NEG": bytes(cos_neg),
        "SIN_NEG": bytes(sin_neg),
        "SIN_SIGNED": bytes(sin_signed),
        "SQ_LO": bytes(sq_lo),
        "SQ_HI": bytes(sq_hi),
        "RING_PPU_LO": bytes(ring_ppu_lo),
        "RING_PPU_HI": bytes(ring_ppu_hi),
        "DPAD_ANGLE": bytes(dpad_angle),
        "DPAD_VALID": bytes(dpad_valid),
    }


# =============================================================================
# 4. 6502 GAME & APU ENGINE SOURCE (NULLDRIFT 1P NES EDITION)
# =============================================================================

ASM_SOURCE = r"""
; -----------------------------------------------------------------------------
; HARDWARE REGISTERS
; -----------------------------------------------------------------------------
PPUCTRL   = $2000
PPUMASK   = $2001
PPUSTATUS = $2002
OAMADDR   = $2003
PPUSCROLL = $2005
PPUADDR   = $2006
PPUDATA   = $2007

APU_PL1_VOL = $4000
APU_PL1_SWP = $4001
APU_PL1_LO  = $4002
APU_PL1_HI  = $4003
APU_PL2_VOL = $4004
APU_PL2_SWP = $4005
APU_PL2_LO  = $4006
APU_PL2_HI  = $4007
APU_TRI_LIN = $4008
APU_TRI_LO  = $400A
APU_TRI_HI  = $400B
APU_NOI_VOL = $400C
APU_NOI_PRD = $400E
APU_NOI_LEN = $400F
APU_STATUS  = $4015
APU_FRAME   = $4017

OAMDMA    = $4014
JOY1      = $4016

; -----------------------------------------------------------------------------
; ZERO PAGE ($00-$5F)
; -----------------------------------------------------------------------------
t0          = $00
t1          = $01
t2          = $02
t3          = $03
t4          = $04
t5          = $05
t6          = $06
t7          = $07
ptr_lo      = $08
ptr_hi      = $09
polar_r     = $0A
polar_th    = $0B
polar_x     = $0C
polar_y     = $0D
mul_a       = $0E
mul_b       = $0F

nmi_count   = $10
frame_ready = $11
game_state  = $12   ; 0=TITLE, 1=PLAY, 2=PAUSE, 3=COLLAPSE
joy1        = $13
joy1_prev   = $14
joy1_trig   = $15
rng_lo      = $16
rng_hi      = $17
steer_mode  = $18   ; 0=ORBIT, 1=VECTOR
audio_mode  = $19   ; 0=FULL, 1=NOISE, 2=MUTE
oam_idx     = $1A
oam_rot     = $1B
phase       = $1C
phase_flash = $1D

node_th_lo  = $30
node_th_hi  = $31
node_vth_lo = $32
node_vth_hi = $33
node_r_lo   = $34
node_r_hi   = $35
node_vr_lo  = $36
node_vr_hi  = $37
wave_phase  = $38
coherence   = $39
coh_sub     = $3A
pressure    = $3B
abs_vel     = $3C
pulse_eng   = $3D
pulse_cd    = $3E
res_mult    = $3F
res_streak  = $40
res_timer   = $41
spawn_tmr   = $42
near_prox   = $43
mast_d0     = $44
mast_d1     = $45
mast_d2     = $46
mast_d3     = $47
mast_sub    = $48
best_d0     = $49
best_d1     = $4A
best_d2     = $4B
best_d3     = $4C
hud_dirty   = $4D
ring_dirty  = $4E
sfx_tmr     = $4F
sfx_type    = $50
sfx_pitch   = $51
sfx_vol     = $52
coll_tmr    = $53
new_rec     = $54
pad_target  = $55
passive_tmr = $56

; -----------------------------------------------------------------------------
; RAM ARRAYS ($0200-$04FF)
; -----------------------------------------------------------------------------
OAM_BUF      = $0200

sector_val   = $0300  ; 16 bytes (0..63)
sector_tile  = $0310  ; 16 bytes ($80..$BF)

shard_act    = $0320  ; 12 bytes (0=dead, 1=drift, 2=echo, 3=anchor)
shard_th_lo  = $0330  ; 12 bytes
shard_th_hi  = $0340  ; 12 bytes
shard_vth    = $0350  ; 12 bytes (signed)
shard_r_lo   = $0360  ; 12 bytes
shard_r_hi   = $0370  ; 12 bytes
shard_vr     = $0380  ; 12 bytes (unsigned speed)

part_life    = $0390  ; 12 bytes
part_x       = $03A0  ; 12 bytes
part_y       = $03B0  ; 12 bytes
part_vx      = $03C0  ; 12 bytes (signed)
part_vy      = $03D0  ; 12 bytes (signed)
part_pal     = $03E0  ; 12 bytes

hud_coh_bar  = $0400  ; 6 bytes
hud_prs_bar  = $0406  ; 6 bytes
hud_pls_bar  = $040C  ; 4 bytes
hud_mast_str = $0410  ; 5 bytes "00.00"
hud_best_str = $0415  ; 5 bytes "00.00"
hud_coh_str  = $041A  ; 4 bytes "100%"
hud_phase_ch = $041E  ; 1 byte '1'..'6'
hud_res_ch   = $041F  ; 1 byte '1'..'4'

; -----------------------------------------------------------------------------
; CONSTANTS
; -----------------------------------------------------------------------------
ARENA_CX     = 124
ARENA_CY     = 132
R_INNER      = 23
R_MIN        = 28
R_MAX        = 74
R_HORIZON    = 96
MAX_SHARDS   = 12
MAX_PARTS    = 12

BTN_A        = $80
BTN_B        = $40
BTN_SELECT   = $20
BTN_START    = $10
BTN_UP       = $08
BTN_DOWN     = $04
BTN_LEFT     = $02
BTN_RIGHT    = $01

; =============================================================================
; CODE SEGMENT ($8000)
; =============================================================================
.org $8000

RESET:
    SEI
    CLD
    LDX #$40
    STX APU_FRAME       ; Disable APU frame IRQ
    LDX #$FF
    TXS                 ; Stack at $01FF
    INX                 ; X = 0
    STX PPUCTRL         ; Disable NMI
    STX PPUMASK         ; Disable rendering
    STX $4010           ; Disable DMC IRQ

    ; Wait 1st VBlank
@vb1:
    BIT PPUSTATUS
    BPL @vb1

    ; Clear Zero Page and $0200-$04FF
    LDA #$00
    TAX
@clr_ram:
    STA $00,X
    STA $0200,X
    STA $0300,X
    STA $0400,X
    INX
    BNE @clr_ram

    ; Hide all OAM sprites
    JSR ClearOAM

    ; Initialize RNG seed & persistent defaults
    LDA #$A7
    STA rng_lo
    LDA #$5D
    STA rng_hi
    LDA #$00
    STA steer_mode
    STA audio_mode
    STA best_d0
    STA best_d1
    STA best_d2
    STA best_d3

    ; Enable APU channels: Pulse 1, Pulse 2, Triangle, Noise
    LDA #$0F
    STA APU_STATUS

    ; Wait 2nd VBlank
@vb2:
    BIT PPUSTATUS
    BPL @vb2

    ; Load Palettes & enter Title State
    JSR LoadPalettes
    JSR EnterTitleState

    ; Enable NMI + Rendering
    LDA #%10001000      ; NMI on, BG=$0000, SP=$1000
    STA PPUCTRL

MainLoop:
    ; Dispatch by game_state
    LDA game_state
    BEQ @st_title
    CMP #$01
    BEQ @st_play
    CMP #$02
    BEQ @st_pause
    JMP @st_collapse

@st_title:
    JSR UpdateTitle
    JMP @frame_done
@st_play:
    JSR UpdatePlay
    JMP @frame_done
@st_pause:
    JSR UpdatePause
    JMP @frame_done
@st_collapse:
    JSR UpdateCollapse

@frame_done:
    LDA #$01
    STA frame_ready
@wait_vbl:
    LDA frame_ready
    BNE @wait_vbl
    JSR ReadController
    JMP MainLoop

; -----------------------------------------------------------------------------
; NMI HANDLER (VBLANK PPU UPDATES + AUDIO TICK)
; -----------------------------------------------------------------------------
NMI:
    PHA
    TXA
    PHA
    TYA
    PHA

    INC nmi_count
    LDA frame_ready
    BNE @do_nmi
    JMP @nmi_audio
@do_nmi:

    ; 1. OAM DMA ($0200)
    LDA #$00
    STA OAMADDR
    LDA #$02
    STA OAMDMA

    ; 2. If PLAY or TITLE demo, update 16-sector ring tiles if dirty
    LDA ring_dirty
    BEQ @skip_ring
    LDA #$00
    STA ring_dirty
    LDX #$00
@ring_loop:
    LDA RING_PPU_HI,X
    STA PPUADDR
    LDA RING_PPU_LO,X
    STA PPUADDR
    LDA sector_tile,X
    STA PPUDATA
    INX
    CPX #$10
    BNE @ring_loop
@skip_ring:

    ; 3. If PLAY state and hud_dirty, push HUD telemetry & meters
    LDA hud_dirty
    BNE @do_hud
    JMP @skip_hud
@do_hud:
    LDA #$00
    STA hud_dirty

    ; Row 1 ($2021..): Mastery "00.00", Phase '1', Res '1', Coh "100%"
    LDA #$20
    STA PPUADDR
    LDA #$29            ; Col 9: Mastery
    STA PPUADDR
    LDX #$00
@hud_m:
    LDA hud_mast_str,X
    STA PPUDATA
    INX
    CPX #$05
    BNE @hud_m

    LDA #$20
    STA PPUADDR
    LDA #$31            ; Col 17: Phase digit
    STA PPUADDR
    LDA hud_phase_ch
    STA PPUDATA

    LDA #$20
    STA PPUADDR
    LDA #$38            ; Col 24: Resonance digit
    STA PPUADDR
    LDA hud_res_ch
    STA PPUDATA

    LDA #$20
    STA PPUADDR
    LDA #$3A            ; Col 26: Coherence %
    STA PPUADDR
    LDX #$00
@hud_c:
    LDA hud_coh_str,X
    STA PPUDATA
    INX
    CPX #$04
    BNE @hud_c

    ; Row 2 ($2040..): Coherence bar (col 5..10), Pressure bar (col 16..21), Pulse bar (col 27..30)
    LDA #$20
    STA PPUADDR
    LDA #$45
    STA PPUADDR
    LDX #$00
@bar_c:
    LDA hud_coh_bar,X
    STA PPUDATA
    INX
    CPX #$06
    BNE @bar_c

    LDA #$20
    STA PPUADDR
    LDA #$50
    STA PPUADDR
    LDX #$00
@bar_p:
    LDA hud_prs_bar,X
    STA PPUDATA
    INX
    CPX #$06
    BNE @bar_p

    LDA #$20
    STA PPUADDR
    LDA #$5B
    STA PPUADDR
    LDX #$00
@bar_pl:
    LDA hud_pls_bar,X
    STA PPUDATA
    INX
    CPX #$04
    BNE @bar_pl

@skip_hud:
    ; Reset PPU scroll and ensure rendering ON
    LDA #$00
    STA PPUSCROLL
    STA PPUSCROLL
    LDA #%10001000
    STA PPUCTRL
    LDA #%00011110      ; Show BG + Sprites + Left 8px
    STA PPUMASK

    LDA #$00
    STA frame_ready

@nmi_audio:
    JSR UpdateAudio

    PLA
    TAY
    PLA
    TAX
    PLA
    RTI

IRQ:
    RTI

; -----------------------------------------------------------------------------
; PPU HELPERS (RENDERING OFF ONLY)
; -----------------------------------------------------------------------------
LoadPalettes:
    BIT PPUSTATUS
    LDA #$3F
    STA PPUADDR
    LDA #$00
    STA PPUADDR
    LDX #$00
@pal_lp:
    LDA PALETTE_DATA,X
    STA PPUDATA
    INX
    CPX #$20
    BNE @pal_lp
    RTS

ClearNametable:
    BIT PPUSTATUS
    LDA #$20
    STA PPUADDR
    LDA #$00
    STA PPUADDR
    LDX #$04
    LDY #$00
    LDA #$00
@clr_nt:
    STA PPUDATA
    INY
    BNE @clr_nt
    DEX
    BNE @clr_nt
    RTS

LoadArenaNametable:
    BIT PPUSTATUS
    LDA #$20
    STA PPUADDR
    LDA #$00
    STA PPUADDR
    LDA #<ARENA_NT
    STA ptr_lo
    LDA #>ARENA_NT
    STA ptr_hi
    LDX #$04            ; 4 * 256 = 1024 bytes (960 NT + 64 Attr)
    LDY #$00
@nt_lp:
    LDA (ptr_lo),Y
    STA PPUDATA
    INY
    BNE @nt_lp
    INC ptr_hi
    DEX
    BNE @nt_lp
    RTS

; Write ASCII string at (ptr_lo/hi) to PPUADDR (t0=hi, t1=lo, t2=len)
WritePPUString:
    BIT PPUSTATUS
    LDA t0
    STA PPUADDR
    LDA t1
    STA PPUADDR
    LDY #$00
@str_lp:
    LDA (ptr_lo),Y
    STA PPUDATA
    INY
    CPY t2
    BNE @str_lp
    RTS

WaitVBlankSync:
    BIT PPUSTATUS
@wv:
    BIT PPUSTATUS
    BPL @wv
    RTS

EnableRendering:
    JSR WaitVBlankSync
    LDA #$00
    STA PPUSCROLL
    STA PPUSCROLL
    LDA #%10001000
    STA PPUCTRL
    LDA #%00011110
    STA PPUMASK
    RTS

ClearOAM:
    LDX #$00
    LDA #$FE
@co_lp:
    STA OAM_BUF,X
    INX
    INX
    INX
    INX
    BNE @co_lp
    RTS

; -----------------------------------------------------------------------------
; CONTROLLER READER (STANDARD NES PAD)
; -----------------------------------------------------------------------------
ReadController:
    LDA joy1
    STA joy1_prev
    LDA #$01
    STA JOY1
    LDA #$00
    STA JOY1
    LDX #$08
@rc_lp:
    LDA JOY1
    LSR A
    ROL joy1
    DEX
    BNE @rc_lp
    ; Trigger = (joy1 ^ joy1_prev) & joy1
    LDA joy1
    EOR joy1_prev
    AND joy1
    STA joy1_trig
    RTS

; -----------------------------------------------------------------------------
; 16-BIT GALOIS LFSR RNG
; -----------------------------------------------------------------------------
NextRNG:
    LDA rng_lo
    ASL A
    ROL rng_hi
    BCC @no_xor
    EOR #$2D
@no_xor:
    STA rng_lo
    RTS

; -----------------------------------------------------------------------------
; STATE TRANSITIONS & SCREENS
; -----------------------------------------------------------------------------
EnterTitleState:
    LDA #$00
    STA PPUCTRL
    STA PPUMASK
    JSR WaitVBlankSync
    JSR LoadArenaNametable

    ; Title Header HUD (Row 1-2)
    LDA #$20
    STA t0
    LDA #$24
    STA t1
    LDA #$18
    STA t2
    LDA #<STR_TITLE_BAR
    STA ptr_lo
    LDA #>STR_TITLE_BAR
    STA ptr_hi
    JSR WritePPUString

    ; Best score on Row 2
    JSR FormatBestString
    LDA #$20
    STA t0
    LDA #$4A
    STA t1
    LDA #$05
    STA t2
    LDA #<STR_BEST_LBL
    STA ptr_lo
    LDA #>STR_BEST_LBL
    STA ptr_hi
    JSR WritePPUString

    LDA #$20
    STA t0
    LDA #$50
    STA t1
    LDA #$05
    STA t2
    LDA #<hud_best_str
    STA ptr_lo
    LDA #>hud_best_str
    STA ptr_hi
    JSR WritePPUString

    ; Center overlay prompts (Rows 6, 8, 25, 27 — clear of core!)
    LDA #$20
    STA t0
    LDA #$CA            ; Row 6, Col 10
    STA t1
    LDA #$0B
    STA t2
    LDA #<STR_PRESS_START
    STA ptr_lo
    LDA #>STR_PRESS_START
    STA ptr_hi
    JSR WritePPUString

    JSR DrawTitleOptionsPPU

    ; Init demo orbit state
    LDA #$00
    STA game_state
    STA pulse_eng
    STA pulse_cd
    STA pressure
    STA abs_vel
    LDA #$C0
    STA node_th_hi
    LDA #$32
    STA node_r_hi
    LDA #$64
    STA coherence

    LDX #$0F
    LDA #$80
@clr_sec_t:
    LDA RING_EMPTY_TILES,X
    STA sector_tile,X
    LDA #$00
    STA sector_val,X
    DEX
    BPL @clr_sec_t

    LDA #$01
    STA ring_dirty
    JSR ClearOAM
    JSR EnableRendering
    RTS

DrawTitleOptionsPPU:
    ; Row 25 ($2326): Mode string (ORBIT / VECTOR)
    LDA #$23
    STA t0
    LDA #$26
    STA t1
    LDA #$14
    STA t2
    LDA steer_mode
    BNE @vec_m
    LDA #<STR_MODE_ORBIT
    STA ptr_lo
    LDA #>STR_MODE_ORBIT
    STA ptr_hi
    JMP @do_m
@vec_m:
    LDA #<STR_MODE_VECTOR
    STA ptr_lo
    LDA #>STR_MODE_VECTOR
    STA ptr_hi
@do_m:
    JSR WritePPUString

    ; Row 27 ($2366): Controls hint
    LDA #$23
    STA t0
    LDA #$65
    STA t1
    LDA #$16
    STA t2
    LDA #<STR_CTRL_HINT
    STA ptr_lo
    LDA #>STR_CTRL_HINT
    STA ptr_hi
    JSR WritePPUString
    RTS

EnterPlayState:
    LDA #$00
    STA PPUCTRL
    STA PPUMASK
    JSR WaitVBlankSync
    JSR LoadArenaNametable

    ; Static HUD Labels on Row 1 & Row 2
    LDA #$20
    STA t0
    LDA #$21
    STA t1
    LDA #$1E
    STA t2
    LDA #<STR_HUD_ROW1
    STA ptr_lo
    LDA #>STR_HUD_ROW1
    STA ptr_hi
    JSR WritePPUString

    LDA #$20
    STA t0
    LDA #$41
    STA t1
    LDA #$1E
    STA t2
    LDA #<STR_HUD_ROW2
    STA ptr_lo
    LDA #>STR_HUD_ROW2
    STA ptr_hi
    JSR WritePPUString

    ; Reset all simulation variables
    LDA #$01
    STA game_state
    STA phase
    STA res_mult
    LDA #$00
    STA node_th_lo
    STA node_vth_lo
    STA node_vth_hi
    STA node_r_lo
    STA node_vr_lo
    STA node_vr_hi
    STA wave_phase
    STA coh_sub
    STA pressure
    STA abs_vel
    STA pulse_eng
    STA pulse_cd
    STA res_streak
    STA res_timer
    STA near_prox
    STA mast_d0
    STA mast_d1
    STA mast_d2
    STA mast_d3
    STA mast_sub
    STA phase_flash
    STA sfx_tmr
    STA sfx_type
    STA new_rec
    STA passive_tmr
    LDA #$C0
    STA node_th_hi
    LDA #$32
    STA node_r_hi
    LDA #$64            ; 100%
    STA coherence
    LDA #$20
    STA spawn_tmr

    LDX #$0F
@rst_sec:
    LDA #$00
    STA sector_val,X
    LDA RING_EMPTY_TILES,X
    STA sector_tile,X
    DEX
    BPL @rst_sec

    LDX #MAX_SHARDS-1
    LDA #$00
@rst_sh:
    STA shard_act,X
    DEX
    BPL @rst_sh

    LDX #MAX_PARTS-1
@rst_pt:
    STA part_life,X
    DEX
    BPL @rst_pt

    JSR FormatHUD
    LDA #$01
    STA hud_dirty
    STA ring_dirty
    JSR ClearOAM
    JSR EnableRendering
    RTS

EnterPauseState:
    LDA #$02
    STA game_state
    LDA #$00
    STA PPUCTRL
    STA PPUMASK
    JSR WaitVBlankSync
    ; Draw SUSPENDED at Row 5 Col 11 ($20AB)
    LDA #$20
    STA t0
    LDA #$AB
    STA t1
    LDA #$09
    STA t2
    LDA #<STR_SUSPENDED
    STA ptr_lo
    LDA #>STR_SUSPENDED
    STA ptr_hi
    JSR WritePPUString
    JSR DrawPauseModePPU
    JSR EnableRendering
    RTS

DrawPauseModePPU:
    LDA #$23
    STA t0
    LDA #$26
    STA t1
    LDA #$14
    STA t2
    LDA steer_mode
    BNE @pm_vec
    LDA #<STR_MODE_ORBIT
    STA ptr_lo
    LDA #>STR_MODE_ORBIT
    STA ptr_hi
    JMP @pm_go
@pm_vec:
    LDA #<STR_MODE_VECTOR
    STA ptr_lo
    LDA #>STR_MODE_VECTOR
    STA ptr_hi
@pm_go:
    JSR WritePPUString
    RTS

ResumeFromPause:
    LDA #$00
    STA PPUCTRL
    STA PPUMASK
    JSR WaitVBlankSync
    ; Clear Row 5 & Row 25 text
    LDA #$20
    STA t0
    LDA #$AB
    STA t1
    LDA #$09
    STA t2
    LDA #<STR_BLANKS_20
    STA ptr_lo
    LDA #>STR_BLANKS_20
    STA ptr_hi
    JSR WritePPUString

    LDA #$23
    STA t0
    LDA #$26
    STA t1
    LDA #$14
    STA t2
    LDA #<STR_BLANKS_20
    STA ptr_lo
    LDA #>STR_BLANKS_20
    STA ptr_hi
    JSR WritePPUString

    LDA #$01
    STA game_state
    JSR EnableRendering
    RTS

EnterCollapseState:
    LDA #$03
    STA game_state
    LDA #$00
    STA coll_tmr

    ; Trigger collapse sound
    LDA #$05
    STA sfx_type
    LDA #$28
    STA sfx_tmr

    ; Check & update best score
    JSR CheckBestMastery

    LDA #$00
    STA PPUCTRL
    STA PPUMASK
    JSR WaitVBlankSync

    ; Display DECOHERENCE banner at Row 6 Col 10 ($20CA)
    LDA #$20
    STA t0
    LDA #$CA
    STA t1
    LDA #$0B
    STA t2
    LDA #<STR_DECOHERENCE
    STA ptr_lo
    LDA #>STR_DECOHERENCE
    STA ptr_hi
    JSR WritePPUString

    ; Display Final Mastery or NEW RECORD at Row 24 ($2309)
    LDA new_rec
    BEQ @no_rec
    LDA #$23
    STA t0
    LDA #$0A
    STA t1
    LDA #$0C
    STA t2
    LDA #<STR_NEW_RECORD
    STA ptr_lo
    LDA #>STR_NEW_RECORD
    STA ptr_hi
    JSR WritePPUString
    JMP @show_retry
@no_rec:
    JSR FormatBestString
    LDA #$23
    STA t0
    LDA #$0A
    STA t1
    LDA #$05
    STA t2
    LDA #<STR_BEST_LBL
    STA ptr_lo
    LDA #>STR_BEST_LBL
    STA ptr_hi
    JSR WritePPUString
    LDA #$23
    STA t0
    LDA #$10
    STA t1
    LDA #$05
    STA t2
    LDA #<hud_best_str
    STA ptr_lo
    LDA #>hud_best_str
    STA ptr_hi
    JSR WritePPUString

@show_retry:
    LDA #$23
    STA t0
    LDA #$4A
    STA t1
    LDA #$0B
    STA t2
    LDA #<STR_PRESS_START
    STA ptr_lo
    LDA #>STR_PRESS_START
    STA ptr_hi
    JSR WritePPUString

    JSR FormatHUD
    LDA #$01
    STA hud_dirty
    JSR ClearOAM
    JSR EnableRendering
    RTS

; -----------------------------------------------------------------------------
; UPDATE STATES
; -----------------------------------------------------------------------------
UpdateTitle:
    JSR NextRNG

    ; Select toggles Steering Mode (ORBIT / VECTOR)
    LDA joy1_trig
    AND #BTN_SELECT
    BEQ @chk_audio
    LDA steer_mode
    EOR #$01
    STA steer_mode
    LDA #$00
    STA PPUCTRL
    STA PPUMASK
    JSR WaitVBlankSync
    JSR DrawTitleOptionsPPU
    JSR EnableRendering

@chk_audio:
    ; B toggles Audio Mode on Title
    LDA joy1_trig
    AND #BTN_B
    BEQ @chk_start
    INC audio_mode
    LDA audio_mode
    CMP #$03
    BCC @aud_ok
    LDA #$00
    STA audio_mode
@aud_ok:

@chk_start:
    LDA joy1_trig
    AND #BTN_START
    BEQ @demo_orbit
    JSR EnterPlayState
    RTS

@demo_orbit:
    ; Smooth attract orbit preview
    INC node_th_hi
    INC wave_phase
    INC wave_phase
    JSR ClearOAM
    LDA #$00
    STA oam_idx
    JSR RenderPlayerSprites
    RTS

UpdatePause:
    LDA joy1_trig
    AND #BTN_START
    BEQ @chk_p_sel
    JSR ResumeFromPause
    RTS
@chk_p_sel:
    LDA joy1_trig
    AND #BTN_SELECT
    BEQ @p_done
    LDA steer_mode
    EOR #$01
    STA steer_mode
    LDA #$00
    STA PPUCTRL
    STA PPUMASK
    JSR WaitVBlankSync
    JSR DrawPauseModePPU
    JSR EnableRendering
@p_done:
    RTS

UpdateCollapse:
    LDA coll_tmr
    CMP #$28
    BCS @can_restart
    INC coll_tmr
    RTS
@can_restart:
    LDA joy1_trig
    AND #BTN_START
    BEQ @stay_col
    JSR EnterPlayState
@stay_col:
    RTS

; -----------------------------------------------------------------------------
; ACTIVE GAMEPLAY STEP
; -----------------------------------------------------------------------------
UpdatePlay:
    JSR NextRNG

    ; Check Pause
    LDA joy1_trig
    AND #BTN_START
    BEQ @no_pause
    JSR EnterPauseState
    RTS
@no_pause:

    ; Check Audio Cycle on SELECT during play
    LDA joy1_trig
    AND #BTN_SELECT
    BEQ @no_sel_aud
    INC audio_mode
    LDA audio_mode
    CMP #$03
    BCC @no_sel_aud
    LDA #$00
    STA audio_mode
@no_sel_aud:

    ; Timers & Decays
    LDA pulse_cd
    BEQ @no_pcd
    DEC pulse_cd
@no_pcd:
    LDA pulse_eng
    BEQ @no_peng
    DEC pulse_eng
    DEC pulse_eng
    BPL @no_peng
    LDA #$00
    STA pulse_eng
@no_peng:
    LDA abs_vel
    BEQ @no_avel
    DEC abs_vel
@no_avel:
    LDA phase_flash
    BEQ @no_pf
    DEC phase_flash
@no_pf:

    ; Resonance combo decay
    LDA res_timer
    BEQ @no_rtim
    DEC res_timer
    BNE @no_rtim
    LDA #$00
    STA res_streak
    LDA #$01
    STA res_mult
@no_rtim:

    ; Check Harmonic Pulse (A button)
    LDA joy1_trig
    AND #BTN_A
    BEQ @no_pulse
    JSR TriggerHarmonicPulse
@no_pulse:

    ; Steering Physics
    JSR StepPlayerSteering

    ; Spawn Shards
    JSR StepSpawner

    ; Update Shards & Absorption / Core Impact
    JSR StepShards

    ; Update Wall Shaving, Pressure, Erosion & Mastery
    JSR StepCoalescenceAndMastery

    ; Update Dissolution Particles
    JSR StepParticles

    ; Render All Sprites (with OAM rotation for anti-dropout)
    JSR ClearOAM
    LDA #$00
    STA oam_idx
    JSR RenderPlayerSprites
    JSR RenderPulseRing
    JSR RenderShards
    JSR RenderParticles

    ; Format HUD & mark dirty
    JSR FormatHUD
    LDA #$01
    STA hud_dirty
    LDA #$01
    STA ring_dirty

    ; Check Decoherence (Coherence == 0)
    LDA coherence
    BNE @still_alive
    JSR EnterCollapseState
@still_alive:
    RTS

; -----------------------------------------------------------------------------
; PLAYER STEERING (ORBIT MODE & VECTOR MODE)
; -----------------------------------------------------------------------------
StepPlayerSteering:
    LDA steer_mode
    BNE @vector_mode

    ; --- ORBIT MODE ---
    ; Angular input: Left (-), Right (+)
    LDA joy1
    AND #BTN_RIGHT
    BEQ @chk_left
    ; Add +48 to vtheta (16-bit signed)
    CLC
    LDA node_vth_lo
    ADC #$34
    STA node_vth_lo
    LDA node_vth_hi
    ADC #$00
    STA node_vth_hi
@chk_left:
    LDA joy1
    AND #BTN_LEFT
    BEQ @chk_rad
    SEC
    LDA node_vth_lo
    SBC #$34
    STA node_vth_lo
    LDA node_vth_hi
    SBC #$00
    STA node_vth_hi

@chk_rad:
    ; Radial input: Up (-r inward), Down (+r outward), B = inner magnet
    LDA joy1
    AND #BTN_UP
    BEQ @chk_down
    SEC
    LDA node_vr_lo
    SBC #$38
    STA node_vr_lo
    LDA node_vr_hi
    SBC #$00
    STA node_vr_hi
@chk_down:
    LDA joy1
    AND #BTN_DOWN
    BEQ @chk_b_mag
    CLC
    LDA node_vr_lo
    ADC #$38
    STA node_vr_lo
    LDA node_vr_hi
    ADC #$00
    STA node_vr_hi
@chk_b_mag:
    LDA joy1
    AND #BTN_B
    BNE @do_b_mag
    JMP @integrate
@do_b_mag:
    ; Fine shave pull inward + slight angular brake
    SEC
    LDA node_vr_lo
    SBC #$28
    STA node_vr_lo
    LDA node_vr_hi
    SBC #$00
    STA node_vr_hi
    JMP @integrate

    ; --- VECTOR MODE (8-way D-Pad aims around ring) ---
@vector_mode:
    LDA joy1
    AND #$0F
    TAX
    LDA DPAD_VALID,X
    BEQ @vec_rad
    LDA DPAD_ANGLE,X
    STA pad_target
    ; Shortest signed angle delta = pad_target - node_th_hi
    SEC
    LDA pad_target
    SBC node_th_hi
    BEQ @vec_rad
    BMI @vec_ccw
    ; CW (+vtheta proportional)
    LSR A
    LSR A
    CLC
    ADC #$18
    CLC
    ADC node_vth_lo
    STA node_vth_lo
    LDA node_vth_hi
    ADC #$00
    STA node_vth_hi
    JMP @vec_rad
@vec_ccw:
    EOR #$FF
    CLC
    ADC #$01
    LSR A
    LSR A
    CLC
    ADC #$18
    STA t0
    SEC
    LDA node_vth_lo
    SBC t0
    STA node_vth_lo
    LDA node_vth_hi
    SBC #$00
    STA node_vth_hi

@vec_rad:
    ; In Vector mode, holding B pulls inward to R_MIN to shave; else drifts toward R=52
    LDA joy1
    AND #BTN_B
    BEQ @vec_mid
    LDA #R_MIN
    JMP @vec_r_seek
@vec_mid:
    LDA #$34            ; R=52
@vec_r_seek:
    CMP node_r_hi
    BEQ @integrate
    BCC @vec_in
    ; Outward
    CLC
    LDA node_vr_lo
    ADC #$28
    STA node_vr_lo
    LDA node_vr_hi
    ADC #$00
    STA node_vr_hi
    JMP @integrate
@vec_in:
    SEC
    LDA node_vr_lo
    SBC #$28
    STA node_vr_lo
    LDA node_vr_hi
    SBC #$00
    STA node_vr_hi

@integrate:
    ; Clamp & Damp vTheta: subtract vTheta / 8
    JSR DampVTheta
    JSR DampVR

    ; theta += vTheta
    CLC
    LDA node_th_lo
    ADC node_vth_lo
    STA node_th_lo
    LDA node_th_hi
    ADC node_vth_hi
    STA node_th_hi

    ; r += vR, clamped to [R_MIN, R_MAX]
    CLC
    LDA node_r_lo
    ADC node_vr_lo
    STA node_r_lo
    LDA node_r_hi
    ADC node_vr_hi
    STA node_r_hi

    CMP #R_MIN
    BCS @chk_rmax
    LDA #R_MIN
    STA node_r_hi
    LDA #$00
    STA node_r_lo
    STA node_vr_lo
    STA node_vr_hi
    JMP @adv_wave
@chk_rmax:
    CMP #R_MAX+1
    BCC @adv_wave
    LDA #R_MAX
    STA node_r_hi
    LDA #$00
    STA node_r_lo
    STA node_vr_lo
    STA node_vr_hi

@adv_wave:
    ; Advance waveform phase faster with pulse or angular motion
    LDA #$03
    LDX pulse_eng
    BEQ @wp_add
    LDA #$08
@wp_add:
    CLC
    ADC wave_phase
    STA wave_phase
    RTS

; Signed arithmetic right shift by 3 (divide by 8) subtracted from 16-bit signed value
DampVTheta:
    LDA node_vth_hi
    STA t1
    LDA node_vth_lo
    STA t0
    LDX #$03
@dv_lp:
    LDA t1
    CMP #$80            ; Carry = sign bit
    ROR t1
    ROR t0
    DEX
    BNE @dv_lp
    ; If delta is 0 and value != 0, nudge toward 0
    LDA t0
    ORA t1
    BNE @dv_sub
    LDA node_vth_hi
    BNE @dv_zero
    LDA node_vth_lo
    BEQ @dv_done
@dv_zero:
    LDA #$00
    STA node_vth_lo
    STA node_vth_hi
    RTS
@dv_sub:
    SEC
    LDA node_vth_lo
    SBC t0
    STA node_vth_lo
    LDA node_vth_hi
    SBC t1
    STA node_vth_hi
@dv_done:
    RTS

DampVR:
    LDA node_vr_hi
    STA t1
    LDA node_vr_lo
    STA t0
    LDX #$03
@dr_lp:
    LDA t1
    CMP #$80
    ROR t1
    ROR t0
    DEX
    BNE @dr_lp
    LDA t0
    ORA t1
    BNE @dr_sub
    LDA node_vr_lo
    ORA node_vr_hi
    BEQ @dr_done
    LDA #$00
    STA node_vr_lo
    STA node_vr_hi
    RTS
@dr_sub:
    SEC
    LDA node_vr_lo
    SBC t0
    STA node_vr_lo
    LDA node_vr_hi
    SBC t1
    STA node_vr_hi
@dr_done:
    RTS

; -----------------------------------------------------------------------------
; HARMONIC PULSE (A BUTTON)
; -----------------------------------------------------------------------------
TriggerHarmonicPulse:
    LDA pulse_cd
    BEQ @do_pulse
    RTS
@do_pulse:
    LDA #$3C            ; 60 frames active/cooldown
    STA pulse_eng
    STA pulse_cd

    ; Play Pulse shockwave SFX
    LDA #$03
    STA sfx_type
    LDA #$16
    STA sfx_tmr
    LDA #$10
    STA sfx_pitch

    ; Shave nearby sectors within +/- 38 angles (~53 deg)
    LDX #$0F
@psec_lp:
    TXA
    ASL A
    ASL A
    ASL A
    ASL A               ; sector center angle = X * 16
    SEC
    SBC node_th_hi
    BPL @ps_pos
    EOR #$FF
    CLC
    ADC #$01
@ps_pos:
    CMP #$28            ; within 40 units?
    BCS @ps_next
    ; Shave sector X by 24
    LDA sector_val,X
    CMP #$2B            ; was critical (>=43)?
    BCC @ps_not_crit
    SEC
    SBC #$18
    BCS @ps_store
    ; Critical sector purged!
    LDA #$00
    STA sector_val,X
    LDA #$06
    JSR AddMasteryUnits
    JMP @ps_next
@ps_not_crit:
    SEC
    SBC #$18
    BCS @ps_store
    LDA #$00
@ps_store:
    STA sector_val,X
@ps_next:
    DEX
    BPL @psec_lp

    ; Dissolve nearby shards
    LDX #MAX_SHARDS-1
@psh_lp:
    LDA shard_act,X
    BEQ @psh_next
    LDA shard_th_hi,X
    SEC
    SBC node_th_hi
    BPL @psh_ap
    EOR #$FF
    CLC
    ADC #$01
@psh_ap:
    CMP #$26
    BCS @psh_next
    LDA shard_r_hi,X
    SEC
    SBC node_r_hi
    BPL @psh_rp
    EOR #$FF
    CLC
    ADC #$01
@psh_rp:
    CMP #$24
    BCS @psh_next
    JSR AbsorbShardX
@psh_next:
    DEX
    BPL @psh_lp
    RTS

; -----------------------------------------------------------------------------
; SHARD SPAWNER & ARCHETYPES
; -----------------------------------------------------------------------------
StepSpawner:
    LDA spawn_tmr
    BEQ @do_spawn
    DEC spawn_tmr
    RTS
@do_spawn:
    ; Interval = max(14, 54 - phase * 6)
    LDA phase
    ASL A
    STA t0
    ASL A
    CLC
    ADC t0              ; phase * 6
    STA t0
    LDA #$36            ; 54
    SEC
    SBC t0
    CMP #$0E
    BCS @set_tmr
    LDA #$0E
@set_tmr:
    STA spawn_tmr

    JSR SpawnOneShard

    ; Phase 3+: 25% chance of antipodal twin shard
    LDA phase
    CMP #$03
    BCC @sp_done
    JSR NextRNG
    AND #$03
    BNE @sp_done
    JSR SpawnOneShard
@sp_done:
    RTS

SpawnOneShard:
    LDX #MAX_SHARDS-1
@find_slot:
    LDA shard_act,X
    BEQ @found_slot
    DEX
    BPL @find_slot
    RTS
@found_slot:
    ; Pick shard archetype via RNG
    JSR NextRNG
    AND #$0F
    CMP #$02            ; 2/16 (12.5%) Harmonic Echo
    BCC @type_echo
    CMP #$0D            ; 3/16 (18.7%) Heavy Anchor in Phase 2+
    BCC @type_drift
    LDA phase
    CMP #$02
    BCC @type_drift
    LDA #$03            ; Anchor
    JMP @set_type
@type_echo:
    LDA #$02
    JMP @set_type
@type_drift:
    LDA #$01
@set_type:
    STA shard_act,X

    ; Random angle
    JSR NextRNG
    STA shard_th_hi,X
    LDA #$00
    STA shard_th_lo,X

    ; Radius = R_HORIZON
    LDA #R_HORIZON
    STA shard_r_hi,X
    LDA #$00
    STA shard_r_lo,X

    ; Radial inward speed (subpixels/frame, scaled by phase & type)
    JSR NextRNG
    AND #$3F            ; 0..63
    CLC
    ADC #$68            ; base ~104 (0.40 px/frame)
    STA t0
    LDA phase
    ASL A
    ASL A
    ASL A
    ASL A               ; phase * 16
    CLC
    ADC t0
    LDY shard_act,X
    CPY #$03            ; Anchor is slower
    BNE @chk_echo_spd
    SEC
    SBC #$28
    JMP @store_vr
@chk_echo_spd:
    CPY #$02            ; Echo is slightly brisk
    BNE @store_vr
    CLC
    ADC #$1C
@store_vr:
    STA shard_vr,X

    ; Angular spiral vTheta (signed 8-bit)
    JSR NextRNG
    AND #$7F
    SEC
    SBC #$40            ; -64..+63
    LDY shard_act,X
    CPY #$03            ; Anchor curves less
    BNE @store_vth
    CMP #$80
    ROR A               ; / 2
@store_vth:
    STA shard_vth,X
    RTS

; -----------------------------------------------------------------------------
; SHARDS STEP, COLLISION & ABSORPTION
; -----------------------------------------------------------------------------
StepShards:
    LDA #$00
    STA near_prox
    LDX #MAX_SHARDS-1
@sh_loop:
    LDA shard_act,X
    BNE @sh_active
    JMP @sh_next
@sh_active:

    ; Update radius: r -= vr
    SEC
    LDA shard_r_lo,X
    SBC shard_vr,X
    STA shard_r_lo,X
    LDA shard_r_hi,X
    SBC #$00
    STA shard_r_hi,X

    ; Update theta: theta += sign_extend(vth)
    LDA shard_vth,X
    BMI @vth_neg
    CLC
    ADC shard_th_lo,X
    STA shard_th_lo,X
    LDA shard_th_hi,X
    ADC #$00
    STA shard_th_hi,X
    JMP @chk_absorb
@vth_neg:
    CLC
    ADC shard_th_lo,X
    STA shard_th_lo,X
    LDA shard_th_hi,X
    ADC #$FF
    STA shard_th_hi,X

@chk_absorb:
    ; Check player absorption
    LDA shard_th_hi,X
    SEC
    SBC node_th_hi
    BPL @dth_pos
    EOR #$FF
    CLC
    ADC #$01
@dth_pos:
    STA t0              ; |dTheta|

    LDA shard_r_hi,X
    SEC
    SBC node_r_hi
    BPL @dr_pos
    EOR #$FF
    CLC
    ADC #$01
@dr_pos:
    STA t1              ; |dR|

    ; Update nearest proximity for noise modulation
    LDA t0
    CLC
    ADC t1
    CMP #$30
    BCS @not_near
    EOR #$FF
    CLC
    ADC #$31
    CMP near_prox
    BCC @not_near
    STA near_prox
@not_near:

    ; Threshold widened by pulse_eng
    LDA #$0F            ; 15 angle units (~21 deg)
    LDY pulse_eng
    BEQ @cmp_ang
    LDA #$1B
@cmp_ang:
    CMP t0
    BCC @chk_core_hit

    LDA #$0C            ; 12 px radial
    LDY pulse_eng
    BEQ @cmp_rad
    LDA #$18
@cmp_rad:
    CMP t1
    BCC @chk_core_hit

    ; Absorbed!
    JSR AbsorbShardX
    JMP @sh_next

@chk_core_hit:
    LDA shard_r_hi,X
    CMP #R_INNER+1
    BCC @do_core_hit
    JMP @sh_next
@do_core_hit:

    ; Shard hit inner containment ring -> Coalesce into sector!
    LDA shard_th_hi,X
    CLC
    ADC #$08
    LSR A
    LSR A
    LSR A
    LSR A
    AND #$0F
    TAY                 ; Y = sector 0..15

    LDA shard_act,X
    CMP #$03
    BEQ @hit_anchor
    CMP #$02
    BEQ @hit_echo
    LDA #$0A            ; Drift mass = 10
    JMP @add_sec
@hit_echo:
    LDA #$04            ; Echo doesn't break streak, light mass
    JMP @add_sec_keep_res
@hit_anchor:
    LDA #$12            ; Anchor mass = 18
@add_sec:
    ; Break resonance streak on missed drift/anchor
    PHA
    LDA #$00
    STA res_streak
    LDA #$01
    STA res_mult
    PLA
@add_sec_keep_res:
    STA t2
    ; Add full to sector Y, half to (Y-1)&15 and (Y+1)&15
    LDA sector_val,Y
    CLC
    ADC t2
    CMP #$40
    BCC @s0_ok
    LDA #$3F
@s0_ok:
    STA sector_val,Y

    LSR t2              ; half
    TYA
    SEC
    SBC #$01
    AND #$0F
    TAY
    LDA sector_val,Y
    CLC
    ADC t2
    CMP #$40
    BCC @s1_ok
    LDA #$3F
@s1_ok:
    STA sector_val,Y

    TYA
    CLC
    ADC #$02
    AND #$0F
    TAY
    LDA sector_val,Y
    CLC
    ADC t2
    CMP #$40
    BCC @s2_ok
    LDA #$3F
@s2_ok:
    STA sector_val,Y

    ; Spawn impact sparks at shard pos & deactivate
    LDA shard_r_hi,X
    STA polar_r
    LDA shard_th_hi,X
    STA polar_th
    JSR PolarToXY
    LDA #$01            ; Rose palette
    JSR SpawnBurstAtPolarXY

    ; Low thud SFX if idle
    LDA sfx_tmr
    BNE @kill_sh
    LDA #$04
    STA sfx_type
    LDA #$08
    STA sfx_tmr
@kill_sh:
    LDA #$00
    STA shard_act,X

@sh_next:
    DEX
    BMI @sh_done
    JMP @sh_loop
@sh_done:
    RTS

; Absorb shard index X
AbsorbShardX:
    ; Save kind in t3
    LDA shard_act,X
    STA t3
    LDA #$00
    STA shard_act,X

    ; Increment Resonance streak -> multiplier 1..4
    INC res_streak
    LDA #$F0            ; 240 frames (4s)
    STA res_timer
    LDA res_streak
    CMP #$09
    BCS @rm_4
    CMP #$06
    BCS @rm_3
    CMP #$03
    BCS @rm_2
    LDA #$01
    JMP @rm_set
@rm_4:
    LDA #$04
    JMP @rm_set
@rm_3:
    LDA #$03
    JMP @rm_set
@rm_2:
    LDA #$02
@rm_set:
    STA res_mult

    ; Boost absorptionVel for noise modulation
    LDA abs_vel
    CLC
    ADC #$14
    CMP #$40
    BCC @av_ok
    LDA #$3F
@av_ok:
    STA abs_vel

    ; Compute particle position
    LDA shard_r_hi,X
    STA polar_r
    LDA shard_th_hi,X
    STA polar_th
    JSR PolarToXY

    LDA t3
    CMP #$02
    BEQ @abs_echo
    CMP #$03
    BEQ @abs_anchor

    ; Drift shard: +2 coherence, +2*res mastery
    LDA #$02
    JSR AddCoherence
    LDA res_mult
    ASL A
    JSR AddMasteryUnits
    LDA #$00            ; Cyan particles
    JSR SpawnBurstAtPolarXY
    LDA #$01            ; Absorb chime
    STA sfx_type
    LDA #$0B
    STA sfx_tmr
    RTS

@abs_echo:
    ; Echo shard: halve pulse_cd, +6 coherence, +5*res mastery
    LSR pulse_cd
    LDA #$06
    JSR AddCoherence
    LDA res_mult
    ASL A
    ASL A
    CLC
    ADC res_mult
    JSR AddMasteryUnits
    LDA #$02            ; Gold particles
    JSR SpawnBurstAtPolarXY
    LDA #$02            ; Echo bright chime
    STA sfx_type
    LDA #$10
    STA sfx_tmr
    RTS

@abs_anchor:
    ; Anchor shard: +4 coherence, +4*res mastery
    LDA #$04
    JSR AddCoherence
    LDA res_mult
    ASL A
    ASL A
    JSR AddMasteryUnits
    LDA #$02
    JSR SpawnBurstAtPolarXY
    LDA #$01
    STA sfx_type
    LDA #$0D
    STA sfx_tmr
    RTS

AddCoherence:
    CLC
    ADC coherence
    CMP #$65
    BCC @ac_ok
    LDA #$64
@ac_ok:
    STA coherence
    RTS

; Add A hundredths (0.01) to 4-digit BCD mastery (d3 d2 . d1 d0)
AddMasteryUnits:
    CLC
    ADC mast_d0
    STA mast_d0
@bcd_d0:
    LDA mast_d0
    CMP #$0A
    BCC @bcd_d1
    SEC
    SBC #$0A
    STA mast_d0
    INC mast_d1
    JMP @bcd_d0
@bcd_d1:
    LDA mast_d1
    CMP #$0A
    BCC @bcd_d2
    SEC
    SBC #$0A
    STA mast_d1
    INC mast_d2
    JMP @bcd_d1
@bcd_d2:
    LDA mast_d2
    CMP #$0A
    BCC @bcd_d3
    SEC
    SBC #$0A
    STA mast_d2
    INC mast_d3
    JMP @bcd_d2
@bcd_d3:
    LDA mast_d3
    CMP #$0A
    BCC @chk_phase
    LDA #$09
    STA mast_d3
    STA mast_d2
    STA mast_d1
    STA mast_d0
@chk_phase:
    ; Phase advances at mastery integer (d3*10 + d2): 2, 5, 8, 12, 16
    LDA mast_d3
    ASL A
    STA t0
    ASL A
    ASL A
    CLC
    ADC t0
    CLC
    ADC mast_d2         ; t0 = integer mastery
    CMP #$10
    BCS @p6
    CMP #$0C
    BCS @p5
    CMP #$08
    BCS @p4
    CMP #$05
    BCS @p3
    CMP #$02
    BCS @p2
    LDA #$01
    JMP @set_ph
@p6:
    LDA #$06
    JMP @set_ph
@p5:
    LDA #$05
    JMP @set_ph
@p4:
    LDA #$04
    JMP @set_ph
@p3:
    LDA #$03
    JMP @set_ph
@p2:
    LDA #$02
@set_ph:
    CMP phase
    BEQ @ph_done
    BCC @ph_done
    STA phase
    LDA #$18
    STA phase_flash
    LDA #$02
    STA sfx_type
    LDA #$16
    STA sfx_tmr
@ph_done:
    RTS

; -----------------------------------------------------------------------------
; COALESCENCE SHAVING, PRESSURE, EROSION & TILE MAPPING
; -----------------------------------------------------------------------------
StepCoalescenceAndMastery:
    ; Player sector = ((node_th_hi + 8) >> 4) & 15
    LDA node_th_hi
    CLC
    ADC #$08
    LSR A
    LSR A
    LSR A
    LSR A
    AND #$0F
    STA t0              ; player sector

    ; Check if player is in shaving band (node_r_hi <= R_MIN + 7 = 35)
    LDA #$00
    STA t1              ; t1 = shave flag
    LDA node_r_hi
    CMP #R_MIN+8
    BCS @no_shave
    LDA #$01
    STA t1
@no_shave:

    ; Loop 16 sectors: shave or decay, sum pressure, map to CHR tile
    LDA #$00
    STA t2              ; sum_lo
    STA t3              ; sum_hi
    LDX #$0F
@sec_lp:
    LDA t1
    BEQ @sec_decay
    ; Distance in ring sectors: min(|X - t0|, 16 - |X - t0|) <= 1
    TXA
    SEC
    SBC t0
    AND #$0F
    BEQ @do_shave
    CMP #$01
    BEQ @do_shave
    CMP #$0F
    BEQ @do_shave
    JMP @sec_decay

@do_shave:
    LDA sector_val,X
    BEQ @sec_done_x
    CMP #$2B            ; Critical?
    BCC @shave_norm
    SEC
    SBC #$02
    BNE @shave_ok
    ; Critical purged!
    LDA #$00
    STA sector_val,X
    LDA res_mult
    ASL A
    JSR AddMasteryUnits
    JMP @shave_fx
@shave_norm:
    DEC sector_val,X
@shave_ok:
    ; Boost absorptionVel & emit spark occasionally
    LDA abs_vel
    CMP #$38
    BCS @shave_fx
    INC abs_vel
@shave_fx:
    LDA nmi_count
    AND #$03
    BNE @sec_done_x
    LDA #R_MIN
    STA polar_r
    LDA node_th_hi
    STA polar_th
    JSR PolarToXY
    LDA #$02
    JSR SpawnOneParticle
    JMP @sec_done_x

@sec_decay:
    ; Slow natural decay every 32 frames
    LDA nmi_count
    AND #$1F
    BNE @sec_done_x
    LDA sector_val,X
    BEQ @sec_done_x
    DEC sector_val,X

@sec_done_x:
    ; Accumulate sum into t3:t2
    LDA sector_val,X
    CLC
    ADC t2
    STA t2
    LDA t3
    ADC #$00
    STA t3

    ; Convert sector_val[X] (0..63) to tile $80 + (X<<2) + level (0..3)
    LDA sector_val,X
    BEQ @lvl0
    CMP #$2B
    BCS @lvl3
    CMP #$15
    BCS @lvl2
    LDA #$01
    JMP @mk_tile
@lvl0:
    LDA #$00
    JMP @mk_tile
@lvl2:
    LDA #$02
    JMP @mk_tile
@lvl3:
    LDA #$03
@mk_tile:
    STA t4
    TXA
    ASL A
    ASL A
    ORA #$80
    ORA t4
    STA sector_tile,X

    DEX
    BMI @sec_loop_done
    JMP @sec_lp
@sec_loop_done:

    ; Pressure = sum / 16 (0..63)
    LDX #$04
@div16:
    LSR t3
    ROR t2
    DEX
    BNE @div16
    LDA t2
    CMP #$40
    BCC @prs_ok
    LDA #$3F
@prs_ok:
    STA pressure

    ; Coherence erosion if pressure > 16
    CMP #$11
    BCC @passive_mast
    SEC
    SBC #$10            ; excess 1..47
    CLC
    ADC coh_sub
    STA coh_sub
    BCC @passive_mast
    ; Sub overflowed -> erode coherence
    LDA coherence
    BEQ @passive_mast
    DEC coherence

@passive_mast:
    ; Passive mastery gain: every 12 frames (+1 when calm, +2 when low pressure & high res)
    INC passive_tmr
    LDA passive_tmr
    CMP #$0C
    BCC @pm_done
    LDA #$00
    STA passive_tmr
    LDA #$01
    LDY pressure
    CPY #$14
    BCS @pm_add
    LDA res_mult
    CMP #$02
    BCC @pm_add
    LDA #$02
@pm_add:
    JSR AddMasteryUnits
@pm_done:
    RTS

CheckBestMastery:
    LDA mast_d3
    CMP best_d3
    BCC @not_best
    BNE @is_best
    LDA mast_d2
    CMP best_d2
    BCC @not_best
    BNE @is_best
    LDA mast_d1
    CMP best_d1
    BCC @not_best
    BNE @is_best
    LDA mast_d0
    CMP best_d0
    BCC @not_best
    BEQ @not_best
@is_best:
    LDA mast_d0
    STA best_d0
    LDA mast_d1
    STA best_d1
    LDA mast_d2
    STA best_d2
    LDA mast_d3
    STA best_d3
    LDA #$01
    STA new_rec
@not_best:
    RTS

; -----------------------------------------------------------------------------
; DISSOLUTION PARTICLES
; -----------------------------------------------------------------------------
; Spawn 3-particle burst at polar_x, polar_y with palette A
SpawnBurstAtPolarXY:
    STA t5
    LDY #$03
@sb_lp:
    TYA
    PHA
    LDA t5
    JSR SpawnOneParticle
    PLA
    TAY
    DEY
    BNE @sb_lp
    RTS

SpawnOneParticle:
    STA t6              ; palette
    STX t7              ; preserve caller X
    LDX #MAX_PARTS-1
@sp_find:
    LDA part_life,X
    BEQ @sp_found
    DEX
    BPL @sp_find
    LDX t7
    RTS
@sp_found:
    LDA #$14            ; 20 frames
    STA part_life,X
    LDA polar_x
    STA part_x,X
    LDA polar_y
    STA part_y,X
    LDA t6
    STA part_pal,X

    JSR NextRNG
    AND #$03
    SEC
    SBC #$02            ; -2..+1
    STA part_vx,X
    JSR NextRNG
    AND #$03
    SEC
    SBC #$02
    STA part_vy,X
    LDX t7
    RTS

StepParticles:
    LDX #MAX_PARTS-1
@pt_lp:
    LDA part_life,X
    BEQ @pt_next
    DEC part_life,X
    LDA nmi_count
    AND #$01
    BNE @pt_next
    LDA part_x,X
    CLC
    ADC part_vx,X
    STA part_x,X
    LDA part_y,X
    CLC
    ADC part_vy,X
    STA part_y,X
@pt_next:
    DEX
    BPL @pt_lp
    RTS

; -----------------------------------------------------------------------------
; FAST QUARTER-SQUARE POLAR-TO-CARTESIAN CONVERSION
; Input: polar_r (0..112), polar_th (0..255)
; Output: polar_x, polar_y (screen pixels)
; -----------------------------------------------------------------------------
PolarToXY:
    LDY polar_th
    ; --- X = ARENA_CX +/- (r * cos_abs) >> 7 ---
    LDA COS_ABS,Y
    JSR Mul8x8_Hi7      ; returns (polar_r * A) >> 7 in A
    LDY polar_th
    LDX COS_NEG,Y
    BNE @x_sub
    CLC
    ADC #ARENA_CX
    STA polar_x
    JMP @do_y
@x_sub:
    STA t0
    LDA #ARENA_CX
    SEC
    SBC t0
    STA polar_x

@do_y:
    ; --- Y = ARENA_CY +/- (r * sin_abs) >> 7 ---
    LDA SIN_ABS,Y
    JSR Mul8x8_Hi7
    LDY polar_th
    LDX SIN_NEG,Y
    BNE @y_sub
    CLC
    ADC #ARENA_CY
    STA polar_y
    RTS
@y_sub:
    STA t0
    LDA #ARENA_CY
    SEC
    SBC t0
    STA polar_y
    RTS

; Multiply polar_r (0..112) by A (0..127), return product >> 7
; Uses quarter-square: (r + a)^2/4 - |r - a|^2/4
Mul8x8_Hi7:
    STA mul_b
    BEQ @m_zero
    LDA polar_r
    BEQ @m_zero
    STA mul_a
    CLC
    ADC mul_b
    TAX                 ; X = a + b (< 240)
    LDA mul_a
    SEC
    SBC mul_b
    BPL @diff_pos
    EOR #$FF
    CLC
    ADC #$01
@diff_pos:
    TAY                 ; Y = |a - b|
    SEC
    LDA SQ_LO,X
    SBC SQ_LO,Y
    STA t0
    LDA SQ_HI,X
    SBC SQ_HI,Y
    ; Product = A:t0. We want (A:t0) >> 7 = (A << 1) | (t0 >> 7)
    ASL t0
    ROL A
    RTS
@m_zero:
    LDA #$00
    RTS

; -----------------------------------------------------------------------------
; SPRITE RENDERING (OAM SHADOW BUFFER $0200)
; -----------------------------------------------------------------------------
; Push one sprite: A=tile, X=attr, polar_x, polar_y
PushSprite:
    LDY oam_idx
    CPY #$FC
    BCS @ps_full
    PHA
    LDA polar_y
    SEC
    SBC #$04            ; Center 8x8 sprite
    STA OAM_BUF,Y
    PLA
    STA OAM_BUF+1,Y
    TXA
    STA OAM_BUF+2,Y
    LDA polar_x
    SEC
    SBC #$04
    STA OAM_BUF+3,Y
    INY
    INY
    INY
    INY
    STY oam_idx
@ps_full:
    RTS

RenderPlayerSprites:
    ; Core Node
    LDA node_r_hi
    STA polar_r
    LDA node_th_hi
    STA polar_th
    JSR PolarToXY

    LDA #$01            ; Tile $01 (or $03 when pulse active)
    LDX pulse_eng
    BEQ @core_t
    LDA #$03
@core_t:
    LDX #$00            ; SP Pal 0 (cyan/white)
    LDY res_mult
    CPY #$03
    BCC @push_core
    LDX #$02            ; Gold highlight at Res x3/x4
@push_core:
    JSR PushSprite

    ; 4 Waveform Ribbon Nodes at offsets: -20, -10, +10, +20
    LDX #$00
@rib_lp:
    STX t4
    LDA RIBBON_OFFSETS,X
    CLC
    ADC node_th_hi
    STA polar_th

    ; Wave radial modulation: SIN_SIGNED[(wave_phase + X*48)] / 32 -> -3..+3 px
    TXA
    ASL A
    ASL A
    ASL A
    ASL A
    ASL A               ; X * 32
    CLC
    ADC wave_phase
    TAY
    LDA SIN_SIGNED,Y
    ; Divide signed by 32 (arithmetic shift right 5 -> -3..+3)
    CMP #$80
    ROR A
    CMP #$80
    ROR A
    CMP #$80
    ROR A
    CMP #$80
    ROR A
    CMP #$80
    ROR A
    CLC
    ADC node_r_hi
    STA polar_r

    JSR PolarToXY
    LDX t4
    LDA RIBBON_TILES,X
    LDX #$00
    LDY res_mult
    CPY #$03
    BCC @rib_pal
    LDX #$02
@rib_pal:
    JSR PushSprite

    LDX t4
    INX
    CPX #$04
    BNE @rib_lp
    RTS

RenderPulseRing:
    LDA pulse_eng
    BEQ @pr_done
    ; Expanding radius: node_r + (60 - pulse_eng) >> 1
    LDA #$3C
    SEC
    SBC pulse_eng
    LSR A
    CLC
    ADC node_r_hi
    CMP #$68
    BCS @pr_done
    STA polar_r

    ; 4 arc sprites spanning node_th_hi +/- 24
    LDX #$00
@pr_lp:
    STX t4
    LDA PULSE_OFFSETS,X
    CLC
    ADC node_th_hi
    STA polar_th
    JSR PolarToXY
    LDA polar_th
    CLC
    ADC #$08
    LSR A
    LSR A
    LSR A
    LSR A
    AND #$0F
    ORA #$30            ; Pulse arc tiles $30..$3F
    LDX #$00
    JSR PushSprite
    LDX t4
    INX
    CPX #$04
    BNE @pr_lp
@pr_done:
    RTS

RenderShards:
    ; Rotate starting index each frame for hardware 8-sprite/scanline fairness
    INC oam_rot
    LDX #$00
@rs_lp:
    TXA
    CLC
    ADC oam_rot
    TAY
@mod12:
    CPY #MAX_SHARDS
    BCC @idx_ok
    TYA
    SEC
    SBC #MAX_SHARDS
    TAY
    JMP @mod12
@idx_ok:
    LDA shard_act,Y
    BEQ @rs_next
    STX t4
    STY t5
    STA t6              ; shard kind 1..3

    LDA shard_r_hi,Y
    STA polar_r
    LDA shard_th_hi,Y
    STA polar_th
    JSR PolarToXY

    ; Sector index 0..15 for rotated tile
    LDA polar_th
    CLC
    ADC #$08
    LSR A
    LSR A
    LSR A
    LSR A
    AND #$0F
    STA t7

    LDA t6
    CMP #$02
    BEQ @sh_echo
    CMP #$03
    BEQ @sh_anchor

    ; Drift shard: tile $08 + sec, Pal 1 (rose)
    LDA t7
    ORA #$08
    LDX #$01
    JMP @sh_push
@sh_echo:
    ; Echo shard: tile $28 + (nmi_count & 3), Pal 2 (gold)
    LDA nmi_count
    AND #$03
    ORA #$28
    LDX #$02
    JMP @sh_push
@sh_anchor:
    ; Anchor shard: tile $18 + sec, Pal 3 (amber/magenta)
    LDA t7
    ORA #$18
    LDX #$03
@sh_push:
    JSR PushSprite
    LDX t4
@rs_next:
    INX
    CPX #MAX_SHARDS
    BNE @rs_lp
    RTS

RenderParticles:
    LDX #MAX_PARTS-1
@rp_lp:
    LDA part_life,X
    BEQ @rp_next
    STX t4
    LDA part_x,X
    STA polar_x
    LDA part_y,X
    STA polar_y
    ; Tile $2C..$2F by remaining life (20..1)
    LDA part_life,X
    CMP #$0F
    BCS @pt_t0
    CMP #$0A
    BCS @pt_t1
    CMP #$05
    BCS @pt_t2
    LDA #$2F
    JMP @pt_go
@pt_t0:
    LDA #$2C
    JMP @pt_go
@pt_t1:
    LDA #$2D
    JMP @pt_go
@pt_t2:
    LDA #$2E
@pt_go:
    LDY part_pal,X
    PHA
    TYA
    TAX
    PLA
    JSR PushSprite
    LDX t4
@rp_next:
    DEX
    BPL @rp_lp
    RTS

; -----------------------------------------------------------------------------
; HUD FORMATTING (TILES + ASCII DIGITS)
; -----------------------------------------------------------------------------
FormatHUD:
    ; Mastery "d3 d2 . d1 d0"
    LDA mast_d3
    ORA #$30
    STA hud_mast_str
    LDA mast_d2
    ORA #$30
    STA hud_mast_str+1
    LDA #'.'
    STA hud_mast_str+2
    LDA mast_d1
    ORA #$30
    STA hud_mast_str+3
    LDA mast_d0
    ORA #$30
    STA hud_mast_str+4

    ; Phase & Resonance digits
    LDA phase
    ORA #$30
    STA hud_phase_ch
    LDA res_mult
    ORA #$30
    STA hud_res_ch

    ; Coherence 0..100 -> "100%" or " 85%"
    LDA coherence
    CMP #$64
    BCC @coh_under100
    LDA #'1'
    STA hud_coh_str
    LDA #'0'
    STA hud_coh_str+1
    STA hud_coh_str+2
    JMP @coh_pct
@coh_under100:
    LDA #' '
    STA hud_coh_str
    ; Divide coherence (0..99) by 10
    LDA coherence
    LDX #$00
@c_div10:
    CMP #$0A
    BCC @c_tens_done
    SEC
    SBC #$0A
    INX
    JMP @c_div10
@c_tens_done:
    ORA #$30
    STA hud_coh_str+2
    TXA
    ORA #$30
    STA hud_coh_str+1
@coh_pct:
    LDA #'%'
    STA hud_coh_str+3

    ; Coherence bar: 6 tiles (0..48px from coherence 0..100 -> coh >> 1)
    LDA coherence
    LSR A
    CMP #$31
    BCC @cb_ok
    LDA #$30
@cb_ok:
    JSR Fill6Bar_Coh

    ; Pressure bar: 6 tiles (pressure 0..63 -> 0..48px = prs * 3 / 4)
    LDA pressure
    STA t0
    LSR A
    LSR A
    STA t1
    LDA t0
    SEC
    SBC t1
    JSR Fill6Bar_Prs

    ; Pulse bar: 4 tiles (32px ready when pulse_cd == 0)
    LDA #$3C
    SEC
    SBC pulse_cd
    LSR A               ; 0..30 (32 when 0)
    LDX pulse_cd
    BNE @pb_fill
    LDA #$20            ; Full 32px
@pb_fill:
    LDX #$00
@pb_lp:
    CMP #$08
    BCC @pb_part
    PHA
    LDA #$0D            ; Full 8px tile
    STA hud_pls_bar,X
    PLA
    SEC
    SBC #$08
    JMP @pb_next
@pb_part:
    CLC
    ADC #$05
    STA hud_pls_bar,X
    LDA #$00
@pb_next:
    INX
    CPX #$04
    BNE @pb_lp
    RTS

Fill6Bar_Coh:
    LDX #$00
@fc_lp:
    CMP #$08
    BCC @fc_part
    PHA
    LDA #$0D
    STA hud_coh_bar,X
    PLA
    SEC
    SBC #$08
    JMP @fc_next
@fc_part:
    CLC
    ADC #$05
    STA hud_coh_bar,X
    LDA #$00
@fc_next:
    INX
    CPX #$06
    BNE @fc_lp
    RTS

Fill6Bar_Prs:
    LDX #$00
@fp_lp:
    CMP #$08
    BCC @fp_part
    PHA
    LDA #$0D
    STA hud_prs_bar,X
    PLA
    SEC
    SBC #$08
    JMP @fp_next
@fp_part:
    CLC
    ADC #$05
    STA hud_prs_bar,X
    LDA #$00
@fp_next:
    INX
    CPX #$06
    BNE @fp_lp
    RTS

FormatBestString:
    LDA best_d3
    ORA #$30
    STA hud_best_str
    LDA best_d2
    ORA #$30
    STA hud_best_str+1
    LDA #'.'
    STA hud_best_str+2
    LDA best_d1
    ORA #$30
    STA hud_best_str+3
    LDA best_d0
    ORA #$30
    STA hud_best_str+4
    RTS

; -----------------------------------------------------------------------------
; NES APU SOUND ENGINE (CONTINUOUS FILTERED-NOISE BED + DRONE + HARMONICS)
; -----------------------------------------------------------------------------
UpdateAudio:
    LDA audio_mode
    CMP #$02            ; MUTE
    BNE @aud_on
    LDA #$30
    STA APU_PL1_VOL
    STA APU_PL2_VOL
    STA APU_NOI_VOL
    LDA #$00
    STA APU_TRI_LIN
    RTS

@aud_on:
    ; --- 1. CONTINUOUS NOISE BED ($400C-$400F) ---
    ; Always running during PLAY & TITLE (quiet during PAUSE/COLLAPSE)
    LDA game_state
    CMP #$01
    BEQ @noi_play
    ; Quiet ambient hush on Title/Pause
    LDA #$31            ; Const vol 1
    STA APU_NOI_VOL
    LDA #$0E
    STA APU_NOI_PRD
    LDA #$F8
    STA APU_NOI_LEN
    JMP @tri_drone

@noi_play:
    ; Volume = 1 + (pressure >> 4) + (abs_vel >> 4) + (pulse_eng > 0 ? 2 : 0), clamped 1..8
    LDA pressure
    LSR A
    LSR A
    LSR A
    LSR A
    CLC
    ADC #$01
    STA t0
    LDA abs_vel
    LSR A
    LSR A
    LSR A
    LSR A
    CLC
    ADC t0
    LDX pulse_eng
    BEQ @nv_ok
    CLC
    ADC #$02
@nv_ok:
    CMP #$09
    BCC @nv_clamp
    LDA #$08
@nv_clamp:
    ORA #$30            ; Disable length counter + constant volume
    STA APU_NOI_VOL

    ; Noise period ("cutoff"): calmer low rumble ($0E) -> brighter hiss ($06)
    LDA #$0E
    STA t0
    LDA pressure
    LSR A
    LSR A
    LSR A               ; 0..7
    STA t1
    LDA abs_vel
    LSR A
    LSR A
    LSR A
    LSR A               ; 0..3
    CLC
    ADC t1
    CMP #$09
    BCC @np_sub
    LDA #$08
@np_sub:
    STA t1
    LDA t0
    SEC
    SBC t1
    ; Short metallic noise mode during active Harmonic Pulse!
    LDX pulse_eng
    BEQ @np_set
    ORA #$80
@np_set:
    STA APU_NOI_PRD
    LDA #$F8
    STA APU_NOI_LEN

    ; --- 2. TRIANGLE SUB-BASS DRONE ($4008-$400B) ---
@tri_drone:
    LDA audio_mode
    BNE @mute_synth     ; Mode 1 = PURE NOISE BED ONLY
    LDA game_state
    CMP #$01
    BNE @tri_off
    LDA #$FF            ; Continuous triangle active
    STA APU_TRI_LIN
    ; Timer = $0280 - (pressure * 4)
    LDA pressure
    ASL A
    ASL A
    STA t0
    LDA #$80
    SEC
    SBC t0
    STA APU_TRI_LO
    LDA #$02
    SBC #$00
    ORA #$08
    STA APU_TRI_HI
    JMP @pulse_sfx
@tri_off:
    LDA #$00
    STA APU_TRI_LIN

    ; --- 3. PULSE 1 HARMONIC ACCENTS ($4000-$4003) ---
@pulse_sfx:
    LDA sfx_tmr
    BNE @run_sfx
    LDA #$30
    STA APU_PL1_VOL
    STA APU_PL2_VOL
    RTS

@mute_synth:
    LDA #$00
    STA APU_TRI_LIN
    LDA #$30
    STA APU_PL1_VOL
    STA APU_PL2_VOL
    RTS

@run_sfx:
    DEC sfx_tmr
    LDA sfx_type
    CMP #$01
    BEQ @sfx_absorb
    CMP #$02
    BEQ @sfx_echo
    CMP #$03
    BEQ @sfx_pulse
    CMP #$04
    BNE @not_thud
    JMP @sfx_thud
@not_thud:
    ; 5 = Collapse descend
    LDA #$7F
    STA APU_PL1_VOL
    LDA #$30
    SEC
    SBC sfx_tmr
    ASL A
    ASL A
    ASL A
    CLC
    ADC #$80
    STA APU_PL1_LO
    LDA #$01
    STA APU_PL1_HI
    RTS

@sfx_absorb:
    ; Crisp rising harmonic blip scaled by resonance
    LDA sfx_tmr
    LSR A
    ORA #$B0            ; 50% duty, const vol
    STA APU_PL1_VOL
    LDA #$00
    STA APU_PL1_SWP
    LDX res_mult
    LDA RES_PITCH_LO-1,X
    SEC
    SBC sfx_tmr
    STA APU_PL1_LO
    LDA #$00
    STA APU_PL1_HI
    RTS

@sfx_echo:
    ; Bright two-note harmonic shimmer
    LDA sfx_tmr
    LSR A
    ORA #$70
    STA APU_PL1_VOL
    LDA #$68
    LDX sfx_tmr
    CPX #$08
    BCC @se_hi
    LDA #$98
@se_hi:
    STA APU_PL1_LO
    LDA #$00
    STA APU_PL1_HI
    RTS

@sfx_pulse:
    ; Harmonic pulse sweep across Pulse 1 & 2
    LDA sfx_tmr
    LSR A
    ORA #$B0
    STA APU_PL1_VOL
    ORA #$70
    STA APU_PL2_VOL
    LDA #$20
    SEC
    SBC sfx_tmr
    ASL A
    ASL A
    CLC
    ADC #$40
    STA APU_PL1_LO
    LDA #$00
    STA APU_PL1_HI
    LDA APU_PL1_LO
    CLC
    ADC #$28
    STA APU_PL2_LO
    LDA #$00
    STA APU_PL2_HI
    RTS

@sfx_thud:
    LDA sfx_tmr
    ORA #$B0
    STA APU_PL1_VOL
    LDA #$E0
    STA APU_PL1_LO
    LDA #$02
    STA APU_PL1_HI
    RTS

; -----------------------------------------------------------------------------
; CONSTANT DATA & STRINGS
; -----------------------------------------------------------------------------
PALETTE_DATA:
    ; BG Pal 0: Void, Midnight, Slate, White
    .byte $0F, $01, $11, $20
    ; BG Pal 1: Void, Cyan Ring, Amber Wall, Crimson Critical
    .byte $0F, $1C, $27, $16
    ; BG Pal 2: Void, Teal, Bright Cyan, Ice
    .byte $0F, $0C, $2C, $3C
    ; BG Pal 3: Void, Deep Crimson, Rose, Coral
    .byte $0F, $06, $16, $25
    ; SP Pal 0: Player Cyan/White
    .byte $0F, $11, $2C, $30
    ; SP Pal 1: Drift Shard Rose
    .byte $0F, $06, $16, $25
    ; SP Pal 2: Echo / Gold Resonance
    .byte $0F, $17, $27, $37
    ; SP Pal 3: Heavy Anchor Orange/Coral
    .byte $0F, $07, $15, $37

RIBBON_OFFSETS:
    .byte $EC, $F6, $0A, $14   ; -20, -10, +10, +20
RIBBON_TILES:
    .byte $06, $05, $05, $06
PULSE_OFFSETS:
    .byte $E4, $F4, $0C, $1C   ; -28, -12, +12, +28
RES_PITCH_LO:
    .byte $D4, $B2, $8E, $72   ; A3, C#4, E4, G#4

RING_EMPTY_TILES:
    .byte $80, $84, $88, $8C, $90, $94, $98, $9C
    .byte $A0, $A4, $A8, $AC, $B0, $B4, $B8, $BC

STR_TITLE_BAR:
    .ascii "NULLDRIFT 1P - NES  V1.0"
STR_PRESS_START:
    .ascii "PRESS START"
STR_MODE_ORBIT:
    .ascii "SEL: STEER [ORBIT]  "
STR_MODE_VECTOR:
    .ascii "SEL: STEER [VECTOR] "
STR_CTRL_HINT:
    .ascii "A:PULSE  B:SHAVE/AUDIO"
STR_BEST_LBL:
    .ascii "BEST:"
STR_NEW_RECORD:
    .ascii "NEW RECORD!!"
STR_SUSPENDED:
    .ascii "SUSPENDED"
STR_DECOHERENCE:
    .ascii "DECOHERENCE"
STR_BLANKS_20:
    .ascii "                    "
STR_HUD_ROW1:
    .ascii "MASTERY 00.00  P1  RESx1 100% "
STR_HUD_ROW2:
    .ascii "COH:       PRS:       PLS:    "

; =============================================================================
; FIXED TABLES ($E000) & VECTORS ($FFFA)
; =============================================================================
; Lookup tables injected at $E000 by Python builder
COS_ABS     = $E000
SIN_ABS     = $E100
COS_NEG     = $E200
SIN_NEG     = $E300
SIN_SIGNED  = $E400
SQ_LO       = $E500
SQ_HI       = $E600
RING_PPU_LO = $E700
RING_PPU_HI = $E710
DPAD_ANGLE  = $E720
DPAD_VALID  = $E730
ARENA_NT    = $E800

.org $FFFA
    .word NMI
    .word RESET
    .word IRQ
"""


# =============================================================================
# 5. ROM BUILDER ENTRY POINT
# =============================================================================

def build_rom(output_path):
    print("Building NullDrift 1P (NES Edition)...")
    chr_rom, arena_nt, arena_attrs = build_chr_and_nametable()
    tables = build_tables()

    asm = Assembler6502(base_addr=0x8000, size=0x8000)

    # Place precomputed lookup tables & nametable at $E000+
    asm.add_raw(0xE000, tables["COS_ABS"])
    asm.add_raw(0xE100, tables["SIN_ABS"])
    asm.add_raw(0xE200, tables["COS_NEG"])
    asm.add_raw(0xE300, tables["SIN_NEG"])
    asm.add_raw(0xE400, tables["SIN_SIGNED"])
    asm.add_raw(0xE500, tables["SQ_LO"])
    asm.add_raw(0xE600, tables["SQ_HI"])
    asm.add_raw(0xE700, tables["RING_PPU_LO"])
    asm.add_raw(0xE710, tables["RING_PPU_HI"])
    asm.add_raw(0xE720, tables["DPAD_ANGLE"])
    asm.add_raw(0xE730, tables["DPAD_VALID"])
    asm.add_raw(0xE800, arena_nt + arena_attrs)

    prg_rom = asm.assemble(ASM_SOURCE)
    assert len(prg_rom) == 32768
    assert len(chr_rom) == 8192

    # iNES Header: NROM-256 (2x16KB PRG, 1x8KB CHR, Mapper 0, Vertical Mirroring)
    header = struct.pack(
        "<4sBBBB8x",
        b"NES\x1a",
        2,     # 2 * 16KB PRG-ROM
        1,     # 1 * 8KB CHR-ROM
        0x01,  # Flags 6: vertical mirroring, mapper 0
        0x00,  # Flags 7: mapper 0
    )

    rom_data = header + prg_rom + chr_rom
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(rom_data)

    # Report code footprint
    reset_addr = asm.symbols["RESET"]
    nmi_addr = asm.symbols["NMI"]
    print(f"  Reset vector: ${reset_addr:04X}, NMI vector: ${nmi_addr:04X}")
    print(f"  Wrote {len(rom_data)} bytes -> {out}")
    return out


if __name__ == "__main__":
    default_out = Path(__file__).resolve().parent / "nulldrift.nes"
    build_rom(default_out)
