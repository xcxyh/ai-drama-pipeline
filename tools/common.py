#!/usr/bin/env python3
"""Common helpers for the AI Drama Pipeline local toolbox."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def resolve_path(raw: str, base_dir: Path) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    return (base_dir / p).resolve()


def rel_posix(target: Path, start: Path) -> str:
    return Path(os.path.relpath(target.resolve(), start.resolve())).as_posix()


def parse_resolution(res: str) -> Tuple[int, int]:
    parts = res.lower().split("x")
    if len(parts) != 2:
        raise ValueError(f"Invalid resolution '{res}', expected WxH")
    return int(parts[0]), int(parts[1])


def aspect_to_resolution(aspect: str) -> str:
    mapping = {
        "9:16": "1080x1920",
        "16:9": "1920x1080",
        "3:4": "1200x1600",
        "4:3": "1600x1200",
        "1:1": "1080x1080",
    }
    return mapping.get(aspect, "1080x1920")


def hex_to_rgba(hex_color: str, alpha: float = 1.0) -> List[float]:
    s = hex_color.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) not in (6, 8):
        return [1.0, 1.0, 1.0, alpha]
    r = int(s[0:2], 16) / 255.0
    g = int(s[2:4], 16) / 255.0
    b = int(s[4:6], 16) / 255.0
    a = int(s[6:8], 16) / 255.0 if len(s) == 8 else alpha
    return [round(r, 4), round(g, 4), round(b, 4), round(a, 4)]


def fmt_srt_time(sec: float) -> str:
    ms = max(0, int(round(sec * 1000)))
    h = ms // 3600000
    ms %= 3600000
    m = ms // 60000
    ms %= 60000
    s = ms // 1000
    ms %= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def fmt_tc(sec: float) -> str:
    sec = max(0.0, sec)
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:02d}:{s:04.1f}"


def run_cmd(cmd: List[str], capture: bool = False) -> subprocess.CompletedProcess:
    if capture:
        return subprocess.run(cmd, check=True, text=True, capture_output=True)
    return subprocess.run(cmd, check=True)


def run_jxa(script_code: str, cwd: Optional[Path] = None) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as f:
        f.write(script_code)
        tmp_js = f.name
    try:
        res = subprocess.run(
            ["osascript", "-l", "JavaScript", tmp_js],
            check=True,
            text=True,
            capture_output=True,
            cwd=str(cwd) if cwd else None,
        )
        return res.stdout.strip()
    finally:
        if os.path.exists(tmp_js):
            os.unlink(tmp_js)


def probe_media(path: Path) -> Dict[str, Any]:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        check=True,
        text=True,
        capture_output=True,
    )
    info = json.loads(res.stdout)
    streams = info.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = info.get("format", {})

    fps = None
    if v_stream:
        raw_fps = v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "0/1"
        if "/" in raw_fps:
            num, den = raw_fps.split("/", 1)
            if float(den) > 0:
                fps = round(float(num) / float(den), 3)

    duration = float(fmt.get("duration") or (v_stream or {}).get("duration") or 0.0)
    return {
        "path": str(path),
        "duration_sec": round(duration, 3),
        "size_bytes": int(fmt.get("size") or path.stat().st_size),
        "has_video": v_stream is not None,
        "width": int(v_stream["width"]) if v_stream and "width" in v_stream else None,
        "height": int(v_stream["height"]) if v_stream and "height" in v_stream else None,
        "fps": fps,
        "video_codec": v_stream.get("codec_name") if v_stream else None,
        "has_audio": a_stream is not None,
        "audio_codec": a_stream.get("codec_name") if a_stream else None,
        "sample_rate": int(a_stream["sample_rate"]) if a_stream and a_stream.get("sample_rate") else None,
        "channels": int(a_stream["channels"]) if a_stream and a_stream.get("channels") else None,
    }


def find_pipeline_for(path: Path) -> Optional[Path]:
    for parent in [path.resolve().parent, *path.resolve().parents]:
        cand = parent / "pipeline.json"
        if cand.exists():
            return cand
    return None
