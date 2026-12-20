# -*- coding: utf-8 -*-
"""Find exact PPC64 code functions referencing UIFont TOC entries (0x35c434, 0x35c920) in alice.ppu.elf."""
import struct
from local_paths import repo_path

ELF_PATH = repo_path('work', 'alice1_elf', 'alice.ppu.elf')


def main():
    raw = open(ELF_PATH, "rb").read()
    # Check PRX/OPD TOC base (r2) from ELF entry OPD at VA 0x344430 (file offset 0x334430)
    entry_fo = 0x334430
    fn_addr, toc_base = struct.unpack_from(">II", raw, entry_fo)
    print(f"Entry OPD @ 0x344430: fn={fn_addr:#x}, r2(TOC)={toc_base:#x}")

    targets = {
        "fonts/%s.RitualFont": 0x35c434,
        "indirections": 0x35c440,
        "locations": 0x35c44c,
        "No font loaded to print": 0x35c920,
        "Could not load font shader": 0x35c420,
        "ui_subtitles": 0x358184,
    }
    for name, toc_entry_va in targets.items():
        disp = toc_entry_va - toc_base
        # Signed 16-bit displacement from r2: lwz rD, disp(r2) -> opcode 32, rA=2, d=disp&0xFFFF
        if -32768 <= disp <= 32767:
            d16 = disp & 0xFFFF
            hits = []
            for off in range(0x230, 0x2E8760, 4):
                insn = struct.unpack_from(">I", raw, off)[0]
                op = insn >> 26
                ra = (insn >> 16) & 31
                imm = insn & 0xFFFF
                if ra == 2 and imm == d16 and op in (32, 14, 58):  # lwz, addi, ld
                    hits.append(0x10000 + off)
            print(f"  {name:30s} toc={toc_entry_va:#x} disp={disp:+#x} -> code_hits={[hex(h) for h in hits[:10]]}")
        else:
            print(f"  {name:30s} toc={toc_entry_va:#x} disp={disp:+#x} (out of 16-bit range!)")

    # Also check how many shaders/textures are loaded via gfx/2d/fonts or .tga in pak0
    # Check cgame.ppu.sprx decrypted strings too? Wait: check if alice.ppu.elf has UIFont::Print & UIFont::getWidth in .text near hits!
    # Check if there's any `addis rX, r2, hi` (opcode 15, rA=2)
    print("\n=== Checking TOC-relative addis+lwz if disp out of range ===")
    for name, toc_entry_va in targets.items():
        disp = toc_entry_va - toc_base
        if not (-32768 <= disp <= 32767):
            hi = ((disp + 0x8000) >> 16) & 0xFFFF
            lo = disp & 0xFFFF
            hits = []
            for off in range(0x230, 0x2E8760, 4):
                insn = struct.unpack_from(">I", raw, off)[0]
                if (insn >> 26) == 15 and ((insn >> 16) & 31) == 2 and (insn & 0xFFFF) == hi:
                    for k in range(1, 6):
                        i2 = struct.unpack_from(">I", raw, off + k * 4)[0]
                        if (i2 & 0xFFFF) == lo and (i2 >> 26) in (32, 14, 58):
                            hits.append(0x10000 + off)
                            break
            print(f"  {name:30s} addis/lwz hits={[hex(h) for h in hits[:10]]}")


if __name__ == "__main__":
    main()
