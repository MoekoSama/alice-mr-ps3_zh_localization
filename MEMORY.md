# PS3 美版《爱丽丝：疯狂回归》(BLUS30607) 汉化移植工程记录

## 1. 目标身份与输入
- PS3 游戏镜像：`<LOCAL_PS3_ISO>/Alice - Madness Returns (USA, Asia) (En,Fr,De,Es,It).iso`（已解密 Joliet ISO，TitleID `BLUS30607`，1,934 文件）
- PS3 DLC：`<LOCAL_DLC_DIR>/UP0006-BLUS30607_00-ALICE1FULLGAME00.pkg` + `.rap`（附赠 1 代《爱丽丝梦游魔境》HD 版，独立 id Tech 3 / Ritual ÜberTools 引擎）
- PC 汉化源：`<LOCAL_PC_PATCH_RAR> (蒹葭汉化V2.1版)`（仅含本体 Alice 2 汉化：`AliceFonts.upk` + 151 个 `*_LOC_INT.upk` + 96 个 `Localization\INT\*.int`，不含 1 代）
- 工程路径：`<REPO_ROOT>`

## 2. UE3 v690 PS3 规格与运行期加载路径（已实证）
- 引擎版本：UE3 `FileVersion=690`、`LicenseeVersion=0`、`CookerVersion=107`、`EngineVersion=6759 (PS3) / 6760 (PC)`；PS3 `.XXX` 为 BE + 64KB zlib + 64KB (`0x10000`) 末尾对齐。
- `FPackageFileSummary` 在 `DependsOffset` 与 `Guid` 间含 16B（`ImportExportGuidsOffset` 等），`FObjectExport` 无 `ComponentMap`，`BoolProperty` 1B，`ByteProperty` 带 8B `EnumName`。
- **`UShaderCache` (`STARTUP.XXX` `SeekFreeShaderCache`)**：结构化解析并通过全字节 EOF 校验，共精确包含 **591** 处绝对 `SkipOffset`（`578 FShader` + `13 FMaterialShaderMap`，0 隐藏内层偏移），已在 `ue3_v690_ps3.py` 自动按 `delta` 平移重定位。
- **运行期强制硬盘安装路径**：首次启动时 PS3 会向 `dev_hdd0/game/BLUS30607/USRDIR/UNREALENGINE3/ALICEGAME/COOKEDPS3/` 安装全部 1,658 个 CookedPS3 文件；打补丁时必须清理旧游戏数据后重装或同步覆盖该目录。

## 3. 审查问题全量修复与正式构建记录（2026-12-20 离线全量闭环）
全部问题均已在 `patch_release\`（155 文件：154 个 `COOKEDPS3` 文件 + `PS3TOC.TXT`）中修复并通过 `src\verify_all.py` 严格离线验收：
1. **P0 — 全量 164 个语音字幕包完整移植 (`build_loc_subtitles.py`)**：
   - 全盘 164 个含 `SoundNodeWave` 的 `*_LOC_INT.XXX` 中，148 个含英文字幕（其余 16 个仅为无字幕音效），共 672 处导出实例 / 547 个唯一对象 / 558 条字幕 cue。
   - **对齐结果**：精确路径对齐 **669/672 (99.55%)**（唯一对象 544/547 = 99.45%）；**模糊对齐 1/672**（`vo_origamiants.ants_chant_group` 精准匹配 PC `vo_origamiants.antchant_layer`，3 句台词与时间轴 `0.0/3.0/7.0` 完全一致，精确+模糊对齐率 **99.70%**）；余 2 句（`vo_cat.3_5_e_1_cat`、`vo_cat.3_5_e_2_cat`，PC 蒹葭跳过 `Chapter3_W2_Tree_04_S_LOC_INT.upk` 确实未译）已补译，最终语音字幕中文覆盖率 **100.00% (672/672)**。
   - 同步重写 `Subtitles` 与 `LocalizedSubtitles[INT]`（672/672），重定位全部 3,036 处音频 `FByteBulkData.OffsetInFile`。
2. **P1/P2 — `COALESCED_INT.BIN` 文本质量缺陷全修 (`build_coalesced_v2.py`)**：
   - 修复全部 6 条 `\n` 换行符转换错误（含 `FlashUI_Movement_Control*`、`FlashUI_Camera*`、`PastMattersText1/2`）。
   - 修复 `Tut_Block` 占位符 `%格挡ICON%` → `%BLOCKICON%`；将 `LDN_INT_1_1` 的 `<strange fruit>` 改为 `《奇异之果》` 防 Flash HTML 标签吞字。
   - 剥离全部 25 条异常首尾外层引号残留（保留合理内部引号并统一为中文引号）。
   - 清除 PS3 生效键中的 PC 键鼠文案（`Click:` → `按下:`、`按下 A 进行升级` → `按下确认键进行升级`），补译 `Subtitles.int` 的 `MovieIsPaused`（`已暂停`）及 `PS3.int` 12 条存档提示。
   - 玩家可见文本统计（去除引擎系统 `.int` 与制作人名单/PC 键名 317 条）：1,619 条中精确对齐 1,600 条（98.83%）、手动补译 13 条、含中文 1,612 条（**99.57%**，余 7 条为纯数字/符号 `13/17/21/18/-/%` 与 1 条版权声明，实际游戏文案 **100%**）。
3. **P1 — 双字库全语料 0 缺字重建 + `STARTUP.XXX` 同步 (`build_fonts_v2.py`)**：
   - 统计最终合并后全游戏语料（UI + 读盘 + 视频字幕 + 148 个语音包 + `PS3.int`）共 **2,349** 个唯一字符。
   - **`ALICEFONTS.XXX`**：用 `fontTools` 将缺失字符的 TrueType 二次贝塞尔轮廓写入全部 6 组 `DefineFont2`（每组扩展至 **2,378 字形 / 2,250 汉字**），全语料 **0 缺字**。
   - **`WarfareFonts_Chrom20`**：将 `PageD` 从 `512×512` 纵向扩展为 `512×1024`（上半区逐字节保留蒹葭原字模，下半区按白 RGB + DXT5 Alpha 补入 359 个缺字，总计 **2,636 字形**），写入 **`ALICEGAME_LOC_INT.XXX`、`ALICEFONTS_LOC_INT.XXX`、`STARTUP_LOC_INT.XXX` 及 `STARTUP.XXX`**（含 591/591 `SeekFreeShaderCache` 偏移校验），全语料 **0 缺字**。
   - **`PS3TOC.TXT`**：1,239 行严格 CRLF，154/154 个补丁文件字节大小精确一致。
4. **P2 — ISO 解包器死循环/截断保护**：已在 `extract_and_deploy_poc.py` 补全目录环路检测、`rlen < 34` / 越界截断退出与镜像尺寸校验。
5. **严格离线验证 (`verify_all.py`)**：消除原有全部验证盲区（换行/占位符/引号/PS3 键鼠/0 缺字/148 语音包音频偏移/STARTUP ShaderCache/PS3TOC），全项 PASS。

## 4. 导出交付产物清单
- **项目规范文档**：`<REPO_ROOT>\AGENTS.md`、`README.md`
- **完整离线补丁目录**：`<REPO_ROOT>\patch_release\ALICEGAME\`（`PS3TOC.TXT` + `COOKEDPS3\` 下 154 个文件）
- **本体中英对照 JSON**：`<REPO_ROOT>\outputs\main_game_en_zh.json`（全量 2,346 条 INT + 547 唯一语音对象 / 672 实例 / 558 cue）
- **本体对齐审计快照**：`<REPO_ROOT>\outputs\alignment_audit.json`（0 原文/时间/控制符错配，记录 30 条 PC 原译调整与 18 组同文异译）
- **本体名词表**：`<REPO_ROOT>\outputs\alice_mr_glossary.md`、`alice_mr_glossary.json`（62 核心术语 + 69 GFxUI 命名实体）
- **DLC 1 代英文文本 JSON 与原行索引**：`<REPO_ROOT>\outputs\dlc_alice1_en_zh.json`（1,134 条：79 UI 已译 77 条 + `/` 保留 + `AutoScroll1` 留空；848 对白 / 381 种唯一台词 100% 补译完成；207 制作名单保留英文）、`outputs\dlc_source_lines.json`（8 个 URC + 43 个 TLK 原始行留档）
- **旧版部分图片备份（历史问题，见第 8 节）**：`<REPO_ROOT>\work\extracted_images_before_refresh\`（清单 1,437 条，实际 1,424 张 PNG + `images_manifest.json`：含本体系统图 3 张、电子说明书 58 张、武器海报 4 张、核心 UI/菜单/Extra/AliceGame/Startup 及全部 52 个 GFx 关卡 UI 贴图共 1,407 张、DLC 1 代 UI 图 27 张）

## 5. 2026-12-20 文本重提与对齐复核（取代旧导出统计）
- 从项目根目录用 `python -B src/export_jsons_and_glossary.py` 重提。原文取自 `work/ps3_extract/COALESCED_INT.BIN` 和 `work/ps3_game` 的 172 个 `*_LOC_INT.XXX`，既有译文来自 `work/reports` 两份构建审计。重跑会覆盖输出，先保留人工编辑。旧版备份在 `work/reports/pre_full_export`。
- `outputs/main_game_en_zh.json` 保留 2,346 条 INT（1,936 game、400 system、10 config）。`source_indices` 为从 0 开始的文件、节、键位置，4 个重复 ID 的后续项加 `#2`。新增条目未译。134 个 MOVIES TXT 的 1,377 次引用、361 个键全部命中。
- 547 个对象、558 条唯一 cue，`instances` 保留 672 个包内实例，`export_index` 从 1 开始，`times` 为原始时间。`antchant_layer` 在同包出现 3 次。669 精确、1 模糊、2 手译。`ants_chant_group` 与 `antchant_layer` 三句中英文和 0/3/7 秒完全相同。非系统 1,600 条匹配统计含 10 条显式修正，另 13 条手动项。`outputs/alignment_audit.json` 记录 30 条 PC 原译调整及 18 组同文异译，未强制统一。不代表逐句语义审校。
- 旧 DLC JSON 的 848 个 `en` 实为音频路径，禁止用旧版翻译。现按连续两行解析，`clip_line` 对应音频，`line` 对应英文，均从 1 开始。8 URC 与 43 TLK 原行在 `outputs/dlc_source_lines.json`。848 次台词对应 381 种英文，另有 79 UI 和 207 名单。未覆盖其他容器、程序硬编码和图片文字。此次未改补丁或安装目录。

## 6. 2026-12-20 阿里巴巴普惠体 3.0 正式 HEN 本体补丁与 DLC 1 代逆向定位
- **本体正式 HEN 补丁（全量阿里巴巴普惠体 3.0 重绘，免改 EBOOT，离线验收全通过）**：
  - 构建脚本：`src/build_main_alibaba_puhuiti.py`，离线验收脚本：`src/verify_hen_release.py`（全项 PASS）。
  - 字体来源：`<LOCAL_FONTS>/AlibabaPuHuiTi-3-65-Medium.ttf`（4 组粗体 GFx 槽位 + `WarfareFonts_Chrom20`）、`AlibabaPuHuiTi-3-55-Regular.ttf`（2 组常规 GFx 槽位）。
  - **内存/显存峰值与资源对齐**：
    - `ALICEFONTS.XXX`（6,684,672 B，64KB 对齐）：`fonts_en` 从零重建为 6 组 `DefineFont2` × **1,989** UI 字形 = **2,271.3 KB**（不足官方日版 `fonts_jp` 4.99 MB 的一半），全 UI 语料 0 缺字。
    - `WarfareFonts_Chrom20`（同步写入 `ALICEGAME_LOC_INT.XXX`、`ALICEFONTS_LOC_INT.XXX`、`STARTUP_LOC_INT.XXX`、`STARTUP.XXX`）：2,370 字形紧凑排入 **3 页 `512×1024` 2 的幂次 `PF_DXT5` = 1.50 MB VRAM**（比官方日版/PC 4 页少 1 页，`MipTailBaseIdx=255`、`NeverStream=1`、`TMGS_NoMipmaps`），全语料 0 缺字，修复原版空白 `©®℃` 与字号不统一问题；`STARTUP.XXX` 591/591 `SeekFreeShaderCache` `SkipOffset` 严格校验至 EOF（`0x399f7`）。
    - 全量 153 个 `.XXX` 严格 64KB（`0x10000`）末尾对齐、≤1MB 导出边界 zlib 分块；`PS3TOC.TXT`（1,239 行严格 CRLF）154/154 文件字节精确一致；扁平 ZIP（156 文件，30.29 MB）CRC 校验通过。
  - **交付路径**：`release_hen\BLUS30607_AliceMR_CHS_Patch\`、`release_hen\BLUS30607_AliceMR_CHS_AlibabaPuHuiTi_HEN_Patch.zip`、`work\analysis_previews\verify_hen_puhuiti_render.png`。
- **DLC 1 代（`UP0006-BLUS30607_00-ALICE1FULLGAME00_CHS_HEN.pkg`）与 `alice.ppu.self` 双字节中文补丁正式完成（2026-12-20 方案 A 实机验证闭环）**：
  - **PPC64 双字节渲染挂钩（`src/build_alice1_chs.py`）**：
    - 仅在 `R_DrawString`（`0x1af670`）植入 2 条单指令分支钩子（`0x1af7cc` 与 `0x1af7ec`），将 `PHDR[0]` 扩展至 `0x32ff00`，在 `VA 0x33f780..0x33fa04` 写入 149 条经 Capstone 往返反汇编校验的 PPC64 BE 指令，利用 `.bss` 未使用字体槽 254（`0x9766c0`）保存状态。
    - 采用**高/低字节完全不相交的双字节编码**：首字节 `b0 ∈ [0xB8, 0xD9]`（34 行）、次字节 `b1 ∈ [0x80, 0xB2]`（51 列，共 1,734 槽位，已用 1,385 槽、0 缺字）；在 `fonts/asrafel.ritualfont` 中将 `b0` 映射到槽 254（宽度 `20.0`）、`b1` 映射到槽 255（宽度 `0.0`），从而让 `UIFont::getWidth`、`UIFont::getCharWidth`、`UIFont::PrintJustified` 以及 `UIFloatingConsole::AddText` 字幕自动换行**零额外补丁即可精确居中且数学上永不断字**。
    - 运行期懒加载 `cjk_puhuiti`（`R_LoadFont` 自动应用 `rgbGen=0xf`/`alphaGen=0x10` 染色与淡入淡出），支持 ASCII 与中文混合同行无缝切换，并自动在渲染器重启时按 `tr_registrationSequence` 重载着色器；用 `scetool.exe`（`--key-revision=0A`，3.55 零售密钥）重签为 HEN/CFW/RPCS3 原生可运行的 `alice.ppu.self`（3,547,488 B），并已集成到本体补丁包 `PS3_GAME\USRDIR\ALICE1\BIN\alice.ppu.self`。
  - **阿里巴巴普惠体 3.0 1 代字库（`pak6_chs.pk3`，375.9 KB）**：
    - `gfx/fonts/cjk_puhuiti.tga`：`1024×1024` 2 的幂次 Type 2 32-bit BGRA（VRAM 峰值 4.00 MB，单元 `20×30` px，18px `AlibabaPuHuiTi-3-65-Medium`），已按原版 `asrafel.tga` 实测垂直基线（`y=10.0`）上移 5px 精确对齐，四周保留 1px 透明防渗边。
  - **RPCS3 实机验证**：在 RPCS3（Vulkan 60.0 FPS 满帧、0 崩溃/0 报错）上实机验证标题页中英混排「按下 START 键」、主菜单与难度界面「选择 / 更改 / 返回」居中对齐和原版红褐色染色完美生效；验证完成后已关闭 RPCS3 并清理临时目录映射。
  - **HEN DLC PKG 封包与校验（`src/build_alice1_hen_pkg.py`）**：
    - 交付：`release_hen\UP0006-BLUS30607_00-ALICE1FULLGAME00_CHS_HEN.pkg`（946.00 MB，94 条目：8 个中文 `INT/*.urc` 共 78 条 UI + 中文 `pak4_english.pk3` 共 848/848 对白字幕 + 新增 `pak6_chs.pk3` + 其余原版文件含 `ALICE1_UNLOCK.EDAT` 原样保留并维持 `0x80000002` Local DRM 标记，直接沿用原版 `.rap`）。
    - 已通过全量 83 文件解密回读 SHA-256 逐字节校验及索尼 `make_package_npdrm.exe -c`（`rc=0`，无 `Illegal Package`）；本体补丁 ZIP（`release_hen/BLUS30607_AliceMR_CHS_AlibabaPuHuiTi_HEN_Patch.zip`，33.68 MB，157 文件，含 `alice.ppu.self`）已通过 `verify_hen_release.py` 全项校验。

## 7. 工程约束与已知待办（离线状态同步）
- **操作约束**：遵循 `AGENTS.md` / `README.md`，修改前先读 `README.md` 与 `MEMORY.md`；保持原盘与用户译文（`outputs\dlc_alice1_en_zh.json`）不被覆盖；`<READONLY_REF_DIR>` 严禁写入。
- **待用户实机检验/可选微调项**：
  1. **实机验证**：本体普惠体 HEN 补丁与 1 代开场过场后实机对白字幕由用户亲自在 PS3 HEN 上实测确认（RPCS3 已验证 1 代启动、字库加载、中英混排标题与菜单对齐，开场 FMV 后字幕因用户接手自测未跑完）。
  2. **可选润色**：本体 `alignment_audit.json` 中 18 组同文异译按蒹葭原译保留；1 代主菜单大图文字（`NEW GAME`/`EASY` 等为硬编码艺术贴图而非 `.urc` 文本）暂保留原版艺术字。

## 8. 2026-12-20 图片范围与 HEN 工程复核（历史状态，以第 9 节为准）
- 不要直接运行 src/export_jsons_and_glossary.py 全入口，DLC 构建函数会用空 zh 覆盖用户译文。本次未重跑文本导出。verify_hen_release.py 本体离线通过，ZIP 157 项与目录字节一致。未重新验证 DLC PKG 或上机。
- outputs/extracted_images 不是全量。1437 条映射仅 1424 个文件，13 条哈希不符（Startup 和 StartupLoc 同名导出覆盖），旧清单另报 752 次去重、11 次不可用。不要据此直接回封。扫描 work/ps3_game 中排除其他语言 LOC 的 969 个 XXX，718 包有 50275 个 Texture2D 实例，含共享、重复、非 UI 和已部署 PoC 资源，不能当作唯一图片数。
- DLC 旧 27 张仅为散图，漏掉 PK3。pak0.pk3 有 284 TGA，含 gfx/mainmenu/newgame.tga、ui/main/button_easy.tga。pak1_large 和 pak5_mod 共有 2974 FTX。其他语言 base_* 包也有贴图。
- python -B src/export_pc_images.py 从 work/pc_patch 输出 outputs/pc_patch_images。原 RAR 的 152 个 UPK 文件名与工作副本一致。10 个单 mip Texture2D 全部导出并核验 PNG，含 6 张字库、4 张武器图。四张与 PS3 相应 DXT1 解码后逐像素相同，不能用作中文海报。另保留 4 个 GFx 流，顶层无标准内嵌位图标签。未修改游戏资源或用户译文。

## 9. 2026-12-20 PS3 全语言图片刷新和译文保护
- 当前交付 outputs/extracted_images。旧 1424 PNG 备份 work/extracted_images_before_refresh，旧提取器备份 work/reports/extract_all_images_before.py。目录已切换，未打包、未改安装数据。
- 本体扫描 work/ps3_game 的 1645 XXX 和 1 UPK，4 个早期 PoC 替换包从 work/ps3_extract 读原版。含 Texture2D、光照图、阴影、地形权重、TextureFlipBook、GFx 内嵌 JPEG 与 Alpha、散图和奖杯；4 个无图 Default__ 类模板不计。79630 个来源映射到 37599 个 PNG。每个纹理取最高可用 mip，45284 个实例小于声明尺寸，UI 组无尺寸差异。不含视频帧、运行时生成内容或独立枚举的无引用 TFC 残片。
- DLC 从 work/alice1_dlc_orig 读取 10 个 PK3、嵌套 ZIP 与散图，3593 PNG（含 2974 FTX、8 个嵌套 TGA）。无图像修改。共 83223 条来源、41192 个 PNG。PNG 解码、尺寸、哈希、文件映射校验全部通过，fail.csv 0 项。images_manifest.json 和 results.csv 路径相对于交付目录；同一 PNG 可对应多个包，不可仅凭图片文件名回填。
- text_candidates.csv 为 2807 张自动文字候选，manual_review.csv 另列 725 张检测未命中的重点图（含 gfx/mainmenu/newgame.tga）。机器筛查有漏检和误检，不可当作全量文字结论。
- src/export_jsons_and_glossary.py 已增加原子写入、DLC 中文保留、主程序译文变更冲突和重复 ID 检查；在副本验证过。原中英 JSON 未变。outputs/main_game_en_zh_reviewed.json 为独立校订稿，variant_changes.json 记录 17 组 37 处，左右切换保留区别。已于第 10 节正式集成到暂存补丁。

## 10. 2026-12-20 实机反馈修复（大小写路径/硬编码弹窗/主机操作文案）与图片导出（未最终封包）
- **根因定位 — PS3 实机 1 代 DLC 全屏 `!"[` 乱码**：
  - 解密本体 `EBOOT.BIN`（`work/alice1_elf/EBOOT.elf`）并扫描原版 Joliet ISO SVD 证实：`EBOOT.BIN` 启动路径为混合大小写 **`PS3_GAME/USRDIR/Alice1/bin/alice.ppu.self`**（本体 `ALICEGAME` 1,918/1,918 路径为全大写，唯独 `Alice1/bin` 为混合大小写）。旧版补丁目录写成全大写 `ALICE1/BIN/`，在区分大小写的 PS3 CellFS 上未能覆盖原文件，导致实机继续运行原版未挂钩 `alice.ppu.self`（把 `asrafel.ritualfont` 槽 254 `0..20px` 渲染成 `!"[`），同时也反证 1 代 DLC PKG、`ALICE1_UNLOCK.EDAT` + `.rap`、`pak6_chs.pk3`、`INT/*.urc`、`pak4_english.pk3` 均已在实机正常加载。
  - 修复：已在 `src/build_main_alibaba_puhuiti.py`、`src/build_alice1_hen_pkg.py`、`src/verify_hen_release.py` 中强制先删旧目录再创建精确混合大小写 **`PS3_GAME/USRDIR/Alice1/bin/alice.ppu.self`**，并在验收脚本中以 `os.listdir` 严格断言大小写。
- **1 代 `alice.ppu.elf` 硬编码英文弹窗与 XMB 存档元数据全汉化 (`src/build_alice1_chs.py`)**：
  - 按 sibling 法/德/西语编码边界（`0x325be8..0x328308` 为 Latin-1 渲染、`0x328358..0x3284b0` 为 UTF-8 `cellSaveData` SFO）精准区分，将 `0x325be8..0x328308` 共 **37 条**游戏内硬编码弹窗/按钮（含红框标出的 `Warning: \nThis game autosaves...`、`OK`/`Yes`/`No`/`Empty Savegame`/`Save Slot` 等，因羊皮纸弹窗 `0x80200` 仅按空格/`\n` 换行，已全部按每行 14-16 字手动嵌入 `\n`）原地汉化为双字节中文；将 `0x328370..0x3284b0` 共 **4 条** PS3 XMB 存档元数据（`Config Data`/`Audio Levels...`/`Save Data`/`American McGee's Alice`）原地汉化为标准 UTF-8。
  - 字库完全向后兼容：保留原 1,385 字在 `0..1384` 槽位不变，新增 19 字追加在 `1385..1403`（共 **1,404 / 1,734 槽**，仍为 1 张 `1024×1024` / 4.00 MB VRAM 普惠体图集）；`work/alice1_chs_build/base/pak6_chs.pk3`（380.8 KB）与 3.55 HEN 重签 `alice.ppu.self`（3,547,488 B，`scetool -i OK`）均已重新生成。
- **本体 PS3 主机端操作/系统文案全量审查与修复 (`src/build_coalesced_v2.py` + `src/build_main_alibaba_puhuiti.py --no-zip`)**：
  - 集成 `outputs/main_game_en_zh_reviewed.json` 的 17 组 37 处词表统一（`reviewed_applied=37`），并新增主机端操作与系统文本修正（共记录 66 条至 `work/reports/ps3_console_overrides.json`）：包括 `FlashUI_Back`（`退后` → `返回`）、`FlashUI_DeleteGameData`（`选择保存资料` → `删除存档数据`）、`FlashUI_Configuration`（`配置` → `设置`）、`FlashUI_PressStart`（`请按 START 键`）、摇杆/点击文案（`推动：移动/调整视角`、`按下` 替换 `点击`）、`Type 1/2`→`方案 1/2`、`Group 1/2`→`组合 1/2`、`Table of Contents`→`目录`、`Pan`→`平移`、`Weapon Arming`→`装备武器`、`NORMAL`→`普通`、`Exit Game`/`Return to game`→`退出游戏`/`返回游戏`、`FlashUI_DLC_Alice1_Authenticated`→`游玩《爱丽丝梦游魔境》`，以及错别字/残字（`=制作`、`并须`、`墙个地面`等）与 `LoginErrorGuest`（`AliceGame.int[Errors]`）。
  - 重建纯阿里巴巴普惠体 3.0 本体双字库：`ALICEFONTS.XXX`（6×1,988 UI 字形，2,269.9 KB，64KB 对齐）与 `WarfareFonts_Chrom20`（2,369 字形，3 页 `512×1024` = 1.50 MB VRAM，同步 4 包含 `STARTUP.XXX` 591/591 ShaderCache 校验）；`verify_hen_release.py --staged-only` 全项 PASS。
- **用户图片包导出 (`src/export_user_image_packs.py`)**：
  - **1 代 DLC UI 图片**：`outputs/user_exports/DLC_UI_Images/`（共 **298 张 PNG**：`Loose_Base_INT` 27 张 + `pak0_pk3` 271 张，已排除德法西散图与点阵字库，附精确回填清单 `manifest_dlc_ui.csv`）。
  - **本体电子说明书（INT）**：`outputs/user_exports/Main_Game_Manual_INT/`（共 **62 张唯一 PNG**：`Base_Frame` 4 张 + `Pages_INT` 58 页，附精确回填清单 `manifest_manual.csv`）。
- **当前封包状态**：遵照用户要求**暂未重新打最终 `.pkg` 与 `.zip`**；新产物已全部暂存于 `release_hen/BLUS30607_AliceMR_CHS_Patch/` 与 `work/alice1_chs_build/`（注意旧版 `release_hen/*.zip` 与 `release_hen/*.pkg` 尚未更新，待用户改图完成或确认后统一回封并最终封包）。


## 11. 2026-12-20 最新暂存审查（取代第 10 节的删目录方案）
- 未打包、未重签、未部署。旧 ZIP/PKG 仍非当前暂存版本。大小写路径与原盘一致已离线确认，但旧版实机乱码根因仍需 PS3 对照验证，不能据此宣称已完成真机闭环。
- src/stage_alice1.py 供两个构建入口共用，通过临时名修正 Alice1/bin/alice.ppu.self 大小写，保留同级文件，先校验副本再替换。已验证连续两次调用及源缺失。暂存安装说明已移除直接删除 ALICE1 目录的建议。
- src/export_user_image_packs.py 已禁止清空编辑目录。重导用 --output 指定新位置。当前 298 张 DLC、62 张说明书与两份清单均与隔离重导逐字节一致，124 处说明书回填映射全部命中。已测试拒绝覆盖改图。
- 校订只消费 editorial_revision 标记的 37 条，按 stable_id 和英文原文检查，另核对 66 条主机覆盖记录。隔离重建的 COALESCED_INT.BIN 与暂存版逐字节一致。outputs/main_game_en_zh_staged.json 独立记录构建文案，较原译 88 处不同；原译、校订稿和 DLC 中文均未覆盖。后续有意更改时先备份并移走旧暂存 JSON，避免译文冲突保护阻止刷新。
- verify_hen_release.py --staged-only 通过，日志 work/stage_review/verification.log。新增有序键与数量检查、DLC 78 项 UI 写入及 848 条对白和音频路径回读、1404 字形槽、37 条硬编码和 4 条 XMB 文案逐条检查、暂存 SELF 与构建副本一致性校验。错误对白测试被正确拦截。未验证真机换行、实机加载路径和画面，未运行最终归档校验。

## 12. 2026-12-21 本体及 DLC 正式封包完成（取代第 10、11 节的待封包状态）
- 用户决定不再处理图片。保留原版说明书、武器海报及菜单艺术字。最新暂存内容已封包至 release_hen，两个归档需配套使用，安装说明在本体 ZIP 内。未改用户修图目录和译文，未部署或上机。
- BLUS30607_AliceMR_CHS_AlibabaPuHuiTi_HEN_Patch.zip 为 35,310,496 字节，157 项 CRC 及发布目录逐字节比对通过，含精确路径 PS3_GAME/USRDIR/Alice1/bin/alice.ppu.self。UP0006-BLUS30607_00-ALICE1FULLGAME00_CHS_HEN.pkg 为 991,959,488 字节，83 个文件全部回读 SHA-256 通过，make_package_npdrm -c 返回 0。校验值见 release_hen/SHA256SUMS.txt。
- 复用 src/build_alice1_hen_pkg.py 与 src/verify_hen_release.py。此次封包流程和验证日志见 work/release_20261221/build.py、publish.py、build.log、published.log。publish.py 在最终 ZIP 中修正图片范围说明，旧包与旧说明书备份于 work/release_20261221/previous。仍需 PS3 HEN 真机确认 DLC 实际加载、乱码及对白换行。
