#!/usr/bin/env python3
"""End-to-end smoke test for the AI Drama Pipeline local toolbox."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(cmd: list) -> None:
    print("+", " ".join(str(x) for x in cmd))
    subprocess.run([str(x) for x in cmd], check=True)


def main() -> int:
    # 1. Syntax check all tools
    py_files = sorted((ROOT / "tools").glob("*.py"))
    run([sys.executable, "-m", "py_compile", *py_files])

    smoke_dir = Path(tempfile.mkdtemp(prefix="ai_drama_pipeline_smoke_"))
    try:
        # 2. Initialize episode
        run(
            [
                sys.executable,
                ROOT / "tools/init_episode.py",
                "--episode-id",
                "001-smoke-demo",
                "--title",
                "冒烟测试样片",
                "--series",
                "_template",
                "--aspect",
                "9:16",
                "--engine",
                "local_script",
                "--root",
                smoke_dir,
            ]
        )
        ep = smoke_dir / "001-smoke-demo"

        # 3. Synthesize two 3s test clips (portrait + landscape) with audio
        c1 = ep / "04-clips/raw/clip01.mp4"
        c2 = ep / "04-clips/raw/clip02.mp4"
        run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=30:duration=3",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                c1,
            ]
        )
        run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "smptebars=size=1280x720:rate=30:duration=3",
                "-f", "lavfi", "-i", "sine=frequency=660:duration=3",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                c2,
            ]
        )

        # Register clips in pipeline.json
        pj = ep / "pipeline.json"
        pdata = json.loads(pj.read_text(encoding="utf-8"))
        pdata["clips"] = [
            {
                "clip_id": "CLIP_01",
                "shots": ["SHOT_001"],
                "version": "v01",
                "track_mode": "jimeng_cli",
                "raw_video_path": "04-clips/raw/clip01.mp4",
                "status": "received",
                "usable_range_sec": [0.0, 2.8],
                "review_note": "画面与音轨正常",
            },
            {
                "clip_id": "CLIP_02",
                "shots": ["SHOT_002"],
                "version": "v01",
                "track_mode": "jimeng_cli",
                "raw_video_path": "04-clips/raw/clip02.mp4",
                "status": "received",
                "usable_range_sec": [0.0, 2.8],
                "review_note": "横屏素材自动居中裁切适配竖屏",
            },
        ]
        pj.write_text(json.dumps(pdata, ensure_ascii=False, indent=2), encoding="utf-8")

        # 4. Extract timestamped contact sheets
        run([sys.executable, ROOT / "tools/extract_frames.py", "--episode", ep, "--frames", "6"])

        # 5. Populate edit_spec.json and render master edit + CoreText subtitles
        spec_path = ep / "05-edit/edit_spec.json"
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        spec["segments"] = [
            {"seg_id": "S1", "clip_id": "CLIP_01", "source": "04-clips/raw/clip01.mp4", "start_sec": 0.0, "end_sec": 2.8},
            {"seg_id": "S2", "clip_id": "CLIP_02", "source": "04-clips/raw/clip02.mp4", "start_sec": 0.0, "end_sec": 2.8},
        ]
        spec["subtitles"]["cues"] = [
            {"start_sec": 0.2, "end_sec": 2.4, "style": "default", "text": "第一句中英混排测试 AI Drama", "accent": "AI Drama"},
            {"start_sec": 3.0, "end_sec": 5.2, "style": "narrator", "text": "第二句重点词高亮  自动烧录字幕", "accent": "重点词"},
        ]
        spec["covers"]["title_line1"] = "AI 短剧工作流"
        spec["covers"]["title_line2"] = "端到端样片"
        spec["covers"]["subtitle_hook"] = "6 阶段 × 5 闸门自动化验证"
        spec["covers"]["series_badge"] = "DEMO EP01"
        spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

        run([sys.executable, ROOT / "tools/master_edit.py", "--spec", spec_path, "--update-pipeline"])

        # 6. Render dual covers
        run([sys.executable, ROOT / "tools/render_covers.py", "--spec", spec_path, "--update-pipeline"])

        # 7. Run automated QA
        master_mp4 = ep / "05-edit/001-smoke-demo_master_v01.mp4"
        qa_json = ep / "05-edit/qa_report.json"
        run(
            [
                sys.executable,
                ROOT / "tools/qa_check.py",
                "--video", master_mp4,
                "--spec", spec_path,
                "--out", qa_json,
                "--update-pipeline",
            ]
        )

        # 8. Generate Gate 5 & Gate 6 review pages
        (ep / "06-release/发布文案.md").write_text("# 示例发布文案\n测试发布标题与标签\n", encoding="utf-8")
        run([sys.executable, ROOT / "tools/make_review_page.py", "--episode", ep, "--gate", "5"])
        run([sys.executable, ROOT / "tools/make_review_page.py", "--episode", ep, "--gate", "6"])

        expected = [
            ep / "04-clips/contact_sheets/CLIP_01_sheet.jpg",
            ep / "04-clips/contact_sheets/CLIP_02_sheet.jpg",
            master_mp4,
            ep / "05-edit/001-smoke-demo_v01.srt",
            ep / "06-release/001-smoke-demo_cover_3x4_v01.jpg",
            ep / "06-release/001-smoke-demo_cover_16x9_v01.jpg",
            qa_json,
            ep / "review/review_gate_5.html",
            ep / "review/review_gate_6.html",
        ]
        for p in expected:
            assert p.exists() and p.stat().st_size > 100, f"Missing or tiny output: {p}"
            print(f"OK  {p.name:40s} {p.stat().st_size:>10d} bytes")

        print("\nALL SMOKE TESTS PASSED!")
        return 0
    finally:
        shutil.rmtree(smoke_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
