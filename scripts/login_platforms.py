"""
Guided Multi-Platform QR-Code Login & Session Health Checker.
Opens creator backend tabs for requested platforms in an isolated local Chrome profile,
lets the creator scan QR codes directly, and verifies login state.
"""
import argparse
import json
import sys
import time
from browser_session import RecoveryBrowserSession

PLATFORM_URLS = {
    "douyin": {
        "name": "抖音创作者中心",
        "url": "https://creator.douyin.com/creator-micro/content/manage",
        "login_hints": ("login", "passport", "sso", "creator-micro/home"),
        "ok_path": "/creator-micro/content/manage",
    },
    "bilibili": {
        "name": "B站创作中心",
        "url": "https://member.bilibili.com/platform/home",
        "login_hints": ("passport.bilibili.com", "login"),
        "ok_path": "member.bilibili.com/platform",
    },
    "channels": {
        "name": "微信视频号助手",
        "url": "https://channels.weixin.qq.com/platform/post/list",
        "login_hints": ("/login", "auth"),
        "ok_path": "/platform/post/list",
    },
    "kuaishou": {
        "name": "快手创作者服务平台",
        "url": "https://cp.kuaishou.com/article/manage/video",
        "login_hints": ("passport.kuaishou.com", "login"),
        "ok_path": "cp.kuaishou.com/article/manage",
    },
    "xiaohongshu": {
        "name": "小红书创作服务平台(只读)",
        "url": "https://creator.xiaohongshu.com/new/note-manager",
        "login_hints": ("/login", "passport"),
        "ok_path": "/new/note-manager",
    },
}


def check_page_logged_in(page, platform_key: str) -> tuple[bool, str]:
    meta = PLATFORM_URLS[platform_key]
    url = (page.url or "").lower()
    if any(h in url for h in meta["login_hints"]) and meta["ok_path"] not in url:
        return False, url
    try:
        body_text = (page.locator("body").inner_text(timeout=3000) or "")[:800]
    except Exception:
        body_text = ""
    if any(k in body_text for k in ("扫码登录", "微信扫码", "请先登录", "验证码登录", "密码登录")) and meta["ok_path"] not in url:
        return False, url
    if platform_key == "channels" and ("扫码登录" in body_text or "/login" in url):
        return False, url
    if platform_key == "douyin" and ("扫码登录" in body_text or "验证码登录" in body_text):
        return False, url
    return True, url


def parse_platforms(raw: str) -> list[str]:
    out = []
    for p in (raw or "").split(","):
        k = p.strip().lower()
        if not k:
            continue
        if k not in PLATFORM_URLS:
            raise ValueError(f"Unsupported platform '{k}'. Supported: {', '.join(PLATFORM_URLS)}")
        if k not in out:
            out.append(k)
    return out


def main():
    parser = argparse.ArgumentParser(description="Multi-platform QR-code login & session check")
    parser.add_argument("--profile", default="default", help="Local profile name under profiles/")
    parser.add_argument("--profile-dir", default=None, help="Optional custom Chrome user-data directory to reuse")
    parser.add_argument(
        "--platforms",
        default="douyin,bilibili,channels,kuaishou,xiaohongshu",
        help="Comma-separated platforms: douyin,bilibili,channels,kuaishou,xiaohongshu",
    )
    parser.add_argument("--channel", default="chrome", help="Browser channel: chrome or msedge")
    parser.add_argument("--check-only", action="store_true", help="Only inspect login state and exit with JSON summary")
    parser.add_argument("--wait-seconds", type=int, default=0, help="If >0, auto-wait up to N seconds for all platforms to log in")
    args = parser.parse_args()

    platforms = parse_platforms(args.platforms)
    results = {}

    with RecoveryBrowserSession(
        profile=args.profile,
        profile_dir=args.profile_dir,
        channel=args.channel,
        headless=False,
        background=False,
    ) as sess:
        pages = {}
        for idx, pkey in enumerate(platforms):
            page = sess.context.pages[0] if (idx == 0 and sess.context.pages) else sess.context.new_page()
            meta = PLATFORM_URLS[pkey]
            print(f"[OPEN] {meta['name']} -> {meta['url']}", flush=True)
            try:
                page.goto(meta["url"], wait_until="domcontentloaded", timeout=30000)
            except Exception as exc:
                print(f"[WARN] {pkey} navigation warning: {exc}", flush=True)
            pages[pkey] = page
        time.sleep(4)

        for pkey, page in pages.items():
            ok, cur_url = check_page_logged_in(page, pkey)
            results[pkey] = {"name": PLATFORM_URLS[pkey]["name"], "logged_in": ok, "url": cur_url}

        if args.check_only:
            print(json.dumps({"profile_dir": sess.profile_dir, "platforms": results}, ensure_ascii=False, indent=2))
            all_ok = all(v["logged_in"] for v in results.values())
            sys.exit(0 if all_ok else 2)

        need_login = [k for k, v in results.items() if not v["logged_in"]]
        if not need_login:
            print("[OK] 所有目标平台均已保持登录状态，无需重复扫码。", flush=True)
            print(json.dumps({"profile_dir": sess.profile_dir, "platforms": results}, ensure_ascii=False, indent=2))
            return

        print("\n请在弹出的浏览器窗口中完成以下平台的扫码登录：", flush=True)
        for k in need_login:
            print(f"  - {PLATFORM_URLS[k]['name']} ({PLATFORM_URLS[k]['url']})", flush=True)

        if args.wait_seconds > 0:
            deadline = time.time() + args.wait_seconds
            while time.time() < deadline:
                time.sleep(3)
                all_done = True
                for pkey, page in pages.items():
                    if page.is_closed():
                        continue
                    ok, cur_url = check_page_logged_in(page, pkey)
                    results[pkey] = {"name": PLATFORM_URLS[pkey]["name"], "logged_in": ok, "url": cur_url}
                    if not ok:
                        all_done = False
                if all_done:
                    print("[OK] 检测到所有平台登录成功！", flush=True)
                    break
        else:
            try:
                input("\n全部扫码登录完成后，请回到此处按【回车键】保存登录态并继续...")
            except EOFError:
                print("[INFO] 检测到非交互终端，等待浏览器窗口关闭后自动退出...", flush=True)
                while any(not p.is_closed() for p in pages.values()):
                    time.sleep(1.5)

        for pkey, page in pages.items():
            if not page.is_closed():
                ok, cur_url = check_page_logged_in(page, pkey)
                results[pkey] = {"name": PLATFORM_URLS[pkey]["name"], "logged_in": ok, "url": cur_url}

    print(json.dumps({"profile_dir": sess.profile_dir, "platforms": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
