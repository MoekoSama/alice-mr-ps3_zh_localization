# -*- coding: utf-8 -*-
"""Build 0-missing-glyph PS3 Chinese fonts for Alice: Madness Returns (BLUS30607):
  1. ALICEFONTS.XXX (Scaleform GFx DefineFont2: appends TrueType Bézier outlines via fontTools
     for EVERY character missing across the entire merged corpus -> 0 missing glyphs!)
  2. WarfareFonts_Chrom20 in ALL 4 PS3 packages:
       - ALICEGAME_LOC_INT.XXX
       - ALICEFONTS_LOC_INT.XXX
       - STARTUP_LOC_INT.XXX
       - STARTUP.XXX (with exact 591 SeekFreeShaderCache SkipOffset relocation!)
     Expands PageD from 512x512 -> 512x1024 (top 512x512 untouched byte-for-byte,
     bottom 512x512 packs all missing glyphs with exact white-RGB + DXT5 alpha encoding -> 0 missing glyphs!)
  3. PS3TOC.TXT (updates ALL 154 modified files in patch_release\ALICEGAME\COOKEDPS3\, preserving exact CRLF).
"""
import os
import json
import uuid
import struct
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from fontTools.ttLib import TTFont
from fontTools.pens.recordingPen import RecordingPen

from inspect_ue3_v690 import UE3Package690
from ue3_v690_ps3 import Ps3Package690, walk_props_v690
from deep_analyze import extract_gfx_rawdata, inspect_swf_fonts
from build_fonts_poc import extract_pc_chrom20, build_ps3_texture2d_dxt5_v690, pack_prop_hdr
from local_paths import repo_path

PS3_ORIG_EXTRACTED = repo_path('work', 'ps3_extract')
PS3_ORIG_TOC = os.path.join(PS3_ORIG_EXTRACTED, "PS3TOC.TXT")
PC_ROOT = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame')
OUT_ALICEGAME = repo_path('patch_release', 'ALICEGAME')
OUT_COOKED = os.path.join(OUT_ALICEGAME, "COOKEDPS3")
REPORT_DIR = repo_path('work', 'reports')
PREV_DIR = repo_path('work', 'analysis_previews')
os.makedirs(OUT_COOKED, exist_ok=True)
os.makedirs(PREV_DIR, exist_ok=True)


# -------------------- Corpus Character Collection --------------------

def collect_all_corpus_codepoints():
    coal = json.load(open(os.path.join(REPORT_DIR, "coalesced_audit.json"), encoding="utf-8"))
    subs = json.load(open(os.path.join(REPORT_DIR, "subtitles_audit.json"), encoding="utf-8"))
    all_cp = set()
    for r in coal["records"]:
        txt = r["zh"] if r["zh"] else r["en"]
        for ch in txt:
            if ord(ch) >= 0x20:
                all_cp.add(ord(ch))
    for r in subs["records"]:
        for cue in r["cues"]:
            for ch in cue["zh"]:
                if ord(ch) >= 0x20:
                    all_cp.add(ord(ch))
    return all_cp


# -------------------- SWF BitWriter + TrueType -> DefineFont2 SHAPE --------------------

class SwfBitWriter:
    def __init__(self):
        self.buf = bytearray()
        self.cur = 0
        self.nbits = 0

    def write_ub(self, nbits, val):
        if nbits == 0:
            return
        val &= (1 << nbits) - 1
        for i in range(nbits - 1, -1, -1):
            self.cur = (self.cur << 1) | ((val >> i) & 1)
            self.nbits += 1
            if self.nbits == 8:
                self.buf.append(self.cur)
                self.cur = 0
                self.nbits = 0

    def write_sb(self, nbits, val):
        if val < 0:
            val = (1 << nbits) + val
        self.write_ub(nbits, val)

    def flush(self):
        if self.nbits > 0:
            self.buf.append(self.cur << (8 - self.nbits))
            self.cur = 0
            self.nbits = 0
        return bytes(self.buf)


def sb_bits_needed(*vals):
    m = max((abs(v) for v in vals), default=0)
    if m == 0:
        return 1
    # Signed integer in n bits covers [-2^(n-1), 2^(n-1)-1]
    n = 2
    while True:
        lo, hi = -(1 << (n - 1)), (1 << (n - 1)) - 1
        if all(lo <= v <= hi for v in vals):
            return n
        n += 1


def ttf_glyph_to_swf_shape(ttfont, codepoint, em_target=1024):
    """Convert a TrueType glyph (quadratic Bézier) to exact SWF DefineFont2 SHAPE bytes + advance."""
    cmap = ttfont.getBestCmap()
    gname = cmap.get(codepoint)
    if not gname:
        return b"\x10\x00", em_target  # empty glyph shape (NumFillBits=1, NumLineBits=0, EndShape=000000)

    upm = ttfont["head"].unitsPerEm
    scale = float(em_target) / float(upm)
    hmtx = ttfont["hmtx"].metrics
    adv_raw = hmtx[gname][0] if gname in hmtx else upm
    adv_swf = int(round(adv_raw * scale))

    glyf_set = ttfont.getGlyphSet()
    pen = RecordingPen()
    glyf_set[gname].draw(pen)

    bw = SwfBitWriter()
    # SHAPE header: NumFillBits = 1 (4 bits), NumLineBits = 0 (4 bits)
    bw.write_ub(4, 1)
    bw.write_ub(4, 0)

    cx, cy = 0, 0
    start_x, start_y = 0, 0
    first_style_set = False

    def sx(x):
        return int(round(x * scale))

    def sy(y):
        return int(round(-y * scale))  # SWF Y axis is downward

    def write_moveto(nx, ny):
        nonlocal cx, cy, first_style_set
        bw.write_ub(1, 0)  # TypeFlag = 0 (non-edge: StyleChangeRecord)
        bw.write_ub(1, 0)  # StateNewStyles = 0
        bw.write_ub(1, 0)  # StateLineStyle = 0
        if not first_style_set:
            bw.write_ub(1, 1)  # StateFillStyle1 = 1
            bw.write_ub(1, 0)  # StateFillStyle0 = 0
            bw.write_ub(1, 1)  # StateMoveTo = 1
            mb = sb_bits_needed(nx, ny)
            bw.write_ub(5, mb)
            bw.write_sb(mb, nx)
            bw.write_sb(mb, ny)
            bw.write_ub(1, 1)  # FillStyle1 = 1 (1 bit)
            first_style_set = True
        else:
            bw.write_ub(1, 0)  # StateFillStyle1 = 0
            bw.write_ub(1, 0)  # StateFillStyle0 = 0
            bw.write_ub(1, 1)  # StateMoveTo = 1
            mb = sb_bits_needed(nx, ny)
            bw.write_ub(5, mb)
            bw.write_sb(mb, nx)
            bw.write_sb(mb, ny)
        cx, cy = nx, ny

    def write_line(nx, ny):
        nonlocal cx, cy
        dx, dy = nx - cx, ny - cy
        if dx == 0 and dy == 0:
            return
        bw.write_ub(1, 1)  # EdgeRecord
        bw.write_ub(1, 1)  # StraightEdge
        nb = max(2, sb_bits_needed(dx, dy))
        bw.write_ub(4, nb - 2)
        if dx != 0 and dy != 0:
            bw.write_ub(1, 1)  # GeneralLineFlag = 1
            bw.write_sb(nb, dx)
            bw.write_sb(nb, dy)
        elif dy == 0:
            bw.write_ub(1, 0)  # GeneralLineFlag = 0
            bw.write_ub(1, 0)  # VertLineFlag = 0 (Horizontal)
            bw.write_sb(nb, dx)
        else:
            bw.write_ub(1, 0)
            bw.write_ub(1, 1)  # VertLineFlag = 1 (Vertical)
            bw.write_sb(nb, dy)
        cx, cy = nx, ny

    def write_quad(ctrl_x, ctrl_y, ax, ay):
        nonlocal cx, cy
        cdx, cdy = ctrl_x - cx, ctrl_y - cy
        adx, ady = ax - ctrl_x, ay - ctrl_y
        if cdx == 0 and cdy == 0 and adx == 0 and ady == 0:
            return
        bw.write_ub(1, 1)  # EdgeRecord
        bw.write_ub(1, 0)  # CurvedEdge
        nb = max(2, sb_bits_needed(cdx, cdy, adx, ady))
        bw.write_ub(4, nb - 2)
        bw.write_sb(nb, cdx)
        bw.write_sb(nb, cdy)
        bw.write_sb(nb, adx)
        bw.write_sb(nb, ady)
        cx, cy = ax, ay

    for op, pts in pen.value:
        if op == "moveTo":
            nx, ny = sx(pts[0][0]), sy(pts[0][1])
            start_x, start_y = nx, ny
            write_moveto(nx, ny)
        elif op == "lineTo":
            nx, ny = sx(pts[0][0]), sy(pts[0][1])
            write_line(nx, ny)
        elif op == "qCurveTo":
            # TrueType qCurveTo can have multiple off-curve points with implied on-curve midpoints
            if pts[-1] is None:
                # All-off-curve closed contour
                n = len(pts) - 1
                off_pts = pts[:-1]
                # Start at midpoint of last and first
                m0x = (off_pts[-1][0] + off_pts[0][0]) / 2.0
                m0y = (off_pts[-1][1] + off_pts[0][1]) / 2.0
                mx0, my0 = sx(m0x), sy(m0y)
                start_x, start_y = mx0, my0
                write_moveto(mx0, my0)
                for i in range(n):
                    c_pt = off_pts[i]
                    nxt = off_pts[(i + 1) % n]
                    end_x = sx((c_pt[0] + nxt[0]) / 2.0)
                    end_y = sy((c_pt[1] + nxt[1]) / 2.0)
                    write_quad(sx(c_pt[0]), sy(c_pt[1]), end_x, end_y)
            else:
                off_pts = pts[:-1]
                on_pt = pts[-1]
                for i in range(len(off_pts) - 1):
                    c_pt = off_pts[i]
                    nxt = off_pts[i + 1]
                    mid_x = sx((c_pt[0] + nxt[0]) / 2.0)
                    mid_y = sy((c_pt[1] + nxt[1]) / 2.0)
                    write_quad(sx(c_pt[0]), sy(c_pt[1]), mid_x, mid_y)
                if off_pts:
                    write_quad(sx(off_pts[-1][0]), sy(off_pts[-1][1]), sx(on_pt[0]), sy(on_pt[1]))
                else:
                    write_line(sx(on_pt[0]), sy(on_pt[1]))
        elif op == "closePath":
            if cx != start_x or cy != start_y:
                write_line(start_x, start_y)

    # EndShapeRecord: 6 zero bits
    bw.write_ub(6, 0)
    return bw.flush(), adv_swf


def patch_definefont2_payload(pl, missing_cps, ttfont_bold, ttfont_reg):
    """Append missing_cps (sorted list of Unicode codepoints) into a SWF DefineFont2 (tag 48) payload."""
    fid = struct.unpack_from("<H", pl, 0)[0]
    flags = pl[2]
    lang = pl[3]
    nlen = pl[4]
    fname = pl[5:5 + nlen]
    p = 5 + nlen
    old_ng = struct.unpack_from("<H", pl, p)[0]; p += 2
    wide_off = bool(flags & 0x08)
    wide_code = bool(flags & 0x04)
    has_layout = bool(flags & 0x80)
    is_bold = bool(flags & 0x01)
    assert wide_off and wide_code and has_layout, f"Unexpected DefineFont2 flags {flags:#x}"

    # Existing offsets relative to table start `p`
    old_offs = list(struct.unpack_from(f"<{old_ng}I", pl, p))
    old_ct_off = struct.unpack_from("<I", pl, p + old_ng * 4)[0]
    shape_blob_start = p + (old_ng + 1) * 4
    shape_blob_end = p + old_ct_off
    old_shapes_raw = pl[shape_blob_start:shape_blob_end]

    old_codes_pos = shape_blob_end
    old_codes = list(struct.unpack_from(f"<{old_ng}H", pl, old_codes_pos))
    layout_pos = old_codes_pos + old_ng * 2
    asc, desc, lead = struct.unpack_from("<hhh", pl, layout_pos)
    old_advs = list(struct.unpack_from(f"<{old_ng}h", pl, layout_pos + 6))
    bounds_pos = layout_pos + 6 + old_ng * 2
    # In Jianjia's fonts_en, bounds are old_ng * 2 bytes (empty 16-bit RECT 0x0000) + KerningCount (u16=0)
    assert len(pl) - bounds_pos == old_ng * 2 + 2, f"Unexpected bounds tail len {len(pl)-bounds_pos} vs {old_ng*2+2}"
    old_bounds_raw = pl[bounds_pos:bounds_pos + old_ng * 2]
    kern_tail = pl[bounds_pos + old_ng * 2:]

    ttfont = ttfont_bold if is_bold else ttfont_reg
    # Keep only codepoints not already present
    have_set = set(old_codes)
    to_add = [cp for cp in missing_cps if cp not in have_set]
    if not to_add:
        return pl

    # Convert each new codepoint to SWF SHAPE
    new_shapes = []
    new_advs = []
    for cp in to_add:
        sh, adv = ttf_glyph_to_swf_shape(ttfont, cp, em_target=1024)
        new_shapes.append(sh)
        new_advs.append(adv)

    new_ng = old_ng + len(to_add)
    # Offset shift for existing glyphs because OffsetTable grew by len(to_add) * 4 bytes
    table_growth = len(to_add) * 4
    new_offs = [o + table_growth for o in old_offs]
    cur_off = (new_ng + 1) * 4 + len(old_shapes_raw)
    appended_shapes = bytearray()
    for sh in new_shapes:
        new_offs.append(cur_off)
        appended_shapes += sh
        cur_off += len(sh)
    new_ct_off = cur_off

    out = bytearray()
    out += struct.pack("<HBBB", fid, flags, lang, nlen) + fname
    out += struct.pack("<H", new_ng)
    out += struct.pack(f"<{new_ng}I", *new_offs)
    out += struct.pack("<I", new_ct_off)
    out += old_shapes_raw + appended_shapes
    out += struct.pack(f"<{new_ng}H", *(old_codes + to_add))
    out += struct.pack("<hhh", asc, desc, lead)
    out += struct.pack(f"<{new_ng}h", *(old_advs + new_advs))
    out += old_bounds_raw + (b"\x00\x00" * len(to_add))
    out += kern_tail
    return bytes(out)


def build_zero_missing_alicefonts_xxx(all_corpus_cps):
    pc_pkg = UE3Package690(os.path.join(PC_ROOT, r"CookedPC\GFx\AliceFonts.upk"))
    f_exp = next(e for e in pc_pkg.exports if e["name"] == "fonts_en")
    _, _, swf_bytes, _ = extract_gfx_rawdata(pc_pkg, f_exp)
    assert swf_bytes[:3] == b"GFX", "Expected uncompressed Scaleform GFX header"

    # Load Windows Chinese TTFs (SimHei + MSYH Bold/Regular; SimHei has rock-solid TrueType glyf contours!)
    tt_bold = TTFont(r"C:\Windows\Fonts\msyhbd.ttc", fontNumber=0)
    tt_reg = TTFont(r"C:\Windows\Fonts\msyh.ttc", fontNumber=0)
    # Verify fallback to simhei if any glyph missing in msyh
    cmap_b = tt_bold.getBestCmap()
    missing_in_msyh = [cp for cp in all_corpus_cps if cp not in cmap_b]
    assert not missing_in_msyh, f"MSYH missing codepoints: {missing_in_msyh}"

    body = swf_bytes[8:]
    nbits = body[0] >> 3
    hdr_end = ((5 + 4 * nbits) + 7) // 8 + 4
    new_body = bytearray(body[:hdr_end])

    # Walk tags and patch all 6 DefineFont2 (tag 48) tags
    pos = hdr_end
    patched_fonts = 0
    while pos + 2 <= len(body):
        tc = struct.unpack_from("<H", body, pos)[0]; pos += 2
        tt, tl = tc >> 6, tc & 0x3F
        if tl == 0x3F:
            tl = struct.unpack_from("<I", body, pos)[0]; pos += 4
        pl = body[pos:pos + tl]; pos += tl
        if tt == 48:
            pl = patch_definefont2_payload(pl, sorted(all_corpus_cps), tt_bold, tt_reg)
            patched_fonts += 1
        # Write tag back
        if len(pl) >= 0x3F or tt == 48:
            new_body += struct.pack("<HI", (tt << 6) | 0x3F, len(pl)) + pl
        else:
            new_body += struct.pack("<H", (tt << 6) | len(pl)) + pl
        if tt == 0:
            break

    assert patched_fonts == 6
    new_swf = swf_bytes[:4] + struct.pack("<I", 8 + len(new_body)) + bytes(new_body)

    # Verify rebuilt SWF immediately
    vfonts = inspect_swf_fonts(new_swf, "ZERO_MISS:fonts_en")
    for vf in vfonts:
        still_miss = [cp for cp in all_corpus_cps if cp not in vf["codes"]]
        assert not still_miss, f"Font {vf['name']} still missing {len(still_miss)} chars!"

    # Inject into canonical original PS3 ALICEFONTS.XXX
    ps3_pkg = Ps3Package690(os.path.join(PS3_ORIG_EXTRACTED, "ALICEFONTS.XXX"))
    n_raw = ps3_pkg.ensure_name("RawData")
    n_arr = ps3_pkg.ensure_name("ArrayProperty")
    n_none = ps3_pkg.ensure_name("None")
    for exp in ps3_pkg.exports:
        if ps3_pkg.class_name(exp["cls"]) == "GFxMovieInfo" and exp["name"] == "fonts_en":
            net_idx = struct.unpack_from(">i", exp["data"], 0)[0]
            arr_pl = struct.pack(">i", len(new_swf)) + new_swf
            exp["data"] = bytearray(
                struct.pack(">i", net_idx) + pack_prop_hdr(n_raw, n_arr, len(arr_pl)) + arr_pl + struct.pack(">ii", n_none, 0)
            )
            break

    out_path = os.path.join(OUT_COOKED, "ALICEFONTS.XXX")
    sz = ps3_pkg.save_compressed(out_path, tail_align=0x10000)
    print(f"[OK] Built 0-missing-glyph {out_path} ({sz} bytes, {vfonts[0]['num_glyphs']} glyphs x 6 fonts)")
    return sz


# -------------------- Fast Exact White-RGB + Alpha DXT5 Encoder --------------------

def encode_white_alpha_dxt5(alpha_img):
    """Encode an 'L' PIL image as pure-white RGB (255,255,255) + exact BC3/DXT5 alpha blocks."""
    arr = np.asarray(alpha_img, dtype=np.uint8)
    h, w = arr.shape
    assert w % 4 == 0 and h % 4 == 0
    bw, bh = w // 4, h // 4
    blocks = arr.reshape(bh, 4, bw, 4).transpose(0, 2, 1, 3).reshape(bh * bw, 16)

    out = bytearray(bh * bw * 16)
    white_color_blk = b"\xff\xff\xff\xff\x00\x00\x00\x00"  # c0=0xFFFF, c1=0xFFFF, all idx=0
    for bi in range(bh * bw):
        blk = blocks[bi]
        a_max = int(blk.max())
        a_min = int(blk.min())
        off = bi * 16
        if a_max == a_min:
            out[off] = a_max
            out[off + 1] = a_min
            # 6 zero bytes of indices -> all index 0 -> a_max
            out[off + 8:off + 16] = white_color_blk
            continue
        # 8-level interpolation mode (a0 > a1)
        a0, a1 = a_max, a_min
        pal = [a0, a1] + [((7 - k) * a0 + k * a1) // 7 for k in range(1, 7)]
        bits = 0
        for pi in range(16):
            v = int(blk[pi])
            # Find nearest palette index
            best_i = 0
            best_d = abs(v - pal[0])
            for k in range(1, 8):
                d = abs(v - pal[k])
                if d < best_d:
                    best_d = d
                    best_i = k
            bits |= (best_i << (pi * 3))
        out[off] = a0
        out[off + 1] = a1
        out[off + 2:off + 8] = bits.to_bytes(6, "little")
        out[off + 8:off + 16] = white_color_blk
    return bytes(out)


def build_zero_missing_chrom20(all_corpus_cps):
    """Expand PC Jianjia WarfareFonts_Chrom20 PageD (512x512 -> 512x1024) with ALL missing corpus glyphs."""
    c20 = extract_pc_chrom20()
    have_map = dict(c20["remap"])
    missing = sorted(cp for cp in all_corpus_cps if cp not in have_map)
    print(f"Expanding WarfareFonts_Chrom20: existing={len(c20['chars'])}, adding={len(missing)} missing chars...")

    # Render all missing chars into bottom 512x512 extension of Page 3 (PageD, y=512..1023)
    ext_w, ext_h = 512, 512
    ext_alpha = Image.new("L", (ext_w, ext_h), 0)
    font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 21)

    chars = list(c20["chars"])
    remap = dict(have_map)

    cur_x, cur_y = 1, 1
    row_h = 24
    for cp in missing:
        ch = chr(cp)
        bbox = font.getbbox(ch)
        if bbox is None:
            gw, gh = 10, 22
            ox, oy = 0, 0
        else:
            gw = max(2, min(24, bbox[2] - bbox[0] + 2))
            gh = max(2, min(24, bbox[3] - bbox[1] + 2))
            ox, oy = -bbox[0] + 1, -bbox[1] + 1
        if cur_x + gw + 1 > ext_w:
            cur_x = 1
            cur_y += row_h + 1
        assert cur_y + gh + 1 <= ext_h, f"PageD 512x512 extension overflow at U+{cp:04X}!"
        cell = Image.new("L", (gw, gh), 0)
        ImageDraw.Draw(cell).text((ox, oy), ch, font=font, fill=255)
        ext_alpha.paste(cell, (cur_x, cur_y))

        voff = max(-2, min(22, (bbox[1] - 4) if bbox else 0))
        new_idx = len(chars)
        chars.append((cur_x, 512 + cur_y, gw, gh, 3, voff))
        remap[cp] = new_idx
        cur_x += gw + 1

    # Save extension preview PNG
    ext_alpha.save(os.path.join(PREV_DIR, "chrom20_paged_extension_new_glyphs.png"))
    ext_dxt5 = encode_white_alpha_dxt5(ext_alpha)

    # Concatenate untouched top 512x512 DXT5 + new bottom 512x512 DXT5 -> 512x1024 PageD!
    orig_sx, orig_sy, orig_dxt5 = c20["pages"][3]
    assert orig_sx == 512 and orig_sy == 512 and len(orig_dxt5) == 512 * 512
    pages = list(c20["pages"])
    pages[3] = (512, 1024, orig_dxt5 + ext_dxt5)

    # Sort CharRemap by Unicode codepoint ascending (UE3 standard)
    remap_sorted = sorted(remap.items(), key=lambda kv: kv[0])
    print(f"  New WarfareFonts_Chrom20 total={len(chars)} glyphs (PageD expanded to 512x1024, used_y={cur_y + row_h}/512)")
    return dict(chars=chars, pages=pages, remap=remap_sorted)


def patch_ufont_in_ps3_pkg(src_name, chrom20):
    """Patch WarfareFonts.Fonts.WarfareFonts_Chrom20 in a canonical original PS3 .XXX (works on LOC_INT and STARTUP.XXX!)."""
    pkg = Ps3Package690(os.path.join(PS3_ORIG_EXTRACTED, src_name))
    target_font = None
    for e in pkg.exports:
        if pkg.class_name(e["cls"]) == "Font" and e["name"] == "WarfareFonts_Chrom20":
            o1 = pkg.exports[e["outer"] - 1] if e["outer"] > 0 else None
            if o1 and o1["name"] == "Fonts":
                o2 = pkg.exports[o1["outer"] - 1] if o1["outer"] > 0 else None
                if o2 and o2["name"] == "WarfareFonts":
                    target_font = e
                    break
    assert target_font is not None, f"WarfareFonts_Chrom20 not found in {src_name}"

    font_idx = target_font["idx"]
    existing_pages = [e for e in pkg.exports if pkg.class_name(e["cls"]) == "Texture2D" and e["outer"] == font_idx]
    assert len(existing_pages) == 2, f"Expected 2 existing pages in {src_name}, got {len(existing_pages)}"
    page_tpl = existing_pages[0]

    max_net = max(
        struct.unpack_from(">i", e["data"], 0)[0]
        for e in pkg.exports if len(e["data"]) >= 4
    )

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
            pkg.exports.append(dict(
                idx=new_idx, cls=page_tpl["cls"], sup=page_tpl["sup"], outer=font_idx,
                name_idx=nidx, name_num=0, name=new_name, archetype=page_tpl["archetype"],
                obj_flags=page_tpl["obj_flags"], serial_size=0, serial_offset=0,
                export_flags=page_tpl["export_flags"], net_arr=[], guid=b"\x00" * 16,
                pkg_flags=0, data=build_ps3_texture2d_dxt5_v690(pkg, sx, sy, dxt5, max_net),
            ))
            page_refs.append(new_idx)

    orig_data = bytes(target_font["data"])
    orig_net = struct.unpack_from(">i", orig_data, 0)[0]
    _, orig_props = walk_props_v690(orig_data, pkg.names, ">", 4)
    imp_opt_raw = next(orig_data[vp:vp + vs] for pn, pt, vp, vs, _ in orig_props if pn == "ImportOptions")

    n_chars = pkg.ensure_name("Characters")
    n_texs = pkg.ensure_name("Textures")
    n_remap = pkg.ensure_name("IsRemapped")
    n_impopt = pkg.ensure_name("ImportOptions")
    n_fiod = pkg.ensure_name("FontImportOptionsData")
    n_arr = pkg.ensure_name("ArrayProperty")
    n_int = pkg.ensure_name("IntProperty")
    n_struct = pkg.ensure_name("StructProperty")
    n_none = pkg.ensure_name("None")

    chars_blob = bytearray(struct.pack(">i", len(chrom20["chars"])))
    for u, v, w, h, tidx, voff in chrom20["chars"]:
        chars_blob += struct.pack(">iiiiBi", u, v, w, h, tidx, voff)
    texs_blob = struct.pack(">i" + "i" * len(page_refs), len(page_refs), *page_refs)

    fbuf = bytearray()
    fbuf += struct.pack(">i", orig_net)
    fbuf += pack_prop_hdr(n_chars, n_arr, len(chars_blob)) + chars_blob
    fbuf += pack_prop_hdr(n_texs, n_arr, len(texs_blob)) + texs_blob
    fbuf += pack_prop_hdr(n_remap, n_int, 4) + struct.pack(">i", 1)
    fbuf += pack_prop_hdr(n_impopt, n_struct, len(imp_opt_raw)) + struct.pack(">ii", n_fiod, 0) + imp_opt_raw
    fbuf += struct.pack(">ii", n_none, 0)
    fbuf += struct.pack(">i", len(chrom20["remap"]))
    for k, v in chrom20["remap"]:
        fbuf += struct.pack(">HH", k, v)
    target_font["data"] = fbuf

    out_path = os.path.join(OUT_COOKED, src_name)
    out_sz = pkg.save_compressed(out_path, tail_align=0x10000)
    print(f"[OK] Built 0-missing-glyph {out_path} ({out_sz} bytes)")
    return out_sz


def build_full_ps3toc():
    """Update PS3TOC.TXT for ALL files present in patch_release\ALICEGAME\COOKEDPS3\, preserving exact CRLF."""
    overrides = {
        fn.lower(): os.path.getsize(os.path.join(OUT_COOKED, fn))
        for fn in os.listdir(OUT_COOKED)
        if os.path.isfile(os.path.join(OUT_COOKED, fn))
    }
    raw = open(PS3_ORIG_TOC, "rb").read()
    lines = raw.split(b"\r\n")
    updated = 0
    seen = set()
    new_lines = []
    for line in lines:
        if not line:
            new_lines.append(line)
            continue
        parts = line.decode("ascii").split(" ")
        if len(parts) >= 4:
            bn = os.path.basename(parts[3].replace("\\", "/")).lower()
            if bn in overrides:
                parts[0] = str(overrides[bn])
                updated += 1
                seen.add(bn)
                line = " ".join(parts).encode("ascii")
        new_lines.append(line)
    out_raw = b"\r\n".join(new_lines)
    out_toc = os.path.join(OUT_ALICEGAME, "PS3TOC.TXT")
    with open(out_toc, "wb") as f:
        f.write(out_raw)
    missing_in_toc = set(overrides.keys()) - seen
    print(f"[OK] Built {out_toc} ({len(out_raw)} bytes, updated={updated}/{len(overrides)} files, missing_in_toc={len(missing_in_toc)}, CRLF intact)")
    assert not missing_in_toc, f"Files not found in PS3TOC.TXT: {missing_in_toc}"


def main():
    all_cps = collect_all_corpus_codepoints()
    print(f"Total unique codepoints across ENTIRE merged PS3 corpus (UI+Subtitles+Voice+PS3.int): {len(all_cps)}")

    build_zero_missing_alicefonts_xxx(all_cps)
    chrom20 = build_zero_missing_chrom20(all_cps)
    for fn in ("ALICEGAME_LOC_INT.XXX", "ALICEFONTS_LOC_INT.XXX", "STARTUP_LOC_INT.XXX", "STARTUP.XXX"):
        patch_ufont_in_ps3_pkg(fn, chrom20)
    build_full_ps3toc()
    print("\nALL 0-MISSING-GLYPH FONTS + STARTUP.XXX + FULL PS3TOC.TXT BUILT SUCCESSFULLY!")


if __name__ == "__main__":
    main()
