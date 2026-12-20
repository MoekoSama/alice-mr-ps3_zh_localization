"""Stage the Alice 1 executable without deleting unrelated files."""
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4
import shutil


def exact_child(parent, name):
    matches = [p for p in parent.iterdir() if p.name.casefold() == name.casefold()]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous directory entries: {matches}")
    target = parent / name
    if matches:
        old = matches[0]
        if old.is_symlink() or old.resolve().parent != parent.resolve() or old.resolve() != old.absolute():
            raise ValueError(f"Unexpected link: {old}")
        if old.name != name:
            temp = parent / (".case-" + uuid4().hex)
            old.rename(temp)
            try:
                temp.rename(target)
            except OSError:
                temp.rename(old)
                raise
    return target


def stage_self(usrdir, source):
    source = Path(source)
    if not source.is_file() or source.stat().st_size == 0:
        raise FileNotFoundError(source)
    parent = Path(usrdir).resolve(strict=True)
    for name in ("Alice1", "bin"):
        parent = exact_child(parent, name)
        parent.mkdir(exist_ok=True)
    target = exact_child(parent, "alice.ppu.self")
    with NamedTemporaryFile(dir=parent, delete=False) as f:
        temp = Path(f.name)
    try:
        shutil.copy2(source, temp)
        if source.read_bytes() != temp.read_bytes():
            raise IOError("Incomplete SELF copy")
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return str(target)
