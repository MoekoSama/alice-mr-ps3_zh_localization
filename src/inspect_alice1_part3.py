# -*- coding: utf-8 -*-
"""Check DEU/FRA non-ASCII byte handling, COM_Parse signedness, asrafel.ritualfont metrics,
and UIFloatingConsole subtitle line-wrapping in alice.ppu.elf."""
import os
import struct
import zipfile
from capstone import Cs, CS_ARCH_PPC, CS_MODE_64, CS_MODE_BIG_ENDIAN
from local_paths import repo_path

ELF_PATH = repo_path('work', 'alice1_elf', 'alice.ppu.elf')
DLC_DIR = repo_path('work', 'alice1_dlc_orig', 'USRDIR', 'UNREALENGINE3', 'Alice1', 'bin', 'base')


def main():
    # 1. Check high bytes in DEU/FRA/ESN .urc and base_f.pk3 .tlk
    print("=== 1. High bytes (>=0x80) in official DEU/FRA .urc & base_f.pk3 .tlk ===")
    for lang in ("DEU", "FRA", "ESN"):
        hi = set()
        d = os.path.join(DLC_DIR, lang)
        for fn in os.listdir(d):
            if fn.endswith(".urc"):
                for b in open(os.path.join(d, fn), "rb").read():
                    if b >= 0x80: hi.add(b)
        print(f"  {lang} .urc high bytes ({len(hi)}): {[hex(x) for x in sorted(hi)[:16]]}")
    with zipfile.ZipFile(os.path.join(DLC_DIR, "loc", "base_f.pk3"), "r") as zf:
        tlks = [n for n in zf.namelist() if n.lower().endswith(".tlk")]
        hi = set()
        for t in tlks:
            for b in zf.read(t):
                if b >= 0x80: hi.add(b)
        print(f"  base_f.pk3 .tlk ({len(tlks)} files) high bytes ({len(hi)}): {[hex(x) for x in sorted(hi)[:16]]}")

    # 2. Check asrafel.ritualfont header & sample locations
    print("\n=== 2. fonts/asrafel.ritualfont ===")
    with zipfile.ZipFile(os.path.join(DLC_DIR, "pak0.pk3"), "r") as zf:
        txt = zf.read("fonts/asrafel.ritualfont").decode("latin1")
        print(txt[:350])
        loc_idx = txt.find("locations")
        print(txt[loc_idx:loc_idx + 400])

    # 3. Check COM_Parse (0x4339c) & subtitle AddLine (0x8f050..0x8f600)
    raw = open(ELF_PATH, "rb").read()
    def v2f(va):
        if 0x10000 <= va < 0x10000 + 0x32F768: return va - 0x10000
        if 0x340000 <= va < 0x340000 + 0x31360: return 0x330000 + (va - 0x340000)
        return None
    md = Cs(CS_ARCH_PPC, CS_MODE_64 | CS_MODE_BIG_ENDIAN)
    r2 = 0x35CF60
    def read_u32(va):
        fo = v2f(va); return struct.unpack_from(">I", raw, fo)[0] if fo is not None and fo + 4 <= len(raw) else None
    def read_cstr(va):
        fo = v2f(va)
        if fo is None: return None
        end = raw.find(b"\x00", fo, fo + 100)
        if end < 0: return None
        bs = raw[fo:end]
        return bs.decode("ascii") if len(bs) >= 2 and all(32 <= b < 127 or b in (9, 10, 13) for b in bs) else None

    out = []
    for title, s, e in [
        ("COM_Parse (0x4339c..0x43464)", 0x4339C, 0x43464),
        ("Subtitle AddLine / WordWrap (0x8f050..0x8f650)", 0x8F050, 0x8F650),
    ]:
        out.append(f"\n=== {title} ===")
        for insn in md.disasm(raw[v2f(s):v2f(e)], s):
            note = ""
            w = struct.unpack_from(">I", insn.bytes, 0)[0]
            op, ra, imm = w >> 26, (w >> 16) & 31, w & 0xFFFF
            simm = imm - 0x10000 if imm & 0x8000 else imm
            if ra == 2 and op in (32, 14, 58, 48, 50):
                val = read_u32(r2 + simm)
                if val is not None:
                    cs = read_cstr(val)
                    note = f" ; TOC -> {val:#x} {cs!r}" if cs else f" ; TOC -> {val:#x}"
            out.append(f"{insn.address:08x}: {insn.bytes.hex():8s} {insn.mnemonic:10s} {insn.op_str}{note}")
    out_p = repo_path('work', 'alice1_elf', 'disasm_part3.txt')
    open(out_p, "w", encoding="utf-8").write("\n".join(out))
    print(f"\nWrote {out_p} ({len(out)} lines)")


if __name__ == "__main__":
    main()
