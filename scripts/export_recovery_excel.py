"""
Schema-Driven Paste-Ready Excel & Handover Report Generator.
Outputs:
  1. 数据回收_合并终版_防错位.xlsx — Merged group columns, protected dropdown columns left blank,
     ZERO floating images (safe for pasting into Tencent Docs / WPS / Feishu), plus drag-and-drop
     photo checklist and payout/redline analysis sheets.
  2. 数据回收_零合并备用版.xlsx — Unmerged flat backup in case a cloud sheet rejects merged paste.
  3. 填表交接说明.md — Clear Chinese handover guide with paste range, ordered photo list, and checks.
"""
import argparse
import json
import os
import re
from datetime import datetime, timedelta, timezone
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

TZ8 = timezone(timedelta(hours=8))

THIN = Side(border_style="thin", color="D0D7DE")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
FILL_HDR = PatternFill("solid", fgColor="DCE6F1")
FILL_BAND_EVEN = PatternFill("solid", fgColor="FFFFFF")
FILL_BAND_ODD = PatternFill("solid", fgColor="F7F9FC")
FILL_OK = PatternFill("solid", fgColor="E6F4EA")
FILL_WARN = PatternFill("solid", fgColor="FCE8E6")
FONT_HDR = Font(name="微软雅黑", size=10, bold=True, color="1F2328")
FONT_CELL = Font(name="微软雅黑", size=10, color="1F2328")
FONT_BOLD = Font(name="微软雅黑", size=10, bold=True, color="1F2328")
ALIGN_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
ALIGN_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)

DEFAULT_WIDTHS = {
    "affiliation": 12,
    "nickname": 18,
    "main_platform_label": 10,
    "main_profile_url": 34,
    "track": 12,
    "duration_sec": 12,
    "platform_name": 11,
    "date_label": 12,
    "caption": 44,
    "url": 42,
    "view": 12,
    "like": 10,
    "comment": 10,
    "favorite": 10,
    "share": 10,
    "strong_node": 26,
    "remark": 14,
    "anchor_status": 14,
}


def clean_caption(text: str) -> str:
    s = (text or "").replace("＃", "#")
    s = re.sub(r"[\r\n\t]+", " ", s)
    s = re.sub(r" {2,}", " ", s)
    return s.strip()


def format_bili_caption(b_item: dict | None, priority_tag: str = "") -> str:
    if not b_item:
        return ""
    title = clean_caption(b_item.get("title") or "")
    tags = [t.strip() for t in (b_item.get("tag") or "").split(",") if t.strip()]
    ordered = []
    if priority_tag:
        pt = priority_tag.lstrip("#")
        if pt in tags or f"#{pt}" not in title:
            ordered.append(f"#{pt}")
    for t in tags:
        ht = f"#{t}"
        if ht not in ordered and ht not in title:
            ordered.append(ht)
    return f"{title} {' '.join(ordered)}".strip()


def extract_platform_row(entry: dict, plat: str, schema: dict) -> dict:
    disp = (schema.get("platform_display_names") or {}).get(plat, plat)
    item = entry.get(plat)
    if not item:
        return {
            "platform_name": disp,
            "caption": "",
            "url": "",
            "view": "",
            "like": "",
            "comment": "",
            "favorite": "",
            "share": "",
        }
    if plat == "douyin":
        m = item.get("day_n_metrics") or item.get("now_metrics") or {}
        return {
            "platform_name": disp,
            "caption": clean_caption(item.get("description") or ""),
            "url": item.get("url") or "",
            "view": int(m.get("view") or 0),
            "like": int(m.get("like") or 0),
            "comment": int(m.get("comment") or 0),
            "favorite": int(m.get("favorite") or 0),
            "share": int(m.get("share") or 0),
        }
    if plat == "bilibili":
        return {
            "platform_name": disp,
            "caption": format_bili_caption(item, schema.get("bili_priority_tag") or ""),
            "url": item.get("url") or "",
            "view": int(item.get("view") or 0),
            "like": int(item.get("like") or 0),
            "comment": int(item.get("comment") or 0),
            "favorite": int(item.get("favorite") or 0),
            "share": int(item.get("share") or 0),
        }
    if plat == "channels":
        return {
            "platform_name": disp,
            "caption": clean_caption(item.get("title_desc") or ""),
            "url": item.get("url") or "",
            "view": int(item.get("view") or 0),
            "like": int(item.get("like") or 0),
            "comment": int(item.get("comment") or 0),
            "favorite": int(item.get("favorite") or 0),
            "share": int(item.get("share") or 0),
        }
    if plat == "kuaishou":
        return {
            "platform_name": disp,
            "caption": clean_caption(item.get("title") or ""),
            "url": item.get("url") or "",
            "view": int(item.get("view") or 0),
            "like": int(item.get("like") or 0),
            "comment": int(item.get("comment") or 0),
            "favorite": int(item.get("favorite") or 0),
            "share": int(item.get("share") or 0),
        }
    # xiaohongshu or generic
    return {
        "platform_name": disp,
        "caption": clean_caption(item.get("caption") or item.get("title") or ""),
        "url": item.get("url") or "",
        "view": int(item.get("view") or 0),
        "like": int(item.get("like") or 0),
        "comment": int(item.get("comment") or 0),
        "favorite": int(item.get("favorite") or 0),
        "share": int(item.get("share") or 0),
    }


def build_main_sheet(wb, items: list[dict], cfg: dict, merge_groups: bool, title: str):
    schema = cfg.get("schema") or {}
    meta = cfg.get("creator_meta") or {}
    headers = schema["headers"]
    col_keys = schema["column_keys"]
    group_keys = set(schema.get("group_level_keys") or [])
    blank_keys = set(schema.get("blank_keys") or [])
    plat_order = schema.get("platform_row_order") or ["douyin"]
    rows_per_group = len(plat_order)

    ws = wb.active
    ws.title = title
    for ci, h in enumerate(headers, 1):
        c = ws.cell(row=1, column=ci, value=h)
        c.font = FONT_HDR
        c.fill = FILL_HDR
        c.alignment = ALIGN_CENTER
        c.border = BORDER
        key = col_keys[ci - 1]
        ws.column_dimensions[get_column_letter(ci)].width = DEFAULT_WIDTHS.get(key, 14)
    ws.row_dimensions[1].height = 34

    row_cursor = 2
    for g_idx, entry in enumerate(items):
        main_plat = entry.get("main_platform") or cfg.get("main_platform") or "douyin"
        m_item = entry.get(main_plat) or entry.get("douyin") or {}
        node_name = m_item.get("strong_node") or ""
        group_vals = {
            "affiliation": meta.get("affiliation", ""),
            "nickname": meta.get("nickname", ""),
            "main_platform_label": meta.get("main_platform_label", main_plat),
            "main_profile_url": meta.get("main_profile_url", ""),
            "track": meta.get("track", ""),
            "duration_sec": int(m_item.get("duration_sec") or 0),
            "date_label": m_item.get("date_label", ""),
            "strong_node": node_name,
            "remark": "强节点" if node_name else "",
            "anchor_status": "已挂" if m_item.get("has_game_anchor") else "未检出",
        }

        start_r = row_cursor
        end_r = start_r + rows_per_group - 1
        entry["excel_start_row"] = start_r
        entry["excel_end_row"] = end_r
        band = FILL_BAND_EVEN if (g_idx % 2 == 0) else FILL_BAND_ODD

        for offset, plat in enumerate(plat_order):
            r = start_r + offset
            ws.row_dimensions[r].height = 26
            prow = extract_platform_row(entry, plat, schema)

            for ci, key in enumerate(col_keys, 1):
                if key in blank_keys or key.startswith("blank_"):
                    val = None
                elif key in group_keys:
                    val = group_vals.get(key, "") if offset == 0 else None
                else:
                    val = prow.get(key, "")

                cell = ws.cell(row=r, column=ci, value=val)
                cell.font = FONT_CELL
                cell.border = BORDER
                cell.fill = band
                cell.alignment = ALIGN_LEFT if key in ("caption", "url", "main_profile_url") else ALIGN_CENTER
                if key in ("duration_sec", "view", "like", "comment", "favorite", "share") and isinstance(val, int):
                    cell.number_format = "0"

        if merge_groups and rows_per_group > 1:
            for ci, key in enumerate(col_keys, 1):
                if key in group_keys:
                    ws.merge_cells(start_row=start_r, start_column=ci, end_row=end_r, end_column=ci)
                    ws.cell(row=start_r, column=ci).alignment = ALIGN_CENTER

        row_cursor += rows_per_group

    ws.freeze_panes = "A2"
    return row_cursor - 1, len(headers)


def build_drag_sheet(wb, items: list[dict], cfg: dict):
    ws = wb.create_sheet("拖图顺序对照表")
    sc = ((cfg.get("schema") or {}).get("screenshots")) or {}
    cols = ["序号", "行范围", "发布日", "视频标题摘要", f"主数据图({sc.get('main_stat_col','Q')}列)", f"组件图({sc.get('dy_anchor_col','R')}列)", "手工/手机截图按序文件", "气泡核验记录"]
    widths = [8, 12, 10, 34, 38, 38, 42, 28]
    for ci, (h, w) in enumerate(zip(cols, widths), 1):
        c = ws.cell(row=1, column=ci, value=h)
        c.font = FONT_HDR
        c.fill = FILL_HDR
        c.alignment = ALIGN_CENTER
        c.border = BORDER
        ws.column_dimensions[get_column_letter(ci)].width = w
    ws.row_dimensions[1].height = 28

    for r_idx, entry in enumerate(items, 2):
        main_plat = entry.get("main_platform") or cfg.get("main_platform") or "douyin"
        m_item = entry.get(main_plat) or entry.get("douyin") or {}
        title_s = clean_caption(m_item.get("description") or m_item.get("title") or "")[:30]
        manual_txt = "; ".join(f"{k}: {v['cell']}->{v['file']}" for k, v in (entry.get("manual_photos") or {}).items())
        vals = [
            f"{int(entry['rank']):02d}",
            f"{entry['excel_start_row']}-{entry['excel_end_row']}",
            m_item.get("date_label", ""),
            title_s,
            entry.get("main_screenshot_file", ""),
            entry.get("anchor_screenshot_file", ""),
            manual_txt,
            entry.get("main_hover_tip", ""),
        ]
        for ci, val in enumerate(vals, 1):
            c = ws.cell(row=r_idx, column=ci, value=val)
            c.font = FONT_CELL
            c.border = BORDER
            c.alignment = ALIGN_CENTER if ci <= 3 else ALIGN_LEFT
        ws.row_dimensions[r_idx].height = 24
    ws.freeze_panes = "A2"


def build_analysis_sheet(wb, items: list[dict], cfg: dict) -> dict:
    p_cfg = cfg.get("payout_check") or {}
    ws = wb.create_sheet("收益与红线测算")
    headers = ["序号", "发布日", "视频摘要", "主平台口径播放", "点赞", "评论", "播赞比", "赞评比", "折算有效播放", "红线状态"]
    widths = [8, 10, 32, 16, 10, 10, 12, 12, 16, 22]
    for ci, (h, w) in enumerate(zip(headers, widths), 1):
        c = ws.cell(row=1, column=ci, value=h)
        c.font = FONT_HDR
        c.fill = FILL_HDR
        c.alignment = ALIGN_CENTER
        c.border = BORDER
        ws.column_dimensions[get_column_letter(ci)].width = w
    ws.row_dimensions[1].height = 28

    max_vl = float(p_cfg.get("max_view_like_ratio", 100.0))
    max_lc = float(p_cfg.get("max_like_comment_ratio", 200.0))
    top_k = int(p_cfg.get("top_k", len(items)))
    cpm = float(p_cfg.get("cpm", 10.0))
    cap_yuan = float(p_cfg.get("cap_yuan", 10000.0))

    raw_sum_k = 0
    eff_sum_k = 0
    for idx, entry in enumerate(items, 1):
        main_plat = entry.get("main_platform") or cfg.get("main_platform") or "douyin"
        m_item = entry.get(main_plat) or entry.get("douyin") or {}
        m = (m_item.get("day_n_metrics") or m_item.get("now_metrics") or m_item) if main_plat == "douyin" else m_item
        v = int(m.get("view") or 0)
        l = int(m.get("like") or 0)
        c_cnt = int(m.get("comment") or 0)
        vl = (v / l) if l > 0 else (9999.0 if v > 0 else 0.0)
        lc = (l / c_cnt) if c_cnt > 0 else (9999.0 if l > 0 else 0.0)
        eff_v = min(v, int(round(l * max_vl))) if max_vl > 0 else v

        flags = []
        if vl > max_vl:
            flags.append(f"播赞超{int(max_vl)}:1")
        if lc > max_lc and l >= 50:
            flags.append(f"赞评超{int(max_lc)}:1")
        status = "正常" if not flags else " / ".join(flags)

        if idx <= top_k:
            raw_sum_k += v
            eff_sum_k += eff_v

        r = idx + 1
        vals = [
            f"{idx:02d}",
            m_item.get("date_label", ""),
            clean_caption(m_item.get("description") or m_item.get("title") or "")[:28],
            v,
            l,
            c_cnt,
            f"{vl:.1f}:1" if l > 0 else "-",
            f"{lc:.1f}:1" if c_cnt > 0 else "-",
            eff_v,
            status,
        ]
        for ci, val in enumerate(vals, 1):
            cell = ws.cell(row=r, column=ci, value=val)
            cell.font = FONT_CELL
            cell.border = BORDER
            cell.alignment = ALIGN_LEFT if ci == 3 else ALIGN_CENTER
            if ci == 10:
                cell.fill = FILL_OK if status == "正常" else FILL_WARN

    raw_yuan = raw_sum_k / 1000.0 * cpm
    eff_yuan = eff_sum_k / 1000.0 * cpm
    sum_r = len(items) + 3
    ws.cell(row=sum_r, column=1, value=f"Top {min(top_k, len(items))} 汇总").font = FONT_BOLD
    ws.cell(row=sum_r, column=4, value=raw_sum_k).font = FONT_BOLD
    ws.cell(row=sum_r, column=9, value=eff_sum_k).font = FONT_BOLD
    ws.cell(
        row=sum_r,
        column=10,
        value=f"原始≈{raw_yuan:,.2f}元｜折算≈{eff_yuan:,.2f}元｜封顶{cap_yuan:,.0f}元",
    ).font = FONT_BOLD
    ws.freeze_panes = "A2"

    return {
        "top_k": min(top_k, len(items)),
        "raw_views": raw_sum_k,
        "effective_views": eff_sum_k,
        "raw_yuan": round(raw_yuan, 2),
        "effective_yuan": round(eff_yuan, 2),
        "cap_yuan": cap_yuan,
    }


def write_handover_md(out_dir: str, items: list[dict], cfg: dict, stats: dict, last_row: int, col_count: int):
    last_col = get_column_letter(col_count)
    campaign = cfg.get("campaign_name") or "数据回收"
    sc = ((cfg.get("schema") or {}).get("screenshots")) or {}
    lines = [
        f"# {campaign} · 填表交接说明",
        "",
        f"> 生成时间：{datetime.now(TZ8).strftime('%Y-%m-%d %H:%M:%S')}｜全程仅读写本地文件，未修改线上云表。",
        "",
        "## 1. 交付文件清单",
        f"- **合并终版（推荐直接复制）**：`{os.path.join(out_dir, '数据回收_合并终版_防错位.xlsx')}`（复制范围：`A2:{last_col}{last_row}`，已去除浮动图防错位，保护列已留白）",
        f"- **零合并备用版**：`{os.path.join(out_dir, '数据回收_零合并备用版.xlsx')}`",
        f"- **主平台数据截图目录**：`{os.path.join(out_dir, sc.get('day_n_folder') or '01_主平台数据截图')}`",
        f"- **抖音组件截图目录**：`{os.path.join(out_dir, sc.get('anchor_folder') or '02_抖音组件截图')}`",
        "",
        "## 2. 收益与红线速览",
        f"- Top {stats['top_k']} 原始播放合计：**{stats['raw_views']:,}**（折合约 **{stats['raw_yuan']:,.2f} 元**）",
        f"- 按播赞比红线折算有效播放：**{stats['effective_views']:,}**（折合约 **{stats['effective_yuan']:,.2f} 元**，参考封顶 {stats['cap_yuan']:,.0f} 元）",
        "",
        "## 3. 按表格顺序拖图对照表",
        "| 序号 | 所属行 | 发布日 | 标题摘要 | 主数据图 | 组件图 |",
        "|---|---|---|---|---|---|",
    ]
    for entry in items:
        main_plat = entry.get("main_platform") or cfg.get("main_platform") or "douyin"
        m_item = entry.get(main_plat) or entry.get("douyin") or {}
        title_s = clean_caption(m_item.get("description") or m_item.get("title") or "")[:24]
        lines.append(
            f"| {int(entry['rank']):02d} | {entry['excel_start_row']}–{entry['excel_end_row']} | "
            f"{m_item.get('date_label','')} | {title_s} | "
            f"`{entry.get('main_screenshot_file','')}` | `{entry.get('anchor_screenshot_file','')}` |"
        )

    md_path = os.path.join(out_dir, "填表交接说明.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return md_path


def main():
    parser = argparse.ArgumentParser(description="Export paste-ready Excel workbooks and handover guide")
    parser.add_argument("--config", required=True, help="Path to recovery_config.json")
    parser.add_argument("--selected", required=True, help="Path to selected.json")
    parser.add_argument("--out-dir", required=True, help="Output directory")
    args = parser.parse_args()

    with open(args.config, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)
    with open(args.selected, "r", encoding="utf-8-sig") as f:
        items = json.load(f)

    os.makedirs(args.out_dir, exist_ok=True)

    # 1. Merged final workbook (zero floating images)
    wb_merged = openpyxl.Workbook()
    last_row, col_count = build_main_sheet(wb_merged, items, cfg, merge_groups=True, title="合并终版_直接复制")
    stats = build_analysis_sheet(wb_merged, items, cfg)
    build_drag_sheet(wb_merged, items, cfg)
    merged_path = os.path.join(args.out_dir, "数据回收_合并终版_防错位.xlsx")
    wb_merged.save(merged_path)

    # 2. Unmerged flat backup workbook
    wb_flat = openpyxl.Workbook()
    build_main_sheet(wb_flat, items, cfg, merge_groups=False, title="零合并备用版")
    build_analysis_sheet(wb_flat, items, cfg)
    build_drag_sheet(wb_flat, items, cfg)
    flat_path = os.path.join(args.out_dir, "数据回收_零合并备用版.xlsx")
    wb_flat.save(flat_path)

    # 3. Handover markdown
    md_path = write_handover_md(args.out_dir, items, cfg, stats, last_row, col_count)

    print(f"[DONE] Merged Excel: {merged_path} ({last_row} rows x {col_count} cols)", flush=True)
    print(f"[DONE] Flat Excel:   {flat_path}", flush=True)
    print(f"[DONE] Handover MD:  {md_path}", flush=True)


if __name__ == "__main__":
    main()
