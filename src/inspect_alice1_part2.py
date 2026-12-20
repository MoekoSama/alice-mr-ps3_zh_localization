# -*- coding: utf-8 -*-
"""Inspect 0x1af400..0x1af580, 0x80100..0x80450, URC font usage, and max texture size in alice.ppu.elf."""
import os
import struct
import zipfile
from capstone import Cs, CS_ARCH_PPC, CS_MODE_64, CS_MODE_BIG_ENDIAN
from local_paths import repo_path

ELF_PATH = repo_path('work', 'alice1_elf', 'alice.ppu.elf')
DLC_DIR = repo_path('work', 'alice1_dlc_orig', 'USRDIR', 'UNREALENGINE3', 'Alice1', 'bin', 'base')


def main():
    # 1. Check all font lines in INT/*.urc
    print("=== 1. Font references in INT/*.urc ===")
    int_dir = os.path.join(DLC_DIR, "INT")
    for fn in sorted(os.listdir(int_dir)):
        if fn.endswith(".urc"):
            txt = open(os.path.join(int_dir, fn), encoding="latin1").read()
            hits = [l.strip() for l in txt.splitlines() if "font" in l.lower()]
            print(f"  {fn:20s}: {len(hits)} hits -> {sorted(set(hits))[:8]}")

    # 2. Check sample .tlk in pak4_english.pk3
    print("\n=== 2. Sample .tlk in pak4_english.pk3 ===")
    with zipfile.ZipFile(os.path.join(DLC_DIR, "pak4_english.pk3"), "r") as zf:
        names = sorted(zf.namelist())
        print(f"  total={len(names)}, sample={names[:5]}")
        print(zf.read(names[0])[:600].decode("latin1", "replace"))

    # 3. Disassemble 0x1af400..0x1af580 and 0x80100..0x80400
    raw = open(ELF_PATH, "rb").read()
    def v2f(va):
        if 0x10000 <= va < 0x10000 + 0x32F768: return va - 0x10000
        if 0x340000 <= va < 0x340000 + 0x31360: return 0x330000 + (va - 0x340000)
        return None
    def read_u32(va):
        fo = v2f(va)
        return struct.unpack_from(">I", raw, fo)[0] if fo is not None and fo + 4 <= len(raw) else None
    def read_cstr(va):
        fo = v2f(va)
        if fo is None: return None
        end = raw.find(b"\x00", fo, fo + 120)
        if end < 0: return None
        bs = raw[fo:end]
        return bs.decode("ascii") if len(bs) >= 2 and all(32 <= b < 127 or b in (9, 10, 13) for b in bs) else None

    md = Cs(CS_ARCH_PPC, CS_MODE_64 | CS_MODE_BIG_ENDIAN)
    r2 = 0x35CF60
    out_p = repo_path('work', 'alice1_elf', 'disasm_part2.txt')
    with open(out_p, "w", encoding="utf-8") as f:
        for title, s, e in [
            ("Func before R_LoadFont (0x1af400..0x1af584)", 0x1AF400, 0x1AF584),
            ("Subtitle/Text wrap around 0x80100..0x80450", 0x80100, 0x80450),
            ("Subtitle draw around 0x80650..0x80d00", 0x80650, 0x80D00),
        ]:
            f.write(f"\n==================== {title} ====================\n")
            fo = v2f(s)
            for insn in md.disasm(raw[fo:fo + (e - s)], s):
                note = ""
                w = struct.unpack_from(">I", insn.bytes, 0)[0]
                op, ra, imm = w >> 26, (w >> 16) & 31, w & 0xFFFF
                simm = imm - 0x10000 if imm & 0x8000 else imm
                if ra == 2 and op in (32, 14, 58, 48, 50):
                    tva = r2 + simm
                    val = read_u32(tva)
                    if val is not None:
                        cs = read_cstr(val)
                        note = f"  ; TOC[{tva:#x}] -> {val:#x} {cs!r}" if cs else f"  ; TOC[{tva:#x}] -> {val:#x}"
                f.write(f"  {insn.address:08x}: {insn.bytes.hex():8s}  {insn.mnemonic:10s} {insn.op_str}{note}\n")
    print(f"\nWrote {out_p}")


if __name__ == "__main__":
    main()
