# -*- coding: utf-8 -*-
"""Batch-port ALL 164 PS3 *_LOC_INT.XXX voice subtitle packages from PC Jianjia V2.1:
  - Exact full_path match: 669/672 export instances (544/547 unique SoundNodeWaves)
  - Verified 3-line timestamp-identical fuzzy match: vo_origamiants.ants_chant_group <- vo_origamiants.antchant_layer
  - In-house translation for the 2 PC-absent Cheshire Cat lines in CHAPTER3_W2_TREE_04_S_LOC_INT.XXX
  - Updates BOTH Subtitles and LocalizedSubtitles[INT] in canonical UE3 v690 BE format
  - Relocates all 4 SoundNodeWave audio FByteBulkData.OffsetInFile fields
  - Saves 64KB-aligned zlib PS3 .XXX files to patch_release\ALICEGAME\COOKEDPS3\
  - Emits complete alignment + EN-ZH records JSON to work\reports\subtitles_audit.json
"""
import os
import json
import struct
from inspect_ue3_v690 import UE3Package690
from ue3_v690_ps3 import (
    Ps3Package690, walk_props_v690, read_fstr, pack_fstr_auto, pack_fstr_utf16le
)
from analyze_text_and_images import collect_pc_subtitles
from local_paths import repo_path

PS3_COOKED = repo_path('work', 'ps3_game', 'PS3_GAME', 'USRDIR', 'ALICEGAME', 'COOKEDPS3')
OUT_COOKED = repo_path('patch_release', 'ALICEGAME', 'COOKEDPS3')
REPORT_DIR = repo_path('work', 'reports')
os.makedirs(OUT_COOKED, exist_ok=True)
os.makedirs(REPORT_DIR, exist_ok=True)

# Verified fuzzy mapping (identical 3 lines, identical timestamps 0.0 / 3.0 / 7.0)
FUZZY_KEY_MAP = {
    "vo_origamiants.ants_chant_group": "vo_origamiants.antchant_layer",
}

# 2 lines genuinely absent from PC Jianjia V2.1 (Chapter3_W2_Tree_04_S_LOC_INT.upk was never translated)
MANUAL_SUBTITLE_TRANSLATIONS = {
    "vo_cat.3_5_e_1_cat": [
        ("心怀感恩之人，往往最能回馈施恩之源。", 0.0),
    ],
    "vo_cat.3_5_e_2_cat": [
        ("对某些人而言，自由弥足珍贵，甚至不惜以生命为代价。", 0.0),
    ],
}


def pack_prop_hdr(name_idx, type_idx, size, arr_idx=0):
    return struct.pack(">iiiiii", name_idx, 0, type_idx, 0, size, arr_idx)


def pack_subtitles_array_payload(pkg, sub_entries):
    """Build BE payload for ArrayProperty<FSubtitleCue> (count + each cue struct)."""
    n_text = pkg.ensure_name("Text")
    n_time = pkg.ensure_name("Time")
    n_str = pkg.ensure_name("StrProperty")
    n_flt = pkg.ensure_name("FloatProperty")
    n_none = pkg.ensure_name("None")

    buf = bytearray(struct.pack(">i", len(sub_entries)))
    for txt, tm in sub_entries:
        fstr = pack_fstr_auto(txt, ">")
        buf += pack_prop_hdr(n_text, n_str, len(fstr)) + fstr
        if tm != 0.0:
            buf += pack_prop_hdr(n_time, n_flt, 4) + struct.pack(">f", tm)
        buf += struct.pack(">ii", n_none, 0)
    return bytes(buf)


def extract_ps3_subtitles(raw, names, vp):
    cnt = struct.unpack_from(">i", raw, vp)[0]
    sp = vp + 4
    out = []
    for _ in range(cnt):
        sp, sprops = walk_props_v690(raw, names, ">", sp)
        txt, tm = "", 0.0
        for spn, spt, svp, svs, _ in sprops:
            if spn == "Text" and spt == "StrProperty":
                txt, _ = read_fstr(raw, svp, ">")
            elif spn == "Time" and spt == "FloatProperty":
                tm = struct.unpack_from(">f", raw, svp)[0]
        out.append((txt, tm))
    return out


def rebuild_localized_subtitles_payload(pkg, raw, vp, new_sub_payload):
    """Rebuild LocalizedSubtitles ArrayProperty payload, replacing Subtitles inside the INT slot."""
    n_sub = pkg.ensure_name("Subtitles")
    n_arr = pkg.ensure_name("ArrayProperty")

    cnt = struct.unpack_from(">i", raw, vp)[0]
    sp = vp + 4
    out = bytearray(struct.pack(">i", cnt))
    replaced_int = False
    for _ in range(cnt):
        elem_start = sp
        elem_end, sprops = walk_props_v690(raw, pkg.names, ">", sp)
        # Check LanguageExt
        lang = ""
        sub_prop = None
        for spn, spt, svp, svs, sex in sprops:
            if spn == "LanguageExt" and spt == "StrProperty":
                lang, _ = read_fstr(raw, svp, ">")
            elif spn == "Subtitles" and spt == "ArrayProperty":
                sub_prop = (svp, svs)
        if lang.upper() == "INT" and sub_prop is not None:
            # Replace only the Subtitles property header+payload inside [elem_start, elem_end)
            svp, svs = sub_prop
            hdr_start = svp - 24
            out += raw[elem_start:hdr_start]
            out += pack_prop_hdr(n_sub, n_arr, len(new_sub_payload))
            out += new_sub_payload
            out += raw[svp + svs:elem_end]
            replaced_int = True
        else:
            out += raw[elem_start:elem_end]
        sp = elem_end
    return bytes(out), replaced_int


def rewrite_soundnodewave(pkg, exp, new_sub_entries):
    """Rewrite Subtitles and LocalizedSubtitles[INT] in a PS3 SoundNodeWave export."""
    raw = bytes(exp["data"])
    end_pos, props = walk_props_v690(raw, pkg.names, ">", 4)
    n_sub = pkg.ensure_name("Subtitles")
    n_locsub = pkg.ensure_name("LocalizedSubtitles")
    n_arr = pkg.ensure_name("ArrayProperty")
    n_none = pkg.ensure_name("None")

    new_sub_payload = pack_subtitles_array_payload(pkg, new_sub_entries)

    # Rebuild property stream preserving untouched properties verbatim
    out = bytearray(raw[:4])  # NetIndex
    cursor = 4
    replaced_top = False
    replaced_loc = False
    for pname, ptype, vp, vs, extra in props:
        # Property header starts before vp:
        # BoolProperty: 24B hdr + 1B val (vp = hdr+24)
        # ByteProperty/StructProperty: 24B hdr + 8B extra + val (vp = hdr+32)
        # Others: 24B hdr + val (vp = hdr+24)
        hdr_len = 32 if ptype in ("ByteProperty", "StructProperty") else 24
        p_start = vp - hdr_len
        p_end = vp + vs
        assert p_start == cursor, f"Property cursor mismatch {p_start} != {cursor} on {pname}"
        if pname == "Subtitles" and ptype == "ArrayProperty":
            out += pack_prop_hdr(n_sub, n_arr, len(new_sub_payload))
            out += new_sub_payload
            replaced_top = True
        elif pname == "LocalizedSubtitles" and ptype == "ArrayProperty":
            new_loc_payload, r_int = rebuild_localized_subtitles_payload(pkg, raw, vp, new_sub_payload)
            out += pack_prop_hdr(n_locsub, n_arr, len(new_loc_payload))
            out += new_loc_payload
            replaced_loc = r_int
        else:
            out += raw[p_start:p_end]
        cursor = p_end

    # Append None terminator + untouched audio BulkData tail (relocated by Ps3Package690)
    out += raw[cursor:]
    exp["data"] = out
    return replaced_top, replaced_loc


def full_path_ps3(pkg, exp):
    parts = [exp["name"]]
    cur = exp["outer"]
    while cur > 0:
        parent = pkg.exports[cur - 1]
        parts.append(parent["name"])
        cur = parent["outer"]
    return ".".join(reversed(parts))


def main():
    pc_full, _ = collect_pc_subtitles()
    print(f"Loaded PC Jianjia subtitle DB: {len(pc_full)} unique SoundNodeWaves")

    SKIP_LOC = {
        "alicegame_loc_int.xxx", "alicefonts_loc_int.xxx", "startup_loc_int.xxx",
        "aliceentry_loc_int.xxx", "aliceentrymanual_loc_int.xxx",
    }

    stats = dict(
        packages_scanned=0,
        packages_rebuilt=0,
        total_snw=0,
        snw_with_en_subtitles=0,
        matched_exact=0,
        matched_fuzzy=0,
        matched_manual=0,
        unmatched=0,
        loc_int_slots_updated=0,
    )
    records_by_fp = {}
    built_sizes = {}

    for fn in sorted(os.listdir(PS3_COOKED)):
        low = fn.lower()
        if not low.endswith("_loc_int.xxx") or low in SKIP_LOC:
            continue
        src_path = os.path.join(PS3_COOKED, fn)
        pkg = Ps3Package690(src_path)
        snws = [e for e in pkg.exports if pkg.class_name(e["cls"]) == "SoundNodeWave"]
        if not snws:
            continue
        stats["packages_scanned"] += 1
        pkg_modified = False

        for exp in snws:
            stats["total_snw"] += 1
            raw = bytes(exp["data"])
            _, props = walk_props_v690(raw, pkg.names, ">", 4)
            en_subs = []
            for pn, pt, vp, vs, _ in props:
                if pn == "Subtitles":
                    en_subs = extract_ps3_subtitles(raw, pkg.names, vp)
                    break
            if not any(t.strip() for t, _ in en_subs):
                continue

            stats["snw_with_en_subtitles"] += 1
            fp = full_path_ps3(pkg, exp)
            fpl = fp.lower()

            zh_subs = None
            align = None
            matched_pc_key = None
            if fpl in pc_full:
                zh_subs = pc_full[fpl]
                align = "exact"
                matched_pc_key = fpl
                stats["matched_exact"] += 1
            elif fpl in FUZZY_KEY_MAP and FUZZY_KEY_MAP[fpl] in pc_full:
                matched_pc_key = FUZZY_KEY_MAP[fpl]
                zh_subs = pc_full[matched_pc_key]
                align = "fuzzy"
                stats["matched_fuzzy"] += 1
            elif fpl in MANUAL_SUBTITLE_TRANSLATIONS:
                zh_subs = MANUAL_SUBTITLE_TRANSLATIONS[fpl]
                align = "manual"
                stats["matched_manual"] += 1
            else:
                stats["unmatched"] += 1
                continue

            # Align timestamps to PS3 original cues when cue counts match!
            if len(zh_subs) == len(en_subs):
                final_subs = [(zh_subs[i][0], en_subs[i][1]) for i in range(len(en_subs))]
            else:
                final_subs = zh_subs

            r_top, r_loc = rewrite_soundnodewave(pkg, exp, final_subs)
            assert r_top, f"Failed to rewrite top Subtitles on {fn}:{fp}"
            if r_loc:
                stats["loc_int_slots_updated"] += 1
            pkg_modified = True

            if fpl not in records_by_fp:
                records_by_fp[fpl] = dict(
                    stable_id=f"voice/{fp}",
                    source_packages=[fn],
                    object_path=fp,
                    alignment=align,
                    matched_pc_key=matched_pc_key,
                    cues=[
                        dict(
                            time=final_subs[i][1] if i < len(final_subs) else 0.0,
                            en=en_subs[i][0] if i < len(en_subs) else "",
                            zh=final_subs[i][0] if i < len(final_subs) else "",
                        )
                        for i in range(max(len(en_subs), len(final_subs)))
                    ],
                )
            else:
                if fn not in records_by_fp[fpl]["source_packages"]:
                    records_by_fp[fpl]["source_packages"].append(fn)

        if pkg_modified:
            out_path = os.path.join(OUT_COOKED, fn)
            sz = pkg.save_compressed(out_path, tail_align=0x10000)
            built_sizes[fn.lower()] = sz
            stats["packages_rebuilt"] += 1

    audit = dict(
        stats=stats,
        unique_subtitled_waves=len(records_by_fp),
        built_sizes=built_sizes,
        records=[records_by_fp[k] for k in sorted(records_by_fp)],
    )
    with open(os.path.join(REPORT_DIR, "subtitles_audit.json"), "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2)

    print(f"\n[OK] Rebuilt {stats['packages_rebuilt']}/{stats['packages_scanned']} PS3 voice subtitle packages!")
    print("  Stats:", json.dumps(stats, ensure_ascii=False))
    print(f"  Unique subtitled SoundNodeWaves: {len(records_by_fp)}")


if __name__ == "__main__":
    main()
