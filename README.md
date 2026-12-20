# Alice MR PS3 CHS
PS3 BLUS30607 localization. Python 3 scripts live in src. Inputs and audit reports live in work. Text exports live in outputs. Game patches live in patch_release.
## Text export specification (2026-12-20)
Read original COALESCED_INT.BIN and all English localization packages. Keep every INT occurrence including system and font settings. Preserve translations, assign unique IDs, and retain package, one-based export index and cue times. Validate 2346 INT records and 672 subtitled instances against original sources before publication. Stop on unmatched translations or inconsistent duplicate texts. Check movie references. Keep DLC inventory separate.
Run python -B src/export_jsons_and_glossary.py from this directory. Back up edited translations first. DLC dialogue uses a quoted WAV path followed by an unquoted subtitle. Preserve both line numbers. The alignment audit is a separate snapshot.

## PC patch image inventory (2026-12-20)
Scan all 152 UPK files under work/pc_patch. Export every Texture2D mip 0 to lossless PNG with unique source IDs under outputs/pc_patch_images. Preserve GFx raw streams and check bitmap tags. Verify pixel roundtrip and compare weapon textures against PS3. Do not overwrite existing translations, releases or PS3 image exports. Inventory counts refer to export instances, not distinct artwork.

## PS3 image refresh (2026-12-20)
Scan all languages, use original pre-PoC copies, include inline and TFC textures, GFx bitmaps, loose PNGs, trophy icons, DLC loose and PK3 images. Keep one source row per instance and reuse only identical content. Record unhandled data and review suspected lettering. Stage in work/image_stage, verify decoded sizes, hashes and mapping, then replace outputs/extracted_images with backup. Protect translated JSON and do not build packages.

### Reproduce the PS3 image inventory
Use a fresh work/image_stage and fresh screening CSVs. Run from the project root. The verifier requires both source trees and does not publish automatically.

    python -B src/extract_all_images.py
    python -B src/export_dlc_images.py
    python -B src/screen_images.py work/image_stage/Main work/reports/main_screen.csv
    python -B src/screen_images.py work/image_stage/DLC work/reports/dlc_fast.csv
    python -B src/verify_image_export.py

Keep every row of results.csv for backreferences. File paths are relative to the exported root. PNGs store the highest available mip, not every mip or video frame. Review text_candidates.csv and manual_review.csv together. Preserve prior exports before promotion.

## Staging review
Preserve user edits during re-export and directory case correction. Keep original, reviewed and staged translations separate. Verify ordered keys, all console overrides, DLC dialogue, UI and the actual staged font files. Use isolated test copies for failure cases. No deployment, signing or packaging in this review.

Use python -B src/export_user_image_packs.py --output work/new_image_review with a fresh destination. Existing editing folders are protected. The console export now writes outputs/main_game_en_zh_staged.json. Preserve that snapshot before refreshing after intentional content changes. Use python -B src/verify_hen_release.py --staged-only for offline checks without creating packages.
