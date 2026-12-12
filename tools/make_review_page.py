#!/usr/bin/env python3
"""Generate self-contained dark-mode HTML review pages for Gate 1..6."""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

from common import load_json, now_iso, rel_posix, resolve_path, save_json

GATE_META = {
    1: ("gate1_script", "Gate 1 · 选题与剧本定稿", "核对前 3 秒钩子、中段升级、结尾反转、台词味与目标时长。"),
    2: ("gate2_style", "Gate 2 · 视觉风格与人设定调", "核对定调图质感、光线、色板与人物方向。"),
    3: ("gate3_assets", "Gate 3 · 独立资产与即梦主体锁库", "逐项核对角色四面板、场景九宫格、道具尺度及即梦 Element 绑定。"),
    4: ("gate4_storyboard_budget", "Gate 4 · 分镜与视频预算终审（烧积分前闸门）", "确认镜头表、台词起止、资产绑定以及即梦视频生成轨/预算上限。"),
    5: ("gate5_raw_review", "Gate 5 · 原片抽帧审片与补拍确认", "逐镜检查换脸/换装/比例/动作完整性/口型与声音，圈出需补拍 CLIP。"),
    6: ("gate6_final_release", "Gate 6 · 终版成片、双版封面与发布验收", "完整观看成片、核对 QA 质检项、3:4 与 16:9 封面及抖音发布文案。"),
}

CSS = """
:root {
  --bg: #0d1015; --panel: #151a22; --panel2: #1b222d; --border: #283241;
  --text: #eef2f7; --muted: #93a1b5; --accent: #e6b84c; --ok: #3fbf7f;
  --warn: #e69d35; --bad: #e05a5a;
}
* { box-sizing: border-box; }
body {
  margin: 0; padding: 28px; background: var(--bg); color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif;
  line-height: 1.55;
}
.wrap { max-width: 1320px; margin: 0 auto; }
header {
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end;
  gap: 16px; padding-bottom: 18px; border-bottom: 1px solid var(--border); margin-bottom: 24px;
}
h1 { margin: 0 0 6px; font-size: 24px; font-weight: 600; }
.sub { color: var(--muted); font-size: 14px; }
.meta-pills { display: flex; flex-wrap: wrap; gap: 8px; }
.pill {
  background: var(--panel2); border: 1px solid var(--border); border-radius: 999px;
  padding: 5px 12px; font-size: 12px; color: var(--muted);
}
.pill strong { color: var(--text); font-weight: 600; }
.pill.accent { border-color: rgba(230,184,76,0.45); color: var(--accent); }
.card {
  background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
  padding: 18px 20px; margin-bottom: 18px;
}
.card h2 { margin: 0 0 12px; font-size: 16px; color: var(--accent); }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 16px; }
.grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 18px; }
.tile {
  background: var(--panel2); border: 1px solid var(--border); border-radius: 10px;
  overflow: hidden; display: flex; flex-direction: column;
}
.tile img, .tile video { width: 100%; display: block; background: #05070a; max-height: 460px; object-fit: contain; }
.tile-body { padding: 12px 14px; font-size: 13px; }
.badge {
  display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 11px;
  font-weight: 600; text-transform: uppercase; letter-spacing: 0.4px;
}
.b-ok { background: rgba(63,191,127,0.16); color: var(--ok); }
.b-warn { background: rgba(230,157,53,0.16); color: var(--warn); }
.b-bad { background: rgba(224,90,90,0.18); color: var(--bad); }
.b-muted { background: rgba(147,161,181,0.15); color: var(--muted); }
pre {
  background: #0a0d12; border: 1px solid var(--border); border-radius: 8px;
  padding: 14px; overflow-x: auto; white-space: pre-wrap; word-break: break-word;
  font-family: "SF Mono", Menlo, monospace; font-size: 13px; color: #dbe4f0;
}
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { border-bottom: 1px solid var(--border); padding: 9px 10px; text-align: left; vertical-align: top; }
th { color: var(--muted); font-weight: 600; background: rgba(255,255,255,0.02); }
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.empty { color: var(--muted); font-style: italic; padding: 12px 0; }
"""


def esc(val: Any) -> str:
    return html.escape("" if val is None else str(val))


def badge_html(status: str) -> str:
    s = (status or "pending").lower()
    if s in ("approved", "pass", "ok", "completed", "received"):
        cls = "b-ok"
    elif s in ("rejected", "fail", "reshoot_needed", "changes_requested"):
        cls = "b-bad"
    elif s in ("awaiting_review", "submitted", "generated", "warn", "prompt_ready"):
        cls = "b-warn"
    else:
        cls = "b-muted"
    return f'<span class="badge {cls}">{esc(status)}</span>'


def media_rel(raw: str | None, ep_dir: Path, review_dir: Path) -> str | None:
    if not raw:
        return None
    p = resolve_path(raw, ep_dir)
    if not p.exists():
        return None
    return rel_posix(p, review_dir)


def read_text_if_exists(raw: str | None, ep_dir: Path) -> str | None:
    if not raw:
        return None
    p = resolve_path(raw, ep_dir)
    if not p.exists():
        return None
    return p.read_text(encoding="utf-8", errors="replace")


def render_gate_body(gate: int, data: Dict[str, Any], ep_dir: Path, review_dir: Path) -> str:
    artifacts = data.get("artifacts", {})
    sections: List[str] = []

    if gate == 1:
        script_txt = read_text_if_exists(artifacts.get("script_path"), ep_dir)
        if script_txt:
            sections.append(f'<div class="card"><h2>当前剧本 ({esc(artifacts.get("script_path"))})</h2><pre>{esc(script_txt)}</pre></div>')
        else:
            sections.append('<div class="card"><h2>剧本</h2><div class="empty">尚未生成剧本文档。</div></div>')

    elif gate == 2:
        kfs = [a for a in data.get("assets", []) if a.get("kind") == "keyframe"]
        chars = [a for a in data.get("assets", []) if a.get("kind") == "character"]
        if kfs:
            tiles = []
            for a in kfs:
                src = media_rel(a.get("local_path"), ep_dir, review_dir)
                img = f'<img src="{esc(src)}" alt="{esc(a.get("asset_id"))}">' if src else '<div class="tile-body empty">图片未生成</div>'
                tiles.append(
                    f'<div class="tile">{img}<div class="tile-body"><strong>{esc(a.get("asset_id"))} · {esc(a.get("name"))}</strong> '
                    f'{badge_html(a.get("status", ""))}<div class="sub">{esc(a.get("notes", ""))}</div></div></div>'
                )
            sections.append(f'<div class="card"><h2>风格定调图</h2><div class="grid">{"".join(tiles)}</div></div>')
        else:
            sections.append('<div class="card"><h2>风格定调图</h2><div class="empty">暂无定调图（老系列可直接复用系列基准）。</div></div>')
        if chars:
            rows = "".join(
                f'<tr><td>{esc(c.get("asset_id"))}</td><td>{esc(c.get("name"))}</td><td>{badge_html(c.get("status",""))}</td><td>{esc(c.get("notes",""))}</td></tr>'
                for c in chars
            )
            sections.append(f'<div class="card"><h2>角色列表</h2><table><thead><tr><th>ID</th><th>名称</th><th>状态</th><th>说明</th></tr></thead><tbody>{rows}</tbody></table></div>')

    elif gate == 3:
        assets = data.get("assets", [])
        if assets:
            tiles = []
            for a in assets:
                src = media_rel(a.get("local_path"), ep_dir, review_dir)
                img = f'<img src="{esc(src)}" alt="{esc(a.get("asset_id"))}">' if src else '<div class="tile-body empty">未关联本地图片</div>'
                extra = []
                if a.get("inherited_from_series"):
                    extra.append("继承自系列库")
                if a.get("jimeng_node_id"):
                    extra.append(f"即梦节点: {a['jimeng_node_id']}")
                tiles.append(
                    f'<div class="tile">{img}<div class="tile-body">'
                    f'<div><strong>{esc(a.get("asset_id"))}</strong> · {esc(a.get("name"))} ({esc(a.get("kind"))}) {badge_html(a.get("status",""))}</div>'
                    f'<div class="sub">{" | ".join(esc(x) for x in extra) if extra else esc(a.get("notes",""))}</div>'
                    f'</div></div>'
                )
            sections.append(f'<div class="card"><h2>独立资产总览（共 {len(assets)} 项）</h2><div class="grid">{"".join(tiles)}</div></div>')
        else:
            sections.append('<div class="card"><h2>独立资产</h2><div class="empty">暂无登记资产。</div></div>')

    elif gate == 4:
        sb_txt = read_text_if_exists(artifacts.get("storyboard_json"), ep_dir)
        if sb_txt:
            try:
                sb = json.loads(sb_txt)
                rows = []
                for s in sb.get("shots", []):
                    dials = "<br>".join(
                        f'<strong>{esc(d.get("speaker",""))}</strong> ({d.get("start_sec",0)}-{d.get("end_sec",0)}s): {esc(d.get("text",""))}'
                        for d in s.get("dialogue", [])
                    )
                    rows.append(
                        f'<tr><td><strong>{esc(s.get("shot_id"))}</strong><br><span class="sub">{esc(s.get("clip_id"))}</span></td>'
                        f'<td>{esc(s.get("duration_sec"))}s<br><span class="sub">{esc(s.get("beat",""))}</span></td>'
                        f'<td>{esc(s.get("shot_size"))}<br><span class="sub">{esc(s.get("camera",""))}</span></td>'
                        f'<td>{esc(s.get("action"))}<br><span class="sub">{esc(s.get("blocking",""))}</span></td>'
                        f'<td>{dials or "—"}</td>'
                        f'<td>{esc(", ".join(s.get("asset_refs", [])))}</td></tr>'
                    )
                sections.append(
                    f'<div class="card"><h2>结构化分镜表（目标总长 {esc(sb.get("total_target_sec", "?"))}s）</h2>'
                    f'<table><thead><tr><th>镜号/CLIP</th><th>时长/节拍</th><th>景别/运镜</th><th>动作与调度</th><th>台词</th><th>绑定资产</th></tr></thead>'
                    f'<tbody>{"".join(rows)}</tbody></table></div>'
                )
            except json.JSONDecodeError:
                sections.append(f'<div class="card"><h2>分镜原始文本</h2><pre>{esc(sb_txt)}</pre></div>')
        else:
            sections.append('<div class="card"><h2>分镜表</h2><div class="empty">尚未生成 storyboard.json。</div></div>')

        jimeng = data.get("jimeng", {})
        clips = data.get("clips", [])
        clip_rows = "".join(
            f'<tr><td>{esc(c.get("clip_id"))}</td><td>{esc(", ".join(c.get("shots", [])))}</td>'
            f'<td>{esc(c.get("track_mode", data.get("video_track_mode")))}</td>'
            f'<td>{esc(c.get("prompt_file") or "—")}</td><td>{badge_html(c.get("status",""))}</td></tr>'
            for c in clips
        )
        sections.append(
            f'<div class="card"><h2>视频生成轨道与积分预算确认</h2>'
            f'<p class="sub">视频模型：<strong>{esc(jimeng.get("video_model"))}</strong> ｜ 默认轨道：<strong>{esc(data.get("video_track_mode"))}</strong>'
            f' ｜ 已批准积分上限：<strong>{esc(jimeng.get("approved_credit_ceiling") if jimeng.get("approved_credit_ceiling") is not None else "待确认")}</strong></p>'
            f'<table><thead><tr><th>CLIP</th><th>覆盖 SHOT</th><th>执行轨</th><th>提示词文件</th><th>状态</th></tr></thead>'
            f'<tbody>{clip_rows or "<tr><td colspan=5 class=empty>尚未生成 CLIP 清单</td></tr>"}</tbody></table></div>'
        )

    elif gate == 5:
        clips = data.get("clips", [])
        if clips:
            cards = []
            for c in clips:
                vid_src = media_rel(c.get("raw_video_path"), ep_dir, review_dir)
                sheet_src = media_rel(c.get("contact_sheet_path"), ep_dir, review_dir)
                media_blocks = []
                if sheet_src:
                    media_blocks.append(f'<img src="{esc(sheet_src)}" alt="{esc(c.get("clip_id"))} contact sheet">')
                if vid_src:
                    media_blocks.append(f'<video controls preload="metadata" src="{esc(vid_src)}"></video>')
                if not media_blocks:
                    media_blocks.append('<div class="tile-body empty">原片尚未入库</div>')
                usable = c.get("usable_range_sec")
                usable_txt = f"{usable[0]}s - {usable[1]}s" if isinstance(usable, list) and len(usable) == 2 else "未标注"
                cards.append(
                    f'<div class="tile">{"".join(media_blocks)}<div class="tile-body">'
                    f'<div><strong>{esc(c.get("clip_id"))}</strong> ({esc(c.get("version","v01"))}) {badge_html(c.get("status",""))}</div>'
                    f'<div class="sub">覆盖镜头：{esc(", ".join(c.get("shots", [])))} ｜ 可用段：{esc(usable_txt)}</div>'
                    f'<div style="margin-top:6px;">{esc(c.get("review_note") or "待填写审查意见")}</div>'
                    f'</div></div>'
                )
            sections.append(f'<div class="card"><h2>原片抽帧与逐镜审查（共 {len(clips)} 条 CLIP）</h2><div class="grid-2">{"".join(cards)}</div></div>')
        else:
            sections.append('<div class="card"><h2>原片审查</h2><div class="empty">尚无 CLIP 记录。</div></div>')

    elif gate == 6:
        master_src = media_rel(artifacts.get("master_video_path"), ep_dir, review_dir)
        if master_src:
            sections.append(
                f'<div class="card"><h2>终版成片预览</h2>'
                f'<video controls style="width:100%;max-height:620px;background:#000;border-radius:8px;" src="{esc(master_src)}"></video>'
                f'<p class="sub">文件：{esc(artifacts.get("master_video_path"))} ｜ 字幕：{esc(artifacts.get("subtitle_srt_path") or "无")}</p></div>'
            )
        else:
            sections.append('<div class="card"><h2>终版成片预览</h2><div class="empty">尚未导出成片。</div></div>')

        cov_tiles = []
        for key, label in [("cover_3x4_path", "3:4 抖音主页封面"), ("cover_16x9_path", "16:9 横版封面")]:
            src = media_rel(artifacts.get(key), ep_dir, review_dir)
            if src:
                cov_tiles.append(f'<div class="tile"><img src="{esc(src)}" alt="{esc(label)}"><div class="tile-body"><strong>{esc(label)}</strong><div class="sub">{esc(artifacts.get(key))}</div></div></div>')
        if cov_tiles:
            sections.append(f'<div class="card"><h2>双版封面</h2><div class="grid-2">{"".join(cov_tiles)}</div></div>')

        qa_txt = read_text_if_exists(artifacts.get("qa_report_json"), ep_dir)
        if qa_txt:
            try:
                qa = json.loads(qa_txt)
                rows = "".join(
                    f'<tr><td>{esc(chk.get("name"))}</td><td>{badge_html(chk.get("status",""))}</td><td>{esc(chk.get("detail",""))}</td></tr>'
                    for chk in qa.get("checks", [])
                )
                sections.append(
                    f'<div class="card"><h2>成片自动质检（总体：{badge_html(qa.get("overall_status",""))}）</h2>'
                    f'<table><thead><tr><th>检查项</th><th>结果</th><th>详情</th></tr></thead><tbody>{rows}</tbody></table></div>'
                )
            except json.JSONDecodeError:
                sections.append(f'<div class="card"><h2>QA 报告</h2><pre>{esc(qa_txt)}</pre></div>')

        copy_txt = read_text_if_exists(artifacts.get("release_copy_md"), ep_dir)
        if copy_txt:
            sections.append(f'<div class="card"><h2>抖音发布文案</h2><pre>{esc(copy_txt)}</pre></div>')

    return "\n".join(sections)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate HTML review page for Gate 1..6.")
    parser.add_argument("--episode", required=True, help="Episode directory containing pipeline.json")
    parser.add_argument("--gate", required=True, type=int, choices=[1, 2, 3, 4, 5, 6])
    args = parser.parse_args()

    ep_dir = Path(args.episode).resolve()
    pipeline_path = ep_dir / "pipeline.json"
    if not pipeline_path.exists():
        print(f"ERROR: Missing {pipeline_path}", file=sys.stderr)
        return 1

    data = load_json(pipeline_path)
    gate_key, gate_title, gate_desc = GATE_META[args.gate]
    review_dir = ep_dir / "review"
    review_dir.mkdir(parents=True, exist_ok=True)
    out_html = review_dir / f"review_gate_{args.gate}.html"

    fmt = data.get("format", {})
    jimeng = data.get("jimeng", {})
    canvas_link = ""
    if jimeng.get("canvas_url"):
        canvas_link = f'<span class="pill accent"><a href="{esc(jimeng["canvas_url"])}" target="_blank">打开即梦画布 ↗</a></span>'

    body = render_gate_body(args.gate, data, ep_dir, review_dir)
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(data.get("episode_id"))} · {esc(gate_title)}</title>
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>{esc(data.get("episode_id"))}｜{esc(data.get("title"))}</h1>
      <div class="sub">{esc(gate_title)} — {esc(gate_desc)}</div>
    </div>
    <div class="meta-pills">
      <span class="pill">系列 <strong>{esc(data.get("series_id"))}</strong></span>
      <span class="pill">画幅 <strong>{esc(fmt.get("aspect_ratio"))} ({esc(fmt.get("resolution"))})</strong></span>
      <span class="pill">视频轨 <strong>{esc(data.get("video_track_mode"))}</strong></span>
      <span class="pill">剪辑引擎 <strong>{esc(data.get("edit_engine"))}</strong></span>
      {canvas_link}
    </div>
  </header>
  {body}
</div>
</body>
</html>
"""
    out_html.write_text(doc, encoding="utf-8")

    gates = data.setdefault("gates", {})
    gobj = gates.setdefault(gate_key, {"status": "pending", "review_page": None, "reviewed_at": None, "feedback": ""})
    gobj["review_page"] = rel_posix(out_html, ep_dir)
    if gobj.get("status") == "pending":
        gobj["status"] = "awaiting_review"
    data["updated_at"] = now_iso()
    save_json(pipeline_path, data)

    print(f"Generated review page: {out_html}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
