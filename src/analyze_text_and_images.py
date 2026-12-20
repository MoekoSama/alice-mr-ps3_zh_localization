# -*- coding: utf-8 -*-
"""Full audit of PS3 vs PC SoundNodeWave subtitles (all 164 PS3 _LOC_INT.XXX)
and localized Texture2D / GFxMovieInfo inventory for extraction/repack analysis."""
import os
import struct
from collections import Counter
from inspect_ue3_v690 import UE3Package690, read_fstr
from ue3_v690_ps3 import walk_props_v690
from local_paths import repo_path

PS3_COOKED = repo_path('work', 'ps3_game', 'PS3_GAME', 'USRDIR', 'ALICEGAME', 'COOKEDPS3')
PC_COOKED = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame', 'CookedPC')


def collect_pc_subtitles():
    by_full = {}
    by_name = {}
    for root, _, files in os.walk(PC_COOKED):
        for fn in files:
            if not fn.lower().endswith("_loc_int.upk") or fn.lower() == "alicegame_loc_int.upk":
                continue
            pkg = UE3Package690(os.path.join(root, fn))
            for exp in pkg.exports:
                if pkg.ref_name(exp["cls_ref"]) != "SoundNodeWave":
                    continue
                raw = pkg.virt[exp["serial_offset"]:exp["serial_offset"] + exp["serial_size"]]
                _, props = walk_props_v690(raw, pkg.names, "<", 4)
                for pname, ptype, vpos, vsz, extra in props:
                    if pname == "Subtitles":
                        cnt = struct.unpack_from("<i", raw, vpos)[0]
                        sp = vpos + 4
                        subs = []
                        for _ in range(cnt):
                            sp, sprops = walk_props_v690(raw, pkg.names, "<", sp)
                            txt = ""
                            tm = 0.0
                            for spn, spt, svp, svs, sex in sprops:
                                if spn == "Text" and spt == "StrProperty":
                                    txt, _ = read_fstr(raw, svp, "<")
                                elif spn == "Time" and spt == "FloatProperty":
                                    tm = struct.unpack_from("<f", raw, svp)[0]
                            subs.append((txt, tm))
                        if subs:
                            fp = pkg.full_path(exp)
                            by_full[fp.lower()] = subs
                            by_name[exp["name"].lower()] = subs
    return by_full, by_name


def audit_ps3_loc_int():
    pc_full, pc_name = collect_pc_subtitles()
    print(f"PC Jianjia SoundNodeWave unique full_paths={len(pc_full)}, names={len(pc_name)}")

    ps3_snw_total = 0
    ps3_snw_with_subs = 0
    matched_full = 0
    matched_name = 0
    unmatched = []
    ps3_unique_sub_waves = set()
    ps3_matched_unique = set()
    ps3_unmatched_unique = {}

    for fn in sorted(os.listdir(PS3_COOKED)):
        if not fn.lower().endswith("_loc_int.xxx"):
            continue
        if fn.lower() in ("alicegame_loc_int.xxx", "alicefonts_loc_int.xxx", "startup_loc_int.xxx",
                          "aliceentry_loc_int.xxx", "aliceentrymanual_loc_int.xxx"):
            continue
        pkg = UE3Package690(os.path.join(PS3_COOKED, fn))
        for exp in pkg.exports:
            if pkg.ref_name(exp["cls_ref"]) != "SoundNodeWave":
                continue
            ps3_snw_total += 1
            raw = pkg.virt[exp["serial_offset"]:exp["serial_offset"] + exp["serial_size"]]
            _, props = walk_props_v690(raw, pkg.names, ">", 4)
            subs = []
            for pname, ptype, vpos, vsz, extra in props:
                if pname == "Subtitles":
                    cnt = struct.unpack_from(">i", raw, vpos)[0]
                    sp = vpos + 4
                    for _ in range(cnt):
                        sp, sprops = walk_props_v690(raw, pkg.names, ">", sp)
                        txt = ""
                        for spn, spt, svp, svs, sex in sprops:
                            if spn == "Text" and spt == "StrProperty":
                                txt, _ = read_fstr(raw, svp, ">")
                        if txt.strip():
                            subs.append(txt)
            if not subs:
                continue
            ps3_snw_with_subs += 1
            fp = pkg.full_path(exp).lower()
            nm = exp["name"].lower()
            ps3_unique_sub_waves.add(fp)
            if fp in pc_full:
                matched_full += 1
                ps3_matched_unique.add(fp)
            elif nm in pc_name:
                matched_name += 1
                ps3_matched_unique.add(fp)
            else:
                unmatched.append((fn, fp, subs[0][:60]))
                ps3_unmatched_unique[fp] = (fn, subs[0][:80])

    print(f"\n=== PS3 _LOC_INT.XXX SoundNodeWave MATCH AUDIT ===")
    print(f"  Total SoundNodeWave exports across PS3 _LOC_INT.XXX: {ps3_snw_total}")
    print(f"  With non-empty English Subtitles:                    {ps3_snw_with_subs}")
    print(f"  Matched PC Jianjia (exact full_path):                {matched_full}")
    print(f"  Matched PC Jianjia (object name fallback):           {matched_name}")
    print(f"  Unmatched export instances:                          {len(unmatched)}")
    print(f"  Unique subtitle SoundNodeWaves on PS3:               {len(ps3_unique_sub_waves)}")
    print(f"  Unique matched ({len(ps3_matched_unique)}/{len(ps3_unique_sub_waves)} = {100.0*len(ps3_matched_unique)/max(1,len(ps3_unique_sub_waves)):.2f}%)")
    print(f"  Unique unmatched ({len(ps3_unmatched_unique)}):")
    for k, (fn, sample) in sorted(ps3_unmatched_unique.items())[:25]:
        print(f"    {k:45s} [{fn}] {sample!r}")


if __name__ == "__main__":
    audit_ps3_loc_int()
