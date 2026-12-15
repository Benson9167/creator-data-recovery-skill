"""
Fetch clickable WeChat Channels short links (https://weixin.qq.com/sph/...)
by clicking '.more-actions' -> '复制视频链接' inside wujie-app Shadow DOM and
intercepting the 'get_object_short_link' JSON response.
"""
import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from browser_session import RecoveryBrowserSession

TZ8 = timezone(timedelta(hours=8))


def main():
    parser = argparse.ArgumentParser(description="Fetch WeChat Channels clickable short links for selected items")
    parser.add_argument("--selected", required=True, help="Path to selected.json (updated in-place)")
    parser.add_argument("--profile", default="default", help="Local browser profile name")
    parser.add_argument("--profile-dir", default=None, help="Optional custom Chrome profile directory")
    parser.add_argument("--channel", default="chrome", help="Browser channel: chrome or msedge")
    parser.add_argument("--max-pages", type=int, default=6, help="Max pages to scan on Channels post list")
    args = parser.parse_args()

    with open(args.selected, "r", encoding="utf-8-sig") as f:
        items = json.load(f)

    targets = []
    for entry in items:
        wx = entry.get("channels")
        if wx and not (wx.get("url") or "").startswith("https://weixin.qq.com/sph/"):
            ts_str = datetime.fromtimestamp(int(wx["create_time"]), TZ8).strftime("%Y年%m月%d日 %H:%M")
            targets.append((entry["rank"], wx["objectId"], ts_str))

    if not targets:
        print("[WX] All selected items already have short links or have no Channels match.", flush=True)
        return

    found_links = {}

    with RecoveryBrowserSession(
        profile=args.profile,
        profile_dir=args.profile_dir,
        channel=args.channel,
        headless=False,
        background=False,
    ) as sess:
        page = sess.context.pages[0] if sess.context.pages else sess.context.new_page()

        def on_resp(resp):
            if "get_object_short_link" in resp.url:
                try:
                    req_j = json.loads(resp.request.post_data or "{}")
                    eid = req_j.get("exportId") or ""
                    res_j = resp.json()
                    short_url = ((res_j.get("data") or {}).get("shortUrl")) or ""
                    if eid and short_url:
                        found_links[eid] = short_url
                        print(f"  [WX_LINK_OK] {eid[:26]} -> {short_url}", flush=True)
                except Exception as exc:
                    print(f"  [WX_LINK_ERR] {exc}", flush=True)

        sess.context.on("response", on_resp)
        page.goto("https://channels.weixin.qq.com/platform/post/list", wait_until="domcontentloaded", timeout=30000)
        time.sleep(6)

        def trigger_visible_targets():
            for rank, oid, ts_str in targets:
                if oid in found_links:
                    continue
                found = page.evaluate(
                    """(ts) => {
                    const w = document.querySelector('wujie-app');
                    const root = (w && w.shadowRoot) ? w.shadowRoot : document;
                    for (const r of root.querySelectorAll('.post-feed-item')) {
                        if ((r.innerText || '').includes(ts)) {
                            r.scrollIntoView({block: 'center'});
                            return true;
                        }
                    }
                    return false;
                }""",
                    ts_str,
                )
                if not found:
                    continue
                time.sleep(0.35)
                icon_pos = page.evaluate(
                    """(ts) => {
                    const w = document.querySelector('wujie-app');
                    const root = (w && w.shadowRoot) ? w.shadowRoot : document;
                    for (const r of root.querySelectorAll('.post-feed-item')) {
                        if ((r.innerText || '').includes(ts)) {
                            const icon = r.querySelector('.more-actions');
                            if (icon) {
                                const rect = icon.getBoundingClientRect();
                                return {x: rect.x + rect.width/2, y: rect.y + rect.height/2};
                            }
                        }
                    }
                    return null;
                }""",
                    ts_str,
                )
                if not icon_pos:
                    continue

                page.mouse.click(icon_pos["x"], icon_pos["y"])
                time.sleep(0.8)
                copy_pos = page.evaluate(
                    """() => {
                    const w = document.querySelector('wujie-app');
                    const root = (w && w.shadowRoot) ? w.shadowRoot : document;
                    for (const el of root.querySelectorAll('.action-item, span, div')) {
                        const t = (el.innerText || '').trim();
                        const r = el.getBoundingClientRect();
                        if (t === '复制视频链接' && r.width > 0 && r.height > 0 && r.y > 0 && r.y < 900) {
                            return {x: r.x + r.width/2, y: r.y + r.height/2};
                        }
                    }
                    return null;
                }"""
                )
                if copy_pos:
                    page.mouse.click(copy_pos["x"], copy_pos["y"])
                    time.sleep(1.2)
                else:
                    print(f"  [WX_NO_POP] rank={rank:02d} {ts_str}", flush=True)

                page.mouse.click(50, 200)
                time.sleep(0.3)

        for pno in range(args.max_pages):
            trigger_visible_targets()
            if len(found_links) >= len(targets):
                break
            clicked_next = page.evaluate(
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
            if not clicked_next:
                break
            time.sleep(4)

        sess.context.remove_listener("response", on_resp)

    for entry in items:
        wx = entry.get("channels")
        if wx and wx["objectId"] in found_links:
            wx["url"] = found_links[wx["objectId"]]

    with open(args.selected, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    print(f"[DONE] Saved {len(found_links)}/{len(targets)} WX short links into {args.selected}", flush=True)


if __name__ == "__main__":
    main()
