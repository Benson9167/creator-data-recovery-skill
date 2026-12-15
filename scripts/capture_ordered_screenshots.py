"""
Ordered Screenshot Capturer for Douyin Day-N Cumulative Trend & Component Handle Crops.
Captures high-resolution screenshots strictly in final spreadsheet order (01..NN):
  1. Binary-searches + pixel-refines mouse hover over the Douyin cumulative hourly canvas
     so the tooltip pins directly onto the exact publish_time + N days hour.
  2. Crops the top video-header strip (title + game anchor badge) as component proof.
"""
import argparse
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from PIL import Image as PILImage
from browser_session import RecoveryBrowserSession

TZ8 = timezone(timedelta(hours=8))


def short_safe_name(desc: str, max_len: int = 12) -> str:
    s = (desc or "").split("#")[0].strip()
    s = re.sub(r"\[[^\]]+\]", "", s)
    s = re.sub(r'[\\/:*?"<>|\s【】《》！!，,。\.：:]+', "", s)
    return s[:max_len] or "视频"


def parse_tip_dt(tip_text: str, pub_dt: datetime):
    m = re.search(r"(\d{2})-(\d{2})(?:\s+(\d{2}):(\d{2}))?", tip_text or "")
    if not m:
        return None
    mo, da = int(m.group(1)), int(m.group(2))
    hh = int(m.group(3)) if m.group(3) else 0
    mm = int(m.group(4)) if m.group(4) else 0
    year = pub_dt.year
    if mo == 1 and pub_dt.month == 12:
        year += 1
    try:
        return datetime(year, mo, da, hh, mm, tzinfo=TZ8)
    except Exception:
        return None


def read_chart_tooltip(page, x: float, y: float) -> str:
    page.mouse.move(x, y)
    time.sleep(0.16)
    return page.evaluate(
        """() => {
        const els = [...document.querySelectorAll('div')].filter(d => {
            const t = (d.innerText || '').trim();
            const s = getComputedStyle(d);
            return t.includes('播放量') && s.position === 'absolute' && d.offsetWidth > 60 && d.offsetWidth < 340 && d.offsetHeight > 40;
        });
        for (const e of els) {
            const r = e.getBoundingClientRect();
            if (r.width > 0 && r.left < 950) return e.innerText.trim();
        }
        return els.length ? els[0].innerText.trim() : '';
    }"""
    )


def capture_douyin_screenshots(sess, items: list[dict], cfg: dict, out_dir: str):
    metric_win = cfg.get("metric_window") or {}
    day_n = int(metric_win.get("days", 7))
    use_day_n = (metric_win.get("mode") or "day_n") == "day_n"
    sc_cfg = ((cfg.get("schema") or {}).get("screenshots")) or {}
    q_dir = os.path.join(out_dir, sc_cfg.get("day_n_folder") or "01_主平台数据截图")
    r_dir = os.path.join(out_dir, sc_cfg.get("anchor_folder") or "02_抖音组件截图")
    crop_anchor = bool(sc_cfg.get("crop_douyin_anchor", True))

    os.makedirs(q_dir, exist_ok=True)
    if crop_anchor:
        os.makedirs(r_dir, exist_ok=True)

    page = sess.context.pages[0] if sess.context.pages else sess.context.new_page()

    for entry in items:
        rank = int(entry["rank"])
        dy = entry.get("douyin")
        if not dy:
            continue
        iid = dy["item_id"]
        pub_dt = datetime.fromtimestamp(int(dy["create_time"]), TZ8)
        target_dt = pub_dt + timedelta(days=day_n)
        target_hour_dt = target_dt.replace(minute=0, second=0, microsecond=0)
        mmdd = pub_dt.strftime("%m%d")
        sname = short_safe_name(dy.get("description") or "", 12)
        tag_lbl = f"抖音{day_n}天" if use_day_n else "抖音数据"
        q_fname = f"{rank:02d}_{mmdd}_{sname}_{tag_lbl}.png"
        q_fpath = os.path.join(q_dir, q_fname)
        entry["main_screenshot_file"] = q_fname

        url = f"https://creator.douyin.com/creator-micro/work-management/work-detail/{iid}"
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(4.2)

        leiji = page.get_by_text("累计", exact=True)
        if leiji.count() > 0:
            try:
                leiji.first.click(force=True)
                time.sleep(2.0)
            except Exception:
                pass

        hovered_tip = ""
        if use_day_n:
            charts = page.evaluate(
                """() => [...document.querySelectorAll('canvas')].map(el => {
                    const r = el.getBoundingClientRect();
                    return {x: r.x, y: r.y, w: r.width, h: r.height};
                }).filter(c => c.w > 300 && c.h > 100 && c.x < 500)"""
            )
            if charts:
                c = charts[0]
                lo, hi = 0.05, 0.95
                best_frac = 0.50
                best_diff = 10**9
                cy = c["y"] + c["h"] * 0.50

                for _ in range(18):
                    mid = (lo + hi) / 2.0
                    tip = read_chart_tooltip(page, c["x"] + c["w"] * mid, cy)
                    dt = parse_tip_dt(tip, pub_dt)
                    if dt is None:
                        tip = read_chart_tooltip(page, c["x"] + c["w"] * min(0.98, mid + 0.01), cy)
                        dt = parse_tip_dt(tip, pub_dt)
                    if dt is not None:
                        diff = abs((dt - target_hour_dt).total_seconds())
                        if diff < best_diff:
                            best_diff = diff
                            best_frac = mid
                            hovered_tip = tip
                        if dt < target_hour_dt:
                            lo = mid
                        elif dt > target_hour_dt:
                            hi = mid
                        else:
                            best_frac = mid
                            hovered_tip = tip
                            break
                    else:
                        lo += 0.02

                if best_diff > 0:
                    px_start = max(c["x"] + 2, c["x"] + c["w"] * best_frac - 20)
                    px_end = min(c["x"] + c["w"] - 2, c["x"] + c["w"] * best_frac + 20)
                    for px in range(int(px_start), int(px_end) + 1, 2):
                        tip = read_chart_tooltip(page, px, cy)
                        dt = parse_tip_dt(tip, pub_dt)
                        if dt is not None:
                            diff = abs((dt - target_hour_dt).total_seconds())
                            if diff <= best_diff:
                                best_diff = diff
                                best_frac = (px - c["x"]) / c["w"]
                                hovered_tip = tip
                            if diff == 0:
                                break

                page.mouse.move(c["x"] + c["w"] * best_frac, cy)
                time.sleep(0.35)

        page.screenshot(path=q_fpath, clip={"x": 200, "y": 115, "width": 1185, "height": 745})
        entry["main_hover_tip"] = hovered_tip.replace("\n", " | ")

        if crop_anchor:
            r_fname = f"{rank:02d}_{mmdd}_{sname}_抖音组件.png"
            r_fpath = os.path.join(r_dir, r_fname)
            with PILImage.open(q_fpath) as im:
                w, h = im.size
                cropped = im.crop((0, 0, min(1080, w), min(178, h)))
                cropped.save(r_fpath)
            entry["anchor_screenshot_file"] = r_fname

        print(
            f"  [SHOT {rank:02d}/{len(items)}] {q_fname} | target={target_hour_dt.strftime('%m-%d %H:%M')} | tip={entry['main_hover_tip']}",
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description="Capture ordered Douyin Day-N & component screenshots")
    parser.add_argument("--config", required=True, help="Path to recovery_config.json")
    parser.add_argument("--selected", required=True, help="Path to selected.json (updated with filenames)")
    parser.add_argument("--profile", default="default", help="Local browser profile name")
    parser.add_argument("--profile-dir", default=None, help="Optional custom Chrome profile directory")
    parser.add_argument("--channel", default="chrome", help="Browser channel: chrome or msedge")
    parser.add_argument("--out-dir", required=True, help="Output root directory")
    args = parser.parse_args()

    with open(args.config, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)
    with open(args.selected, "r", encoding="utf-8-sig") as f:
        items = json.load(f)

    os.makedirs(args.out_dir, exist_ok=True)
    with RecoveryBrowserSession(
        profile=args.profile,
        profile_dir=args.profile_dir,
        channel=args.channel,
        headless=False,
        background=False,
    ) as sess:
        capture_douyin_screenshots(sess, items, cfg, args.out_dir)

    with open(args.selected, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    print(f"[DONE] Screenshots saved under {args.out_dir} and updated {args.selected}", flush=True)


if __name__ == "__main__":
    main()
