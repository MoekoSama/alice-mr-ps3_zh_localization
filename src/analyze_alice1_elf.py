# -*- coding: utf-8 -*-
"""Locate UIFont::LoadFont, UIFont::Print, UIFont::getWidth in decrypted alice.ppu.elf (PPC64 BE)."""
import struct
from local_paths import repo_path

ELF_PATH = repo_path('work', 'alice1_elf', 'alice.ppu.elf')


def main():
    raw = open(ELF_PATH, "rb").read()
    # Program header 0: file_off=0x0 -> vaddr=0x10000, size=0x32F768
    # Program header 1: file_off=0x330000 -> vaddr=0x340000, size=0x31360
    def v2f(va):
        if 0x10000 <= va < 0x10000 + 0x32F768:
            return va - 0x10000
        if 0x340000 <= va < 0x340000 + 0x31360:
            return 0x330000 + (va - 0x340000)
        return None

    def f2v(fo):
        if fo < 0x32F768:
            return 0x10000 + fo
        if 0x330000 <= fo < 0x330000 + 0x31360:
            return 0x340000 + (fo - 0x330000)
        return None

    targets = [
        b"fonts/%s.RitualFont\x00",
        b"RitFont\x00",
        b"indirections\x00",
        b"locations\x00",
        b'No font loaded to print "%s"!\n\x00',
        b'No font loaded to print "%s"!',
        b"LoadFont: Couldn't load font %s",
        b"Could not load font shader for %s",
        b"ui_subtitles\x00",
        b"gfx/2d/fonts/",
        b"dialog/",
        b".tlk",
    ]
    str_vas = {}
    for t in targets:
        idx = raw.find(t)
        if idx >= 0:
            va = f2v(idx)
            str_vas[t.decode("latin1").rstrip("\x00\n")] = va
            print(f"STR {va:#010x} (fo={idx:#x}): {t!r}")

    # Find PPC64 TOC/lis+addi xrefs to these string VAs in .text (0x000230..0x2E8760 -> VA 0x10230..0x2F8760)
    # In PS3 PPC64 ELF, strings are referenced either via TOC (.toc at VA 0x344420..0x354F60) or lis/addi!
    # Check TOC entries (8-byte or 4-byte pointers in LOAD 1)
    print("\n=== TOC / DATA POINTER XREFS ===")
    for label, va in str_vas.items():
        pat4 = struct.pack(">I", va)
        hits = []
        pos = 0x330000
        while True:
            i = raw.find(pat4, pos)
            if i < 0: break
            hits.append(f2v(i))
            pos = i + 4
        # Also search .text for lis (opcode 15) + addi/ori referencing hi16/lo16 of va
        hi_a = ((va + 0x8000) >> 16) & 0xFFFF
        lo_a = va & 0xFFFF
        code_hits = []
        for off in range(0x230, 0x2E8760, 4):
            insn = struct.unpack_from(">I", raw, off)[0]
            op = insn >> 26
            if op == 15 and (insn & 0xFFFF) == hi_a:  # lis rD, hi_a
                # check next 8 insns for addi (op 14) or ori (op 24) with lo_a
                for k in range(1, 9):
                    if off + k * 4 >= 0x2E8760: break
                    i2 = struct.unpack_from(">I", raw, off + k * 4)[0]
                    if (i2 >> 26) in (14, 24) and (i2 & 0xFFFF) == lo_a:
                        code_hits.append(f2v(off))
                        break
        print(f"  {label:38s} VA={va:#x} -> data_ptrs={[hex(x) for x in hits[:6]]} code_lis_addi={[hex(x) for x in code_hits[:6]]}")


if __name__ == "__main__":
    main()
