# -*- coding: utf-8 -*-
"""Diagnose all Coalesced issues (newlines, quotes, placeholders, PC terms, PS3-only keys)
and test fuzzy matching for unmatched PS3 keys & SoundNodeWaves."""
import os
import re
import struct
from difflib import SequenceMatcher
from ue3_v690_ps3 import read_fstr
from build_fonts_poc import parse_int_file
from local_paths import repo_path

PS3_ORIG = repo_path('work', 'ps3_extract', 'COALESCED_INT.BIN')
PS3_POC = repo_path('work', 'font_poc', 'ALICEGAME', 'COOKEDPS3', 'COALESCED_INT.BIN')
PC_INT_DIR = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame', 'Localization', 'INT')


def load_coalesced(path):
    raw = open(path, "rb").read()
    pos = 0
    fc = struct.unpack_from(">i", raw, pos)[0]; pos += 4
    out = []
    for _ in range(fc):
        fn, pos = read_fstr(raw, pos, ">")
        sc = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        secs = []
        for _ in range(sc):
            sn, pos = read_fstr(raw, pos, ">")
            kc = struct.unpack_from(">i", raw, pos)[0]; pos += 4
            kvs = []
            for _ in range(kc):
                k, pos = read_fstr(raw, pos, ">")
                v, pos = read_fstr(raw, pos, ">")
                kvs.append((k, v))
            secs.append((sn, kvs))
        out.append((fn, secs))
    return out


def extract_placeholders(s):
    return re.findall(r"%[A-Za-z0-9_]+%|<[^>]+>|\{[0-9A-Za-z_]+\}", s)


def main():
    orig = load_coalesced(PS3_ORIG)
    poc = load_coalesced(PS3_POC)

    nl_bugs = []
    ph_bugs = []
    quote_bugs = []
    pc_leaks = []
    unmatched_int_keys = []
    total_int_keys = 0
    changed_keys = 0

    for (fn1, s1), (fn2, s2) in zip(orig, poc):
        bn = os.path.basename(fn1)
        if not bn.lower().endswith(".int"):
            continue
        for (sn1, kvs1), (sn2, kvs2) in zip(s1, s2):
            for (k1, v1), (k2, v2) in zip(kvs1, kvs2):
                total_int_keys += 1
                if v1 != v2:
                    changed_keys += 1
                # 1. Literal \n vs real newline
                if ("\\n" in v2 and "\\n" not in v1) or ("\n" in v1 and "\n" not in v2):
                    nl_bugs.append((bn, sn1, k1, v1, v2))
                # 2. Placeholders
                p1 = extract_placeholders(v1)
                p2 = extract_placeholders(v2)
                if sorted(p1) != sorted(p2):
                    ph_bugs.append((bn, sn1, k1, p1, p2, v1, v2))
                # 3. Leading/trailing quotes changed
                q1 = (v1.startswith('"'), v1.endswith('"'))
                q2 = (v2.startswith('"'), v2.endswith('"'))
                if q1 != q2:
                    quote_bugs.append((bn, sn1, k1, v1, v2))
                # 4. PC terms leaking into PS3 keys
                if v1 != v2 and any(w in v2.lower() for w in ("click", "mouse", "鼠标", "左键", "右键", "键盘", "按 a", "按a", "键位", "滚轮")):
                    pc_leaks.append((bn, sn1, k1, v1, v2))
                # 5. Unchanged English prose keys
                if v1 == v2 and any(c.isalpha() for c in v1) and sn1.lower() not in ("fontlib", "fonts", "ime", "translation"):
                    unmatched_int_keys.append((bn, sn1, k1, v1))

    print(f"Total .int keys={total_int_keys}, changed={changed_keys}, unchanged_alpha={len(unmatched_int_keys)}")
    print(f"\n=== 1. NEWLINE BUGS ({len(nl_bugs)}) ===")
    for x in nl_bugs:
        print(f"  [{x[0]}][{x[1]}] {x[2]}:\n    ORIG={x[3]!r}\n    POC ={x[4]!r}")

    print(f"\n=== 2. PLACEHOLDER BUGS ({len(ph_bugs)}) ===")
    for x in ph_bugs:
        print(f"  [{x[0]}][{x[1]}] {x[2]}: orig={x[3]} vs poc={x[4]}\n    ORIG={x[5]!r}\n    POC ={x[6]!r}")

    print(f"\n=== 3. QUOTE BUGS ({len(quote_bugs)}) ===")
    for x in quote_bugs:
        print(f"  [{x[0]}][{x[1]}] {x[2]}:\n    ORIG={x[3]!r}\n    POC ={x[4]!r}")

    print(f"\n=== 4. PC TERMS IN CHANGED KEYS ({len(pc_leaks)}) ===")
    for x in pc_leaks:
        print(f"  [{x[0]}][{x[1]}] {x[2]}:\n    ORIG={x[3]!r}\n    POC ={x[4]!r}")

    print(f"\n=== 5. UNCHANGED .INT KEYS BY FILE ===")
    from collections import Counter
    by_f = Counter(x[0] for x in unmatched_int_keys)
    for f, c in by_f.most_common():
        print(f"  {f:35s} {c}")
    print("  Sample unchanged in GFxUI.int / AliceGame.int / Subtitles.int:")
    for x in unmatched_int_keys:
        if x[0].lower() in ("gfxui.int", "alicegame.int", "subtitles.int"):
            print(f"    [{x[0]}][{x[1]}] {x[2]} = {x[3]!r}")


if __name__ == "__main__":
    main()
