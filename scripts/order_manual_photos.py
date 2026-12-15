"""
Order & Rename Manual / Phone Screenshots (e.g. Kuaishou game-handle mobile screenshots)
to match the exact spreadsheet rank & target cell coordinate:
  e.g. 01_S5_1122_短标题_快手手柄.jpg
Copies originals non-destructively into out-dir so source photos remain untouched.
"""
import argparse
import json
import os
import re
import shutil
from datetime import datetime, timedelta, timezone

TZ8 = timezone(timedelta(hours=8))
IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def short_safe_name(text: str, max_len: int = 12) -> str:
    s = (text or "").split("#")[0].strip()
    s = re.sub(r"\[[^\]]+\]", "", s)
    s = re.sub(r'[\\/:*?"<>|\s【】《》！!，,。\.：:]+', "", s)
    return s[:max_len] or "视频"


def list_images(src_dir: str, sort_mode: str = "by-name") -> list[str]:
    files = [
        f
        for f in os.listdir(src_dir)
        if os.path.isfile(os.path.join(src_dir, f)) and os.path.splitext(f)[1].lower() in IMG_EXTS
    ]
    if sort_mode == "by-mtime":
        files.sort(key=lambda fn: os.path.getmtime(os.path.join(src_dir, fn)))
    else:
        files.sort()
    return files


def main():
    parser = argparse.ArgumentParser(description="Copy and rename manual photos into exact spreadsheet row order")
    parser.add_argument("--selected", required=True, help="Path to selected.json")
    parser.add_argument("--src-dir", required=True, help="Folder containing user's raw manual/phone photos")
    parser.add_argument("--out-dir", required=True, help="Output folder for ordered photos")
    parser.add_argument("--label", default="手工截图", help="Suffix tag in filename, e.g. 快手手柄")
    parser.add_argument("--target-col", default="S", help="Target spreadsheet column letter, e.g. S")
    parser.add_argument("--start-row", type=int, default=2, help="First data row in cloud sheet (default 2)")
    parser.add_argument("--rows-per-group", type=int, default=5, help="Rows per video group (default 5)")
    parser.add_argument("--row-offset", type=int, default=3, help="0-based platform offset inside group (default 3 for Kuaishou)")
    parser.add_argument(
        "--mapping",
        default=None,
        help="Optional JSON mapping rank -> filename, e.g. {\"1\": \"IMG_001.jpg\", \"2\": \"IMG_003.jpg\"}",
    )
    parser.add_argument(
        "--mode",
        choices=("by-name", "by-mtime"),
        default="by-name",
        help="Auto-pairing order when --mapping is omitted",
    )
    args = parser.parse_args()

    with open(args.selected, "r", encoding="utf-8-sig") as f:
        items = json.load(f)

    os.makedirs(args.out_dir, exist_ok=True)
    mapping = {}
    if args.mapping:
        with open(args.mapping, "r", encoding="utf-8-sig") as f:
            raw_map = json.load(f)
        mapping = {int(k): str(v) for k, v in raw_map.items()}
    else:
        imgs = list_images(args.src_dir, sort_mode=args.mode)
        for idx, fn in enumerate(imgs, 1):
            mapping[idx] = fn

    manifest = []
    for entry in items:
        rank = int(entry["rank"])
        src_name = mapping.get(rank)
        if not src_name:
            print(f"  [SKIP] rank {rank:02d}: no mapped photo.", flush=True)
            continue
        src_path = src_name if os.path.isabs(src_name) else os.path.join(args.src_dir, src_name)
        if not os.path.exists(src_path):
            print(f"  [MISSING] rank {rank:02d}: {src_path}", flush=True)
            continue

        main_plat = entry.get("main_platform") or "douyin"
        m_item = entry.get(main_plat) or entry.get("douyin") or {}
        ct = int(m_item.get("create_time") or 0)
        mmdd = datetime.fromtimestamp(ct, TZ8).strftime("%m%d") if ct else "0000"
        desc = m_item.get("description") or m_item.get("title") or m_item.get("title_desc") or ""
        sname = short_safe_name(desc, 12)
        ext = os.path.splitext(src_path)[1].lower() or ".jpg"
        cell_row = args.start_row + (rank - 1) * args.rows_per_group + args.row_offset
        cell_ref = f"{args.target_col.upper()}{cell_row}"
        out_name = f"{rank:02d}_{cell_ref}_{mmdd}_{sname}_{args.label}{ext}"
        out_path = os.path.join(args.out_dir, out_name)
        shutil.copy2(src_path, out_path)
        entry.setdefault("manual_photos", {})[args.label] = {"cell": cell_ref, "file": out_name}
        manifest.append({"rank": rank, "cell": cell_ref, "source": os.path.basename(src_path), "output": out_name})
        print(f"  [ORDERED {rank:02d}] {cell_ref} <- {out_name}", flush=True)

    with open(args.selected, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    manifest_path = os.path.join(args.out_dir, "_photo_order_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"[DONE] Ordered {len(manifest)} manual photos -> {args.out_dir}", flush=True)


if __name__ == "__main__":
    main()
