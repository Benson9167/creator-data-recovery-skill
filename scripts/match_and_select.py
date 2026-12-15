"""
Cross-Platform Video Matcher, Strong-Node Selector & Rank Sorter.
Matches main-platform videos with Bilibili, WeChat Channels, Kuaishou, and Xiaohongshu
using publish-time proximity, token similarity, and duration similarity.
"""
import argparse
import json
import os
import re


def clean_title_tokens(text: str) -> set[str]:
    base = (text or "").split("#")[0]
    base = re.sub(r"\[[^\]]+\]", " ", base)
    # Extract CJK 2-grams and alphanumeric words (>=2 chars)
    cleaned = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", " ", base).strip().lower()
    tokens = set()
    for part in cleaned.split():
        if re.fullmatch(r"[a-z0-9]+", part):
            if len(part) >= 2:
                tokens.add(part)
        else:
            if len(part) >= 2:
                for i in range(len(part) - 1):
                    tokens.add(part[i : i + 2])
            elif part:
                tokens.add(part)
    return tokens


def get_primary_views(main_item: dict, main_plat: str) -> int:
    if main_plat == "douyin":
        dm = main_item.get("day_n_metrics") or main_item.get("now_metrics") or {}
        return int(dm.get("view") or 0)
    return int(main_item.get("view") or 0)


def get_item_id(item: dict, plat: str) -> str:
    for k in ("item_id", "bvid", "objectId", "workId", "note_id", "id"):
        if item.get(k):
            return str(item[k])
    return ""


def get_item_text(item: dict) -> str:
    return (
        item.get("description")
        or item.get("title_desc")
        or item.get("caption")
        or item.get("title")
        or ""
    )


def best_match(main_item: dict, pool: list[dict], match_cfg: dict, used_ids: set[str], plat: str):
    if not pool:
        return None
    min_h = float(match_cfg.get("min_diff_hours", -2.0))
    max_h = float(match_cfg.get("max_diff_hours", 72.0))
    extra_kws = [k for k in (match_cfg.get("match_keywords") or []) if k]

    m_ct = int(main_item.get("create_time") or 0)
    m_txt = get_item_text(main_item)
    m_toks = clean_title_tokens(m_txt)
    m_dur = int(main_item.get("duration_sec") or 0)

    cands = []
    for p in pool:
        pid = get_item_id(p, plat)
        if pid in used_ids:
            continue
        p_ct = int(p.get("create_time") or 0)
        diff_h = (p_ct - m_ct) / 3600.0
        if not (min_h <= diff_h <= max_h):
            continue
        p_txt = get_item_text(p)
        p_toks = clean_title_tokens(p_txt)
        overlap = len(m_toks & p_toks)
        kw_bonus = sum(8 for kw in extra_kws if kw in m_txt and kw in p_txt)
        p_dur = int(p.get("duration_sec") or m_dur)
        dur_diff = abs(p_dur - m_dur) if (m_dur > 0 and p_dur > 0) else 5
        score = overlap * 3 + kw_bonus - min(dur_diff, 30) * 0.25 - abs(diff_h) * 0.08
        cands.append((score, overlap, -dur_diff, -abs(diff_h), p, pid))

    if not cands:
        return None
    cands.sort(key=lambda x: (x[0], x[1], x[2], x[3]), reverse=True)
    best_p, best_pid = cands[0][4], cands[0][5]
    if best_pid:
        used_ids.add(best_pid)
    return best_p


def main():
    parser = argparse.ArgumentParser(description="Match multi-platform items and select Top-N")
    parser.add_argument("--config", required=True, help="Path to recovery_config.json")
    parser.add_argument("--raw", required=True, help="Path to raw_data.json")
    parser.add_argument("--out", required=True, help="Path to selected.json")
    args = parser.parse_args()

    with open(args.config, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)
    with open(args.raw, "r", encoding="utf-8-sig") as f:
        raw = json.load(f)

    main_plat = (cfg.get("main_platform") or "douyin").lower()
    sel_cfg = cfg.get("selection") or {}
    match_cfg = cfg.get("matching") or {}
    top_n = sel_cfg.get("top_n")
    sort_by = sel_cfg.get("sort_by") or "main_views_desc"
    strong_nodes = sel_cfg.get("strong_nodes") or {}
    overrides = match_cfg.get("manual_overrides") or {}

    main_pool = list(raw.get(main_plat) or [])
    if not main_pool:
        raise RuntimeError(f"No items found for main platform '{main_plat}' in {args.raw}")

    for item in main_pool:
        iid = get_item_id(item, main_plat)
        item["strong_node"] = strong_nodes.get(iid, "")

    strong_items = [it for it in main_pool if it.get("strong_node")]
    other_items = [it for it in main_pool if not it.get("strong_node")]

    if sort_by == "publish_time_asc":
        other_items.sort(key=lambda x: int(x.get("create_time") or 0))
    elif sort_by == "publish_time_desc":
        other_items.sort(key=lambda x: int(x.get("create_time") or 0), reverse=True)
    else:
        other_items.sort(key=lambda x: get_primary_views(x, main_plat), reverse=True)

    if isinstance(top_n, int) and top_n > 0:
        remain = max(0, top_n - len(strong_items))
        chosen = strong_items + other_items[:remain]
    else:
        chosen = strong_items + other_items

    if sort_by == "publish_time_asc":
        chosen.sort(key=lambda x: int(x.get("create_time") or 0))
    elif sort_by == "publish_time_desc":
        chosen.sort(key=lambda x: int(x.get("create_time") or 0), reverse=True)
    else:
        chosen.sort(key=lambda x: get_primary_views(x, main_plat), reverse=True)

    other_plats = [p for p in ("douyin", "bilibili", "channels", "kuaishou", "xiaohongshu") if p != main_plat]
    used_by_plat = {p: set() for p in other_plats}

    # Reserve manual overrides first
    for mid, ov in overrides.items():
        if isinstance(ov, dict):
            for p, pid in ov.items():
                if p in used_by_plat and pid:
                    used_by_plat[p].add(str(pid))

    selected = []
    for rank, m_item in enumerate(chosen, 1):
        mid = get_item_id(m_item, main_plat)
        entry = {"rank": rank, "main_platform": main_plat, main_plat: m_item}
        ov = overrides.get(mid) or {}

        for p in other_plats:
            pool = raw.get(p) or []
            if p in ov and ov[p]:
                target_id = str(ov[p])
                matched = next((x for x in pool if get_item_id(x, p) == target_id), None)
            else:
                matched = best_match(m_item, pool, match_cfg, used_by_plat[p], p)
            entry[p] = matched

        selected.append(entry)
        pv = get_primary_views(m_item, main_plat)
        print(
            f"RANK {rank:02d} | {m_item.get('date_label','')} | {main_plat}={pv:,} | "
            f"B={'OK' if entry.get('bilibili') else '-'} "
            f"WX={'OK' if entry.get('channels') else '-'} "
            f"KS={'OK' if entry.get('kuaishou') else '-'} "
            f"XHS={'OK' if entry.get('xiaohongshu') else '-'} | "
            f"node={m_item.get('strong_node') or '-'} | {get_item_text(m_item)[:28]}",
            flush=True,
        )

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(selected, f, ensure_ascii=False, indent=2)
    print(f"[DONE] Selected {len(selected)} groups -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
