# -*- coding: utf-8 -*-
"""Extract all files from original UP0006-BLUS30607_00-ALICE1FULLGAME00.pkg to work/alice1_dlc_orig
and inspect its layout, flags, PARAM.SFO, and PK3 font/UI files."""
import os
import struct
import zipfile
from Crypto.Cipher import AES
from local_paths import get_env_path, get_ps3_pkg_key, repo_path

PKG_PATH = get_env_path("ALICE_DLC_PKG")
OUT_DIR = repo_path('work', 'alice1_dlc_orig')
PS3_PKG_KEY = get_ps3_pkg_key()


def decrypt_ctr_range(f, data_off, iv_bytes, rel_off, length):
    aes = AES.new(PS3_PKG_KEY, AES.MODE_ECB)
    blk0 = rel_off // 16
    skip = rel_off % 16
    nblks = (skip + length + 15) // 16
    f.seek(data_off + blk0 * 16)
    enc = f.read(nblks * 16)
    iv_int = int.from_bytes(iv_bytes, "big") + blk0
    # Use AES-CTR mode directly for speed!
    from Crypto.Util import Counter
    ctr = Counter.new(128, initial_value=iv_int)
    dec = AES.new(PS3_PKG_KEY, AES.MODE_CTR, counter=ctr).decrypt(enc)
    return dec[skip:skip + length]


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(PKG_PATH, "rb") as f:
        hdr = f.read(0xC0)
        magic, rev, ptype = struct.unpack_from(">4sHH", hdr, 0)
        meta_off, meta_cnt, meta_sz, item_cnt = struct.unpack_from(">4I", hdr, 8)
        tot_sz, data_off, data_sz = struct.unpack_from(">3Q", hdr, 0x18)
        content_id = hdr[0x30:0x54].rstrip(b"\x00").decode("ascii")
        qa_digest = hdr[0x60:0x70]
        iv = hdr[0x70:0x80]
        print(f"PKG: magic={magic} rev={rev:#06x} ptype={ptype:#06x} cid={content_id}")
        print(f"  meta_off={meta_off:#x} meta_cnt={meta_cnt} meta_sz={meta_sz:#x}")
        print(f"  item_cnt={item_cnt} tot_sz={tot_sz} data_off={data_off:#x} data_sz={data_sz:#x}")
        print(f"  qa_digest={qa_digest.hex()}")

        # Print metadata blocks
        f.seek(meta_off)
        mbuf = f.read(meta_sz)
        pos = 0
        for _ in range(meta_cnt):
            bid, bsz = struct.unpack_from(">II", mbuf, pos)
            bval = mbuf[pos + 8:pos + 8 + bsz]
            print(f"  META id={bid:#x} sz={bsz} val={bval.hex()}")
            pos += 8 + bsz

        tbl = decrypt_ctr_range(f, data_off, iv, 0, item_cnt * 32)
        items = []
        for i in range(item_cnt):
            no, ns, fo, fs, fl, _ = struct.unpack_from(">IIQQII", tbl, i * 32)
            name = decrypt_ctr_range(f, data_off, iv, no, ns).decode("utf-8")
            items.append((name, fo, fs, fl))
            print(f"  [{i:2d}] fl={fl:#010x} sz={fs:10d} {name}")

        # Extract all entries
        for name, fo, fs, fl in items:
            dst = os.path.join(OUT_DIR, name.replace("/", os.sep))
            if (fl & 0xFF) == 4:
                os.makedirs(dst, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if not (os.path.exists(dst) and os.path.getsize(dst) == fs):
                    # Stream in 8MB chunks
                    from Crypto.Util import Counter
                    with open(dst, "wb") as out_f:
                        rem = fs
                        cur_rel = fo
                        while rem > 0:
                            take = min(8 << 20, rem)
                            assert cur_rel % 16 == 0
                            aligned = ((take + 15) // 16) * 16
                            f.seek(data_off + cur_rel)
                            enc = f.read(aligned)
                            iv_int = int.from_bytes(iv, "big") + (cur_rel // 16)
                            ctr = Counter.new(128, initial_value=iv_int)
                            dec = AES.new(PS3_PKG_KEY, AES.MODE_CTR, counter=ctr).decrypt(enc)
                            out_f.write(dec[:take])
                            rem -= take
                            cur_rel += aligned
        print("Extraction complete!")

        # Check all .pk3 files and list fonts/*, shaders/*, ui/*, etc.
        for r, _, fs_list in os.walk(OUT_DIR):
            for fn in sorted(fs_list):
                if fn.lower().endswith(".pk3"):
                    p = os.path.join(r, fn)
                    with zipfile.ZipFile(p, "r") as zf:
                        names = zf.namelist()
                        fonts = [n for n in names if "font" in n.lower()]
                        shaders = [n for n in names if n.lower().startswith("scripts/") and n.lower().endswith(".shader")]
                        print(f"\nPK3 {fn}: {len(names)} files | fonts={len(fonts)} | shaders={len(shaders)}")
                        for x in sorted(fonts):
                            print("   font:", x, zf.getinfo(x).file_size)


if __name__ == "__main__":
    main()
