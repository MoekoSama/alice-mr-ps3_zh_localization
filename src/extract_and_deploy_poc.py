# -*- coding: utf-8 -*-
"""Extract decrypted PS3 Joliet ISO to <REPO_ROOT>\work\ps3_game and deploy font PoC."""
import os
import shutil
import struct
import time
from local_paths import get_env_path, repo_path

ISO_PATH = get_env_path("ALICE_PS3_ISO")
GAME_OUT = repo_path('work', 'ps3_game')
POC_ROOT = repo_path('work', 'font_poc')


def extract_iso():
    t0 = time.time()
    os.makedirs(GAME_OUT, exist_ok=True)
    with open(ISO_PATH, "rb") as f:
        f.seek(17 * 2048)
        vd = f.read(2048)
        assert vd[0] == 2 and vd[1:6] == b"CD001", "Joliet SVD not found at sector 17"
        root_rec = vd[156:190]
        root_lba = struct.unpack("<I", root_rec[2:6])[0]
        root_len = struct.unpack("<I", root_rec[10:14])[0]
        files = []

        iso_size = os.path.getsize(ISO_PATH)
        visited_dirs = set()

        def walk(lba, dlen, prefix):
            if (lba, dlen) in visited_dirs:
                return
            visited_dirs.add((lba, dlen))
            byte_off = lba * 2048
            if byte_off >= iso_size or dlen <= 0:
                return
            f.seek(byte_off)
            data = f.read(min(dlen, iso_size - byte_off))
            pos = 0
            while pos < len(data):
                rlen = data[pos]
                if rlen == 0:
                    ns = ((pos // 2048) + 1) * 2048
                    if ns <= pos or ns >= len(data):
                        break
                    pos = ns
                    continue
                if pos + rlen > len(data) or rlen < 34:
                    break
                flba = struct.unpack("<I", data[pos + 2:pos + 6])[0]
                flen = struct.unpack("<I", data[pos + 10:pos + 14])[0]
                flags = data[pos + 25]
                nlen = data[pos + 32]
                if 33 + nlen > rlen:
                    break
                rn = data[pos + 33:pos + 33 + nlen]
                pos += rlen
                if rn in (b"\x00", b"\x01"):
                    continue
                name = rn.decode("utf-16-be", "replace").split(";")[0]
                full = prefix + "/" + name if prefix else name
                if flags & 2:
                    walk(flba, flen, full)
                else:
                    # Skip PS3_UPDATE (256MB firmware PUP not needed for RPCS3)
                    if full.upper().startswith("PS3_UPDATE/"):
                        continue
                    if flba * 2048 + flen > iso_size:
                        raise ValueError(f"Truncated ISO entry: {full} (LBA={flba}, len={flen}, iso={iso_size})")
                    files.append((full, flba, flen))

        walk(root_lba, root_len, "")
        print(f"Found {len(files)} game files to extract...")
        total_bytes = 0
        for idx, (rel, lba, flen) in enumerate(files):
            dst = os.path.join(GAME_OUT, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst) and os.path.getsize(dst) == flen:
                total_bytes += flen
                continue
            f.seek(lba * 2048)
            with open(dst, "wb") as out:
                rem = flen
                while rem > 0:
                    chunk = f.read(min(rem, 4 << 20))
                    out.write(chunk)
                    rem -= len(chunk)
            total_bytes += flen
            if (idx + 1) % 400 == 0:
                print(f"  [{idx+1}/{len(files)}] {total_bytes / (1<<20):.1f} MB ({time.time()-t0:.1f}s)")
    print(f"Extraction done: {len(files)} files, {total_bytes / (1<<20):.1f} MB in {time.time()-t0:.1f}s")


def deploy_poc():
    usrdir = os.path.join(GAME_OUT, "PS3_GAME", "USRDIR")
    for root, _, files in os.walk(POC_ROOT):
        for fn in files:
            src = os.path.join(root, fn)
            rel = os.path.relpath(src, POC_ROOT)
            dst = os.path.join(usrdir, rel)
            assert os.path.exists(dst), f"Target does not exist in extracted game: {dst}"
            shutil.copy2(src, dst)
            print(f"  Deployed {rel} ({os.path.getsize(dst)} bytes)")


if __name__ == "__main__":
    extract_iso()
    deploy_poc()
