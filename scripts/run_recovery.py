"""
One-Shot Unattended Recovery Orchestrator ("Hands-Off Middle Stage").
Designed for the 2-touchpoint creator workflow:
  1. Start (User does everything once): share table format + rules + QR login (+ optional manual photos).
  2. Middle (THIS SCRIPT - 100% hands-off):
       collect_multi_platform -> match_and_select -> fetch_wx_short_links ->
       capture_ordered_screenshots -> order_manual_photos (if provided) ->
       export_recovery_excel -> write summary.json with any flagged items.
  3. End (User does final pass once): paste Excel + drag ordered photos (+ optional --rebuild-only).
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

TZ8 = timezone(timedelta(hours=8))
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def run_step(title: str, cmd: list[str], allow_fail: bool = False) -> tuple[bool, str]:
    print(f"\n{'=' * 60}\n[STEP] {title}\n[CMD]  {' '.join(cmd)}\n{'=' * 60}", flush=True)
    cp = subprocess.run(cmd, check=False)
    if cp.returncode != 0:
        msg = f"{title} exited with code {cp.returncode}"
        if allow_fail:
            print(f"[WARN] {msg} (continuing hands-off pipeline)", flush=True)
            return False, msg
        raise RuntimeError(msg)
    return True, "ok"


def build_summary(cfg: dict, raw_path: str, selected_path: str, out_dir: str, warnings: list[str]) -> dict:
    raw = {}
    if os.path.exists(raw_path):
        with open(raw_path, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
    items = []
    if os.path.exists(selected_path):
        with open(selected_path, "r", encoding="utf-8-sig") as f:
            items = json.load(f)

    platforms = [p.lower() for p in (cfg.get("platforms") or ["douyin", "bilibili", "channels", "kuaishou", "xiaohongshu"])]
    platform_counts = {p: len(raw.get(p) or []) for p in platforms}

    missing_matches = []
    missing_anchors = []
    for entry in items:
        rank = entry.get("rank")
        main_plat = entry.get("main_platform") or cfg.get("main_platform") or "douyin"
        m_item = entry.get(main_plat) or entry.get("douyin") or {}
        title = (m_item.get("description") or m_item.get("title") or "").split("#")[0].strip()[:24]
        miss_plats = [p for p in platforms if p != main_plat and not entry.get(p)]
        if miss_plats:
            missing_matches.append({"rank": rank, "title": title, "missing_platforms": miss_plats})
        if main_plat == "douyin" and not m_item.get("has_game_anchor"):
            missing_anchors.append({"rank": rank, "title": title})

    return {
        "generated_at": datetime.now(TZ8).strftime("%Y-%m-%d %H:%M:%S"),
        "campaign_name": cfg.get("campaign_name", ""),
        "selected_count": len(items),
        "platform_raw_counts": platform_counts,
        "warnings": warnings,
        "missing_platform_matches": missing_matches,
        "douyin_anchor_not_detected": missing_anchors,
        "deliverables": {
            "merged_excel": os.path.join(out_dir, "数据回收_合并终版_防错位.xlsx"),
            "flat_excel": os.path.join(out_dir, "数据回收_零合并备用版.xlsx"),
            "handover_md": os.path.join(out_dir, "填表交接说明.md"),
            "out_dir": out_dir,
        },
    }


def main():
    parser = argparse.ArgumentParser(description="One-shot hands-off multi-platform data recovery runner")
    parser.add_argument("--config", required=True, help="Path to recovery_config.json")
    parser.add_argument("--work-dir", required=True, help="Working directory for raw_data.json & selected.json")
    parser.add_argument("--out-dir", required=True, help="Final deliverables directory (Excel + ordered screenshots)")
    parser.add_argument("--profile", default="default", help="Local browser profile name")
    parser.add_argument("--profile-dir", default=None, help="Optional existing Chrome user-data directory")
    parser.add_argument("--channel", default="chrome", help="Browser channel: chrome or msedge")
    parser.add_argument("--skip-xhs", action="store_true", help="Skip Xiaohongshu read-only fetch")
    parser.add_argument("--skip-wx-links", action="store_true", help="Skip WeChat Channels short-link clicker")
    parser.add_argument("--skip-screenshots", action="store_true", help="Skip Douyin Day-N & anchor screenshots")
    parser.add_argument("--manual-photos-dir", default=None, help="Optional folder of user's raw manual/phone photos")
    parser.add_argument("--manual-label", default="快手手柄", help="Filename tag for ordered manual photos")
    parser.add_argument("--manual-col", default="S", help="Target column letter for manual photos")
    parser.add_argument("--manual-row-offset", type=int, default=3, help="0-based platform offset inside group (default 3 for Kuaishou)")
    parser.add_argument("--manual-mapping", default=None, help="Optional JSON mapping rank -> filename for manual photos")
    parser.add_argument("--manual-mode", choices=("by-name", "by-mtime"), default="by-name")
    parser.add_argument(
        "--rebuild-only",
        action="store_true",
        help="Reuse existing raw_data.json/screenshots: re-run match (unless --keep-selected), order manual photos, and re-export Excel in seconds",
    )
    parser.add_argument("--keep-selected", action="store_true", help="With --rebuild-only, keep manually edited selected.json")
    args = parser.parse_args()

    os.makedirs(args.work_dir, exist_ok=True)
    os.makedirs(args.out_dir, exist_ok=True)

    with open(args.config, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)

    py = sys.executable
    raw_path = os.path.join(args.work_dir, "raw_data.json")
    selected_path = os.path.join(args.work_dir, "selected.json")
    summary_path = os.path.join(args.out_dir, "recovery_summary.json")

    profile_args = ["--profile", args.profile, "--channel", args.channel]
    if args.profile_dir:
        profile_args += ["--profile-dir", args.profile_dir]

    platforms = [p.lower() for p in (cfg.get("platforms") or ["douyin", "bilibili", "channels", "kuaishou", "xiaohongshu"])]
    warnings: list[str] = []

    if not args.rebuild_only:
        collect_cmd = [
            py, "-X", "utf8", os.path.join(SCRIPT_DIR, "collect_multi_platform.py"),
            "--config", args.config,
            "--out", raw_path,
            *profile_args,
        ]
        if args.skip_xhs:
            collect_cmd.append("--skip-xhs")
        run_step("1/5 只读拉取多平台数据", collect_cmd, allow_fail=False)

    if not (args.rebuild_only and args.keep_selected and os.path.exists(selected_path)):
        run_step(
            "2/5 跨平台自动对齐与选片排序",
            [
                py, "-X", "utf8", os.path.join(SCRIPT_DIR, "match_and_select.py"),
                "--config", args.config,
                "--raw", raw_path,
                "--out", selected_path,
            ],
            allow_fail=False,
        )

    if (not args.rebuild_only) and ("channels" in platforms) and (not args.skip_wx_links):
        ok, msg = run_step(
            "3/5 抓取微信视频号可点击短链",
            [
                py, "-X", "utf8", os.path.join(SCRIPT_DIR, "fetch_wx_short_links.py"),
                "--selected", selected_path,
                *profile_args,
            ],
            allow_fail=True,
        )
        if not ok:
            warnings.append(msg)

    sc_cfg = ((cfg.get("schema") or {}).get("screenshots")) or {}
    want_sc = bool(sc_cfg.get("capture_douyin_day_n", True))
    if (not args.rebuild_only) and (not args.skip_screenshots) and want_sc and ("douyin" in platforms):
        ok, msg = run_step(
            "4/5 按表格顺序截取主平台数据图与组件图",
            [
                py, "-X", "utf8", os.path.join(SCRIPT_DIR, "capture_ordered_screenshots.py"),
                "--config", args.config,
                "--selected", selected_path,
                "--out-dir", args.out_dir,
                *profile_args,
            ],
            allow_fail=True,
        )
        if not ok:
            warnings.append(msg)

    if args.manual_photos_dir and os.path.isdir(args.manual_photos_dir):
        plat_order = ((cfg.get("schema") or {}).get("platform_row_order")) or ["douyin"]
        manual_cmd = [
            py, "-X", "utf8", os.path.join(SCRIPT_DIR, "order_manual_photos.py"),
            "--selected", selected_path,
            "--src-dir", args.manual_photos_dir,
            "--out-dir", os.path.join(args.out_dir, f"03_{args.manual_label}按序"),
            "--label", args.manual_label,
            "--target-col", args.manual_col,
            "--rows-per-group", str(len(plat_order)),
            "--row-offset", str(args.manual_row_offset),
            "--mode", args.manual_mode,
        ]
        if args.manual_mapping:
            manual_cmd += ["--mapping", args.manual_mapping]
        ok, msg = run_step("4.5/5 按表格顺序整理手工/手机截图", manual_cmd, allow_fail=True)
        if not ok:
            warnings.append(msg)

    run_step(
        "5/5 导出零错位合并Excel与最终交接说明",
        [
            py, "-X", "utf8", os.path.join(SCRIPT_DIR, "export_recovery_excel.py"),
            "--config", args.config,
            "--selected", selected_path,
            "--out-dir", args.out_dir,
        ],
        allow_fail=False,
    )

    summary = build_summary(cfg, raw_path, selected_path, args.out_dir, warnings)
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 60)
    print("[ALL DONE] 后台全自动回收已完成，可直接向用户端出最终成品！")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("=" * 60, flush=True)


if __name__ == "__main__":
    main()
