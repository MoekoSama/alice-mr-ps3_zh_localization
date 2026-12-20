"""Extract all PC Jianjia UPK textures and preserve associated GFx streams."""
import hashlib
import json
import struct
from pathlib import Path

from PIL import Image
from inspect_ue3_v690 import UE3Package690
from ue3_v690_ps3 import walk_props_v690

root = Path(__file__).resolve().parents[1]
source = root / "work/pc_patch"
out = root / "outputs/pc_patch_images"


def bitmap_tags(raw):
    if raw[:3] != b"GFX" or len(raw) != int.from_bytes(raw[4:8], "little"):
        raise ValueError("Unexpected GFx header")
    pos = 12 + (12 + 4 * (raw[8] >> 3)) // 8
    tags = []
    while pos < len(raw):
        code = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        tag, size = divmod(code, 64)
        if size == 63:
            size = struct.unpack_from("<I", raw, pos)[0]
            pos += 4
        if tag in (6, 20, 21, 35, 36, 90):
            tags.append(tag)
        pos += size
        if not tag:
            break
    if pos != len(raw):
        raise ValueError("GFx length mismatch")
    return tags


def main():
    packages = sorted(source.rglob("*.upk"))
    rows = []
    for path in packages:
        pkg = UE3Package690(str(path))
        for index, exp in enumerate(pkg.exports, 1):
            kind = pkg.ref_name(exp["cls_ref"])
            if kind not in ("Texture2D", "GFxMovieInfo"):
                continue
            start = exp["serial_offset"]
            data = pkg.virt[start:start + exp["serial_size"]]
            end, props = walk_props_v690(data, pkg.names, "<", 4)
            offsets = {name: pos for name, _, pos, *_ in props}
            name = pkg.full_path(exp)
            row = dict(package=path.relative_to(source).as_posix(), export_index=index,
                       object=name, kind=kind)
            key = f"{path.stem}__{index:03}__{name}"
            if kind == "GFxMovieInfo":
                pos = offsets["RawData"]
                size = struct.unpack_from("<I", data, pos)[0]
                raw = data[pos + 4:pos + 4 + size]
                row["bitmap_tags"] = bitmap_tags(raw)
                target = out / "gfx" / (key + ".gfx")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
                assert target.read_bytes() == raw
            else:
                w, h, fmt_id = (struct.unpack_from("<i", data, offsets[k])[0]
                                for k in ("SizeX", "SizeY", "Format"))
                fmt = pkg.names[fmt_id][0]
                mode = {"PF_DXT1": 1, "PF_DXT5": 3}[fmt]
                _, _, art, _, count, flags, _, size, _ = struct.unpack_from("<9i", data, end)
                assert not art and count == 1 and not flags
                assert size == w * h // (2 if mode == 1 else 1)
                raw = data[end + 36:end + 36 + size]
                assert struct.unpack_from("<ii", data, end + 36 + size) == (w, h)
                img = Image.frombytes("RGBA", (w, h), raw, "bcn", (mode,))
                group = "weapons" if name.startswith("weaponFound.") else "fonts"
                target = out / group / (key + ".png")
                target.parent.mkdir(parents=True, exist_ok=True)
                img.save(target)
                with Image.open(target) as check:
                    assert check.size == img.size and check.tobytes() == img.tobytes()
                row.update(width=w, height=h, format=fmt)
            row.update(file=target.relative_to(out).as_posix(),
                       sha256=hashlib.sha256(target.read_bytes()).hexdigest())
            rows.append(row)
    assert len(packages) == 152 and len({r["file"] for r in rows}) == 14
    manifest = dict(packages=len(packages), items=rows)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
    print(len(packages), len(rows), [r["bitmap_tags"] for r in rows if "bitmap_tags" in r])


if __name__ == "__main__":
    main()

