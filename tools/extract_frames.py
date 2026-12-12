#!/usr/bin/env python3
"""Extract evenly spaced frames from video clips and build timestamped contact sheets via macOS CoreText."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

from common import (
    fmt_tc,
    load_json,
    now_iso,
    probe_media,
    rel_posix,
    resolve_path,
    run_cmd,
    run_jxa,
    save_json,
)


def make_contact_sheet(video_path: Path, output_jpg: Path, num_frames: int = 6, title: str = "") -> Path:
    info = probe_media(video_path)
    dur = max(0.2, float(info.get("duration_sec") or 0.2))
    vw = int(info.get("width") or 1280)
    vh = int(info.get("height") or 720)
    num_frames = max(1, min(16, num_frames))

    if num_frames == 1:
        times = [min(dur * 0.5, max(0.0, dur - 0.05))]
    else:
        margin = min(0.15, dur * 0.04)
        span = max(0.05, dur - 2 * margin)
        times = [margin + span * i / (num_frames - 1) for i in range(num_frames)]

    tmp_dir = Path(tempfile.mkdtemp(prefix="drama_frames_"))
    try:
        items: List[Dict[str, str]] = []
        for idx, t in enumerate(times, 1):
            frame_jpg = tmp_dir / f"f_{idx:02d}.jpg"
            run_cmd(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-ss",
                    f"{t:.3f}",
                    "-i",
                    str(video_path),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "3",
                    str(frame_jpg),
                ]
            )
            if frame_jpg.exists():
                items.append({"path": str(frame_jpg), "label": f"#{idx}  {fmt_tc(t)}"})

        if not items:
            raise RuntimeError(f"Failed to extract any frames from {video_path}")

        cols = 3 if num_frames >= 3 else num_frames
        rows = math.ceil(len(items) / cols)
        cell_w = 420 if vw >= vh else 300
        cell_h = max(180, min(540, int(round(cell_w * vh / max(1, vw)))))
        pad = 16
        header_h = 54
        canvas_w = pad + cols * (cell_w + pad)
        canvas_h = header_h + pad + rows * (cell_h + pad)

        output_jpg.parent.mkdir(parents=True, exist_ok=True)
        cfg = {
            "items": items,
            "cols": cols,
            "rows": rows,
            "cellW": cell_w,
            "cellH": cell_h,
            "pad": pad,
            "headerH": header_h,
            "canvasW": canvas_w,
            "canvasH": canvas_h,
            "title": title or video_path.name,
            "meta": f"{vw}x{vh}  |  {info.get('fps') or '?'}fps  |  {dur:.2f}s  |  audio={'YES' if info.get('has_audio') else 'NO'}",
            "output": str(output_jpg.resolve()),
        }
        cfg_path = tmp_dir / "sheet_cfg.json"
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

        jxa = f"""
ObjC.import("AppKit");
ObjC.import("Foundation");

var raw = $.NSString.stringWithContentsOfFileEncodingError({json.dumps(str(cfg_path))}, $.NSUTF8StringEncoding, null);
var cfg = JSON.parse(ObjC.unwrap(raw));

function rgba(r, g, b, a) {{
  return $.NSColor.colorWithCalibratedRedGreenBlueAlpha(r, g, b, a);
}}

var W = cfg.canvasW;
var H = cfg.canvasH;
var rep = $.NSBitmapImageRep.alloc.initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(
  null, W, H, 8, 4, true, false, $.NSCalibratedRGBColorSpace, 0, 0
);
var ctx = $.NSGraphicsContext.graphicsContextWithBitmapImageRep(rep);
$.NSGraphicsContext.saveGraphicsState;
$.NSGraphicsContext.setCurrentContext(ctx);

rgba(0.08, 0.09, 0.11, 1.0).set;
$.NSRectFill($.NSMakeRect(0, 0, W, H));

rgba(0.12, 0.14, 0.17, 1.0).set;
$.NSRectFill($.NSMakeRect(0, H - cfg.headerH, W, cfg.headerH));

var titleAttr = $.NSMutableDictionary.dictionary;
titleAttr.setObjectForKey($.NSFont.fontWithNameSize("PingFangSC-Semibold", 18), $.NSFontAttributeName);
titleAttr.setObjectForKey(rgba(0.95, 0.96, 0.98, 1.0), $.NSForegroundColorAttributeName);
$(cfg.title).drawAtPointWithAttributes($.NSMakePoint(cfg.pad, H - 32), titleAttr);

var metaAttr = $.NSMutableDictionary.dictionary;
metaAttr.setObjectForKey($.NSFont.fontWithNameSize("Menlo-Regular", 12), $.NSFontAttributeName);
metaAttr.setObjectForKey(rgba(0.66, 0.72, 0.80, 1.0), $.NSForegroundColorAttributeName);
var metaSize = $(cfg.meta).sizeWithAttributes(metaAttr);
$(cfg.meta).drawAtPointWithAttributes($.NSMakePoint(W - cfg.pad - metaSize.width, H - 30), metaAttr);

var badgeAttr = $.NSMutableDictionary.dictionary;
badgeAttr.setObjectForKey($.NSFont.fontWithNameSize("Menlo-Bold", 13), $.NSFontAttributeName);
badgeAttr.setObjectForKey(rgba(0.98, 0.96, 0.90, 1.0), $.NSForegroundColorAttributeName);

for (var i = 0; i < cfg.items.length; i++) {{
  var item = cfg.items[i];
  var col = i % cfg.cols;
  var row = Math.floor(i / cfg.cols);
  var x = cfg.pad + col * (cfg.cellW + cfg.pad);
  var y = H - cfg.headerH - cfg.pad - (row + 1) * cfg.cellH - row * cfg.pad;

  rgba(0.03, 0.04, 0.05, 1.0).set;
  $.NSRectFill($.NSMakeRect(x, y, cfg.cellW, cfg.cellH));

  var img = $.NSImage.alloc.initWithContentsOfFile($(item.path));
  if (img) {{
    img.drawInRectFromRectOperationFraction(
      $.NSMakeRect(x, y, cfg.cellW, cfg.cellH),
      $.NSZeroRect,
      $.NSCompositingOperationSourceOver,
      1.0
    );
  }}

  var lbl = $(item.label);
  var lsz = lbl.sizeWithAttributes(badgeAttr);
  rgba(0.04, 0.05, 0.07, 0.78).set;
  $.NSRectFill($.NSMakeRect(x + 8, y + 8, lsz.width + 14, lsz.height + 8));
  lbl.drawAtPointWithAttributes($.NSMakePoint(x + 15, y + 12), badgeAttr);
}}

ctx.flushGraphics;
$.NSGraphicsContext.restoreGraphicsState;

var props = $.NSMutableDictionary.dictionary;
props.setObjectForKey($(0.9), $.NSImageCompressionFactor);
var jpgData = rep.representationUsingTypeProperties($.NSBitmapImageFileTypeJPEG, props);
jpgData.writeToFileAtomically($(cfg.output), true);
"""
        run_jxa(jxa)
        return output_jpg
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract timestamped contact sheets from clips.")
    parser.add_argument("--episode", help="Episode directory containing pipeline.json")
    parser.add_argument("--clips", nargs="*", help="Optional clip IDs to process in --episode mode")
    parser.add_argument("--video", help="Single video input path")
    parser.add_argument("--output", help="Single contact sheet JPG output path")
    parser.add_argument("--frames", type=int, default=6, help="Frames per contact sheet (default: 6)")
    args = parser.parse_args()

    if args.video:
        if not args.output:
            print("ERROR: --output is required with --video", file=sys.stderr)
            return 1
        out = make_contact_sheet(Path(args.video).resolve(), Path(args.output).resolve(), args.frames)
        print(f"Created contact sheet: {out}")
        return 0

    if not args.episode:
        print("ERROR: Provide either --episode <dir> or --video <mp4> --output <jpg>", file=sys.stderr)
        return 1

    ep_dir = Path(args.episode).resolve()
    pipeline_path = ep_dir / "pipeline.json"
    if not pipeline_path.exists():
        print(f"ERROR: Missing {pipeline_path}", file=sys.stderr)
        return 1

    data = load_json(pipeline_path)
    want = set(args.clips) if args.clips else None
    sheets_dir = ep_dir / "04-clips" / "contact_sheets"
    sheets_dir.mkdir(parents=True, exist_ok=True)

    count = 0
    for clip in data.get("clips", []):
        cid = clip.get("clip_id", "CLIP")
        if want and cid not in want:
            continue
        raw = clip.get("raw_video_path")
        if not raw:
            continue
        vid_path = resolve_path(raw, ep_dir)
        if not vid_path.exists():
            print(f"WARN: Missing video for {cid}: {vid_path}", file=sys.stderr)
            continue
        out_jpg = sheets_dir / f"{cid}_sheet.jpg"
        make_contact_sheet(vid_path, out_jpg, args.frames, title=f"{cid} ({clip.get('version', 'v01')})")
        clip["contact_sheet_path"] = rel_posix(out_jpg, ep_dir)
        count += 1
        print(f"[{cid}] -> {out_jpg}")

    data["updated_at"] = now_iso()
    save_json(pipeline_path, data)
    print(f"Done. Generated {count} contact sheet(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
