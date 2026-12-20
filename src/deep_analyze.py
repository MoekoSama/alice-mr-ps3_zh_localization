# -*- coding: utf-8 -*-
"""Deep analysis of PS3 vs PC Alice: Madness Returns fonts, COALESCED_INT.BIN, and LOC/texture packages."""
import os
import struct
import zlib
from collections import Counter
from inspect_ue3_v690 import UE3Package690, read_fstr
from local_paths import repo_path


def parse_properties(pkg, data, start_pos=0):
    """Walk UE3 v690 tagged properties and return list of (name, ptype, val_pos, val_size, extra, end_pos)."""
    e = pkg.endian
    pos = start_pos
    props = []
    while pos + 8 <= len(data):
        name_idx, name_num = struct.unpack_from(e + "ii", data, pos)
        pos += 8
        pname = pkg.names[name_idx][0]
        if pname == "None":
            return props, pos
        type_idx, type_num = struct.unpack_from(e + "ii", data, pos)
        pos += 8
        ptype = pkg.names[type_idx][0]
        size, arr_idx = struct.unpack_from(e + "ii", data, pos)
        pos += 8
        extra = None
        if ptype == "StructProperty":
            s_idx, s_num = struct.unpack_from(e + "ii", data, pos); pos += 8
            extra = pkg.names[s_idx][0]
        elif ptype == "ByteProperty":
            # In UE3 ver >= 633, ByteProperty has EnumName (8 bytes FName)!
            e_idx, e_num = struct.unpack_from(e + "ii", data, pos); pos += 8
            extra = pkg.names[e_idx][0]
        elif ptype == "BoolProperty":
            # In UE3 ver >= 673, BoolProperty value is 1 byte (was 4 bytes before 673)
            bval = data[pos]; pos += 1
            props.append((pname, ptype, pos - 1, 1, bval, pos))
            continue
        val_pos = pos
        if ptype == "StructProperty" and extra in ("FontImportOptionsData",):
            # Tagged struct: parse inner properties to get exact end even if third-party tool miscomputed Tag.Size
            _, next_pos = parse_properties(pkg, data, pos)
            size = next_pos - pos
        elif ptype == "ArrayProperty" and pname in ("Subtitles", "LocalizedSubtitles"):
            # Struct array: walk elements by count to ignore third-party tool Tag.Size bugs
            cnt = struct.unpack_from(e + "i", data, pos)[0]
            sp = pos + 4
            for _ in range(cnt):
                _, sp = parse_properties(pkg, data, sp)
            next_pos = sp
            size = next_pos - pos
        else:
            next_pos = pos + size
            # Jianjia's 2011 PC patcher sometimes wrote ArrayProperty Tag.Size excluding the 4-byte count!
            if ptype == "ArrayProperty" and next_pos + 8 <= len(data):
                n0, _ = struct.unpack_from(e + "ii", data, next_pos)
                t0 = struct.unpack_from(e + "i", data, next_pos + 8)[0] if next_pos + 12 <= len(data) else -1
                valid_here = (0 <= n0 < len(pkg.names)) and (pkg.names[n0][0] == "None" or (0 <= t0 < len(pkg.names) and pkg.names[t0][0].endswith("Property")))
                if not valid_here and next_pos + 12 <= len(data):
                    n4, _ = struct.unpack_from(e + "ii", data, next_pos + 4)
                    t4 = struct.unpack_from(e + "i", data, next_pos + 12)[0] if next_pos + 16 <= len(data) else -1
                    valid_plus4 = (0 <= n4 < len(pkg.names)) and (pkg.names[n4][0] == "None" or (0 <= t4 < len(pkg.names) and pkg.names[t4][0].endswith("Property")))
                    if valid_plus4:
                        size += 4
                        next_pos += 4
        pos = next_pos
        props.append((pname, ptype, val_pos, size, extra, pos))
    return props, pos


def extract_gfx_rawdata(pkg, exp):
    """Extract RawData byte array from a GFxMovieInfo export."""
    raw = pkg.virt[exp["serial_offset"]:exp["serial_offset"] + exp["serial_size"]]
    # Object header: NetIndex (4 bytes)
    e = pkg.endian
    net_idx = struct.unpack_from(e + "i", raw, 0)[0]
    props, end_pos = parse_properties(pkg, raw, 4)
    raw_bytes = None
    prop_summary = []
    for pname, ptype, vpos, vsz, extra, epos in props:
        prop_summary.append((pname, ptype, vsz, extra))
        if pname == "RawData":
            cnt = struct.unpack_from(e + "i", raw, vpos)[0]
            raw_bytes = raw[vpos + 4:vpos + 4 + cnt]
    return net_idx, prop_summary, raw_bytes, raw[end_pos:]


def inspect_swf_fonts(swf_bytes, label):
    """Parse SWF/GFx (GFX/CFX/FWS/CWS) header and DefineFont2/3/DefineFontInfo/ExportAssets tags."""
    sig = swf_bytes[:3].decode("latin1", "replace")
    ver = swf_bytes[3]
    file_len = struct.unpack_from("<I", swf_bytes, 4)[0]
    if sig in ("CWS", "CFX"):
        body = zlib.decompress(swf_bytes[8:])
    else:
        body = swf_bytes[8:]
    # Skip RECT (nbits = top 5 bits)
    nbits = body[0] >> 3
    rect_bits = 5 + 4 * nbits
    rect_bytes = (rect_bits + 7) // 8
    pos = rect_bytes + 4  # skip FrameRate (2) + FrameCount (2)
    tags = Counter()
    fonts = []
    exports = []
    while pos + 2 <= len(body):
        tc = struct.unpack_from("<H", body, pos)[0]
        pos += 2
        tag_type = tc >> 6
        tag_len = tc & 0x3F
        if tag_len == 0x3F:
            tag_len = struct.unpack_from("<I", body, pos)[0]
            pos += 4
        payload = body[pos:pos + tag_len]
        pos += tag_len
        tags[tag_type] += 1
        if tag_type == 0:
            break
        elif tag_type in (48, 75):  # DefineFont2 (48), DefineFont3 (75)
            fid = struct.unpack_from("<H", payload, 0)[0]
            flags = payload[2]
            lang = payload[3]
            nlen = payload[4]
            fname = payload[5:5 + nlen].decode("utf-8", "replace").rstrip("\x00")
            p = 5 + nlen
            num_glyphs = struct.unpack_from("<H", payload, p)[0]
            p += 2
            wide_off = bool(flags & 0x08)
            wide_codes = bool(flags & 0x04)
            has_layout = bool(flags & 0x80)
            # OffsetTable has num_glyphs entries (u32 if wide_off else u16) + CodeTableOffset
            if num_glyphs > 0:
                if wide_off:
                    code_tbl_off = struct.unpack_from("<I", payload, p + num_glyphs * 4)[0]
                else:
                    code_tbl_off = struct.unpack_from("<H", payload, p + num_glyphs * 2)[0]
                code_pos = p + code_tbl_off
                if wide_codes:
                    codes = list(struct.unpack_from(f"<{num_glyphs}H", payload, code_pos))
                else:
                    codes = list(payload[code_pos:code_pos + num_glyphs])
            else:
                codes = []
            cjk = [c for c in codes if 0x4E00 <= c <= 0x9FFF]
            fonts.append(dict(
                tag=tag_type, id=fid, name=fname, flags=flags, lang=lang,
                num_glyphs=num_glyphs, cjk_count=len(cjk),
                min_code=min(codes) if codes else 0, max_code=max(codes) if codes else 0,
                codes=set(codes)
            ))
        elif tag_type == 56:  # ExportAssets
            cnt = struct.unpack_from("<H", payload, 0)[0]
            p = 2
            for _ in range(cnt):
                eid = struct.unpack_from("<H", payload, p)[0]; p += 2
                nul = payload.index(0, p)
                ename = payload[p:nul].decode("utf-8", "replace")
                p = nul + 1
                exports.append((eid, ename))
    print(f"  SWF [{label}]: sig={sig} ver={ver} len={file_len} body={len(body)} tags={dict(tags)}")
    print(f"    Exports: {exports}")
    for f in fonts:
        print(f"    Font tag={f['tag']} id={f['id']} name='{f['name']}' flags={f['flags']:#x} glyphs={f['num_glyphs']} CJK={f['cjk_count']} range={f['min_code']:#x}..{f['max_code']:#x}")
    return fonts


def inspect_coalesced(path):
    raw = open(path, "rb").read()
    pos = 0
    file_cnt = struct.unpack_from(">i", raw, pos)[0]; pos += 4
    files = {}
    for _ in range(file_cnt):
        fname, pos = read_fstr(raw, pos, ">")
        sec_cnt = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        secs = {}
        for _ in range(sec_cnt):
            sname, pos = read_fstr(raw, pos, ">")
            kv_cnt = struct.unpack_from(">i", raw, pos)[0]; pos += 4
            kvs = []
            for _ in range(kv_cnt):
                k, pos = read_fstr(raw, pos, ">")
                v, pos = read_fstr(raw, pos, ">")
                kvs.append((k, v))
            secs[sname] = kvs
        files[fname] = secs
    print(f"\n=== COALESCED_INT.BIN: {file_cnt} files, consumed {pos}/{len(raw)} bytes ===")
    ini_files = [k for k in files if k.lower().endswith(".ini")]
    int_files = [k for k in files if k.lower().endswith(".int")]
    other_files = [k for k in files if not k.lower().endswith((".ini", ".int"))]
    print(f"  .ini={len(ini_files)}, .int={len(int_files)}, other={len(other_files)}")
    print("  INI files:", [os.path.basename(x) for x in ini_files])
    # Search for Font / GFx / FontLib / FontMap settings in all .ini files
    print("  --- Font/GFx settings in COALESCED_INT.BIN ---")
    for fn, secs in files.items():
        if not fn.lower().endswith(".ini"):
            continue
        for sn, kvs in secs.items():
            for k, v in kvs:
                if any(w in (sn + k + v).lower() for w in ("font", "gfx", "alicefonts", "language", "subtitle")):
                    if any(w in (sn + k + v).lower() for w in ("font", "alicefonts", "gfx")):
                        print(f"    [{os.path.basename(fn)}][{sn}] {k}={v}")
    return files


if __name__ == "__main__":
    ps3 = repo_path('work', 'ps3_extract')
    pc = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame')

    print("================ 1. ALICEFONTS COMPARISON ================")
    pc_fonts = UE3Package690(os.path.join(pc, r"CookedPC\GFx\AliceFonts.upk"))
    ps3_fonts = UE3Package690(os.path.join(ps3, "ALICEFONTS.XXX"))

    pc_raws = {}
    for exp in pc_fonts.exports:
        ni, props, rbytes, tail = extract_gfx_rawdata(pc_fonts, exp)
        pc_raws[exp["name"]] = rbytes
        print(f"PC  {exp['name']}: net={ni} props={props} raw_len={len(rbytes)} tail={tail.hex()}")
        inspect_swf_fonts(rbytes, f"PC:{exp['name']}")

    for exp in ps3_fonts.exports:
        if ps3_fonts.ref_name(exp["cls_ref"]) != "GFxMovieInfo":
            continue
        ni, props, rbytes, tail = extract_gfx_rawdata(ps3_fonts, exp)
        same = (rbytes == pc_raws.get(exp["name"]))
        print(f"PS3 {exp['name']}: net={ni} props={props} raw_len={len(rbytes)} tail={tail.hex()} IDENTICAL_TO_PC={same}")
        inspect_swf_fonts(rbytes, f"PS3:{exp['name']}")

    print("\n================ 2. COALESCED_INT.BIN ================")
    coal = inspect_coalesced(os.path.join(ps3, "COALESCED_INT.BIN"))

    # Compare PC Jianjia .int files vs PS3 COALESCED_INT.BIN .int files
    pc_int_dir = os.path.join(pc, r"Localization\INT")
    pc_ints = sorted(f.lower() for f in os.listdir(pc_int_dir) if f.lower().endswith(".int"))
    ps3_ints = sorted(os.path.basename(f).lower() for f in coal if f.lower().endswith(".int"))
    print(f"  PC Jianjia .int count: {len(pc_ints)}")
    print(f"  PS3 COALESCED .int count: {len(ps3_ints)}")
    print(f"  In PS3 only ({len(set(ps3_ints) - set(pc_ints))}): {sorted(set(ps3_ints) - set(pc_ints))[:20]}")
    print(f"  In PC only ({len(set(pc_ints) - set(ps3_ints))}): {sorted(set(pc_ints) - set(ps3_ints))[:20]}")

    print("\n================ 3. OTHER KEY PS3 PACKAGES ================")
    for fn in ("STARTUP.XXX", "STARTUP_LOC_INT.XXX", "ALICEGAME_LOC_INT.XXX",
               "ALICEENTRY_LOC_INT.XXX", "ALICEENTRYMANUAL_LOC_INT.XXX",
               "CHAPTER1_L1_DOCTOR_S_LOC_INT.XXX"):
        pkg = UE3Package690(os.path.join(ps3, fn))
        cls_cnt = Counter(pkg.ref_name(x["cls_ref"]) for x in pkg.exports)
        print(f"  {fn}: exports={pkg.export_count} classes={dict(cls_cnt)}")
        # List Texture2D / GFxMovieInfo / Font if any
        for cls_target in ("Font", "MultiFont", "GFxMovieInfo", "Texture2D", "SoundNodeWave"):
            items = [x for x in pkg.exports if pkg.ref_name(x["cls_ref"]) == cls_target]
            if items:
                sample = [pkg.full_path(x) for x in items[:8]]
                print(f"    {cls_target} ({len(items)}): {sample}")
