# -*- coding: utf-8 -*-
"""Inspect Alice 1 HD font format (.ritualfont) and PS3 binaries (ALICE_PPU.SELF / CGAME_PPU.SPRX / FGAME_PPU.SPRX)
plus check how Alice 2 GFx SWFs reference font names (via $Font aliases vs direct names)."""
import os
import io
import struct
import zipfile
from Crypto.Cipher import AES
from inspect_ue3_v690 import UE3Package690
from deep_analyze import extract_gfx_rawdata
from local_paths import get_env_path, get_ps3_pkg_key, repo_path

PKG_PATH = get_env_path("ALICE_DLC_PKG")
ALICE1_BIN = repo_path('work', 'ps3_game', 'PS3_GAME', 'USRDIR', 'ALICE1', 'BIN')
PS3_COOKED = repo_path('work', 'ps3_game', 'PS3_GAME', 'USRDIR', 'ALICEGAME', 'COOKEDPS3')


def inspect_ritualfonts():
    print("=== 1. ALICE 1 .ritualfont STRUCTURE ===")
    PS3_PKG_KEY = get_ps3_pkg_key()
    with open(PKG_PATH, "rb") as f:
        hdr = f.read(192)
        _, _, _, item_cnt, _, data_off, data_sz = struct.unpack(">IIIIQQQ", hdr[8:48])
        iv = hdr[0x70:0x80]
        aes = AES.new(PS3_PKG_KEY, AES.MODE_ECB)

        def read_dec(rel_off, length):
            blk0 = rel_off // 16
            skip = rel_off % 16
            nblks = (skip + length + 15) // 16
            f.seek(data_off + blk0 * 16)
            enc = f.read(nblks * 16)
            iv_int = int.from_bytes(iv, "big") + blk0
            out = bytearray(len(enc))
            for i in range(nblks):
                ks = aes.encrypt(((iv_int + i) & ((1 << 128) - 1)).to_bytes(16, "big"))
                o = i * 16
                chunk = enc[o:o + 16]
                for j, b in enumerate(chunk):
                    out[o + j] = b ^ ks[j]
            return bytes(out[skip:skip + length])

        toc = read_dec(0, min(data_sz, 262144))
        for i in range(item_cnt):
            no, ns, fo, fs, fl, _ = struct.unpack_from(">IIQQII", toc, i * 32)
            name = toc[no:no + ns].decode("utf-8", "replace")
            if name.endswith("pak0.pk3"):
                # Read central dir to find fonts/asrafel.ritualfont and fonts/verdana-14.ritualfont
                tail_len = min(fs, 65536)
                tail = read_dec(fo + fs - tail_len, tail_len)
                eocd = tail.rfind(b"PK\x05\x06")
                cd_sz, cd_off = struct.unpack_from("<II", tail, eocd + 12)
                cd = read_dec(fo + cd_off, cd_sz)
                pos = 0
                while pos < len(cd) and cd[pos:pos+4] == b"PK\x01\x02":
                    comp_m = struct.unpack_from("<H", cd, pos + 10)[0]
                    cs = struct.unpack_from("<I", cd, pos + 20)[0]
                    us = struct.unpack_from("<I", cd, pos + 24)[0]
                    fn_len, ex_len, cm_len = struct.unpack_from("<HHH", cd, pos + 28)
                    lho = struct.unpack_from("<I", cd, pos + 42)[0]
                    fn = cd[pos + 46:pos + 46 + fn_len].decode("latin1", "replace")
                    pos += 46 + fn_len + ex_len + cm_len
                    if fn in ("fonts/asrafel.ritualfont", "fonts/verdana-14.ritualfont", "fonts/asrafel-30.ritualfont"):
                        lh = read_dec(fo + lho, 30)
                        lfn, lex = struct.unpack_from("<HH", lh, 26)
                        cdata = read_dec(fo + lho + 30 + lfn + lex, cs)
                        import zlib
                        data = zlib.decompress(cdata, -15) if comp_m == 8 else cdata
                        print(f"\n--- {fn} ({len(data)}B) first 600 chars ---")
                        print(data[:600].decode("latin1", "replace"))
                        print("... last 300 chars ...")
                        print(data[-300:].decode("latin1", "replace"))

    print("\n=== 2. ALICE 1 PS3 BINARIES HEADER ===")
    for fn in sorted(os.listdir(ALICE1_BIN)):
        p = os.path.join(ALICE1_BIN, fn)
        b = open(p, "rb").read(64)
        print(f"  {fn:20s} sz={os.path.getsize(p):10d} magic={b[:16].hex()}")


def inspect_alice2_swf_font_refs():
    print("\n=== 3. ALICE 2 UI SWF FONT REFERENCES (ALICEENTRY.XXX) ===")
    pkg = UE3Package690(os.path.join(PS3_COOKED, "ALICEENTRY.XXX"))
    for e in pkg.exports:
        if pkg.ref_name(e["cls_ref"]) == "GFxMovieInfo":
            _, _, rbytes, _ = extract_gfx_rawdata(pkg, e)
            # Search for font names & $Font import names inside SWF
            hits = []
            for kw in (b"$ButtonFont", b"$TitleFont", b"$SmallFont", b"$NormalFont", b"$ContentFont", b"$ChalkFont",
                       b"RequiemFix", b"Arno Pro", b"High Tower Text", b"Jangly walk", b"Arno Pro Fix", b"fonts_en", b"gfxfontlib"):
                if kw in rbytes:
                    hits.append(kw.decode("ascii"))
            print(f"  {pkg.full_path(e):45s} sz={len(rbytes):7d} hits={hits}")


if __name__ == "__main__":
    inspect_ritualfonts()
    inspect_alice2_swf_font_refs()
