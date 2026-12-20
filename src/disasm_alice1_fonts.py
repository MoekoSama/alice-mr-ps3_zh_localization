# -*- coding: utf-8 -*-
"""Disassemble alice.ppu.elf around R_LoadFont, UIFont::*, and ui_subtitles with annotated TOC/string refs."""
import struct
from capstone import Cs, CS_ARCH_PPC, CS_MODE_64, CS_MODE_BIG_ENDIAN
from local_paths import repo_path

ELF_PATH = repo_path('work', 'alice1_elf', 'alice.ppu.elf')


def load_elf():
    raw = open(ELF_PATH, "rb").read()
    # PHDR 0: file 0x0 -> VA 0x10000, sz 0x32F768
    # PHDR 1: file 0x330000 -> VA 0x340000, sz 0x31360
    def v2f(va):
        if 0x10000 <= va < 0x10000 + 0x32F768:
            return va - 0x10000
        if 0x340000 <= va < 0x340000 + 0x31360:
            return 0x330000 + (va - 0x340000)
        return None

    def read_cstr(va):
        fo = v2f(va)
        if fo is None:
            return None
        end = raw.find(b"\x00", fo, fo + 120)
        if end < 0:
            return None
        bs = raw[fo:end]
        if len(bs) >= 2 and all(32 <= b < 127 or b in (9, 10, 13) for b in bs):
            return bs.decode("ascii")
        return None

    def read_u32(va):
        fo = v2f(va)
        if fo is None or fo + 4 > len(raw):
            return None
        return struct.unpack_from(">I", raw, fo)[0]

    return raw, v2f, read_cstr, read_u32


def disasm_range(raw, v2f, read_cstr, read_u32, title, start_va, end_va):
    md = Cs(CS_ARCH_PPC, CS_MODE_64 | CS_MODE_BIG_ENDIAN)
    r2 = 0x35CF60
    print(f"\n==================== {title} ({start_va:#x}..{end_va:#x}) ====================")
    fo = v2f(start_va)
    code = raw[fo:fo + (end_va - start_va)]
    for insn in md.disasm(code, start_va):
        note = ""
        # Check TOC loads: lwz rD, disp(r2) or addi rD, r2, disp
        raw_word = struct.unpack_from(">I", insn.bytes, 0)[0]
        op = raw_word >> 26
        ra = (raw_word >> 16) & 31
        imm = raw_word & 0xFFFF
        simm = imm - 0x10000 if imm & 0x8000 else imm
        if ra == 2 and op in (32, 14, 58, 48, 50):  # lwz, addi, ld, lfs, lfd
            tva = r2 + simm
            val = read_u32(tva)
            if val is not None:
                s = read_cstr(val)
                if s is not None:
                    note = f"  ; TOC[{tva:#x}] -> {val:#x} {s!r}"
                else:
                    note = f"  ; TOC[{tva:#x}] -> {val:#x}"
        print(f"  {insn.address:08x}: {insn.bytes.hex():8s}  {insn.mnemonic:10s} {insn.op_str}{note}")


def main():
    raw, v2f, read_cstr, read_u32 = load_elf()

    # Check function boundaries & RTTI / vtables around UIFont and R_LoadFont
    # 1. R_LoadFont around 0x1af644..0x1b0050
    disasm_range(raw, v2f, read_cstr, read_u32, "R_LoadFont / Font Parser", 0x1AF580, 0x1B0180)
    # 2. UIFont::Print / Draw around 0x1c5780..0x1c6300
    disasm_range(raw, v2f, read_cstr, read_u32, "UIFont methods (Print/Draw/Width)", 0x1C5780, 0x1C6400)


if __name__ == "__main__":
    main()
