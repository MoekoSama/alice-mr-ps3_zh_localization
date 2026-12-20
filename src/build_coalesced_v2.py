# -*- coding: utf-8 -*-
"""Build cleaned, PS3-verified COALESCED_INT.BIN fixing all audited issues:
  - Proper UE3 .int unescaping (\\n -> real newline \\n, \\\" -> \")
  - Strip stray outer quotes when PS3 original had none (fixes all 25 quote discrepancies)
  - Restore lost placeholders (%BLOCKICON% in Tut_Block) & sanitize <strange fruit>
  - Fix PC keyboard/mouse leaks in PS3 active keys (Click -> 按下, 按下 A -> 按下 ✕ 键)
  - Localize MovieIsPaused & PS3.int SaveData titles/subtitles/details
  - Export complete EN-ZH records + alignment/coverage report
"""
import os
import re
import json
import struct
from ue3_v690_ps3 import read_fstr, pack_fstr_utf16le
from local_paths import repo_path

PS3_ORIG_COAL = repo_path('work', 'ps3_extract', 'COALESCED_INT.BIN')
PC_INT_DIR = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame', 'Localization', 'INT')
REVIEWED_JSON = repo_path('outputs', 'main_game_en_zh_reviewed.json')
OUT_COAL = repo_path('patch_release', 'ALICEGAME', 'COOKEDPS3', 'COALESCED_INT.BIN')
REPORT_DIR = repo_path('work', 'reports')
os.makedirs(os.path.dirname(OUT_COAL), exist_ok=True)
os.makedirs(REPORT_DIR, exist_ok=True)


def parse_ue3_int_file(path):
    """Parse PC .int file preserving order and exact raw values."""
    raw = open(path, "rb").read()
    if raw.startswith(b"\xff\xfe"):
        txt = raw[2:].decode("utf-16-le", "replace")
    elif raw.startswith(b"\xef\xbb\xbf"):
        txt = raw[3:].decode("utf-8", "replace")
    else:
        try:
            txt = raw.decode("utf-8")
        except UnicodeDecodeError:
            txt = raw.decode("gb18030", "replace")
    secs = {}
    cur_sec = None
    for line in txt.splitlines():
        s = line.strip()
        if not s or s.startswith(";") or s.startswith("//"):
            continue
        if s.startswith("[") and s.endswith("]"):
            cur_sec = s[1:-1].strip()
            secs.setdefault(cur_sec.lower(), (cur_sec, {}))
            continue
        if cur_sec is not None and "=" in line:
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            secs[cur_sec.lower()][1][k.lower()] = (k, v)
    return secs


def clean_pc_value(orig_v, pc_v, bn_lower, sec_lower, key_lower):
    """Normalize PC Jianjia .int value to match PS3 COALESCED_INT.BIN runtime rules."""
    v = pc_v

    # 1. Strip stray outer double quotes when PS3 original did NOT wrap the whole value in quotes
    if not (orig_v.startswith('"') and orig_v.endswith('"')):
        # Handle Jianjia's '"... " .' pattern (e.g. FlashUI_WeaponUpgradeHint)
        if v.startswith('"') and v.endswith('" .'):
            v = v[1:-3].rstrip() + "."
        elif v.startswith('"') and v.endswith('".'):
            v = v[1:-2].rstrip() + "."
        elif v.startswith('"') and v.endswith('"'):
            inner = v[1:-1]
            # Only strip if it's an outer wrapper (not two separate quoted segments like '"A" ... "B"')
            if inner.count('"') % 2 == 0 and not (inner.find('"') != -1 and inner.find('"') < len(inner) // 2 and inner.rfind('"') > len(inner) // 2 and inner.count('"') == 2 and orig_v.startswith(('"', '“'))):
                v = inner.strip()

    # 2. Unescape literal \n to real newline when PS3 original uses real newlines
    if "\n" in orig_v and "\\n" in v:
        # Preserve double-newline paragraph spacing from PastMattersText1/2
        if "\n\n" in orig_v and "\\n\\n" not in v:
            # First line break after header is single, subsequent paragraph breaks are double
            parts = [p.strip() for p in v.split("\\n")]
            if key_lower == "flashui_extracontent_pastmatterstext1" and len(parts) >= 3:
                v = parts[0] + "\n" + parts[1] + "\n\n" + "\n\n".join(p for p in parts[2:] if p) + "\n\n"
            elif key_lower == "flashui_extracontent_pastmatterstext2":
                v = "\n\n".join(p for p in parts if p)
            else:
                v = v.replace("\\n", "\n")
        else:
            v = v.replace("\\n", "\n")

    # 3. Unescape \" if present
    v = v.replace('\\"', '"')

    return v


# Explicit targeted fixes for audited Jianjia defects & PS3 console terminology
EXPLICIT_OVERRIDES = {
    # Fix placeholder translation bug (%格挡ICON% -> %BLOCKICON%)
    ("gfxui.int", "global", "tut_block"):
        "处于[style3]锁定[/style3]状态时，按下 %BLOCKICON% 进行[style3]格挡[/style3]",
    # Fix angle brackets that could collide with Flash HTML parser
    ("gfxui.int", "global", "ldn_int_1_1"):
        "我对孩子们讲的故事和歌曲《奇异之果》风格类似. 她们画的画折射出我的内心世界.",
    # PS3 console-aligned UI, control hints, button labels & system messages
    ("gfxui.int", "global", "flashui_back"): "返回",
    ("gfxui.int", "global", "flashui_deletegamedata"): "删除存档数据",
    ("gfxui.int", "global", "flashui_deletegamedataconfirm"): "此操作将删除已保存的存档数据",
    ("gfxui.int", "global", "flashui_configuration"): "设置",
    ("gfxui.int", "global", "flashui_pressstart"): "请按 START 键",
    ("gfxui.int", "global", "flashui_ch_tap"): "按下",
    ("gfxui.int", "global", "flashui_movement_control"): "推动：移动\n按下：歇斯底里模式",
    ("gfxui.int", "global", "flashui_movement_control_ps3"): "推动：移动\n按下：歇斯底里模式",
    ("gfxui.int", "global", "flashui_camera"): "推动：调整视角\n按下：瞄准模式",
    ("gfxui.int", "global", "flashui_camera_ps3"): "推动：调整视角\n按下：瞄准模式",
    ("gfxui.int", "global", "flashui_type1"): "方案 1",
    ("gfxui.int", "global", "flashui_type2"): "方案 2",
    ("gfxui.int", "global", "flashui_group1"): "组合 1",
    ("gfxui.int", "global", "flashui_group2"): "组合 2",
    ("gfxui.int", "global", "flashui_pageleft"): "上一页",
    ("gfxui.int", "global", "flashui_pageright"): "下一页",
    ("gfxui.int", "global", "flashui_prev"): "上一页",
    ("gfxui.int", "global", "flashui_next"): "下一页",
    ("gfxui.int", "global", "flashui_tableofcontent"): "目录",
    ("gfxui.int", "global", "flashui_tableofcontents"): "目录",
    ("gfxui.int", "global", "flashui_pan"): "平移",
    ("gfxui.int", "global", "flashui_exitgame"): "退出游戏",
    ("gfxui.int", "global", "flashui_returntogame"): "返回游戏",
    ("gfxui.int", "global", "flashui_dlc_alice1_authenticated"): "游玩《爱丽丝梦游魔境》",
    ("gfxui.int", "global", "flashui_autosaveps3"): "警告：本游戏支持自动保存功能。此图标出现时请勿关闭主机电源。",
    ("gfxui.int", "global", "flashui_autosave"): "警告：本游戏支持自动保存功能。此图标出现时请勿关闭主机电源。",
    ("gfxui.int", "global", "flashui_extracontent_creditsdescription"): "浏览制作人员名单",
    ("gfxui.int", "global", "flashui_weaponarming"): "装备武器",
    ("gfxui.int", "global", "flashui_chalkboard_chesspuzzel_5"): "[style5]国际象棋谜题[/style5]必须在显示的步数限制内完成。",
    ("gfxui.int", "global", "flashui_chalkboard_clockbombbreakablewall_1"): "部分脆弱的墙壁和地面可以被摧毁。",
    ("gfxui.int", "global", "flashui_chalkboard_blockumbrella_1"):
        "处于[style3]锁定[/style3]状态时，按下 %BLOCKICON% 可用爱丽丝的[style5]雨伞[/style5]进行[style3]格挡[/style3]。",
    ("gfxui.int", "global", "flashui_chalkboard_blockumbrella_1_ps3"):
        "处于[style3]锁定[/style3]状态时，按下 %JUMPICON% 可用爱丽丝的[style5]雨伞[/style5]进行[style3]格挡[/style3]。",
    ("gfxui.int", "global", "flashui_chalkboard_blockumbrella_1_xbox"):
        "处于[style3]锁定[/style3]状态时，按下 %JUMPICON% 可用爱丽丝的[style5]雨伞[/style5]进行[style3]格挡[/style3]。",
    ("gfxui.int", "global", "tut_doublejump"): "跳跃途中再次按下 %JUMPICON% 进行[style3]空中旋跃[/style3]",
    ("alicegame.int", "errors", "loginerrorguest"): "你必须登录非访客账户才能进行游戏。",
    ("gfxui.int", "global", "flashui_profile_blank"): "名称至少需包含 1 个字符，请重新输入。",
    ("gfxui.int", "global", "flashui_medium"): "普通",
    ("gfxui.int", "global", "flashui_togglefocus"): "切换锁定模式",
    ("gfxui.int", "global", "flashui_mouse"): "视角",
    ("gfxui.int", "global", "flashui_inverty"): "反转垂直视角",
    ("gfxui.int", "global", "tut_aiming_xbox"): "按下 %CLICKRSICON% 进入[style3]瞄准模式[/style3]",
    ("gfxui.int", "global", "tut_aimingsnout_xbox"): "按下 %CLICKRSICON% 切换[style3]瞄准模式[/style3]，然后使用 %CAMERAICON% 寻找[style5]猪鼻[/style5]",
    ("gfxui.int", "global", "tut_hysteria_xbox"): "生命值较低时，按下 %CLICKLSICON% 进入[style3]歇斯底里模式[/style3]",
    ("gfxui.int", "global", "tut_inspect_xbox"): "按下 %CLICKRSICON% 进入第一人称视角模式",
    # Fix stray quotes + Xbox 'A' button leaked into WeaponUpgradeHint
    ("gfxui.int", "global", "flashui_weaponupgradehint"):
        "小独角锤锤凭借强大的力量可以击退甚至击倒最强大的敌人。按下确认键进行升级。",
    # Fix missing quote normalization on internal quotes (no stray leading/trailing mismatch)
    ("gfxui.int", "global", "ldn_int_1_3"):
        "《画报新闻》永远充斥着无休止的国内重伤案件和工业灾难. “火柴厂大火, 六名少女失踪” 难道就没有可以预知的事情了吗? 这个世界真是疯了.",
    ("gfxui.int", "global", "wnd_poi_2_8"):
        "《约拿与鲸鱼》对于我来说永远是一个神圣的寓言故事. 现在我也不肯定. 我有自己的“鱼故事”, 没什么特别的就是真实.",
    ("subtitles.int", "subtitles", "1_m_8_drwilson_01"):
        "“要么逃, 要么战”是一个永恒的选择题. 但“逃”通常仅意味着将战斗拖延到别的哪一天. 做出选择吧, 爱丽丝.",
    ("subtitles.int", "subtitles", "movieispaused"):
        "已暂停",
    # PS3 Save Data system messages (PS3.int)
    ("ps3.int", "general", "defaultsavedatatitle"): "爱丽丝：疯狂回归™",
    ("ps3.int", "general", "defaultsavedatasubtitle"): "游戏存档数据",
    ("ps3.int", "general", "defaultsavedatadetail"): "游戏存档数据",
    ("ps3.int", "general", "checkpointdatatitle"): "爱丽丝：疯狂回归™",
    ("ps3.int", "general", "checkpointdatasubtitle"): "检查点数据",
    ("ps3.int", "general", "checkpointdatadetail"): "上次保存的游戏进度检查点",
    ("ps3.int", "general", "persistentdatatitle"): "爱丽丝：疯狂回归™",
    ("ps3.int", "general", "persistentdatasubtitle"): "常驻数据",
    ("ps3.int", "general", "persistentdatadetail"): "已保存的游戏常驻数据",
    ("ps3.int", "general", "configdatatitle"): "爱丽丝：疯狂回归™",
    ("ps3.int", "general", "configdatasubtitle"): "设置数据",
    ("ps3.int", "general", "configdatadetail"): "已保存的设置数据",
}


def read_original_files():
    raw = open(PS3_ORIG_COAL, "rb").read()
    pos = 0
    fc = struct.unpack_from(">i", raw, pos)[0]; pos += 4
    files = []
    for _ in range(fc):
        fname, pos = read_fstr(raw, pos, ">")
        sc = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        secs = []
        for _ in range(sc):
            sname, pos = read_fstr(raw, pos, ">")
            kc = struct.unpack_from(">i", raw, pos)[0]; pos += 4
            kvs = []
            for _ in range(kc):
                k, pos = read_fstr(raw, pos, ">")
                v, pos = read_fstr(raw, pos, ">")
                kvs.append([k, v])
            secs.append([sname, kvs])
        files.append([fname, secs])
    assert pos == len(raw)

    return files


def build_coalesced():
    files = read_original_files()
    pc_ints = {
        f.lower(): parse_ue3_int_file(os.path.join(PC_INT_DIR, f))
        for f in os.listdir(PC_INT_DIR) if f.lower().endswith(".int")
    }

    # Load reviewed term unifications from main_game_en_zh_reviewed.json (17 groups / 37 entries)
    reviewed_map = {}
    with open(REVIEWED_JSON, encoding="utf-8") as f:
        for entry in json.load(f)["coalesced_entries"]:
            if not entry.get("editorial_revision"):
                continue
            uid = entry["stable_id"]
            if uid in reviewed_map or not entry["zh"]:
                raise ValueError(f"Invalid reviewed record: {uid}")
            reviewed_map[uid] = entry
    occurrences = {}

    records = []
    override_log = []
    stats = dict(
        total_int_keys=0,
        non_system_int_keys=0,
        exact_pc_matched=0,
        reviewed_applied=0,
        manual_override_only=0,
        unchanged_credits_or_keys=0,
        unchanged_engine_sys=0,
        chinese_keys=0,
    )

    SYSTEM_INT_FILES = {"core.int", "engine.int", "launch.int", "onlinesubsystemgamespy.int", "startup.int", "xenon.int"}
    SKIP_SECTIONS = {"fontlib", "fonts", "ime", "translation"}

    for fname, secs in files:
        bn = os.path.basename(fname)
        bn_l = bn.lower()
        if not bn_l.endswith(".int"):
            continue
        pc_secs = pc_ints.get(bn_l, {})
        for sname, kvs in secs:
            sl = sname.lower()
            pc_kv = pc_secs[sl][1] if sl in pc_secs else {}
            for kv in kvs:
                k, orig_v = kv[0], kv[1]
                kl = k.lower()
                stats["total_int_keys"] += 1
                is_sys = (bn_l in SYSTEM_INT_FILES) or (sl in SKIP_SECTIONS)
                if not is_sys:
                    stats["non_system_int_keys"] += 1

                uid = f"coalesced/{bn}/{sname}/{k}"
                occurrences[uid] = occurrences.get(uid, 0) + 1
                if occurrences[uid] > 1:
                    uid += f"#{occurrences[uid]}"
                ov_key = (bn_l, sl, kl)
                status = "unchanged"
                new_v = orig_v
                if ov_key in EXPLICIT_OVERRIDES:
                    new_v = EXPLICIT_OVERRIDES[ov_key]
                    old_pc = clean_pc_value(orig_v, pc_kv[kl][1], bn_l, sl, kl) if kl in pc_kv else ""
                    override_log.append(dict(file=bn, section=sname, key=k, en=orig_v, prev_zh=old_pc, new_zh=new_v))
                    if kl in pc_kv:
                        status = "exact_fixed"
                        stats["exact_pc_matched"] += 1
                    else:
                        status = "manual_ps3"
                        stats["manual_override_only"] += 1
                elif not is_sys and uid in reviewed_map:
                    reviewed = reviewed_map.pop(uid)
                    if reviewed["en"] != orig_v:
                        raise ValueError(f"Review source changed: {uid}")
                    cand = reviewed["zh"]
                    pc_cand = clean_pc_value(orig_v, pc_kv[kl][1], bn_l, sl, kl) if kl in pc_kv else orig_v
                    new_v = cand
                    if new_v != pc_cand:
                        status = "reviewed_unified"
                        stats["reviewed_applied"] += 1
                    elif new_v != orig_v:
                        status = "exact"
                        stats["exact_pc_matched"] += 1
                    else:
                        status = "unchanged_same_in_pc"
                        stats["unchanged_credits_or_keys"] += 1
                elif not is_sys and kl in pc_kv:
                    cand = clean_pc_value(orig_v, pc_kv[kl][1], bn_l, sl, kl)
                    new_v = cand
                    if new_v != orig_v:
                        status = "exact"
                        stats["exact_pc_matched"] += 1
                    else:
                        status = "unchanged_same_in_pc"
                        stats["unchanged_credits_or_keys"] += 1
                else:
                    if is_sys:
                        status = "system_preserved"
                        stats["unchanged_engine_sys"] += 1
                    else:
                        status = "unchanged_no_pc_key"
                        stats["unchanged_credits_or_keys"] += 1

                kv[1] = new_v
                has_zh = any(0x4E00 <= ord(c) <= 0x9FFF for c in new_v)
                if has_zh:
                    stats["chinese_keys"] += 1

                if not is_sys:
                    records.append(dict(
                        stable_id=f"coalesced/{bn}/{sname}/{k}",
                        source_file=bn,
                        section=sname,
                        key=k,
                        en=orig_v,
                        zh=new_v if has_zh else "",
                        alignment=status,
                    ))

    if reviewed_map:
        raise ValueError(f"Unused reviewed records: {list(reviewed_map)}")
    # Serialize BE COALESCED_INT.BIN
    out = bytearray()
    out += struct.pack(">i", len(files))
    for fname, secs in files:
        out += pack_fstr_utf16le(fname, ">")
        out += struct.pack(">i", len(secs))
        for sname, kvs in secs:
            out += pack_fstr_utf16le(sname, ">")
            out += struct.pack(">i", len(kvs))
            for k, v in kvs:
                out += pack_fstr_utf16le(k, ">")
                out += pack_fstr_utf16le(v, ">")

    with open(OUT_COAL, "wb") as f:
        f.write(out)

    audit = dict(stats=stats, out_path=OUT_COAL, out_size=len(out), records=records)
    with open(os.path.join(REPORT_DIR, "coalesced_audit.json"), "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2)
    with open(os.path.join(REPORT_DIR, "ps3_console_overrides.json"), "w", encoding="utf-8") as f:
        json.dump(override_log, f, ensure_ascii=False, indent=2)
    print(f"[OK] Built cleaned COALESCED_INT.BIN ({len(out)} bytes, {len(override_log)} PS3 overrides logged)")
    print("  Stats:", json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    build_coalesced()
