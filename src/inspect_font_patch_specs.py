# -*- coding: utf-8 -*-
"""Inspect exact missing chars after Coalesced + 164-package subtitle builds,
plus WarfareFonts_Chrom20 DXT5 color/alpha metrics and fonts_en DefineFont2 header layout."""
import os
import json
import struct
from inspect_ue3_v690 import UE3Package690
from ue3_v690_ps3 import walk_props_v690
from deep_analyze import extract_gfx_rawdata, inspect_swf_fonts
from build_fonts_poc import extract_pc_chrom20
from verify_fonts_poc import decode_dxt5_rgba
from local_paths import repo_path

PC_ROOT = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame')
REPORT_DIR = repo_path('work', 'reports')


def main():
    coal = json.load(open(os.path.join(REPORT_DIR, "coalesced_audit.json"), encoding="utf-8"))
    subs = json.load(open(os.path.join(REPORT_DIR, "subtitles_audit.json"), encoding="utf-8"))

    # Collect required chars for GFx (GFxUI.int, AliceGame.int, PS3.int) and UFont (Subtitles.int + voice + AliceGame.int + GFxUI.int)
    gfx_need = set()
    sub_need = set()
    all_need = set()
    for r in coal["records"]:
        txt = r["zh"] if r["zh"] else r["en"]
        bn = r["source_file"].lower()
        for ch in txt:
            if ord(ch) >= 0x20:
                all_need.add(ord(ch))
                if bn in ("gfxui.int", "alicegame.int", "ps3.int"):
                    gfx_need.add(ord(ch))
                if bn in ("subtitles.int", "alicegame.int"):
                    sub_need.add(ord(ch))
    for r in subs["records"]:
        for cue in r["cues"]:
            for ch in cue["zh"]:
                if ord(ch) >= 0x20:
                    sub_need.add(ord(ch))
                    all_need.add(ord(ch))

    # Load existing GFx fonts_en glyphs
    pc_fonts = UE3Package690(os.path.join(PC_ROOT, r"CookedPC\GFx\AliceFonts.upk"))
    f_exp = next(e for e in pc_fonts.exports if e["name"] == "fonts_en")
    _, _, swf_bytes, _ = extract_gfx_rawdata(pc_fonts, f_exp)
    swf_fonts = inspect_swf_fonts(swf_bytes, "PC:fonts_en")
    gfx_have = swf_fonts[0]["codes"]

    # Load existing Chrom20 glyphs
    c20 = extract_pc_chrom20()
    uf_have = set(k for k, _ in c20["remap"])

    gfx_miss = sorted(c for c in gfx_need if c not in gfx_have)
    sub_miss = sorted(c for c in sub_need if c not in uf_have)
    all_miss_uf = sorted(c for c in all_need if c not in uf_have)

    print(f"\n=== EXACT MISSING CHARS (FINAL MERGED CORPUS) ===")
    print(f"  GFx UI need={len(gfx_need)}, missing={len(gfx_miss)}: {''.join(chr(c) for c in gfx_miss)}")
    print(f"  UFont Subtitles+AliceGame need={len(sub_need)}, missing={len(sub_miss)}: {''.join(chr(c) for c in sub_miss)}")
    print(f"  UFont ALL-CORPUS need={len(all_need)}, missing={len(all_miss_uf)}: {''.join(chr(c) for c in all_miss_uf[:80])}...")

    # Check Chrom20 glyph size & RGB/Alpha encoding on Page 0
    sx, sy, pix = c20["pages"][0]
    img = decode_dxt5_rgba(pix, sx, sy)
    remap_d = dict(c20["remap"])
    for ch in ("爱", "丽", "丝", "的", "国"):
        ci = remap_d[ord(ch)]
        u, v, w, h, tidx, voff = c20["chars"][ci]
        if tidx == 0:
            crop = img.crop((u, v, u + w, v + h))
            # Check RGB values where alpha > 128 and alpha == 0
            rgbs_hi = set()
            rgbs_lo = set()
            for y in range(h):
                for x in range(w):
                    r_, g_, b_, a_ = crop.getpixel((x, y))
                    if a_ > 200: rgbs_hi.add((r_, g_, b_))
                    elif a_ < 10: rgbs_lo.add((r_, g_, b_))
            print(f"  Chrom20 '{ch}': u={u} v={v} w={w} h={h} voff={voff} hi_rgb={list(rgbs_hi)[:3]} lo_rgb={list(rgbs_lo)[:3]}")

    # Check DefineFont2 layout fields (ascent, descent, leading, bounds, kerning) in fonts_en
    body = swf_bytes[8:]
    nbits = body[0] >> 3
    pos = ((5 + 4 * nbits) + 7) // 8 + 4
    while pos + 2 <= len(body):
        tc = struct.unpack_from("<H", body, pos)[0]; pos += 2
        tt, tl = tc >> 6, tc & 0x3F
        if tl == 0x3F:
            tl = struct.unpack_from("<I", body, pos)[0]; pos += 4
        pl = body[pos:pos + tl]; pos += tl
        if tt == 48:
            fid = struct.unpack_from("<H", pl, 0)[0]
            fl = pl[2]; lang = pl[3]; nl = pl[4]
            fn = pl[5:5 + nl].decode("utf-8", "replace")
            p = 5 + nl
            ng = struct.unpack_from("<H", pl, p)[0]; p += 2
            wide_off = bool(fl & 0x08)
            wide_code = bool(fl & 0x04)
            has_layout = bool(fl & 0x80)
            ct_off = struct.unpack_from("<I" if wide_off else "<H", pl, p + ng * (4 if wide_off else 2))[0]
            layout_start = p + ct_off + ng * (2 if wide_code else 1)
            if has_layout:
                asc, desc, lead = struct.unpack_from("<hhh", pl, layout_start)
                adv_start = layout_start + 6
                advs = struct.unpack_from(f"<{ng}h", pl, adv_start)
                bounds_start = adv_start + ng * 2
                # Peek last 4 bytes for KerningCount
                print(f"  DF2 id={fid:2d} '{fn:16s}' flags={fl:#x} ng={ng} asc={asc} desc={desc} lead={lead} adv_sample={advs[0]},{advs[50]},{advs[-1]} rem_after_adv={len(pl)-bounds_start}")


if __name__ == "__main__":
    main()
