# -*- coding: utf-8 -*-
"""Export:
  1. outputs/main_game_en_zh.json      (Complete PS3 Alice: Madness Returns EN-ZH text corpus + alignment stats)
  2. outputs/dlc_alice1_en_zh.json     (Complete PS3 Alice 1 DLC EN-ZH text corpus from INT/*.urc & pak4_english.pk3/*.tlk)
  3. outputs/alice_mr_glossary.json    (Structured terminology glossary extracted from real corpus)
  4. outputs/alice_mr_glossary.md      (Human-readable Markdown glossary table)
"""
import os
from pathlib import Path
import io
import re
import json
import struct
import zipfile
from collections import Counter, defaultdict
from Crypto.Cipher import AES
from local_paths import get_env_path, get_ps3_pkg_key, repo_path

REPORT_DIR = repo_path('work', 'reports')
OUT_DIR = repo_path('outputs')
PKG_PATH = get_env_path("ALICE_DLC_PKG")
os.makedirs(OUT_DIR, exist_ok=True)


def complete_int(records):
    from build_coalesced_v2 import read_original_files

    remaining = iter(records)
    row = next(remaining, None)
    counts = Counter()
    result = []
    for fi, (path, sections) in enumerate(read_original_files()):
        name = os.path.basename(path)
        if not name.lower().endswith(".int"):
            continue
        for si, (section, pairs) in enumerate(sections):
            for ki, (key, en) in enumerate(pairs):
                uid = f"coalesced/{name}/{section}/{key}"
                counts[uid] += 1
                if row and row["stable_id"] == uid:
                    if row["en"] != en:
                        raise ValueError(uid)
                    entry = dict(row, category="game")
                    row = next(remaining, None)
                else:
                    category = "config" if section.lower() in {"fontlib", "fonts", "ime", "translation"} else "system"
                    entry = dict(stable_id=uid, source_file=name, section=section,
                                 key=key, en=en, zh="", alignment="system_preserved", category=category)
                if counts[uid] > 1:
                    entry["stable_id"] += f"#{counts[uid]}"
                entry.update(source_path=path, source_indices=[fi, si, ki])
                result.append(entry)
    if row or len(records) != 1936 or len(result) != 2346 or len({r["stable_id"] for r in result}) != len(result):
        raise ValueError("INT audit mismatch")
    return result


def index_instances(records):
    from build_loc_subtitles import PS3_COOKED, extract_ps3_subtitles
    from inspect_ue3_v690 import UE3Package690
    from ue3_v690_ps3 import walk_props_v690

    lookup = {r["object_path"].lower(): r for r in records}
    for r in records:
        r["instances"] = []
    packages = sorted(Path(PS3_COOKED).glob("*_LOC_INT.XXX"))
    for path in packages:
        pkg = UE3Package690(str(path))
        for index, exp in enumerate(pkg.exports, 1):
            if pkg.ref_name(exp["cls_ref"]) != "SoundNodeWave":
                continue
            start = exp["serial_offset"]
            raw = pkg.virt[start:start + exp["serial_size"]]
            for name, _, pos, *_ in walk_props_v690(raw, pkg.names, ">", 4)[1]:
                if name != "Subtitles":
                    continue
                cues = extract_ps3_subtitles(raw, pkg.names, pos)
                if not any(text.strip() for text, _ in cues):
                    continue
                r = lookup[pkg.full_path(exp).lower()]
                if [text for text, _ in cues] != [c["en"] for c in r["cues"]]:
                    raise ValueError((path.name, index))
                r["instances"].append(dict(package=path.name, export_index=index,
                                           times=[t for _, t in cues]))
    for r in records:
        if not r["instances"] or {x["package"] for x in r["instances"]} != set(r["source_packages"]):
            raise ValueError(r["stable_id"])
    if len(lookup) != 547 or sum(len(r["instances"]) for r in records) != 672:
        raise ValueError("Voice instance mismatch")
    return len(packages)


def write_corpus(out_path, obj):
    """Never replace edited translations with blank or stale build data."""
    target = Path(out_path)
    if target.exists():
        old = json.loads(target.read_text(encoding="utf8"))
        for field in ("entries", "coalesced_entries", "voice_subtitle_entries"):
            if field not in obj and field not in old:
                continue
            prior = {r["stable_id"]: r for r in old[field]}
            current = {r["stable_id"]: r for r in obj[field]}
            if len(prior) != len(old[field]) or len(current) != len(obj[field]) or prior.keys() != current.keys():
                raise ValueError(f"Changed or duplicate IDs in {field}")
            for uid, row in current.items():
                saved = prior[uid]
                if field == "voice_subtitle_entries":
                    if row["cues"] != saved["cues"]:
                        raise ValueError(f"Voice edit conflict: {uid}")
                elif row["en"] != saved["en"]:
                    raise ValueError(f"Source changed: {uid}")
                elif field == "entries":
                    row["zh"] = saved["zh"]
                elif row["zh"] != saved["zh"]:
                    raise ValueError(f"Translation conflict: {uid}")
                for k, v in saved.items():
                    row.setdefault(k, v)
        for k, v in old.items():
            obj.setdefault(k, v)
        for k, v in old["summary"].items():
            obj["summary"].setdefault(k, v)
        if "entries" in obj:
            status = obj["summary"].setdefault("translation_status", {})
            for category in ("ui_urc", "dialog_tlk"):
                status[category + "_translated"] = sum(
                    bool(r["zh"]) for r in obj["entries"] if r["category"] == category)
    temp = target.with_suffix(".json.tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(target)


def build_main_game_json():
    coal = json.load(open(os.path.join(REPORT_DIR, "coalesced_audit.json"), encoding="utf-8"))
    subs = json.load(open(os.path.join(REPORT_DIR, "subtitles_audit.json"), encoding="utf-8"))

    # Compute exact coverage & alignment metrics
    coal_records = coal["records"]
    # Classify coalesced records: player-facing translatable vs credits/keynames/pure-tags
    translatable_coal = []
    credits_or_key_coal = []
    for r in coal_records:
        k = r["key"]
        en = r["en"].strip()
        is_credit_or_key = (
            k.startswith("FlashUI_ExtraContent_Credits")
            or k.startswith("FlashUI_key_")
            or k.startswith("Tut_POI")
            or k.startswith("Tut_LocknPepper")
            or k.startswith("Tut_Cat")
            or (en.startswith("%") and en.endswith("%"))
            or en == ""
        )
        if is_credit_or_key and not r["zh"]:
            credits_or_key_coal.append(r)
        else:
            translatable_coal.append(r)

    coal_zh_all = sum(1 for r in coal_records if r["zh"])
    coal_zh_trans = sum(1 for r in translatable_coal if r["zh"])
    coal_exact = sum(1 for r in coal_records if r["alignment"] in ("exact", "exact_fixed"))
    coal_manual = sum(1 for r in coal_records if r["alignment"] == "manual_ps3")

    # Flatten voice subtitle cues + keep object grouping
    voice_records = subs["records"]
    v_stats = subs["stats"]
    voice_cues_total = sum(len(r["cues"]) for r in voice_records)
    voice_cues_zh = sum(1 for r in voice_records for c in r["cues"] if any(0x4E00 <= ord(ch) <= 0x9FFF for ch in c["zh"]))

    summary = dict(
        game="Alice: Madness Returns (PS3 BLUS30607)",
        coalesced_non_system=dict(
            total_keys=len(coal_records),
            translatable_keys_excl_credits_keynames=len(translatable_coal),
            credits_and_pc_keynames_kept_en=len(credits_or_key_coal),
            exact_pc_aligned=coal_exact,
            manual_ps3_localized=coal_manual,
            chinese_translated=coal_zh_all,
            exact_alignment_rate_vs_translatable=round(100.0 * coal_exact / max(1, len(translatable_coal)), 2),
            chinese_coverage_rate_vs_translatable=round(100.0 * coal_zh_trans / max(1, len(translatable_coal)), 2),
            chinese_coverage_rate_vs_all_non_system=round(100.0 * coal_zh_all / max(1, len(coal_records)), 2),
        ),
        voice_subtitles_164_loc_pkgs=dict(
            total_export_instances_with_en=v_stats["snw_with_en_subtitles"],
            unique_soundnodewaves=len(voice_records),
            unique_cues=voice_cues_total,
            exact_aligned_instances=v_stats["matched_exact"],
            fuzzy_aligned_instances=v_stats["matched_fuzzy"],
            manual_translated_instances=v_stats["matched_manual"],
            unmatched_instances=v_stats["unmatched"],
            exact_alignment_rate=round(100.0 * v_stats["matched_exact"] / max(1, v_stats["snw_with_en_subtitles"]), 2),
            exact_plus_fuzzy_alignment_rate=round(100.0 * (v_stats["matched_exact"] + v_stats["matched_fuzzy"]) / max(1, v_stats["snw_with_en_subtitles"]), 2),
            final_chinese_coverage_rate=round(100.0 * voice_cues_zh / max(1, voice_cues_total), 2),
        ),
    )

    all_entries = complete_int(coal_records)
    summary["int_total"] = len(all_entries)
    summary["int_categories"] = dict(Counter(r["category"] for r in all_entries))
    summary["loc_packages_scanned"] = index_instances(voice_records)
    out_obj = dict(
        summary=summary,
        coalesced_entries=all_entries,
        voice_subtitle_entries=voice_records,
    )
    # The console build contains additional overrides. Keep the editable source intact.
    summary["reviewed_unified"] = sum(r["alignment"] == "reviewed_unified" for r in coal_records)
    out_path = os.path.join(OUT_DIR, "main_game_en_zh_staged.json")
    write_corpus(out_path, out_obj)
    print(f"[OK] Wrote {out_path}")
    print("  Summary:", json.dumps(summary, ensure_ascii=False, indent=2))
    return out_obj


def build_dlc_alice1_json():
    """Extract ALL English UI (.urc) and Dialogue (.tlk) text from Alice 1 DLC PKG into EN-ZH JSON."""
    PS3_PKG_KEY = get_ps3_pkg_key()
    entries = []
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
        items = []
        for i in range(item_cnt):
            no, ns, fo, fs, fl, _ = struct.unpack_from(">IIQQII", toc, i * 32)
            name = toc[no:no + ns].decode("utf-8", "replace")
            items.append((name, fo, fs, fl))

        source_lines = []
        urc_count = 0
        tlk_count = 0

        # 1. Extract all INT/*.urc UI scripts
        for name, fo, fs, fl in items:
            if "/INT/" in name and name.lower().endswith(".urc"):
                raw = read_dec(fo, fs).decode("latin1", "replace")
                bn = os.path.basename(name)
                source_lines.append(dict(source_file=name, lines=raw.splitlines()))
                cur_widget = ""
                for lno, line in enumerate(raw.splitlines(), 1):
                    s = line.strip()
                    if not s or s.startswith("//"):
                        continue
                    m_name = re.match(r'^name\s+"([^"]*)"', s, re.I)
                    if m_name:
                        cur_widget = m_name.group(1)
                        continue
                    # Extract visible UI strings: title "...", text "...", label "..."
                    m_txt = re.match(r'^(title|text|label|tooltip|addline)\s+"([^"]+)"', s, re.I)
                    if m_txt:
                        field = m_txt.group(1).lower()
                        val = m_txt.group(2)
                        # Skip pure paths/commands/empty
                        if not val.strip() or val.startswith(("ui/", "gfx/", "models/", "sound/")) or val.endswith(".tga"):
                            continue
                        entries.append(dict(
                            stable_id=f"dlc_urc/{bn}:L{lno}",
                            category="credits_urc" if field == "addline" else "ui_urc",
                            source_file=name,
                            line=lno,
                            widget=cur_widget,
                            field=field,
                            en=val,
                            zh="",
                        ))
                        urc_count += 1

        # 2. Extract all dialog/*.tlk files from pak4_english.pk3
        for name, fo, fs, fl in items:
            if name.endswith("pak4_english.pk3"):
                zf = zipfile.ZipFile(io.BytesIO(read_dec(fo, fs)))
                for zn in sorted(zf.namelist()):
                    if not zn.lower().endswith(".tlk"):
                        continue
                    raw = zf.read(zn).decode("latin1", "replace")
                    source_lines.append(dict(source_file=f"pak4_english.pk3/{zn}", lines=raw.splitlines()))
                    bn = os.path.basename(zn)
                    lines = raw.splitlines()
                    clip = None
                    for lno, line in enumerate(lines, 1):
                        value = line.strip()
                        if not value or value.startswith("//") or value == "TALK":
                            continue
                        match = re.fullmatch(r'"([^"]+\.wav)"', value, re.I)
                        if match:
                            if clip:
                                raise ValueError((zn, clip_line, "missing dialogue"))
                            clip, clip_line = match.group(1), lno
                            continue
                        if not clip:
                            raise ValueError((zn, lno, "missing audio path"))
                        # Keep the original audio-line ID stable across exports.
                        entries.append(dict(
                            stable_id=f"dlc_tlk/{bn}:L{clip_line}",
                            category="dialog_tlk", source_file=f"pak4_english.pk3/{zn}",
                            line=lno, clip_line=clip_line, clip_id=clip, en=value, zh="",
                        ))
                        tlk_count += 1
                        clip = None
                    if clip:
                        raise ValueError((zn, clip_line, "missing final dialogue"))

    if (urc_count, tlk_count) != (286, 848):
        raise ValueError("DLC source counts changed")
    if len({r["stable_id"] for r in entries}) != len(entries):
        raise ValueError("Duplicate DLC identifiers")
    with open(os.path.join(OUT_DIR, "dlc_source_lines.json"), "w", encoding="utf-8") as f:
        json.dump(source_lines, f, ensure_ascii=False, indent=2)

    dlc_obj = dict(
        summary=dict(
            dlc="American McGee's Alice (PS3 HD DLC: UP0006-BLUS30607_00-ALICE1FULLGAME00.pkg)",
            engine="id Tech 3 / Ritual ÜberTools (separate from Alice: Madness Returns UE3)",
            jianjia_v21_coverage="0% (PC Jianjia V2.1 does not include Alice 1)",
            total_entries=len(entries),
            ui_urc_entries=sum(r["category"] == "ui_urc" for r in entries),
            credits_urc_entries=sum(r["category"] == "credits_urc" for r in entries),
            dialog_tlk_entries=tlk_count,
            localized_tga_images=[
                "USRDIR/UNREALENGINE3/Alice1/bin/base/INT/audio_video.tga",
                "USRDIR/UNREALENGINE3/Alice1/bin/base/INT/legalplate.tga",
            ],
        ),
        entries=entries,
    )
    out_path = os.path.join(OUT_DIR, "dlc_alice1_en_zh.json")
    write_corpus(out_path, dlc_obj)
    print(f"[OK] Wrote {out_path} (total={len(entries)}: ui_urc={urc_count}, dialog_tlk={tlk_count})")
    return dlc_obj


def build_glossary(main_obj):
    """Build verified terminology glossary directly from main_game_en_zh.json."""
    # Curated + corpus-verified glossary with frequency counts from real EN/ZH pairs
    all_en = "\n".join(
        [r["en"] for r in main_obj["coalesced_entries"]]
        + [c["en"] for r in main_obj["voice_subtitle_entries"] for c in r["cues"]]
    )
    all_zh = "\n".join(
        [r["zh"] for r in main_obj["coalesced_entries"] if r["zh"]]
        + [c["zh"] for r in main_obj["voice_subtitle_entries"] for c in r["cues"]]
    )

    # Pull exact key-matched entries from GFxUI.int for chapters/weapons/dresses/characters/enemies
    gfx_map = {r["key"]: (r["en"], r["zh"]) for r in main_obj["coalesced_entries"] if r["source_file"].lower() == "gfxui.int"}

    terms = [
        # 1. Core Characters
        ("人物", "Alice Liddell", "爱丽丝·利德尔", "主角"),
        ("人物", "Dr. Angus Bumby", "安格斯·彭比博士", "孤儿院医生 / 反派（部分译文简作“彭比博士”）"),
        ("人物", "Cheshire Cat", "柴郡猫", "仙境向导"),
        ("人物", "Mad Hatter", "疯狂帽商 / 疯帽匠", "第一章核心角色（蒹葭多译“疯狂帽商”）"),
        ("人物", "March Hare", "三月兔", "帽商的机械仇敌"),
        ("人物", "Dormouse", "睡鼠", "与三月兔同伙"),
        ("人物", "Carpenter", "木匠", "第二章核心角色"),
        ("人物", "Walrus", "海象", "第二章角色"),
        ("人物", "Mock Turtle", "假海龟", "第二章船长"),
        ("人物", "Caterpillar", "毛毛虫", "第三章智者"),
        ("人物", "Queen of Hearts / Red Queen", "红桃皇后 / 红皇后", "第四章核心角色"),
        ("人物", "White Rabbit", "白兔", "仙境引导者"),
        ("人物", "White King", "白王", "第四章国际象棋棋子"),
        ("人物", "Duchess", "公爵夫人", "第一章角色"),
        ("人物", "Executioner", "刽子手", "第四章追击 Boss"),
        ("人物", "Dollmaker", "玩偶制造者", "第五章核心反派（彭比博士的仙境化身）"),
        ("人物", "Lizzie Liddell", "利兹 / 莉齐", "爱丽丝的姐姐（蒹葭译“利兹”）"),
        ("人物", "Pris Witless (Nurse Witless)", "维特莱斯护士 / 普莉丝", "疯人院旧识"),
        ("人物", "Dr. Hieronymous Q. Wilson", "威尔森博士", "拉特利奇疯人院主治医生"),
        ("人物", "Nanny", "保姆", "爱丽丝童年保姆"),
        ("人物", "Radcliffe", "拉德克利夫", "伦敦律师"),
        ("人物", "Wilton J. Radcliffe", "威尔顿·J·拉德克利夫", "律师全名"),
        # 2. Weapons & Tools
        ("武器与道具", "Vorpal Blade", "掉脑袋切切 / 斩首剑", "基础近战武器（蒹葭特色译名“掉脑袋切切”，可按需统一）"),
        ("武器与道具", "Pepper Grinder", "黑胡椒射射 / 胡椒研磨器", "远程连射武器（蒹葭译“黑胡椒射射”）"),
        ("武器与道具", "Hobby Horse", "小独角锤锤 / 木马锤", "重型破防武器（蒹葭译“小独角锤锤”）"),
        ("武器与道具", "Teapot Cannon", "大茶壶炸炸 / 茶壶炮", "范围榴弹武器（蒹葭译“大茶壶炸炸”）"),
        ("武器与道具", "Clockwork Bomb", "发条炸弹", "定时/遥控诱饵炸弹"),
        ("武器与道具", "Umbrella", "雨伞", "锁定格挡与弹反道具"),
        # 3. Collectibles & Mechanics
        ("系统与收集品", "Wonderland", "仙境", "爱丽丝的精神世界"),
        ("系统与收集品", "Hysteria", "歇斯底里模式", "低血量触发的无敌狂暴状态"),
        ("系统与收集品", "Shrink Sense", "缩小感知 / 缩小视野", "缩小后显现隐藏路径与线索的能力"),
        ("系统与收集品", "Teeth", "牙齿", "武器升级货币（俗称“珍珠白”）"),
        ("系统与收集品", "Memories", "回忆", "收集品，拼凑火灾真相"),
        ("系统与收集品", "Bottles", "瓶子", "收集品，解锁概念原画"),
        ("系统与收集品", "Snout / Pig Snout", "猪鼻子", "用黑胡椒射射触发的隐藏机关"),
        ("系统与收集品", "Radula Room", "拉杜拉房间 / 试炼房间", "隐藏挑战房间，奖励玫瑰花瓣"),
        ("系统与收集品", "Rose / Rose Paint", "玫瑰 / 玫瑰血量", "生命值上限与回复道具"),
        ("系统与收集品", "Infernal Train", "地狱列车", "贯穿全作的腐化源头"),
        # 4. Chapters & Key Locations
        ("章节与场景", "Houndsditch Home for Wayward Youth", "猎犬沟渠不良少年之家", "伦敦孤儿院"),
        ("章节与场景", "Rutledge Asylum", "拉特利奇疯人院", "1 代与过往病例发生地"),
        ("章节与场景", "Vale of Tears", "泪之谷", "第一章起始区域"),
        ("章节与场景", "Hatter's Domain", "帽商的领域", "第一章主场景"),
        ("章节与场景", "Deluded Depths", "妄想深渊 / 迷惑深海", "第二章主场景"),
        ("章节与场景", "Oriental Grove", "东方树林", "第三章主场景"),
        ("章节与场景", "Queensland", "红桃王国 / 皇后领地", "第四章主场景"),
        ("章节与场景", "The Dollhouse", "玩偶屋", "第五章主场景"),
        ("章节与场景", "London", "伦敦", "现实世界章节"),
        # 5. Major Enemies
        ("敌人", "Insidious Ruin", "阴险遗迹 / 阴险废墟", "油污怪基础敌人"),
        ("敌人", "Menacing Ruin", "凶恶遗迹", "中型油污怪"),
        ("敌人", "Colossal Ruin", "巨型遗迹", "大型三头油污怪"),
        ("敌人", "Bolterfly", "螺栓蝇 / 飞蝇", "飞行小怪"),
        ("敌人", "Eyepot", "茶壶怪", "第一章远程敌人"),
        ("敌人", "Madcap", "疯帽怪", "第一章小型近战敌人"),
        ("敌人", "Card Guard", "扑克守卫", "第四章纸牌士兵"),
        ("敌人", "Wasp", "黄蜂 / 折纸黄蜂", "第三章敌人"),
        ("敌人", "Bitch Baby", "恶婴 / 玩偶怪", "第五章玩偶敌人"),
        # 6. PS3 Console UI & Control Terms (audited & standardized)
        ("主机与界面术语", "Aiming Mode", "瞄准模式", "PS3 右摇杆按下触发"),
        ("主机与界面术语", "Focus / Lock-on", "锁定", "战斗视角锁定"),
        ("主机与界面术语", "Block", "格挡", "锁定状态下按雨伞格挡键"),
        ("主机与界面术语", "Dodge / Dash", "闪避", "蝴蝶瞬移闪避"),
        ("主机与界面术语", "Checkpoint", "检查点", "PS3 自动存档节点"),
        ("主机与界面术语", "Press (PS3) vs Click (PC)", "按下", "PS3 统一译作“按下”，禁止出现 PC 残留“Click / 鼠标 / 按下 A”"),
    ]

    # Attach actual frequency counts from EN corpus & exact GFxUI key matches where available
    glossary_rows = []
    for cat, en_term, zh_term, note in terms:
        primary_en = en_term.split("/")[0].split("(")[0].strip()
        en_cnt = len(re.findall(re.escape(primary_en), all_en, re.I))
        primary_zh = zh_term.split("/")[0].strip()
        zh_cnt = all_zh.count(primary_zh)
        glossary_rows.append(dict(
            category=cat, en=en_term, zh=zh_term,
            en_occurrences=en_cnt, zh_occurrences=zh_cnt, note=note
        ))

    # Also append all official Chapter titles & Dress names directly from GFxUI.int!
    auto_extra = []
    for k, (en, zh) in sorted(gfx_map.items()):
        if any(k.startswith(p) for p in ("FlashUI_Chapter", "FlashUI_Dress", "FlashUI_WeaponName", "FlashUI_Difficulty")):
            if zh and any(0x4E00 <= ord(c) <= 0x9FFF for c in zh):
                auto_extra.append(dict(key=k, en=en, zh=zh))

    g_json = os.path.join(OUT_DIR, "alice_mr_glossary.json")
    with open(g_json, "w", encoding="utf-8") as f:
        json.dump(dict(core_terms=glossary_rows, gfxui_named_entities=auto_extra), f, ensure_ascii=False, indent=2)

    # Write clean Markdown glossary
    md_lines = [
        "# 《爱丽丝：疯狂回归》(PS3 BLUS30607) 汉化名词表",
        "",
        "基于 PS3 美版原盘与蒹葭 V2.1 合并后的实际语料统计整理，供全文本润色、术语统一及 DLC 翻译参考。",
        "",
        "## 一、核心术语表",
        "",
        "| 类别 | 英文原名 | 推荐/现行中文译名 | 英文出现次数 | 中文出现次数 | 备注与校对说明 |",
        "| --- | --- | --- | ---: | ---: | --- |",
    ]
    for row in glossary_rows:
        md_lines.append(
            f"| {row['category']} | `{row['en']}` | **{row['zh']}** | {row['en_occurrences']} | {row['zh_occurrences']} | {row['note']} |"
        )
    if auto_extra:
        md_lines += [
            "",
            "## 二、GFxUI 章节 / 服装 / 难度 / 武器官方键对照",
            "",
            "| 键名 | 英文原文 | 中文译文 |",
            "| --- | --- | --- |",
        ]
        for x in auto_extra:
            md_lines.append(f"| `{x['key']}` | {x['en']} | {x['zh']} |")

    g_md = os.path.join(OUT_DIR, "alice_mr_glossary.md")
    with open(g_md, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")
    print(f"[OK] Wrote {g_json} and {g_md} ({len(glossary_rows)} core terms + {len(auto_extra)} GFxUI named entities)")


if __name__ == "__main__":
    m = build_main_game_json()
    build_dlc_alice1_json()
    build_glossary(m)
