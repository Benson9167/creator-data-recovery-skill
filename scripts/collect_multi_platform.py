"""
Read-Only Multi-Platform Video Metrics Collector.
Supports:
  - Douyin (list + exact Day-N hourly cumulative metrics + game anchor detection)
  - Bilibili (creator archives API with full tags & stats)
  - Kuaishou (creator photo/list pagination)
  - WeChat Channels (wujie-app Shadow DOM post_list pagination)
  - Xiaohongshu (STRICTLY READ-ONLY note-manager listener; enabled by default, never publishes/writes)
"""
import argparse
import json
import os
import time
from datetime import datetime, timedelta, timezone
from browser_session import RecoveryBrowserSession

TZ8 = timezone(timedelta(hours=8))


def parse_date_bounds(cfg: dict):
    dr = cfg.get("date_range") or {}
    start_s = dr.get("start")
    end_s = dr.get("end")
    if not start_s or not end_s:
        raise ValueError("config.date_range.start and config.date_range.end are required (YYYY-MM-DD).")
    start_dt = datetime.strptime(start_s, "%Y-%m-%d").replace(hour=0, minute=0, second=0, tzinfo=TZ8)
    end_dt = datetime.strptime(end_s, "%Y-%m-%d").replace(hour=23, minute=59, second=59, tzinfo=TZ8)
    grace_h = float(dr.get("cross_platform_grace_hours", 72))
    stop_ts = int((start_dt - timedelta(days=3)).timestamp())
    return int(start_dt.timestamp()), int(end_dt.timestamp()), int(grace_h * 3600), stop_ts


def matches_keywords(text: str, filters: dict) -> bool:
    t = (text or "").lower()
    excludes = [k.lower() for k in (filters.get("exclude_keywords") or []) if k]
    if any(bad in t for bad in excludes):
        return False
    includes = [k.lower() for k in (filters.get("include_keywords") or []) if k]
    if not includes:
        return True
    return any(kw in t for kw in includes)


def format_date_label(ts: int, fmt: str = "{m}月{d}日") -> str:
    dt = datetime.fromtimestamp(ts, TZ8)
    return fmt.format(y=dt.year, m=dt.month, d=dt.day, mm=f"{dt.month:02d}", dd=f"{dt.day:02d}")


def pick_day_n_from_hourly(pts: list | None, target_dt: datetime):
    if not pts:
        return None, None
    best = None
    best_dt = None
    for p in pts:
        ds = p.get("date_time")
        if not ds:
            continue
        try:
            dt = datetime.strptime(ds, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ8)
        except Exception:
            continue
        if dt <= target_dt and (best_dt is None or dt > best_dt):
            best_dt = dt
            best = float(p.get("value") or 0)
    if best is None:
        return None, None
    return int(round(best)), best_dt.strftime("%Y-%m-%d %H:%M:%S")


def fetch_douyin(sess, cfg: dict, start_ts: int, end_ts: int, stop_ts: int):
    filters = cfg.get("filters") or {}
    min_views = int(filters.get("min_main_views", 1))
    metric_win = cfg.get("metric_window") or {}
    day_n = int(metric_win.get("days", 7))
    use_day_n = (metric_win.get("mode") or "day_n") == "day_n"
    anchor_kws = [k for k in ((cfg.get("anchor_check") or {}).get("keywords") or ["游戏"]) if k]
    date_fmt = ((cfg.get("schema") or {}).get("date_format")) or "{m}月{d}日"

    page = sess.context.pages[0] if sess.context.pages else sess.context.new_page()
    items = []
    seen = set()

    def on_list_resp(resp):
        u = resp.url
        if "item/list" in u or "work_list" in u:
            try:
                data = resp.json()
                for it in (data.get("items") or data.get("aweme_list") or []):
                    iid = str(
                        it.get("item_id_plain")
                        or it.get("item_id")
                        or it.get("id")
                        or it.get("aweme_id")
                        or ""
                    )
                    if iid and iid not in seen:
                        seen.add(iid)
                        items.append(it)
            except Exception:
                pass

    page.on("response", on_list_resp)
    page.goto("https://creator.douyin.com/creator-micro/content/manage", wait_until="domcontentloaded", timeout=30000)
    time.sleep(4)
    for _ in range(30):
        page.mouse.move(650, 520)
        page.mouse.wheel(0, 1800)
        time.sleep(0.8)
        if items:
            oldest = min(int(x.get("create_time") or 9999999999) for x in items)
            if oldest < stop_ts:
                break
    page.remove_listener("response", on_list_resp)

    matched = []
    for it in sorted(items, key=lambda x: int(x.get("create_time") or 0)):
        ct = int(it.get("create_time") or 0)
        if not (start_ts <= ct <= end_ts):
            continue
        m = it.get("metrics") or {}
        view_now = int(m.get("view_count") or 0)
        vis = it.get("visibility") or {}
        vis_type = vis.get("type") if isinstance(vis, dict) else vis
        if vis_type not in (None, 0, "0", "public", 1) and view_now == 0:
            continue
        if view_now < min_views:
            continue
        desc = it.get("description") or it.get("title") or ""
        if not matches_keywords(desc, filters):
            continue
        iid = str(it.get("item_id_plain") or it.get("item_id") or it.get("id") or it.get("aweme_id"))
        vi = it.get("video_info") or it.get("video") or {}
        dur_raw = float(vi.get("duration") or it.get("duration") or 0)
        dur_sec = round(dur_raw / 1000.0) if dur_raw > 1000 else round(dur_raw)
        matched.append(
            {
                "item_id": iid,
                "create_time": ct,
                "pub_time_str": datetime.fromtimestamp(ct, TZ8).strftime("%Y-%m-%d %H:%M:%S"),
                "date_label": format_date_label(ct, date_fmt),
                "duration_sec": dur_sec,
                "description": desc,
                "url": f"https://www.douyin.com/video/{iid}",
                "now_metrics": {
                    "view": view_now,
                    "like": int(m.get("like_count") or 0),
                    "comment": int(m.get("comment_count") or 0),
                    "favorite": int(m.get("favorite_count") or 0),
                    "share": int(m.get("share_count") or 0),
                },
            }
        )

    print(f"[DOUYIN] Matched {len(matched)} videos in range.", flush=True)

    # Fetch exact Day-N hourly cumulative metrics via authenticated fetch & inspect anchor badge on detail page
    if matched:
        page.goto("https://creator.douyin.com/creator-micro/data-center/content?tab=1", wait_until="domcontentloaded", timeout=30000)
        time.sleep(2.5)

    for idx, v in enumerate(matched, 1):
        iid = v["item_id"]
        pub_dt = datetime.fromtimestamp(v["create_time"], TZ8)
        target_dt = pub_dt + timedelta(days=day_n)
        v["target_day_n"] = day_n
        v["target_day_n_dt"] = target_dt.strftime("%Y-%m-%d %H:%M:%S")

        if use_day_n:
            res = page.evaluate(
                """async (itemId) => {
                const metrics = ['view_count', 'like_count', 'comment_count', 'share_count', 'favorite_count', 'collect_count'];
                const out = {};
                for (const m of metrics) {
                    const u = `https://creator.douyin.com/janus/douyin/creator/data/item_analysis/metrics_trend?aid=2906&app_name=aweme_creator_platform&device_platform=web&timezone_name=Asia%2FShanghai&item_id=${itemId}&trend_type=2&time_unit=2&metrics_group=0,1,3&metrics=${m}`;
                    try {
                        const r = await fetch(u, {credentials: 'include'});
                        const j = await r.json();
                        const tm = j.trend_map || {};
                        if (tm[m]) {
                            const vals = Object.values(tm[m]);
                            if (vals.length) out[m] = vals[0];
                        }
                    } catch (e) {}
                }
                return out;
            }""",
                iid,
            )
            d_v, d_v_ts = pick_day_n_from_hourly(res.get("view_count"), target_dt)
            d_l, _ = pick_day_n_from_hourly(res.get("like_count"), target_dt)
            d_c, _ = pick_day_n_from_hourly(res.get("comment_count"), target_dt)
            d_s, _ = pick_day_n_from_hourly(res.get("share_count"), target_dt)
            d_f, _ = pick_day_n_from_hourly(res.get("favorite_count") or res.get("collect_count"), target_dt)
            v["day_n_metrics"] = {
                "view": d_v if d_v is not None else v["now_metrics"]["view"],
                "view_ts": d_v_ts,
                "like": d_l if d_l is not None else v["now_metrics"]["like"],
                "comment": d_c if d_c is not None else v["now_metrics"]["comment"],
                "favorite": d_f if d_f is not None else v["now_metrics"]["favorite"],
                "share": d_s if d_s is not None else v["now_metrics"]["share"],
            }
        else:
            v["day_n_metrics"] = dict(v["now_metrics"])
            v["day_n_metrics"]["view_ts"] = "current"

        # Anchor detection on detail page header
        has_anchor = False
        anchor_lines = []
        if anchor_kws:
            try:
                page.goto(
                    f"https://creator.douyin.com/creator-micro/work-management/work-detail/{iid}",
                    wait_until="domcontentloaded",
                    timeout=30000,
                )
                time.sleep(2.5)
                body = page.locator("body").inner_text()
                head = body.split("总览")[0] if "总览" in body else body[:400]
                lines = [ln.strip() for ln in head.splitlines() if ln.strip()]
                anchor_lines = [ln for ln in lines if any(k in ln for k in anchor_kws)]
                has_anchor = any(all(k in ln for k in anchor_kws) for ln in lines)
            except Exception:
                pass
        v["has_game_anchor"] = has_anchor
        v["anchor_lines"] = anchor_lines
        print(
            f"  [DY {idx:02d}/{len(matched)}] {v['pub_time_str']} | anchor={has_anchor} | "
            f"d{day_n}_v={v['day_n_metrics']['view']} | now_v={v['now_metrics']['view']} | {v['description'][:28]}",
            flush=True,
        )

    return matched


def fetch_bilibili(sess, cfg: dict, start_ts: int, end_ts: int, grace_sec: int):
    filters = cfg.get("filters") or {}
    date_fmt = ((cfg.get("schema") or {}).get("date_format")) or "{m}月{d}日"
    page = sess.context.new_page()
    page.goto("https://member.bilibili.com/platform/home", wait_until="domcontentloaded", timeout=30000)
    time.sleep(3)
    if "passport" in page.url:
        print("[BILI] Not logged in, skipped.", flush=True)
        return []
    arcs = page.evaluate(
        """async () => {
        const all = [];
        for (let pn = 1; pn <= 8; pn++) {
            const r = await fetch(`https://member.bilibili.com/x/web/archives?status=is_pubing,pubed,not_pubed&pn=${pn}&ps=50&coop=1&interactive=1`, {credentials: 'include'});
            const j = await r.json();
            const chunk = (j && j.data && j.data.arc_audits) ? j.data.arc_audits : [];
            all.push(...chunk);
            if (chunk.length < 50) break;
        }
        return all;
    }"""
    )
    out = []
    for a in arcs:
        arc = a.get("Archive") or {}
        st = a.get("stat") or {}
        pt = int(arc.get("ptime") or arc.get("ctime") or 0)
        if not (start_ts - 7200 <= pt <= end_ts + grace_sec):
            continue
        title = arc.get("title") or ""
        tag = arc.get("tag") or ""
        if not matches_keywords(f"{title} {tag}", filters):
            continue
        bvid = str(arc.get("bvid") or "")
        out.append(
            {
                "bvid": bvid,
                "url": f"https://www.bilibili.com/video/{bvid}",
                "title": title,
                "tag": tag,
                "desc": arc.get("desc") or "",
                "create_time": pt,
                "pub_time_str": datetime.fromtimestamp(pt, TZ8).strftime("%Y-%m-%d %H:%M:%S"),
                "date_label": format_date_label(pt, date_fmt),
                "duration_sec": int(arc.get("duration") or 0),
                "view": int(st.get("view") or 0),
                "like": int(st.get("like") or 0),
                "comment": int(st.get("reply") or 0),
                "favorite": int(st.get("favorite") or 0),
                "share": int(st.get("share") or 0),
            }
        )
    out.sort(key=lambda x: x["create_time"])
    print(f"[BILI] Matched {len(out)} videos.", flush=True)
    return out


def fetch_kuaishou(sess, cfg: dict, start_ts: int, end_ts: int, grace_sec: int, stop_ts: int):
    filters = cfg.get("filters") or {}
    date_fmt = ((cfg.get("schema") or {}).get("date_format")) or "{m}月{d}日"
    page = sess.context.new_page()
    ks_batches = []

    def on_ks(resp):
        u = resp.url
        if "photo/list" in u or "works/v2/video" in u:
            if "json" in (resp.headers.get("content-type") or ""):
                try:
                    ks_batches.append((u, resp.json()))
                except Exception:
                    pass

    sess.context.on("response", on_ks)
    page.goto("https://cp.kuaishou.com/article/manage/video", wait_until="domcontentloaded", timeout=30000)
    for _ in range(15):
        if any("photo/list" in u for u, _ in ks_batches):
            break
        time.sleep(1)

    if not any("photo/list" in u for u, _ in ks_batches):
        page.reload(wait_until="domcontentloaded", timeout=30000)
        for _ in range(12):
            if any("photo/list" in u for u, _ in ks_batches):
                break
            time.sleep(1)

    all_raw = {}

    def ingest():
        for _, d in ks_batches:
            data = d.get("data") or {}
            for it in (data.get("list") or []):
                wid = str(it.get("workId") or it.get("photoId") or it.get("id") or "")
                if wid:
                    all_raw[wid] = it

    ingest()
    for _ in range(12):
        if all_raw:
            cts = []
            for it in all_raw.values():
                ct = int(it.get("createTime") or 0)
                if ct > 10**12:
                    ct //= 1000
                if ct:
                    cts.append(ct)
            if cts and min(cts) < stop_ts:
                break
        prev_n = len(ks_batches)
        clicked = page.evaluate(
            """() => {
            const nxt = document.querySelector('.ant-pagination-next:not(.ant-pagination-disabled) button, .ant-pagination-next:not(.ant-pagination-disabled), [aria-label="right"], li.ant-pagination-next:not(.ant-pagination-disabled)');
            if (nxt) { nxt.click(); return true; }
            for (const el of document.querySelectorAll('button, li, span')) {
                if ((el.innerText||'').trim() === '下一页' && !el.disabled) { el.click(); return true; }
            }
            return false;
        }"""
        )
        if not clicked:
            page.mouse.wheel(0, 2000)
        for _ in range(8):
            if len(ks_batches) > prev_n:
                break
            time.sleep(0.8)
        ingest()
        if len(ks_batches) == prev_n and not clicked:
            break

    sess.context.remove_listener("response", on_ks)

    out = []
    for wid, it in all_raw.items():
        ct = int(it.get("createTime") or it.get("uploadTime") or 0)
        if ct > 10**12:
            ct //= 1000
        if not (start_ts - 7200 <= ct <= end_ts + grace_sec):
            continue
        title = it.get("title") or it.get("caption") or ""
        if not matches_keywords(title, filters):
            continue
        dur_raw = int(it.get("duration") or 0)
        out.append(
            {
                "workId": wid,
                "url": f"https://www.kuaishou.com/short-video/{wid}",
                "title": title,
                "create_time": ct,
                "pub_time_str": datetime.fromtimestamp(ct, TZ8).strftime("%Y-%m-%d %H:%M:%S"),
                "date_label": format_date_label(ct, date_fmt),
                "duration_sec": round(dur_raw / 1000.0) if dur_raw > 1000 else dur_raw,
                "view": int(it.get("playCount") or it.get("viewCount") or 0),
                "like": int(it.get("likeCount") or 0),
                "comment": int(it.get("commentCount") or 0),
                "favorite": int(it.get("collectCount") or it.get("favoriteCount") or 0),
                "share": int(it.get("shareCount") or it.get("forwardCount") or 0),
            }
        )
    out.sort(key=lambda x: x["create_time"])
    print(f"[KS] Total fetched={len(all_raw)}, matched={len(out)}.", flush=True)
    return out


def fetch_channels(sess, cfg: dict, start_ts: int, end_ts: int, grace_sec: int, stop_ts: int):
    filters = cfg.get("filters") or {}
    date_fmt = ((cfg.get("schema") or {}).get("date_format")) or "{m}月{d}日"
    page = sess.context.new_page()
    wx_batches = []

    def on_wx(resp):
        if "post_list" in resp.url:
            try:
                wx_batches.append((resp.url, resp.json()))
            except Exception:
                pass

    sess.context.on("response", on_wx)
    page.goto("https://channels.weixin.qq.com/platform/post/list", wait_until="domcontentloaded", timeout=30000)
    for _ in range(18):
        if wx_batches:
            break
        time.sleep(1)
    if not wx_batches:
        page.reload(wait_until="domcontentloaded", timeout=30000)
        for _ in range(15):
            if wx_batches:
                break
            time.sleep(1)

    all_raw = {}

    def ingest():
        for _, d in wx_batches:
            data = d.get("data") or {}
            for it in (data.get("list") or []):
                oid = str(it.get("objectId") or it.get("exportId") or "")
                if oid:
                    all_raw[oid] = it

    ingest()
    for _ in range(12):
        if all_raw:
            cts = [int(x.get("createTime") or 0) for x in all_raw.values() if x.get("createTime")]
            if cts and min(cts) < stop_ts:
                break
        prev_n = len(wx_batches)
        clicked = page.evaluate(
            """() => {
            const w = document.querySelector('wujie-app');
            const root = (w && w.shadowRoot) ? w.shadowRoot : document;
            for (const el of root.querySelectorAll('button, a, li, span, div')) {
                const t = (el.innerText || '').trim();
                const cls = (el.className || '').toString();
                if ((t === '下一页' || cls.includes('next')) && !cls.includes('disabled') && !el.disabled) {
                    const r = el.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0 && r.width < 120) {
                        el.click();
                        return true;
                    }
                }
            }
            return false;
        }"""
        )
        if not clicked:
            break
        for _ in range(8):
            if len(wx_batches) > prev_n:
                break
            time.sleep(0.8)
        ingest()
        if len(wx_batches) == prev_n:
            break

    sess.context.remove_listener("response", on_wx)

    out = []
    for oid, it in all_raw.items():
        ct = int(it.get("createTime") or 0)
        if not (start_ts - 7200 <= ct <= end_ts + grace_sec):
            continue
        desc_obj = it.get("desc") or {}
        if isinstance(desc_obj, dict):
            desc_txt = desc_obj.get("description") or desc_obj.get("shortTitle") or json.dumps(desc_obj, ensure_ascii=False)
        else:
            desc_txt = str(desc_obj)
        if not matches_keywords(desc_txt, filters):
            continue
        out.append(
            {
                "objectId": oid,
                "exportId": it.get("exportId") or oid,
                "url": it.get("shareUrl") or it.get("url") or "",
                "title_desc": desc_txt,
                "create_time": ct,
                "pub_time_str": datetime.fromtimestamp(ct, TZ8).strftime("%Y-%m-%d %H:%M:%S"),
                "date_label": format_date_label(ct, date_fmt),
                "view": int(it.get("readCount") or 0),
                "like": int(it.get("likeCount") or 0),
                "comment": int(it.get("commentCount") or 0),
                "favorite": int(it.get("favCount") or 0),
                "share": int(it.get("forwardCount") or 0),
            }
        )
    out.sort(key=lambda x: x["create_time"])
    print(f"[WX] Total fetched={len(all_raw)}, matched={len(out)}.", flush=True)
    return out


def fetch_xiaohongshu_readonly(sess, cfg: dict, start_ts: int, end_ts: int, grace_sec: int):
    """STRICTLY READ-ONLY passive listener on creator.xiaohongshu.com/new/note-manager."""
    filters = cfg.get("filters") or {}
    date_fmt = ((cfg.get("schema") or {}).get("date_format")) or "{m}月{d}日"
    page = sess.context.new_page()
    raw_notes = {}

    def on_resp(resp):
        u = resp.url
        if "xiaohongshu.com" not in u or "apm-fe" in u:
            return
        if "json" not in (resp.headers.get("content-type") or ""):
            return
        try:
            j = resp.json()
        except Exception:
            return
        data = j.get("data") or {}
        notes = data.get("notes") or data.get("note_list") or []
        if isinstance(notes, list):
            for n in notes:
                nid = str(n.get("id") or n.get("note_id") or "")
                if nid:
                    raw_notes[nid] = n

    sess.context.on("response", on_resp)
    page.goto("https://creator.xiaohongshu.com/new/note-manager", wait_until="domcontentloaded", timeout=30000)
    time.sleep(5)
    cur_url = (page.url or "").lower()
    if "/login" in cur_url or "passport" in cur_url:
        sess.context.remove_listener("response", on_resp)
        print("[XHS] Not logged in, skipped (read-only).", flush=True)
        return []

    prev_cnt = -1
    stagnant = 0
    for _ in range(16):
        page.evaluate(
            """() => {
            window.scrollBy(0, 1200);
            for (const el of document.querySelectorAll('*')) {
                if (el.scrollHeight > el.clientHeight + 50 && getComputedStyle(el).overflowY !== 'visible') {
                    el.scrollTop += 1200;
                }
            }
        }"""
        )
        page.mouse.move(700, 500)
        page.mouse.wheel(0, 1400)
        time.sleep(1.3)
        if len(raw_notes) == prev_cnt:
            stagnant += 1
        else:
            stagnant = 0
            prev_cnt = len(raw_notes)
        if stagnant >= 4 and len(raw_notes) > 0:
            break

    sess.context.remove_listener("response", on_resp)

    out = []
    for nid, n in raw_notes.items():
        ct = 0
        raw_t = n.get("time") or n.get("create_time") or n.get("publish_time") or n.get("timestamp")
        if isinstance(raw_t, (int, float)):
            ct = int(raw_t // 1000) if raw_t > 10**12 else int(raw_t)
        elif isinstance(raw_t, str):
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
                try:
                    ct = int(datetime.strptime(raw_t.strip(), fmt).replace(tzinfo=TZ8).timestamp())
                    break
                except Exception:
                    pass
        if not (start_ts - 7200 <= ct <= end_ts + grace_sec):
            continue

        title = (n.get("display_title") or n.get("title") or "").strip()
        desc = (n.get("desc") or n.get("content") or "").strip()
        if desc and title and desc.startswith(title):
            caption = desc
        elif desc and title:
            caption = f"{title} {desc}".strip()
        else:
            caption = title or desc

        for tp in (n.get("topics") or n.get("tag_list") or []):
            tname = tp.get("name") if isinstance(tp, dict) else str(tp)
            if tname and tname not in caption:
                caption += f" #{tname}"

        if not matches_keywords(caption, filters):
            continue

        xsec_token = n.get("xsec_token") or ""
        url = (
            f"https://www.xiaohongshu.com/explore/{nid}?xsec_token={xsec_token}&xsec_source=pc_user"
            if xsec_token
            else f"https://www.xiaohongshu.com/explore/{nid}"
        )
        out.append(
            {
                "note_id": nid,
                "xsec_token": xsec_token,
                "url": url,
                "title": title,
                "caption": caption,
                "create_time": ct,
                "pub_time_str": datetime.fromtimestamp(ct, TZ8).strftime("%Y-%m-%d %H:%M:%S"),
                "date_label": format_date_label(ct, date_fmt),
                "view": int(n.get("view_count") or n.get("views") or 0),
                "like": int(n.get("likes") or n.get("like_count") or n.get("liked_count") or 0),
                "comment": int(n.get("comments_count") or n.get("comment_count") or n.get("comments") or 0),
                "favorite": int(n.get("collected_count") or n.get("collect_count") or n.get("fav_count") or 0),
                "share": int(n.get("shared_count") or n.get("share_count") or n.get("shares") or 0),
            }
        )
    out.sort(key=lambda x: x["create_time"])
    print(f"[XHS] Total fetched={len(raw_notes)}, matched={len(out)} (read-only).", flush=True)
    return out


def main():
    parser = argparse.ArgumentParser(description="Collect read-only multi-platform video stats")
    parser.add_argument("--config", required=True, help="Path to recovery_config.json")
    parser.add_argument("--profile", default="default", help="Local browser profile name")
    parser.add_argument("--profile-dir", default=None, help="Optional custom Chrome profile directory")
    parser.add_argument("--channel", default="chrome", help="Browser channel: chrome or msedge")
    parser.add_argument("--include-xhs", action="store_true", help="Explicitly enable read-only Xiaohongshu fetch (default enabled)")
    parser.add_argument("--skip-xhs", action="store_true", help="Skip Xiaohongshu fetch")
    parser.add_argument("--out", required=True, help="Output JSON path (e.g. raw_data.json)")
    args = parser.parse_args()

    with open(args.config, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)

    start_ts, end_ts, grace_sec, stop_ts = parse_date_bounds(cfg)
    platforms = [p.lower() for p in (cfg.get("platforms") or ["douyin", "bilibili", "channels", "kuaishou", "xiaohongshu"])]
    do_xhs = (not args.skip_xhs) and (args.include_xhs or bool(cfg.get("include_xhs", True)) or ("xiaohongshu" in platforms))

    payload = {
        "fetched_at": datetime.now(TZ8).strftime("%Y-%m-%d %H:%M:%S"),
        "campaign_name": cfg.get("campaign_name", ""),
        "date_range": cfg.get("date_range"),
        "douyin": [],
        "bilibili": [],
        "kuaishou": [],
        "channels": [],
        "xiaohongshu": [],
    }

    with RecoveryBrowserSession(
        profile=args.profile,
        profile_dir=args.profile_dir,
        channel=args.channel,
        headless=False,
        background=False,
    ) as sess:
        if "douyin" in platforms:
            payload["douyin"] = fetch_douyin(sess, cfg, start_ts, end_ts, stop_ts)
        if "bilibili" in platforms:
            payload["bilibili"] = fetch_bilibili(sess, cfg, start_ts, end_ts, grace_sec)
        if "kuaishou" in platforms:
            payload["kuaishou"] = fetch_kuaishou(sess, cfg, start_ts, end_ts, grace_sec, stop_ts)
        if "channels" in platforms:
            payload["channels"] = fetch_channels(sess, cfg, start_ts, end_ts, grace_sec, stop_ts)
        if do_xhs:
            payload["xiaohongshu"] = fetch_xiaohongshu_readonly(sess, cfg, start_ts, end_ts, grace_sec)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"[DONE] Saved raw data to {args.out}", flush=True)


if __name__ == "__main__":
    main()
