# -*- coding: utf-8 -*-
"""Build PS3 Chinese Font Proof-of-Concept for Alice: Madness Returns (BLUS30607):
  1. ALICEFONTS.XXX          <- Scaleform GFx Chinese fonts_en (1,989 glyphs / 1,864 CJK)
  2. ALICEGAME_LOC_INT.XXX   <- UE3 UFont WarfareFonts_Chrom20 (2,277 glyphs / 2,015 CJK, 4x PF_DXT5)
  3. ALICEFONTS_LOC_INT.XXX  <- UE3 UFont WarfareFonts_Chrom20
  4. STARTUP_LOC_INT.XXX     <- UE3 UFont WarfareFonts_Chrom20
  5. COALESCED_INT.BIN       <- PS3 INI + PS3-only INT preserved, 96 PC Jianjia INT merged
  6. PS3TOC.TXT              <- Exact CRLF preserved with updated byte sizes
"""
import os
import re
import struct
import uuid
from inspect_ue3_v690 import UE3Package690
from ue3_v690_ps3 import (
    Ps3Package690, walk_props_v690, read_fstr,
    pack_fstr_ansi, pack_fstr_utf16le, pack_fstr_auto
)
from local_paths import repo_path

PS3_ORIG = repo_path('work', 'ps3_extract')
PC_ROOT = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame')
OUT_ROOT = repo_path('work', 'font_poc')
OUT_COOKED = os.path.join(OUT_ROOT, "ALICEGAME", "COOKEDPS3")
OUT_ALICEGAME = os.path.join(OUT_ROOT, "ALICEGAME")
os.makedirs(OUT_COOKED, exist_ok=True)


def pack_prop_hdr(name_idx, type_idx, size, arr_idx=0):
    return struct.pack(">iiiiii", name_idx, 0, type_idx, 0, size, arr_idx)


def build_alicefonts_xxx():
    """Port PC Jianjia Scaleform GFx Chinese fonts_en SWF into PS3 ALICEFONTS.XXX."""
    pc_pkg = UE3Package690(os.path.join(PC_ROOT, r"CookedPC\GFx\AliceFonts.upk"))
    pc_fonts_en_swf = None
    for exp in pc_pkg.exports:
        if exp["name"] == "fonts_en":
            raw = pc_pkg.virt[exp["serial_offset"]:exp["serial_offset"] + exp["serial_size"]]
            _, props = walk_props_v690(raw, pc_pkg.names, "<", 4)
            for pname, ptype, vpos, vsz, extra in props:
                if pname == "RawData":
                    cnt = struct.unpack_from("<i", raw, vpos)[0]
                    pc_fonts_en_swf = raw[vpos + 4:vpos + 4 + cnt]
    assert pc_fonts_en_swf and pc_fonts_en_swf[:3] == b"GFX", "Failed to read PC fonts_en GFX payload"

    ps3_pkg = Ps3Package690(os.path.join(PS3_ORIG, "ALICEFONTS.XXX"))
    n_raw = ps3_pkg.ensure_name("RawData")
    n_arr = ps3_pkg.ensure_name("ArrayProperty")
    n_none = ps3_pkg.ensure_name("None")

    patched = False
    for exp in ps3_pkg.exports:
        if ps3_pkg.class_name(exp["cls"]) == "GFxMovieInfo" and exp["name"] == "fonts_en":
            net_idx = struct.unpack_from(">i", exp["data"], 0)[0]
            arr_payload = struct.pack(">i", len(pc_fonts_en_swf)) + pc_fonts_en_swf
            new_obj = bytearray()
            new_obj += struct.pack(">i", net_idx)
            new_obj += pack_prop_hdr(n_raw, n_arr, len(arr_payload), 0)
            new_obj += arr_payload
            new_obj += struct.pack(">ii", n_none, 0)
            exp["data"] = new_obj
            patched = True
            break
    assert patched, "fonts_en export not found in PS3 ALICEFONTS.XXX"

    out_path = os.path.join(OUT_COOKED, "ALICEFONTS.XXX")
    out_sz = ps3_pkg.save_compressed(out_path, tail_align=0x10000)
    print(f"[OK] Built {out_path} ({out_sz} bytes, fonts_en SWF={len(pc_fonts_en_swf)} bytes)")
    return out_sz


def extract_pc_chrom20():
    """Extract WarfareFonts_Chrom20 Characters, CharRemap, and 4x PF_DXT5 Texture2D pages from PC Jianjia."""
    pc_pkg = UE3Package690(os.path.join(PC_ROOT, r"CookedPC\AliceGame_LOC_INT.upk"))
    fexp = next(e for e in pc_pkg.exports if e["name"] == "WarfareFonts_Chrom20")
    raw = pc_pkg.virt[fexp["serial_offset"]:fexp["serial_offset"] + fexp["serial_size"]]
    end_pos, props = walk_props_v690(raw, pc_pkg.names, "<", 4)
    pmap = {p[0]: p for p in props}

    # Characters
    _, _, c_vp, c_sz, _ = pmap["Characters"]
    cnt = struct.unpack_from("<i", raw, c_vp)[0]
    chars = []
    for i in range(cnt):
        off = c_vp + 4 + i * 21
        u, v, w, h = struct.unpack_from("<iiii", raw, off)
        tidx = raw[off + 16]
        voff = struct.unpack_from("<i", raw, off + 17)[0]
        chars.append((u, v, w, h, tidx, voff))

    # Textures
    _, _, t_vp, t_sz, _ = pmap["Textures"]
    tcnt = struct.unpack_from("<i", raw, t_vp)[0]
    trefs = list(struct.unpack_from(f"<{tcnt}i", raw, t_vp + 4))
    pages = []
    for r in trefs:
        texp = pc_pkg.exports[r - 1]
        traw = pc_pkg.virt[texp["serial_offset"]:texp["serial_offset"] + texp["serial_size"]]
        tend, tprops = walk_props_v690(traw, pc_pkg.names, "<", 4)
        tpm = {p[0]: p for p in tprops}
        sx = struct.unpack_from("<i", traw, tpm["SizeX"][2])[0]
        sy = struct.unpack_from("<i", traw, tpm["SizeY"][2])[0]
        # Skip SourceArt (16B empty) + MipCount (4B=1) + Mip0 header (16B)
        sa_fl, sa_cnt, sa_sz, _ = struct.unpack_from("<Iiii", traw, tend)
        assert sa_sz == 0
        mc = struct.unpack_from("<i", traw, tend + 16)[0]
        assert mc == 1
        m_fl, m_cnt, m_sz, _ = struct.unpack_from("<Iiii", traw, tend + 20)
        assert m_sz == sx * sy
        dxt5 = traw[tend + 36:tend + 36 + m_sz]
        pages.append((sx, sy, dxt5))

    # CharRemap tail
    tail = raw[end_pos:]
    rcnt = struct.unpack_from("<i", tail, 0)[0]
    assert rcnt == cnt
    remap = [struct.unpack_from("<HH", tail, 4 + i * 4) for i in range(rcnt)]
    return dict(chars=chars, pages=pages, remap=remap)


def build_ps3_texture2d_dxt5_v690(pkg, sx, sy, dxt5_bytes, net_index, guid_bytes=None):
    """Build a canonical PS3 UE3 v690 PF_DXT5 Texture2D matching official WarfareFonts_Chrom20_PageA."""
    n_int = pkg.ensure_name("IntProperty")
    n_byte = pkg.ensure_name("ByteProperty")
    n_bool = pkg.ensure_name("BoolProperty")
    n_none = pkg.ensure_name("None")

    n_sx = pkg.ensure_name("SizeX")
    n_sy = pkg.ensure_name("SizeY")
    n_osx = pkg.ensure_name("OriginalSizeX")
    n_osy = pkg.ensure_name("OriginalSizeY")
    n_fmt = pkg.ensure_name("Format")
    n_epf = pkg.ensure_name("EPixelFormat")
    n_dxt5 = pkg.ensure_name("PF_DXT5")
    n_mipbase = pkg.ensure_name("MipTailBaseIdx")
    n_ns = pkg.ensure_name("NeverStream")
    n_lod = pkg.ensure_name("LODGroup")
    n_tg = pkg.ensure_name("TextureGroup")
    n_tgui = pkg.ensure_name("TEXTUREGROUP_UI")
    n_mgs = pkg.ensure_name("MipGenSettings")
    n_tmgs_e = pkg.ensure_name("TextureMipGenSettings")
    n_tmgs_v = pkg.ensure_name("TMGS_NoMipmaps")

    buf = bytearray()
    buf += struct.pack(">i", net_index)
    for nm, val in ((n_sx, sx), (n_sy, sy), (n_osx, sx), (n_osy, sy)):
        buf += pack_prop_hdr(nm, n_int, 4) + struct.pack(">i", val)
    # Format (ByteProperty with EnumName EPixelFormat, value FName PF_DXT5)
    buf += pack_prop_hdr(n_fmt, n_byte, 8) + struct.pack(">ii", n_epf, 0) + struct.pack(">ii", n_dxt5, 0)
    # MipTailBaseIdx = 255
    buf += pack_prop_hdr(n_mipbase, n_int, 4) + struct.pack(">i", 255)
    # NeverStream = True (1 byte BoolProperty)
    buf += pack_prop_hdr(n_ns, n_bool, 0) + bytes([1])
    # LODGroup = TEXTUREGROUP_UI
    buf += pack_prop_hdr(n_lod, n_byte, 8) + struct.pack(">ii", n_tg, 0) + struct.pack(">ii", n_tgui, 0)
    # MipGenSettings = TMGS_NoMipmaps
    buf += pack_prop_hdr(n_mgs, n_byte, 8) + struct.pack(">ii", n_tmgs_e, 0) + struct.pack(">ii", n_tmgs_v, 0)
    # End of properties
    buf += struct.pack(">ii", n_none, 0)
    # SourceArt (empty inline BulkData; OffsetInFile relocated by Ps3Package690)
    buf += struct.pack(">Iiii", 0, 0, 0, 0)
    # Mips array: count = 1
    buf += struct.pack(">i", 1)
    # Mip0 BulkData (inline; OffsetInFile relocated by Ps3Package690)
    buf += struct.pack(">Iiii", 0, len(dxt5_bytes), len(dxt5_bytes), 0)
    buf += dxt5_bytes
    buf += struct.pack(">ii", sx, sy)
    # Trailing 20 bytes: TextureFileCacheGuid (16B) + 0 (4B CachedPVRTCMips count)
    if guid_bytes is None:
        guid_bytes = uuid.uuid4().bytes
    buf += guid_bytes + struct.pack(">i", 0)
    return buf


def patch_ufont_package(src_name, chrom20):
    """Patch WarfareFonts.Fonts.WarfareFonts_Chrom20 in a PS3 _LOC_INT.XXX package."""
    pkg = Ps3Package690(os.path.join(PS3_ORIG, src_name))

    # Find WarfareFonts.Fonts.WarfareFonts_Chrom20 (the English 256-char one, not the JPN 2028-char one!)
    target_font = None
    for e in pkg.exports:
        if pkg.class_name(e["cls"]) == "Font" and e["name"] == "WarfareFonts_Chrom20":
            # Verify its outer chain is WarfareFonts.Fonts
            outer = pkg.exports[e["outer"] - 1] if e["outer"] > 0 else None
            if outer and outer["name"] == "Fonts":
                gp = pkg.exports[outer["outer"] - 1] if outer["outer"] > 0 else None
                if gp and gp["name"] == "WarfareFonts":
                    target_font = e
                    break
    assert target_font is not None, f"WarfareFonts.Fonts.WarfareFonts_Chrom20 not found in {src_name}"

    font_idx = target_font["idx"]  # 1-based export ref
    # Find existing child Texture2D pages of target_font
    existing_pages = [e for e in pkg.exports if pkg.class_name(e["cls"]) == "Texture2D" and e["outer"] == font_idx]
    assert len(existing_pages) == 2, f"Expected 2 existing pages in {src_name}, got {len(existing_pages)}"
    page_template = existing_pages[0]

    # Determine max existing NetIndex across package so new pages get clean sequential NetIndex
    max_net = max(
        struct.unpack_from(">i", e["data"], 0)[0]
        for e in pkg.exports if len(e["data"]) >= 4
    )

    # Update PageA, PageB in-place and append PageC, PageD
    page_suffixes = ["A", "B", "C", "D"]
    page_refs = []
    for i, (sx, sy, dxt5) in enumerate(chrom20["pages"]):
        if i < len(existing_pages):
            pe = existing_pages[i]
            old_net = struct.unpack_from(">i", pe["data"], 0)[0]
            old_guid = bytes(pe["data"][-20:-4])
            pe["data"] = build_ps3_texture2d_dxt5_v690(pkg, sx, sy, dxt5, old_net, old_guid)
            page_refs.append(pe["idx"])
        else:
            max_net += 1
            new_name = f"WarfareFonts_Chrom20_Page{page_suffixes[i]}"
            nidx = pkg.ensure_name(new_name)
            new_idx = len(pkg.exports) + 1
            new_exp = dict(
                idx=new_idx,
                cls=page_template["cls"],
                sup=page_template["sup"],
                outer=font_idx,
                name_idx=nidx,
                name_num=0,
                name=new_name,
                archetype=page_template["archetype"],
                obj_flags=page_template["obj_flags"],
                serial_size=0,
                serial_offset=0,
                export_flags=page_template["export_flags"],
                net_arr=[],
                guid=b"\x00" * 16,
                pkg_flags=0,
                data=build_ps3_texture2d_dxt5_v690(pkg, sx, sy, dxt5, max_net),
            )
            pkg.exports.append(new_exp)
            page_refs.append(new_idx)

    # Extract original ImportOptions raw slice from PS3 target_font
    orig_data = bytes(target_font["data"])
    orig_net = struct.unpack_from(">i", orig_data, 0)[0]
    _, orig_props = walk_props_v690(orig_data, pkg.names, ">", 4)
    imp_opt_raw = None
    for pname, ptype, vpos, vsz, extra in orig_props:
        if pname == "ImportOptions":
            imp_opt_raw = orig_data[vpos:vpos + vsz]
    assert imp_opt_raw is not None

    n_chars = pkg.ensure_name("Characters")
    n_texs = pkg.ensure_name("Textures")
    n_remap = pkg.ensure_name("IsRemapped")
    n_impopt = pkg.ensure_name("ImportOptions")
    n_fiod = pkg.ensure_name("FontImportOptionsData")
    n_arr = pkg.ensure_name("ArrayProperty")
    n_int = pkg.ensure_name("IntProperty")
    n_struct = pkg.ensure_name("StructProperty")
    n_none = pkg.ensure_name("None")

    # Pack Characters (BE: count + N * 21B >iiiiBi)
    chars_blob = bytearray(struct.pack(">i", len(chrom20["chars"])))
    for u, v, w, h, tidx, voff in chrom20["chars"]:
        chars_blob += struct.pack(">iiiiBi", u, v, w, h, tidx, voff)

    # Pack Textures (BE: count=4 + 4 * i32 export refs)
    texs_blob = struct.pack(">i" + "i" * len(page_refs), len(page_refs), *page_refs)

    # Pack Font object
    fbuf = bytearray()
    fbuf += struct.pack(">i", orig_net)
    fbuf += pack_prop_hdr(n_chars, n_arr, len(chars_blob)) + chars_blob
    fbuf += pack_prop_hdr(n_texs, n_arr, len(texs_blob)) + texs_blob
    fbuf += pack_prop_hdr(n_remap, n_int, 4) + struct.pack(">i", 1)
    fbuf += pack_prop_hdr(n_impopt, n_struct, len(imp_opt_raw)) + struct.pack(">ii", n_fiod, 0) + imp_opt_raw
    fbuf += struct.pack(">ii", n_none, 0)
    # Trailing CharRemap TMap<u16, u16>
    fbuf += struct.pack(">i", len(chrom20["remap"]))
    for k, v in chrom20["remap"]:
        fbuf += struct.pack(">HH", k, v)
    target_font["data"] = fbuf

    out_path = os.path.join(OUT_COOKED, src_name)
    out_sz = pkg.save_compressed(out_path, tail_align=0x10000)
    print(f"[OK] Built {out_path} ({out_sz} bytes, Chrom20={len(chrom20['chars'])} chars, 4 pages)")
    return out_sz


def parse_int_file(path):
    """Parse a PC Jianjia .int file into OrderedDict-like {section_lower: [(key, val), ...]}."""
    raw = open(path, "rb").read()
    if raw.startswith(b"\xff\xfe"):
        txt = raw[2:].decode("utf-16-le", "replace")
    elif raw.startswith(b"\xef\xbb\xbf"):
        txt = raw[3:].decode("utf-8", "replace")
    else:
        try:
            txt = raw.decode("utf-8")
        except UnicodeDecodeError:
            txt = raw.decode("gb18030", "replace")
    secs = {}
    cur_sec = None
    for line in txt.splitlines():
        s = line.strip()
        if not s or s.startswith(";") or s.startswith("//"):
            continue
        if s.startswith("[") and s.endswith("]"):
            cur_sec = s[1:-1].strip()
            secs.setdefault(cur_sec.lower(), (cur_sec, {}))
            continue
        if cur_sec is not None and "=" in line:
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            secs[cur_sec.lower()][1][k.lower()] = (k, v)
    return secs


def build_coalesced_int_bin():
    """Merge PC Jianjia 96 .int files into PS3 COALESCED_INT.BIN while preserving ALL PS3 .ini and PS3-only keys."""
    raw = open(os.path.join(PS3_ORIG, "COALESCED_INT.BIN"), "rb").read()
    pos = 0
    file_cnt = struct.unpack_from(">i", raw, pos)[0]; pos += 4
    files = []
    for _ in range(file_cnt):
        fname, pos = read_fstr(raw, pos, ">")
        sec_cnt = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        secs = []
        for _ in range(sec_cnt):
            sname, pos = read_fstr(raw, pos, ">")
            kv_cnt = struct.unpack_from(">i", raw, pos)[0]; pos += 4
            kvs = []
            for _ in range(kv_cnt):
                k, pos = read_fstr(raw, pos, ">")
                v, pos = read_fstr(raw, pos, ">")
                kvs.append([k, v])
            secs.append([sname, kvs])
        files.append([fname, secs])
    assert pos == len(raw)

    pc_int_dir = os.path.join(PC_ROOT, r"Localization\INT")
    pc_ints = {f.lower(): parse_int_file(os.path.join(pc_int_dir, f))
               for f in os.listdir(pc_int_dir) if f.lower().endswith(".int")}

    replaced_keys = 0
    preserved_ps3_keys = 0
    matched_files = 0
    for fname, secs in files:
        bn = os.path.basename(fname).lower()
        if not bn.endswith(".int") or bn not in pc_ints:
            continue
        matched_files += 1
        pc_secs = pc_ints[bn]
        for sname, kvs in secs:
            sl = sname.lower()
            if sl not in pc_secs:
                preserved_ps3_keys += len(kvs)
                continue
            # Keep GFxUI.int [FontLib] and [Fonts] verbatim from PS3/PC (they match!)
            pc_kv = pc_secs[sl][1]
            for kv in kvs:
                kl = kv[0].lower()
                if kl in pc_kv and sl not in ("fontlib", "fonts", "ime", "translation"):
                    new_v = pc_kv[kl][1]
                    if new_v != kv[1]:
                        kv[1] = new_v
                        replaced_keys += 1
                else:
                    preserved_ps3_keys += 1

    # Serialize back to BE COALESCED_INT.BIN (always UTF-16LE FString matching original PS3 format!)
    out = bytearray()
    out += struct.pack(">i", len(files))
    for fname, secs in files:
        out += pack_fstr_utf16le(fname, ">")
        out += struct.pack(">i", len(secs))
        for sname, kvs in secs:
            out += pack_fstr_utf16le(sname, ">")
            out += struct.pack(">i", len(kvs))
            for k, v in kvs:
                out += pack_fstr_utf16le(k, ">")
                out += pack_fstr_utf16le(v, ">")

    out_path = os.path.join(OUT_COOKED, "COALESCED_INT.BIN")
    with open(out_path, "wb") as f:
        f.write(out)
    print(f"[OK] Built {out_path} ({len(out)} bytes, matched_int={matched_files}, replaced_keys={replaced_keys}, preserved={preserved_ps3_keys})")
    return len(out)


def build_ps3toc(size_overrides):
    """Update PS3TOC.TXT preserving exact CRLF line endings."""
    raw = open(os.path.join(PS3_ORIG, "PS3TOC.TXT"), "rb").read()
    lines = raw.split(b"\r\n")
    ov_low = {k.lower(): v for k, v in size_overrides.items()}
    updated = 0
    new_lines = []
    for line in lines:
        if not line:
            new_lines.append(line)
            continue
        parts = line.decode("ascii").split(" ")
        if len(parts) >= 4:
            bn = os.path.basename(parts[3].replace("\\", "/")).lower()
            if bn in ov_low:
                parts[0] = str(ov_low[bn])
                updated += 1
                line = " ".join(parts).encode("ascii")
        new_lines.append(line)
    out_raw = b"\r\n".join(new_lines)
    out_path = os.path.join(OUT_ALICEGAME, "PS3TOC.TXT")
    with open(out_path, "wb") as f:
        f.write(out_raw)
    print(f"[OK] Built {out_path} ({len(out_raw)} bytes, updated {updated}/{len(ov_low)} entries, CRLF intact)")
    assert updated == len(ov_low), f"Expected {len(ov_low)} TOC updates, got {updated}"


def main():
    chrom20 = extract_pc_chrom20()
    print(f"Extracted PC WarfareFonts_Chrom20: {len(chrom20['chars'])} chars, {len(chrom20['pages'])} pages")
    sizes = {}
    sizes["alicefonts.xxx"] = build_alicefonts_xxx()
    sizes["alicegame_loc_int.xxx"] = patch_ufont_package("ALICEGAME_LOC_INT.XXX", chrom20)
    sizes["alicefonts_loc_int.xxx"] = patch_ufont_package("ALICEFONTS_LOC_INT.XXX", chrom20)
    sizes["startup_loc_int.xxx"] = patch_ufont_package("STARTUP_LOC_INT.XXX", chrom20)
    sizes["coalesced_int.bin"] = build_coalesced_int_bin()
    build_ps3toc(sizes)
    print("\nALL FONT POC FILES BUILT SUCCESSFULLY!")


if __name__ == "__main__":
    main()
