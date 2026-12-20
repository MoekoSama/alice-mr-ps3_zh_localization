# -*- coding: utf-8 -*-
"""Comprehensive Alice 1 font/UI/subtitle/shader reverse engineering script."""
import os
import struct
import zipfile
from capstone import Cs, CS_ARCH_PPC, CS_MODE_64, CS_MODE_BIG_ENDIAN
from local_paths import repo_path

ELF_PATH = repo_path('work', 'alice1_elf', 'alice.ppu.elf')
DLC_DIR = repo_path('work', 'alice1_dlc_orig', 'USRDIR', 'UNREALENGINE3', 'Alice1', 'bin', 'base')


def inspect_pk3_fonts_and_urc():
    print("=== 1. scripts/fonts.shader ===")
    with zipfile.ZipFile(os.path.join(DLC_DIR, "pak0.pk3"), "r") as zf:
        print(zf.read("scripts/fonts.shader").decode("latin1", "replace"))
        print("=== fonts/verdana-14.ritualfont (first 400B) ===")
        print(zf.read("fonts/verdana-14.ritualfont")[:400].decode("latin1", "replace"))

    print("=== 2. pak5_mod.pk3 contents ===")
    with zipfile.ZipFile(os.path.join(DLC_DIR, "pak5_mod.pk3"), "r") as zf:
        for info in zf.infolist():
            print(f"  {info.filename:55s} {info.file_size:8d}")

    print("=== 3. Fonts referenced in INT/*.urc ===")
    int_dir = os.path.join(DLC_DIR, "INT")
    fonts_used = set()
    for fn in sorted(os.listdir(int_dir)):
        if fn.endswith(".urc"):
            txt = open(os.path.join(int_dir, fn), encoding="latin1").read()
            for line in txt.splitlines():
                ls = line.strip()
                if ls.lower().startswith("font "):
                    fonts_used.add((fn, ls))
    for fn, ls in sorted(fonts_used):
        print(f"  {fn:20s}: {ls}")


def disasm_more():
    raw = open(ELF_PATH, "rb").read()
    def v2f(va):
        if 0x10000 <= va < 0x10000 + 0x32F768:
            return va - 0x10000
        if 0x340000 <= va < 0x340000 + 0x31360:
            return 0x330000 + (va - 0x340000)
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

    def dump(title, s, e, out_f):
        out_f.write(f"\n==================== {title} ({s:#x}..{e:#x}) ====================\n")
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
            out_f.write(f"  {insn.address:08x}: {insn.bytes.hex():8s}  {insn.mnemonic:10s} {insn.op_str}{note}\n")

    # Search all references to 0x1af670 (R_DrawString), 0x1afc1c (R_LoadFont), 0x1c555c (getWidth), 0x1c584c (Print)
    print("\n=== 4. Searching all direct BL & OPD refs to font functions ===")
    targets = {
        "R_DrawString": 0x1AF670,
        "R_LoadFont": 0x1AFC1C,
        "UIFont_getWidth": 0x1C555C,
        "UIFont_Print": 0x1C584C,
        "UIFont_PrintJustified": 0x1C59E0,
    }
    for name, tva in targets.items():
        bl_hits = []
        for off in range(0x230, 0x2E8760, 4):
            w = struct.unpack_from(">I", raw, off)[0]
            if (w >> 26) == 18 and (w & 1) == 1:  # bl
                li = w & 0x03FFFFFC
                if li & 0x02000000: li -= 0x04000000
                if (0x10000 + off) + li == tva:
                    bl_hits.append(0x10000 + off)
        opd_hits = []
        pat = struct.pack(">I", tva)
        pos = 0x330000
        while True:
            i = raw.find(pat, pos)
            if i < 0: break
            opd_hits.append(0x340000 + (i - 0x330000))
            pos = i + 4
        print(f"  {name:24s} ({tva:#x}): BL={[hex(x) for x in bl_hits[:12]]} (tot {len(bl_hits)}), OPD={[hex(x) for x in opd_hits]}")

    # Also find all code referencing font->locations (+0x400) or 0x1510
    print("\n=== 5. Searching all `addi rX, rY, 0x400` in .text around font/UI ===")
    for off in range(0x190000, 0x1E0000, 4):
        w = struct.unpack_from(">I", raw, off)[0]
        if (w >> 26) == 14 and (w & 0xFFFF) == 0x0400:
            print(f"  addi +0x400 @ {0x10000+off:#x}")

    # Find all strings containing font names in alice.ppu.elf
    print("\n=== 6. Hardcoded font names in alice.ppu.elf ===")
    for kw in (b"verdana", b"asrafel", b"courier", b"hapsburg", b"marlett", b"RitualFont", b"subtitle"):
        pos = 0
        hits = []
        while True:
            i = raw.lower().find(kw.lower(), pos)
            if i < 0: break
            s0 = raw.rfind(b"\x00", max(0, i - 40), i) + 1
            s1 = raw.find(b"\x00", i, i + 80)
            if s1 > s0:
                hits.append((i, raw[s0:s1].decode("latin1", "replace")))
            pos = i + len(kw)
        print(f"  {kw.decode():12s}: {hits[:10]}")

    out_path = repo_path('work', 'alice1_elf', 'disasm_extra.txt')
    with open(out_path, "w", encoding="utf-8") as f:
        dump("UIFont::getWidth + getCharWidth (0x1c5300..0x1c5780)", 0x1C5300, 0x1C5780, f)
        dump("Subtitle code around ui_subtitles (0x7ec00..0x7f600)", 0x7EC00, 0x7F600, f)
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    inspect_pk3_fonts_and_urc()
    disasm_more()
