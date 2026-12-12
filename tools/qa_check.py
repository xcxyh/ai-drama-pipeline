#!/usr/bin/env python3
"""Automated QA check for rendered drama master videos (resolution, fps, audio, black frames, silence, loudness)."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from common import find_pipeline_for, load_json, now_iso, probe_media, rel_posix, save_json


def detect_black_frames(video_path: Path, min_dur: float = 0.25) -> List[Dict[str, float]]:
    proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(video_path),
            "-vf", f"blackdetect=d={min_dur}:pix_th=0.08",
            "-an", "-f", "null", "-",
        ],
        text=True,
        capture_output=True,
    )
    hits: List[Dict[str, float]] = []
    for line in proc.stderr.splitlines():
        m = re.search(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)", line)
        if m:
            hits.append(
                {
                    "start_sec": round(float(m.group(1)), 3),
                    "end_sec": round(float(m.group(2)), 3),
                    "duration_sec": round(float(m.group(3)), 3),
                }
            )
    return hits


def detect_long_silence(video_path: Path, min_dur: float = 3.5) -> List[Dict[str, float]]:
    proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(video_path),
            "-af", f"silencedetect=noise=-42dB:d={min_dur}",
            "-vn", "-f", "null", "-",
        ],
        text=True,
        capture_output=True,
    )
    hits: List[Dict[str, float]] = []
    cur_start: Optional[float] = None
    for line in proc.stderr.splitlines():
        ms = re.search(r"silence_start:\s*([\d.]+)", line)
        if ms:
            cur_start = float(ms.group(1))
        me = re.search(r"silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)", line)
        if me:
            end_v = float(me.group(1))
            dur_v = float(me.group(2))
            hits.append(
                {
                    "start_sec": round(cur_start if cur_start is not None else max(0.0, end_v - dur_v), 3),
                    "end_sec": round(end_v, 3),
                    "duration_sec": round(dur_v, 3),
                }
            )
            cur_start = None
    return hits


def measure_loudness(video_path: Path) -> Dict[str, Optional[float]]:
    proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(video_path),
            "-af", "ebur128=peak=true",
            "-vn", "-f", "null", "-",
        ],
        text=True,
        capture_output=True,
    )
    integrated: Optional[float] = None
    lra: Optional[float] = None
    true_peak: Optional[float] = None
    for line in proc.stderr.splitlines():
        m_i = re.search(r"^\s*I:\s*(-?[\d.]+)\s*LUFS", line)
        if m_i:
            integrated = float(m_i.group(1))
        m_lra = re.search(r"^\s*LRA:\s*(-?[\d.]+)\s*LU", line)
        if m_lra:
            lra = float(m_lra.group(1))
        m_tp = re.search(r"^\s*Peak:\s*(-?[\d.]+)\s*dBFS", line)
        if m_tp:
            true_peak = float(m_tp.group(1))
    return {"integrated_lufs": integrated, "lra_lu": lra, "true_peak_dbfs": true_peak}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run automated QA checks on a rendered video.")
    parser.add_argument("--video", required=True, help="Path to master video mp4")
    parser.add_argument("--spec", default=None, help="Optional edit_spec.json to validate against")
    parser.add_argument("--out", default=None, help="Optional output qa_report.json path")
    parser.add_argument("--update-pipeline", action="store_true", help="Write qa_report_json into pipeline.json")
    args = parser.parse_args()

    vid = Path(args.video).resolve()
    if not vid.exists():
        print(f"ERROR: Video not found: {vid}", file=sys.stderr)
        return 1

    spec = load_json(Path(args.spec).resolve()) if args.spec else None
    info = probe_media(vid)
    checks: List[Dict[str, Any]] = []

    def add_check(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    # 1. Video stream & duration
    if not info.get("has_video") or info["duration_sec"] <= 0.1:
        add_check("video_stream", "FAIL", "Missing valid video stream or zero duration")
    else:
        add_check(
            "video_stream",
            "PASS",
            f"{info['width']}x{info['height']} @ {info['fps']}fps, codec={info['video_codec']}, duration={info['duration_sec']}s",
        )

    # 2. Spec alignment
    if spec:
        vcfg = spec.get("video", {})
        exp_w, exp_h, exp_fps = int(vcfg.get("width", 0)), int(vcfg.get("height", 0)), int(vcfg.get("fps", 0))
        if exp_w and exp_h and (info["width"] != exp_w or info["height"] != exp_h):
            add_check("resolution_match", "FAIL", f"Expected {exp_w}x{exp_h}, got {info['width']}x{info['height']}")
        else:
            add_check("resolution_match", "PASS", f"Matches spec {info['width']}x{info['height']}")

        if exp_fps and info["fps"] and abs(info["fps"] - exp_fps) > 0.5:
            add_check("fps_match", "WARN", f"Expected {exp_fps}fps, got {info['fps']}fps")
        else:
            add_check("fps_match", "PASS", f"Matches spec {info['fps']}fps")

    # 3. Audio stream & loudness
    loudness: Dict[str, Optional[float]] = {"integrated_lufs": None, "lra_lu": None, "true_peak_dbfs": None}
    silences: List[Dict[str, float]] = []
    if not info.get("has_audio"):
        add_check("audio_stream", "FAIL", "No audio stream present")
    else:
        add_check(
            "audio_stream",
            "PASS",
            f"codec={info['audio_codec']}, {info['sample_rate']}Hz, {info['channels']}ch",
        )
        loudness = measure_loudness(vid)
        lufs = loudness.get("integrated_lufs")
        tp = loudness.get("true_peak_dbfs")
        if lufs is None:
            add_check("loudness", "WARN", "Could not measure Integrated LUFS")
        elif lufs < -24.0 or lufs > -9.0:
            add_check("loudness", "WARN", f"Integrated={lufs} LUFS, Peak={tp} dBFS (outside typical -18..-12 LUFS)")
        else:
            add_check("loudness", "PASS", f"Integrated={lufs} LUFS, LRA={loudness.get('lra_lu')} LU, Peak={tp} dBFS")

        silences = detect_long_silence(vid, min_dur=3.5)
        if silences:
            add_check("long_silence", "WARN", f"{len(silences)} segment(s) >3.5s silence: {silences}")
        else:
            add_check("long_silence", "PASS", "No abnormal silence >3.5s (dramatic short pauses preserved)")

    # 4. Black frames
    blacks = detect_black_frames(vid, min_dur=0.25)
    # Ignore brief intentional tail fade-out within last 0.6s
    mid_blacks = [b for b in blacks if b["start_sec"] < max(0.0, info["duration_sec"] - 0.6)]
    if mid_blacks:
        add_check("black_frames", "WARN", f"Detected {len(mid_blacks)} black interval(s): {mid_blacks}")
    else:
        add_check("black_frames", "PASS", "No unintended mid-video black frames")

    statuses = {c["status"] for c in checks}
    overall = "FAIL" if "FAIL" in statuses else ("WARN" if "WARN" in statuses else "PASS")
    report: Dict[str, Any] = {
        "checked_at": now_iso(),
        "video": str(vid),
        "overall_status": overall,
        "media": info,
        "loudness": loudness,
        "black_intervals": blacks,
        "long_silence_intervals": silences,
        "checks": checks,
    }

    out_path = Path(args.out).resolve() if args.out else (vid.parent / f"{vid.stem}_qa.json")
    save_json(out_path, report)

    if args.update_pipeline:
        p_json = find_pipeline_for(vid)
        if p_json and p_json.exists():
            pdata = load_json(p_json)
            pdata.setdefault("artifacts", {})["qa_report_json"] = rel_posix(out_path, p_json.parent)
            pdata["updated_at"] = now_iso()
            save_json(p_json, pdata)

    print(f"QA Overall: {overall}  ({out_path})")
    for c in checks:
        print(f"  [{c['status']:4s}] {c['name']}: {c['detail']}")
    return 1 if overall == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
