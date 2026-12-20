# -*- coding: utf-8 -*-
"""Audit Jianjia PC text coverage vs both font systems, and scan PS3 ISO for font/GFx/text packages."""
import os
import re
import struct
from collections import Counter
from inspect_ue3_v690 import UE3Package690, read_fstr
from deep_analyze import parse_properties, extract_gfx_rawdata, inspect_swf_fonts
from local_paths import get_env_path, repo_path

PC_ROOT = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame')
ISO_PATH = get_env_path("ALICE_PS3_ISO")


def audit_pc_chars_and_fonts():
    # 1. Get Scaleform GFx fonts_en glyph set
    pc_fonts = UE3Package690(os.path.join(PC_ROOT, r"CookedPC\GFx\AliceFonts.upk"))
    gfx_chars = None
    for exp in pc_fonts.exports:
        if exp["name"] == "fonts_en":
            _, _, rbytes, _ = extract_gfx_rawdata(pc_fonts, exp)
            fonts = inspect_swf_fonts(rbytes, "PC:fonts_en")
            gfx_chars = set.intersection(*(f["codes"] for f in fonts))
            gfx_union = set.union(*(f["codes"] for f in fonts))
            print(f"GFx fonts_en: intersection={len(gfx_chars)}, union={len(gfx_union)}")

    # 2. Get UE3 UFont WarfareFonts_Chrom20 glyph set
    pc_loc = UE3Package690(os.path.join(PC_ROOT, r"CookedPC\AliceGame_LOC_INT.upk"))
    ufont_chars = set()
    for exp in pc_loc.exports:
        if exp["name"] == "WarfareFonts_Chrom20":
            raw = pc_loc.virt[exp["serial_offset"]:exp["serial_offset"] + exp["serial_size"]]
            _, end_pos = parse_properties(pc_loc, raw, 4)
            tail = raw[end_pos:]
            cnt = struct.unpack_from("<i", tail, 0)[0]
            for i in range(cnt):
                k, v = struct.unpack_from("<HH", tail, 4 + i * 4)
                ufont_chars.add(k)
    print(f"UFont WarfareFonts_Chrom20: {len(ufont_chars)} chars")

    # 3. Collect all chars in 96 PC .int files (split by UI vs VO/Subtitles)
    int_dir = os.path.join(PC_ROOT, r"Localization\INT")
    ui_chars = Counter()
    vo_int_chars = Counter()
    all_int_files = sorted(f for f in os.listdir(int_dir) if f.lower().endswith(".int"))
    for fn in all_int_files:
        raw = open(os.path.join(int_dir, fn), "rb").read()
        if raw.startswith(b"\xff\xfe"):
            txt = raw[2:].decode("utf-16-le", "replace")
        elif raw.startswith(b"\xef\xbb\xbf"):
            txt = raw[3:].decode("utf-8", "replace")
        else:
            try:
                txt = raw.decode("utf-8")
            except UnicodeDecodeError:
                txt = raw.decode("gb18030", "replace")
        target = vo_int_chars if fn.lower().startswith("vo_") else ui_chars
        for line in txt.splitlines():
            if "=" in line:
                val = line.split("=", 1)[1]
                for ch in val:
                    if ord(ch) > 0x7F:
                        target[ord(ch)] += 1

    # 4. Collect all subtitles from all 150 PC *_LOC_INT.upk SoundNodeWaves
    upk_sub_chars = Counter()
    total_snw = 0
    total_sub_entries = 0
    snw_map = {}
    for root, _, files in os.walk(os.path.join(PC_ROOT, "CookedPC")):
        for fn in files:
            if not fn.lower().endswith("_loc_int.upk") or fn.lower() == "alicegame_loc_int.upk":
                continue
            pkg = UE3Package690(os.path.join(root, fn))
            for exp in pkg.exports:
                if pkg.ref_name(exp["cls_ref"]) != "SoundNodeWave":
                    continue
                total_snw += 1
                raw = pkg.virt[exp["serial_offset"]:exp["serial_offset"] + exp["serial_size"]]
                props, _ = parse_properties(pkg, raw, 4)
                for pname, ptype, vpos, vsz, extra, epos in props:
                    if pname == "Subtitles":
                        cnt = struct.unpack_from("<i", raw, vpos)[0]
                        sp = vpos + 4
                        subs = []
                        for _ in range(cnt):
                            sprops, sp = parse_properties(pkg, raw, sp)
                            t_txt = ""
                            t_time = 0.0
                            for spn, spt, svp, svs, sex, sep in sprops:
                                if spn == "Text" and spt == "StrProperty":
                                    t_txt, _ = read_fstr(raw, svp, "<")
                                elif spn == "Time" and spt == "FloatProperty":
                                    t_time = struct.unpack_from("<f", raw, svp)[0]
                            subs.append((t_txt, t_time))
                            total_sub_entries += 1
                            for ch in t_txt:
                                if ord(ch) > 0x7F:
                                    upk_sub_chars[ord(ch)] += 1
                        snw_map[pkg.full_path(exp)] = subs

    print(f"\n=== PC JIANJIA TEXT STATS ===")
    print(f"  Non-VO .int non-ASCII unique chars: {len(ui_chars)}")
    print(f"  VO_*.int non-ASCII unique chars:    {len(vo_int_chars)}")
    print(f"  *_LOC_INT.upk SoundNodeWaves:       {total_snw} (unique full paths={len(snw_map)}, subtitle entries={total_sub_entries})")
    print(f"  *_LOC_INT.upk non-ASCII uniq chars: {len(upk_sub_chars)}")

    ui_missing_gfx = sorted(c for c in ui_chars if c not in gfx_chars)
    sub_missing_ufont = sorted(c for c in upk_sub_chars if c not in ufont_chars)
    voint_missing_ufont = sorted(c for c in vo_int_chars if c not in ufont_chars)
    ui_missing_ufont = sorted(c for c in ui_chars if c not in ufont_chars)
    sub_missing_gfx = sorted(c for c in upk_sub_chars if c not in gfx_chars)

    print(f"  UI .int missing from GFx fonts_en ({len(ui_missing_gfx)}): {''.join(chr(c) for c in ui_missing_gfx[:60])}")
    print(f"  UPK subtitles missing from UFont Chrom20 ({len(sub_missing_ufont)}): {''.join(chr(c) for c in sub_missing_ufont[:60])}")
    print(f"  VO_*.int missing from UFont Chrom20 ({len(voint_missing_ufont)}): {''.join(chr(c) for c in voint_missing_ufont[:60])}")
    print(f"  UI .int missing from UFont Chrom20 ({len(ui_missing_ufont)}): {''.join(chr(c) for c in ui_missing_ufont[:60])}")
    print(f"  UPK subtitles missing from GFx fonts_en ({len(sub_missing_gfx)}): {''.join(chr(c) for c in sub_missing_gfx[:60])}")


def scan_iso_for_fonts_and_locs():
    print("\n=== SCANNING PS3 ISO FOR WarfareFonts_Chrom20, GFx, AND LOC PACKAGES ===")
    with open(ISO_PATH, "rb") as f:
        f.seek(17 * 2048)
        vd = f.read(2048)
        root_rec = vd[156:190]
        root_lba = struct.unpack("<I", root_rec[2:6])[0]
        root_len = struct.unpack("<I", root_rec[10:14])[0]
        files = []
        def walk(lba, dlen, prefix):
            f.seek(lba * 2048)
            data = f.read(dlen)
            pos = 0
            while pos < len(data):
                rlen = data[pos]
                if rlen == 0:
                    ns = ((pos // 2048) + 1) * 2048
                    if ns >= len(data): break
                    pos = ns; continue
                flba = struct.unpack("<I", data[pos+2:pos+6])[0]
                flen = struct.unpack("<I", data[pos+10:pos+14])[0]
                flags = data[pos+25]
                nlen = data[pos+32]
                rn = data[pos+33:pos+33+nlen]
                pos += rlen
                if rn in (b"\x00", b"\x01"): continue
                name = rn.decode("utf-16-be", "replace").split(";")[0]
                full = prefix + "/" + name if prefix else name
                if flags & 2: walk(flba, flen, full)
                else: files.append((full, flba, flen))
        walk(root_lba, root_len, "")

        # Scan name table of EVERY non-DEU/FRA/ESN/ITA .xxx file (decompressing ONLY chunk 0!)
        import zlib
        font_pkgs = []
        gfx_pkgs = []
        loc_int_summary = []
        for full, lba, flen in files:
            low = full.lower()
            if not low.endswith(".xxx"):
                continue
            if any(low.endswith(s) for s in ("_loc_deu.xxx", "_loc_fra.xxx", "_loc_esn.xxx", "_loc_ita.xxx")):
                continue
            f.seek(lba * 2048)
            hdr = f.read(min(flen, 262144))
            if len(hdr) < 128 or hdr[:4] != b"\x9e\x2a\x83\xc1":
                continue
            # Quick parse header to read chunk 0
            try:
                pos = 12
                fln = struct.unpack_from(">i", hdr, pos)[0]; pos += 4 + fln
                pos += 4  # pkg_flags
                nc, no, ec, eo, ic, io_ = struct.unpack_from(">iiiiii", hdr, pos); pos += 24
                pos += 4 + 16 + 16  # depends + guids/thumb + guid
                gc = struct.unpack_from(">i", hdr, pos)[0]; pos += 4 + 12 * gc
                ev, cv, cf = struct.unpack_from(">III", hdr, pos); pos += 12
                cc = struct.unpack_from(">i", hdr, pos)[0]; pos += 4
                if cc > 0 and cf == 1:
                    u_off, u_sz, c_off, c_sz = struct.unpack_from(">iiii", hdr, pos)
                    if c_off + c_sz > len(hdr):
                        f.seek(lba * 2048 + c_off)
                        cbuf = f.read(c_sz)
                        c_off_rel = 0
                    else:
                        cbuf = hdr
                        c_off_rel = c_off
                    magic, blk_sz, ctot, utot = struct.unpack_from(">IIII", cbuf, c_off_rel)
                    nblks = (utot + blk_sz - 1) // blk_sz
                    tbl = c_off_rel + 16
                    bmeta = [struct.unpack_from(">II", cbuf, tbl + k * 8) for k in range(nblks)]
                    p = tbl + nblks * 8
                    out = bytearray()
                    # Only decompress enough to cover name table + import table
                    need = (io_ - u_off) + ic * 28 + 64
                    for cs, us in bmeta:
                        out.extend(zlib.decompress(cbuf[p:p + cs]))
                        p += cs
                        if len(out) >= need:
                            break
                    raw_names = bytes(out[:io_ - u_off])
                else:
                    raw_names = hdr[no:io_]
                bn = full.split("/")[-1]
                if b"WarfareFonts_Chrom20" in raw_names:
                    font_pkgs.append((bn, flen, ec))
                if b"GFxMovieInfo" in raw_names:
                    gfx_pkgs.append((bn, flen, ec))
                if low.endswith("_loc_int.xxx"):
                    has_snw = b"SoundNodeWave" in raw_names
                    has_tex = b"Texture2D" in raw_names
                    has_fnt = b"Font" in raw_names
                    loc_int_summary.append((bn, flen, ec, has_snw, has_tex, has_fnt))
            except Exception as exc:
                print(f"  WARN {full}: {exc}")

        print(f"\nPackages containing WarfareFonts_Chrom20 ({len(font_pkgs)}):")
        for x in font_pkgs:
            print(f"  {x[0]:45s} size={x[1]:10d} exports={x[2]}")
        print(f"\nPackages containing GFxMovieInfo ({len(gfx_pkgs)}):")
        for x in gfx_pkgs:
            print(f"  {x[0]:45s} size={x[1]:10d} exports={x[2]}")
        print(f"\nAll 172 _LOC_INT.XXX breakdown:")
        print(f"  with SoundNodeWave: {sum(1 for x in loc_int_summary if x[3])}")
        print(f"  with Texture2D:     {sum(1 for x in loc_int_summary if x[4])}")
        print(f"  with Font:          {sum(1 for x in loc_int_summary if x[5])}")
        print("  _LOC_INT.XXX containing Texture2D or Font:")
        for x in loc_int_summary:
            if x[4] or x[5]:
                print(f"    {x[0]:45s} sz={x[1]:10d} exp={x[2]:4d} snw={x[3]} tex={x[4]} fnt={x[5]}")


if __name__ == "__main__":
    audit_pc_chars_and_fonts()
    scan_iso_for_fonts_and_locs()
