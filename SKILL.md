---
name: creator-data-recovery
description: >-
  Ultra-simple 2-touchpoint multi-platform creator data recovery workflow ("数据回收") for Douyin,
  Bilibili, WeChat Channels (视频号), Kuaishou (快手), and Xiaohongshu (小红书, read-only data pull).
  The creator completes all setup in ONE upfront pass (table format + scope + QR login), waits
  hands-off while the agent pulls all 5 platforms, aligns videos, captures ordered Day-N curve &
  game-handle screenshots, orders manual photos, and exports paste-ready Excel files, then does
  ONE final pass to paste and drag photos into the target sheet.
---

# Creator Data Recovery (五平台极简两段式数据回收)

**Core Design Principle: Only disturb the user TWICE — once at the start, once at the end.**

```text
[Touchpoint 1 · Start (2 min)]
  User sends table format + scope (+ optional phone photos) & scans QR codes once
        │
        ▼
[Hands-Off Automated Run (0 interruptions)]
  Agent runs scripts/run_recovery.py end-to-end:
  5-platform read-only pull (DY / Bili / WX / KS / XHS)
  → Cross-platform match & Top-N sort
  → WX clickable short links
  → Ordered Day-N curve & component screenshots (+ visual QA)
  → Ordered manual photos (if provided)
  → Zero-misalignment Excel + handover checklist
        │
        ▼
[Touchpoint 2 · Final Delivery (1 pass)]
  User pastes the Excel once & drags ordered 01..NN photos into the sheet
```

> **Hard Safety Rules (NEVER violate)**
> 1. **100% Read-only on ALL creator backends**: Never publish, edit, delete, or modify any video/note on any platform.
> 2. **Xiaohongshu read-only is safe; auto-publishing is strictly forbidden**: Fetching read-only note metrics from `creator.xiaohongshu.com/new/note-manager` is enabled by default and safe; **never** run write/auto-publish scripts on Xiaohongshu (that triggers account bans).
> 3. **Never touch online cloud sheets directly**: Do NOT auto-edit Tencent Docs / Feishu / DingTalk online sheets. Always generate local paste-ready `.xlsx` files + an ordered photo folder so the creator pastes safely in one shot.
> 4. **Zero-cookie-leakage**: Keep all browser sessions strictly inside a local isolated `--profile-dir` (never export or upload cookies).

---

## Stage 1: Upfront Setup — Do All User Work Once (开工一次搞定)

**NEVER ask piecemeal questions across multiple turns.** Combine table format intake, recovery rules, optional phone photos, and QR login into ONE smooth upfront pass:

### 1.1 One-Shot Intake
Send the concise checklist in [references/intake-checklist.md](./references/intake-checklist.md) to collect:
1. **Target table format**: sample `.xlsx`/`.csv`, pasted header row, or cloud sheet screenshot.
2. **Recovery rules** (all have sensible defaults):
   - Game/topic include & exclude keywords + publish date range (`YYYY-MM-DD` to `YYYY-MM-DD`).
   - Platforms (default all 5 read-only: `douyin`, `bilibili`, `channels`, `kuaishou`, `xiaohongshu`; main platform default `douyin`).
   - Metric window: exact **Day-N (e.g. Day-7 / 168h)** cumulative stats vs. current cumulative stats; all matched or Top N + any mandatory strong-node videos.
   - Creator fixed columns (affiliation, nickname, main profile URL, track) + protected cloud-sheet dropdown columns to keep blank.
   - *(Optional)* Any existing phone screenshots folder (e.g. Kuaishou game-handle mobile screenshots) if the user already has them ready.

Save the confirmed spec as `<work_dir>/recovery_config.json` (starting from [config/default_schema.json](./config/default_schema.json)), matching the user's `schema.headers`, `schema.column_keys`, `schema.group_level_keys`, and `schema.blank_keys` **100%**.

### 1.2 One-Shot Guided QR-Code Login
Immediately check login status and open all needed creator tabs at once so the creator finishes all QR scanning in one go (reusing an existing `--profile-dir` avoids re-scanning):

```powershell
# Default: all 5 platforms (Douyin, Bilibili, WeChat Channels, Kuaishou, Xiaohongshu read-only)
python -X utf8 scripts/login_platforms.py --profile default --platforms douyin,bilibili,channels,kuaishou,xiaohongshu
```

Tell the user: *"扫码完成后回我一句「好了」，接下来全程交给我后台自动跑完，不用管我，做好最终表格和按序编号截图包后一次性发你。*"

---

## Stage 2: Hands-Off Automated Pipeline — Zero User Interruptions (中间全自动跑完)

Once login is confirmed, run the single orchestrator script `scripts/run_recovery.py` so the entire middle pipeline finishes unattended:

```powershell
python -X utf8 scripts/run_recovery.py `
  --config "<work_dir>/recovery_config.json" `
  --work-dir "<work_dir>" `
  --out-dir "<out_dir>" `
  --profile default
```

Optional flags:
- `--profile-dir "<existing_dir>"` — reuse an existing local Chrome profile.
- `--skip-xhs` — skip Xiaohongshu if the user did not log in or does not need it.
- `--manual-photos-dir "<dir>" --manual-label "快手手柄" --manual-col "S" --manual-row-offset 3` — also sort & rename user's raw phone screenshots in the exact same run.
- `--skip-wx-links` / `--skip-screenshots` — skip optional browser stages when not needed.

**Do NOT stop mid-way to ask the user about missing matches or partial platform failures.** `run_recovery.py` logs any missing cross-platform matches, skipped/unlogged platforms, or undetected Douyin anchors into `<out_dir>/recovery_summary.json` so they are presented cleanly in Stage 3.

### Mandatory Agent Visual QA (Before Notifying User)
Before waking the user for Stage 3, the agent MUST independently inspect:
1. `<out_dir>/recovery_summary.json` and the generated Excel row/column counts.
2. At least **3 captured screenshots** (first, middle, last) in `<out_dir>/01_主平台数据截图/` and `<out_dir>/02_抖音组件截图/` to verify:
   - Hover tooltip timestamp matches `publish_time + N days`.
   - Numbers and game-handle badges are sharp and unobscured.
   - Zero login popups or blank canvases.

---

## Stage 3: Final Handover — One Last Pass for the User (收尾一次交付)

Present everything in one clean summary message with clickable file paths:
1. **Paste-ready Excel files**:
   - `数据回收_合并终版_防错位.xlsx` (merged group columns, protected dropdown columns left blank, **zero floating images** so cloud sheets never misalign; includes `拖图顺序对照表` and `收益与红线测算`).
   - `数据回收_零合并备用版.xlsx` (flat backup if the cloud sheet rejects merged-cell paste).
2. **Ordered Screenshot Folders (`01_`..`NN_` matching exact Excel row order)**:
   - `01_主平台数据截图/` — exact Day-N cumulative curve hover screenshots.
   - `02_抖音组件截图/` — cropped video header + game-handle proof.
   - `03_<手工截图>按序/` — ordered phone screenshots if provided.
3. **One-Glance Verification & Action List** (`填表交接说明.md`):
   - Exact paste range (e.g. `A2:U61`).
   - Any flagged items (missing cross-platform matches, unlogged platform, ratio redline warning).
   - If the user wants to tweak a match or drops phone screenshots at the end, edit `selected.json` / drop photos and run **3-second fast rebuild** (no browser re-fetch):

```powershell
python -X utf8 scripts/run_recovery.py `
  --config "<work_dir>/recovery_config.json" `
  --work-dir "<work_dir>" `
  --out-dir "<out_dir>" `
  --rebuild-only --keep-selected `
  --manual-photos-dir "<work_dir>/phone_photos" --manual-label "快手手柄"
```

---

## Modular Scripts & Reference Docs

All sub-steps remain callable individually when needed (`login_platforms.py`, `collect_multi_platform.py`, `match_and_select.py`, `fetch_wx_short_links.py`, `capture_ordered_screenshots.py`, `order_manual_photos.py`, `export_recovery_excel.py`).

- [references/intake-checklist.md](./references/intake-checklist.md) — One-shot Stage-1 intake message & custom table mapping guide.
- [references/platform-notes.md](./references/platform-notes.md) — Five-platform API quirks, Shadow DOM notes, DPI lock, and Xiaohongshu read-only safety boundary.
