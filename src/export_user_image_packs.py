# -*- coding: utf-8 -*-
"""Export two clean, ready-to-edit image packs directly from authoritative PS3 sources:
1. outputs/user_exports/DLC_UI_Images/         (All Alice 1 DLC UI images: Loose INT/Base + pak0.pk3 ui/gfx/pics)
2. outputs/user_exports/Main_Game_Manual_INT/  (All Main Game English digital manual pages + base frames)
Each pack includes a manifest CSV mapping every exported PNG back to exact package/object/format/dimensions.
"""
import os
import io
import csv
import sys
import struct
import hashlib
import zipfile
from pathlib import Path
from PIL import Image
from local_paths import REPO_ROOT

ROOT = REPO_ROOT
sys.path.insert(0, os.path.join(ROOT, "src"))
from inspect_ue3_v690 import UE3Package690
from ue3_v690_ps3 import walk_props_v690

DLC_ORIG = Path(ROOT) / "work" / "alice1_dlc_orig"
PS3_COOKED = Path(ROOT) / "work" / "ps3_game" / "PS3_GAME" / "USRDIR" / "ALICEGAME" / "COOKEDPS3"
OUT_DLC_UI = Path(ROOT) / "outputs" / "user_exports" / "DLC_UI_Images"
OUT_MANUAL = Path(ROOT) / "outputs" / "user_exports" / "Main_Game_Manual_INT"

IMG_EXTS = {".png", ".tga", ".jpg", ".jpeg", ".pcx", ".bmp", ".ftx", ".dds"}


def new_export(p: Path):
    # Never merge regenerated originals into a working directory of edited files.
    p.mkdir(parents=True, exist_ok=False)


def image_path(root, relative):
    target = (root / relative).resolve()
    if not target.is_relative_to(root.resolve()) or target.exists():
        raise ValueError(f"Invalid or colliding export path: {relative}")
    return target


def decode_dlc_image(name: str, raw: bytes) -> Image.Image:
    if name.lower().endswith(".ftx"):
        w, h, alpha = struct.unpack_from("<III", raw)
        assert len(raw) == 12 + 4 * w * h and alpha in (0, 1)
        return Image.frombytes("RGBA", (w, h), raw[12:])
    return Image.open(io.BytesIO(raw)).convert("RGBA")


def export_dlc_ui():
    new_export(OUT_DLC_UI)
    manifest = []

    # 1. Loose files in DLC_ORIG (exclude DEU/ESN/FRA)
    for p in sorted(DLC_ORIG.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in IMG_EXTS:
            continue
        rel_obj = p.relative_to(DLC_ORIG).as_posix()
        ol = rel_obj.lower()
        if any(x in ol for x in ("/deu/", "/esn/", "/fra/")):
            continue
        raw = p.read_bytes()
        img = decode_dlc_image(rel_obj, raw)
        short = rel_obj.replace("USRDIR/UNREALENGINE3/Alice1/bin/base/", "")
        short = short.replace("USRDIR/UNREALENGINE3/Alice1/bin/", "")
        rel_dst = Path("Loose_Base_INT") / (os.path.splitext(short)[0] + ".png")
        dst = image_path(OUT_DLC_UI, rel_dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        img.save(dst, compress_level=2)
        manifest.append(dict(
            export_file=rel_dst.as_posix(),
            package="Loose",
            object=rel_obj,
            orig_format=p.suffix.lstrip(".").upper(),
            width=img.width,
            height=img.height,
            sha256=hashlib.sha256(dst.read_bytes()).hexdigest(),
        ))

    # 2. pak0.pk3 UI/GFX/PICS (exclude bitmap font sheets under fonts/, gfx/fonts/, gfx/2d/fonts/)
    pak0_path = DLC_ORIG / "USRDIR" / "UNREALENGINE3" / "Alice1" / "bin" / "base" / "pak0.pk3"
    with zipfile.ZipFile(pak0_path, "r") as zf:
        for entry in sorted(zf.infolist(), key=lambda e: e.filename):
            name = entry.filename
            ext = Path(name).suffix.lower()
            if ext not in IMG_EXTS:
                continue
            nl = name.lower()
            if nl.startswith(("fonts/", "gfx/fonts/", "gfx/2d/fonts/")):
                continue
            raw = zf.read(entry)
            img = decode_dlc_image(name, raw)
            rel_dst = Path("pak0_pk3") / (os.path.splitext(name)[0] + ".png")
            dst = image_path(OUT_DLC_UI, rel_dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            img.save(dst, compress_level=2)
            manifest.append(dict(
                export_file=rel_dst.as_posix(),
                package="USRDIR/UNREALENGINE3/Alice1/bin/base/pak0.pk3",
                object=name,
                orig_format=ext.lstrip(".").upper(),
                width=img.width,
                height=img.height,
                sha256=hashlib.sha256(dst.read_bytes()).hexdigest(),
            ))

    with open(OUT_DLC_UI / "manifest_dlc_ui.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["export_file", "package", "object", "orig_format", "width", "height", "sha256"])
        w.writeheader()
        w.writerows(manifest)

    print(f"[OK] Exported DLC UI Images: {len(manifest)} PNGs -> {OUT_DLC_UI}")
    print(f"     Loose_Base_INT={sum(1 for x in manifest if x['package']=='Loose')}, "
          f"pak0_pk3={sum(1 for x in manifest if 'pak0' in x['package'])}")


def decode_ue3_tex2d(pkg, data, end, props):
    info = {}
    for key, typ, pos, _, _ in props:
        if key in ("SizeX", "SizeY", "Format", "LODGroup"):
            v = struct.unpack_from(">i", data, pos)[0]
            info[key] = v if typ == "IntProperty" else pkg.names[v][0]
    fmt = info.get("Format", "")
    fl, _, length, _ = struct.unpack_from(">4I", data, end)
    pos = end + 16 + (0 if fl & 33 else length)
    count = struct.unpack_from(">I", data, pos)[0]
    pos += 4
    for _ in range(count):
        flags, _, size, offset = struct.unpack_from(">4I", data, pos)
        pos += 16
        start = pos
        if not (flags & 33):
            pos += size
        w, h = struct.unpack_from(">II", data, pos)
        pos += 8
        if not size or (flags & 32):
            continue
        assert not (flags & 1), "Unexpected external TFC mip in manual texture!"
        raw = data[start:start + size]
        if fmt in ("PF_DXT1", "PF_DXT3", "PF_DXT5"):
            mode = {"PF_DXT1": 1, "PF_DXT3": 2, "PF_DXT5": 3}[fmt]
            img = Image.frombytes("RGBA", (w, h), raw, "bcn", (mode,))
        elif fmt == "PF_A8R8G8B8":
            img = Image.frombytes("RGBA", (w, h), raw, "raw", "ARGB")
        elif fmt == "PF_G8":
            img = Image.frombytes("L", (w, h), raw).convert("RGBA")
        else:
            raise ValueError(f"Unsupported format {fmt}")
        return img, fmt, w, h
    raise ValueError("No usable mip")


def export_main_manual():
    new_export(OUT_MANUAL)
    by_sha = {}  # sha256 -> dict(img, obj, fmt, w, h, is_loc, targets)

    for pkg_name in ("ALICEENTRYMANUAL.XXX", "ALICEENTRY.XXX", "ALICEENTRYMANUAL_LOC_INT.XXX", "ALICEENTRY_LOC_INT.XXX"):
        pkg_path = PS3_COOKED / pkg_name
        pkg = UE3Package690(str(pkg_path))
        for idx_1, exp in enumerate(pkg.exports, 1):
            cls = pkg.ref_name(exp["cls_ref"])
            if cls != "Texture2D":
                continue
            obj = pkg.full_path(exp)
            if "manual" not in pkg_name.lower() and "manual" not in obj.lower():
                continue
            data = pkg.virt[exp["serial_offset"]:exp["serial_offset"] + exp["serial_size"]]
            end, props = walk_props_v690(data, pkg.names, ">", 4)
            img, fmt, w, h = decode_ue3_tex2d(pkg, data, end, props)
            buf = io.BytesIO()
            img.save(buf, format="PNG", compress_level=2)
            png_bytes = buf.getvalue()
            sha = hashlib.sha256(png_bytes).hexdigest()
            is_loc = "LOC_INT" in pkg_name
            if sha not in by_sha:
                by_sha[sha] = dict(png_bytes=png_bytes, obj=obj, fmt=fmt, w=w, h=h, is_loc=is_loc, targets=[])
            by_sha[sha]["targets"].append(f"{pkg_name}#{idx_1}:{obj}")

    # Sort naturally (Manual_I1, Manual_I2, ... Manual_I10...)
    import re
    def nat_key(item):
        parts = [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", item["obj"])]
        return (0 if not item["is_loc"] else 1, parts)

    manifest = []
    for idx, item in enumerate(sorted(by_sha.values(), key=nat_key), 1):
        sub = "Base_Frame" if not item["is_loc"] else "Pages_INT"
        safe_obj = item["obj"].replace("/", "_").replace("\\", "_")
        rel_dst = Path(sub) / f"{idx:03d}_{safe_obj}.png"
        dst = image_path(OUT_MANUAL, rel_dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(item["png_bytes"])
        manifest.append(dict(
            export_file=rel_dst.as_posix(),
            object=item["obj"],
            orig_format=item["fmt"],
            width=item["w"],
            height=item["h"],
            target_count=len(item["targets"]),
            all_targets=" | ".join(sorted(item["targets"])),
            sha256=hashlib.sha256(item["png_bytes"]).hexdigest(),
        ))

    with open(OUT_MANUAL / "manifest_manual.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["export_file", "object", "orig_format", "width", "height", "target_count", "all_targets", "sha256"])
        w.writeheader()
        w.writerows(manifest)

    print(f"[OK] Exported Main Game Digital Manual: {len(manifest)} unique PNGs -> {OUT_MANUAL}")
    print(f"     Base_Frame={sum(1 for x in manifest if x['export_file'].startswith('Base_Frame'))}, "
          f"Pages_INT={sum(1 for x in manifest if x['export_file'].startswith('Pages_INT'))}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT_MANUAL.parent)
    base = parser.parse_args().output
    OUT_DLC_UI = base / OUT_DLC_UI.name
    OUT_MANUAL = base / OUT_MANUAL.name
    if OUT_DLC_UI.exists() or OUT_MANUAL.exists():
        parser.error("Existing image folders protected. Use --output with a fresh directory.")
    export_dlc_ui()
    export_main_manual()
