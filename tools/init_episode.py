#!/usr/bin/env python3
"""Initialize a new episode directory with pipeline.json, edit_spec.json, and README.md."""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path
from typing import Any, Dict, List

from common import (
    WORKSPACE_ROOT,
    aspect_to_resolution,
    load_json,
    now_iso,
    parse_resolution,
    rel_posix,
    save_json,
)

SUBDIRS = [
    "01-script",
    "02-assets",
    "03-storyboard",
    "04-clips/raw",
    "04-clips/contact_sheets",
    "05-edit",
    "06-release",
    "review",
]


def load_series_config(series_id: str) -> Dict[str, Any]:
    series_json = WORKSPACE_ROOT / "series" / series_id / "series.json"
    if series_json.exists():
        return load_json(series_json)
    tpl = WORKSPACE_ROOT / "series" / "_template" / "series.json"
    if tpl.exists():
        return load_json(tpl)
    return {}


def build_inherited_assets(series_cfg: Dict[str, Any], series_dir: Path, ep_dir: Path) -> List[Dict[str, Any]]:
    assets: List[Dict[str, Any]] = []
    rec = series_cfg.get("recurring_assets", {})
    for bucket, kind in [("characters", "character"), ("locations", "location"), ("props", "prop")]:
        for item in rec.get(bucket, []):
            local_path = item.get("local_path")
            if local_path and not Path(local_path).is_absolute():
                resolved = (series_dir / local_path).resolve()
                local_path = rel_posix(resolved, ep_dir)
            assets.append(
                {
                    "asset_id": item["asset_id"],
                    "kind": kind,
                    "name": item.get("name", item["asset_id"]),
                    "inherited_from_series": True,
                    "version": item.get("version", "v01"),
                    "local_path": local_path,
                    "jimeng_node_id": item.get("jimeng_node_id"),
                    "jimeng_resource_id": item.get("jimeng_resource_id"),
                    "status": "approved" if local_path or item.get("jimeng_node_id") else "planned",
                    "notes": item.get("notes", "Inherited from series"),
                }
            )
    return assets


def make_gate(status: str = "pending") -> Dict[str, Any]:
    return {
        "status": status,
        "review_page": None,
        "reviewed_at": None,
        "feedback": "",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize a new AI drama episode workspace.")
    parser.add_argument("--episode-id", required=True, help="Episode directory name, e.g. 001-demo-episode")
    parser.add_argument("--title", required=True, help="Human-readable episode title")
    parser.add_argument("--series", default="_template", help="Series ID under series/ (default: _template)")
    parser.add_argument("--aspect", choices=["9:16", "16:9", "3:4", "4:3", "1:1"], default=None)
    parser.add_argument("--engine", choices=["chatcut_mcp", "local_script"], default=None)
    parser.add_argument("--track", choices=["jimeng_cli", "web_manual"], default="jimeng_cli")
    parser.add_argument("--root", default=None, help="Parent projects directory (default: <workspace>/projects)")
    parser.add_argument("--force", action="store_true", help="Overwrite existing pipeline.json")
    args = parser.parse_args()

    projects_root = Path(args.root).resolve() if args.root else (WORKSPACE_ROOT / "projects")
    ep_dir = projects_root / args.episode_id
    pipeline_path = ep_dir / "pipeline.json"

    if pipeline_path.exists() and not args.force:
        print(f"ERROR: {pipeline_path} already exists. Pass --force to overwrite.", file=sys.stderr)
        return 1

    for sub in SUBDIRS:
        (ep_dir / sub).mkdir(parents=True, exist_ok=True)

    series_cfg = load_series_config(args.series)
    series_dir = WORKSPACE_ROOT / "series" / args.series
    fmt = copy.deepcopy(series_cfg.get("format", {}))
    aspect = args.aspect or fmt.get("aspect_ratio", "9:16")
    resolution = aspect_to_resolution(aspect) if args.aspect else fmt.get("resolution", aspect_to_resolution(aspect))
    width, height = parse_resolution(resolution)
    fps = int(fmt.get("fps", 30))
    target_dur = fmt.get("target_duration_sec", 55)
    if isinstance(target_dur, list) and target_dur:
        target_dur = int(round(sum(target_dur) / len(target_dur)))
    language = fmt.get("language", "zh-CN")
    audio_mode = fmt.get("audio_mode", "seedance_native")

    packaging = series_cfg.get("packaging", {})
    edit_engine = args.engine or packaging.get("preferred_edit_engine", "chatcut_mcp")
    visual_bible = series_cfg.get("visual_bible", {})
    inherited_assets = build_inherited_assets(series_cfg, series_dir, ep_dir)

    ts = now_iso()
    pipeline_data: Dict[str, Any] = {
        "schema_version": "1.0",
        "episode_id": args.episode_id,
        "title": args.title,
        "series_id": args.series,
        "created_at": ts,
        "updated_at": ts,
        "current_stage": "stage1_topic_script",
        "format": {
            "aspect_ratio": aspect,
            "resolution": f"{width}x{height}",
            "fps": fps,
            "target_duration_sec": int(target_dur),
            "language": language,
        },
        "video_track_mode": args.track,
        "audio_mode": audio_mode,
        "edit_engine": edit_engine,
        "gates": {
            "gate1_script": make_gate(),
            "gate2_style": make_gate(),
            "gate3_assets": make_gate(),
            "gate4_storyboard_budget": make_gate(),
            "gate5_raw_review": make_gate(),
            "gate6_final_release": make_gate(),
        },
        "jimeng": {
            "canvas_id": visual_bible.get("jimeng_canvas_id"),
            "canvas_url": visual_bible.get("jimeng_canvas_url"),
            "image_model": "seedream_5.5",
            "video_model": "seedance_2.5",
            "approved_credit_ceiling": None,
            "elements": {},
        },
        "assets": inherited_assets,
        "clips": [],
        "artifacts": {
            "script_path": "01-script/script-v01.md",
            "storyboard_json": "03-storyboard/storyboard.json",
            "edit_spec_json": "05-edit/edit_spec.json",
            "master_video_path": None,
            "subtitle_srt_path": None,
            "cover_3x4_path": None,
            "cover_16x9_path": None,
            "qa_report_json": None,
            "release_copy_md": "06-release/发布文案.md",
        },
    }
    save_json(pipeline_path, pipeline_data)

    cover_preset = copy.deepcopy(packaging.get("cover_preset", {}))
    edit_spec: Dict[str, Any] = {
        "schema_version": "1.0",
        "episode_id": args.episode_id,
        "version": "v01",
        "engine_preference": edit_engine,
        "drama_guardrails": {
            "preserve_dramatic_pauses": True,
            "forbid_auto_silence_cut": True,
            "forbid_flashy_pop_captions": True,
            "keep_seedance_native_audio": audio_mode == "seedance_native",
        },
        "video": {
            "width": width,
            "height": height,
            "fps": fps,
            "crf": 16,
        },
        "segments": [],
        "audio": {
            "target_lufs": float(packaging.get("loudness_lufs", -14.0)),
            "true_peak_db": -1.5,
            "bgm": None,
            "extra_tracks": [],
        },
        "subtitles": {
            "enabled": True,
            "styles": copy.deepcopy(
                packaging.get(
                    "subtitle_styles",
                    {
                        "default": {
                            "cjk_font": "PingFangSC-Semibold",
                            "latin_font": "AvenirNext-DemiBold",
                            "font_size": 46,
                            "color": "#F4F6F9",
                            "accent_color": "#E6B84C",
                            "tracking": 2.5,
                            "y_margin_ratio": 0.14,
                        }
                    },
                )
            ),
            "cues": [],
        },
        "overlays": [],
        "covers": {
            "source_image": None,
            "source_video_sec": 1.0,
            "focus_x": 0.5,
            "focus_y": 0.42,
            "zoom": 1.0,
            "brand_tag": cover_preset.get("brand_tag", "YourStudio"),
            "series_badge": cover_preset.get("series_badge", series_cfg.get("series_name", "")),
            "title_line1": args.title,
            "title_line2": "",
            "subtitle_hook": "",
            "accent_color": cover_preset.get("accent_color", "#E6B84C"),
            "title_color": cover_preset.get("title_color", "#FFFFFF"),
            "cjk_font": cover_preset.get("cjk_font", "PingFangSC-Semibold"),
            "latin_font": cover_preset.get("latin_font", "AvenirNext-Bold"),
        },
    }
    save_json(ep_dir / "05-edit" / "edit_spec.json", edit_spec)

    readme = f"""# {args.episode_id}｜{args.title}

- **所属系列**：`{args.series}`
- **当前阶段**：`stage1_topic_script`
- **规格**：`{aspect}`（`{width}x{height} @ {fps}fps`）｜目标时长约 `{target_dur}s`｜语言 `{language}`
- **视频轨**：`{args.track}`（即梦 CLI / 网页双轨）｜**音画模式**：`{audio_mode}`
- **剪辑引擎**：`{edit_engine}`（自动回退本地脚本 `tools/master_edit.py`）
- **状态机文件**：[pipeline.json](pipeline.json)

## 6 阶段审核进度

| Gate | 状态 | 审核页 |
| --- | --- | --- |
| Gate 1 · 剧本定稿 | pending | — |
| Gate 2 · 风格与人设 | pending | — |
| Gate 3 · 资产锁库 | pending | — |
| Gate 4 · 分镜与预算 | pending | — |
| Gate 5 · 原片验收 | pending | — |
| Gate 6 · 终审发布 | pending | — |
"""
    (ep_dir / "README.md").write_text(readme, encoding="utf-8")

    print(f"Initialized episode: {ep_dir}")
    print(f"  pipeline.json : {pipeline_path}")
    print(f"  edit_spec.json: {ep_dir / '05-edit' / 'edit_spec.json'}")
    print(f"  inherited_assets: {len(inherited_assets)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
