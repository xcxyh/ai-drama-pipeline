#!/usr/bin/env python3
"""Render dual 3:4 (Douyin profile) and 16:9 covers from edit_spec.json using macOS CoreText."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Optional

from common import (
    find_pipeline_for,
    hex_to_rgba,
    load_json,
    now_iso,
    rel_posix,
    resolve_path,
    run_cmd,
    run_jxa,
    save_json,
)


def resolve_base_dir(spec_path: Path) -> Path:
    parent = spec_path.resolve().parent
    return parent.parent if parent.name == "05-edit" else parent


def extract_cover_frame(video_path: Path, sec: float, out_jpg: Path) -> Path:
    run_cmd(
        [
            "ffmpeg", "-v", "error", "-y",
            "-ss", f"{max(0.0, sec):.3f}",
            "-i", str(video_path),
            "-frames:v", "1",
            "-q:v", "2",
            str(out_jpg),
        ]
    )
    if not out_jpg.exists():
        raise RuntimeError(f"Failed to extract cover frame at {sec}s from {video_path}")
    return out_jpg


def main() -> int:
    parser = argparse.ArgumentParser(description="Render 3:4 and 16:9 covers via macOS CoreText.")
    parser.add_argument("--spec", required=True, help="Path to edit_spec.json")
    parser.add_argument("--video", default=None, help="Optional video path to extract cover frame from")
    parser.add_argument("--out-dir", default=None, help="Output directory (default: 06-release/ or spec dir)")
    parser.add_argument("--update-pipeline", action="store_true", help="Write cover paths back to pipeline.json")
    args = parser.parse_args()

    spec_path = Path(args.spec).resolve()
    if not spec_path.exists():
        print(f"ERROR: Missing spec: {spec_path}", file=sys.stderr)
        return 1

    spec = load_json(spec_path)
    base_dir = resolve_base_dir(spec_path)
    default_out = (base_dir / "06-release") if (base_dir / "06-release").exists() else spec_path.parent
    out_dir = Path(args.out_dir).resolve() if args.out_dir else default_out
    out_dir.mkdir(parents=True, exist_ok=True)

    cov = spec.get("covers") or {}
    ver = spec.get("version", "v01")
    ep_id = spec.get("episode_id", "episode")
    out_34 = out_dir / f"{ep_id}_cover_3x4_{ver}.jpg"
    out_169 = out_dir / f"{ep_id}_cover_16x9_{ver}.jpg"

    tmp_dir = Path(tempfile.mkdtemp(prefix="drama_covers_"))
    try:
        src_img: Optional[Path] = None
        if cov.get("source_image"):
            cand = resolve_path(cov["source_image"], base_dir)
            if cand.exists():
                src_img = cand

        if src_img is None:
            vid_path: Optional[Path] = Path(args.video).resolve() if args.video else None
            if vid_path is None:
                p_json = find_pipeline_for(spec_path)
                if p_json and p_json.exists():
                    m_rel = load_json(p_json).get("artifacts", {}).get("master_video_path")
                    if m_rel:
                        cand_v = resolve_path(m_rel, p_json.parent)
                        if cand_v.exists():
                            vid_path = cand_v
            if vid_path is None or not vid_path.exists():
                print("ERROR: Need covers.source_image in edit_spec.json or --video <mp4>.", file=sys.stderr)
                return 1
            sec = float(cov.get("source_video_sec") or 1.0)
            src_img = extract_cover_frame(vid_path, sec, tmp_dir / "frame.jpg")

        cfg = {
            "sourceImage": str(src_img.resolve()),
            "out34": str(out_34.resolve()),
            "out169": str(out_169.resolve()),
            "focusX": float(cov.get("focus_x", 0.5)),
            "focusY": float(cov.get("focus_y", 0.42)),
            "zoom": max(1.0, float(cov.get("zoom", 1.0))),
            "brandTag": str(cov.get("brand_tag") or ""),
            "seriesBadge": str(cov.get("series_badge") or ""),
            "titleLine1": str(cov.get("title_line1") or ep_id),
            "titleLine2": str(cov.get("title_line2") or ""),
            "subtitleHook": str(cov.get("subtitle_hook") or ""),
            "accentColor": hex_to_rgba(cov.get("accent_color", "#E6B84C"), 1.0),
            "titleColor": hex_to_rgba(cov.get("title_color", "#FFFFFF"), 1.0),
            "cjkFont": str(cov.get("cjk_font", "PingFangSC-Semibold")),
            "latFont": str(cov.get("latin_font", "AvenirNext-Bold")),
        }
        cfg_path = tmp_dir / "cover_cfg.json"
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

        jxa = f"""
ObjC.import("AppKit");
ObjC.import("Foundation");

var raw = $.NSString.stringWithContentsOfFileEncodingError({json.dumps(str(cfg_path))}, $.NSUTF8StringEncoding, null);
var cfg = JSON.parse(ObjC.unwrap(raw));
var srcImg = $.NSImage.alloc.initWithContentsOfFile($(cfg.sourceImage));
if (!srcImg || srcImg.isNil()) {{
  throw new Error("Failed to load source image: " + cfg.sourceImage);
}}

function rgba(arr) {{
  return $.NSColor.colorWithCalibratedRedGreenBlueAlpha(arr[0], arr[1], arr[2], arr[3]);
}}

function safeFont(name, size) {{
  var f = $.NSFont.fontWithNameSize(name, size);
  if (!f || f.isNil()) f = $.NSFont.systemFontOfSizeWeight(size, $.NSFontWeightBold);
  return f;
}}

function drawCropped(img, W, H, fx, fy, zoom) {{
  var isz = img.size;
  var dstAspect = W / H;
  var srcAspect = isz.width / isz.height;
  var sw, sh;
  if (srcAspect > dstAspect) {{
    sh = isz.height / zoom;
    sw = sh * dstAspect;
  }} else {{
    sw = isz.width / zoom;
    sh = sw / dstAspect;
  }}
  var sx = Math.max(0, Math.min(isz.width - sw, isz.width * fx - sw / 2.0));
  var sy = Math.max(0, Math.min(isz.height - sh, isz.height * (1.0 - fy) - sh / 2.0));
  img.drawInRectFromRectOperationFraction(
    $.NSMakeRect(0, 0, W, H),
    $.NSMakeRect(sx, sy, sw, sh),
    $.NSCompositingOperationSourceOver,
    1.0
  );
}}

function buildText(text, fontName, latName, size, colorArr, kern, strokeW) {{
  var fCjk = safeFont(fontName, size);
  var fLat = safeFont(latName, size * 0.96);
  var d = $.NSMutableDictionary.dictionary;
  d.setObjectForKey(fCjk, $.NSFontAttributeName);
  d.setObjectForKey($(kern), $.NSKernAttributeName);
  if (strokeW > 0) {{
    d.setObjectForKey(rgba([0.02, 0.02, 0.04, 0.72]), $.NSStrokeColorAttributeName);
    d.setObjectForKey($(strokeW), $.NSStrokeWidthAttributeName);
    var sh = $.NSShadow.alloc.init;
    sh.shadowOffset = $.NSMakeSize(0, -4);
    sh.shadowBlurRadius = 24.0;
    sh.shadowColor = rgba([0, 0, 0, 0.85]);
    d.setObjectForKey(sh, $.NSShadowAttributeName);
  }} else {{
    d.setObjectForKey(rgba(colorArr), $.NSForegroundColorAttributeName);
    var sh2 = $.NSShadow.alloc.init;
    sh2.shadowOffset = $.NSMakeSize(0, -2);
    sh2.shadowBlurRadius = 6.0;
    sh2.shadowColor = rgba([0, 0, 0, 0.75]);
    d.setObjectForKey(sh2, $.NSShadowAttributeName);
  }}
  var attr = $.NSMutableAttributedString.alloc.init;
  attr.mutableString.appendString($(text));
  attr.setAttributesRange(d, $.NSMakeRange(0, attr.length));
  var re = /[A-Za-z0-9]+/g;
  var m;
  while ((m = re.exec(text)) !== null) {{
    attr.addAttributeValueRange($.NSFontAttributeName, fLat, $.NSMakeRange(m.index, m[0].length));
  }}
  return attr;
}}

function drawFittedCentered(text, W, y, maxW, baseSize, colorArr, kern) {{
  if (!text) return 0;
  var probe = buildText(text, cfg.cjkFont, cfg.latFont, baseSize, colorArr, kern, 0);
  var size = baseSize;
  if (probe.size.width > maxW && probe.size.width > 0) {{
    size = Math.max(28, baseSize * (maxW / probe.size.width));
  }}
  var st = buildText(text, cfg.cjkFont, cfg.latFont, size, colorArr, kern, 4.2);
  var fl = buildText(text, cfg.cjkFont, cfg.latFont, size, colorArr, kern, 0);
  var x = Math.round((W - fl.size.width) / 2.0);
  st.drawAtPoint($.NSMakePoint(x, y));
  fl.drawAtPoint($.NSMakePoint(x, y));
  return fl.size.height;
}}

function renderVariant(W, H, outPath, isPortrait) {{
  var rep = $.NSBitmapImageRep.alloc.initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(
    null, W, H, 8, 4, true, false, $.NSCalibratedRGBColorSpace, 0, 0
  );
  var ctx = $.NSGraphicsContext.graphicsContextWithBitmapImageRep(rep);
  $.NSGraphicsContext.saveGraphicsState;
  $.NSGraphicsContext.setCurrentContext(ctx);

  drawCropped(srcImg, W, H, cfg.focusX, cfg.focusY, cfg.zoom);

  // Subtle top and strong bottom gradients for legible typography
  var gradBottom = $.NSGradient.alloc.initWithStartingColorEndingColor(
    rgba([0.04, 0.05, 0.07, 0.90]),
    rgba([0.04, 0.05, 0.07, 0.0])
  );
  gradBottom.drawInRectAngle($.NSMakeRect(0, 0, W, Math.round(H * 0.50)), 90.0);

  var gradTop = $.NSGradient.alloc.initWithStartingColorEndingColor(
    rgba([0.04, 0.05, 0.07, 0.0]),
    rgba([0.04, 0.05, 0.07, 0.58])
  );
  gradTop.drawInRectAngle($.NSMakeRect(0, Math.round(H * 0.78), W, Math.round(H * 0.22)), 90.0);

  // Top badges
  var padX = Math.round(W * 0.06);
  var topY = H - Math.round(H * 0.085);
  var badgeText = [cfg.seriesBadge, cfg.brandTag].filter(function(s) {{ return s && s.length > 0; }}).join("  ·  ");
  if (badgeText.length > 0) {{
    var bAttr = buildText(badgeText, cfg.cjkFont, cfg.latFont, isPortrait ? 30 : 28, [0.92, 0.94, 0.97, 0.92], 2.0, 0);
    var bsz = bAttr.size;
    rgba([0.06, 0.08, 0.11, 0.72]).set;
    var pill = $.NSBezierPath.bezierPathWithRoundedRectXRadiusYRadius(
      $.NSMakeRect(padX, topY - 10, bsz.width + 32, bsz.height + 20), 10, 10
    );
    pill.fill;
    rgba(cfg.accentColor).set;
    $.NSRectFill($.NSMakeRect(padX, topY - 10, 6, bsz.height + 20));
    bAttr.drawAtPoint($.NSMakePoint(padX + 18, topY));
  }}

  var maxW = W * 0.86;
  var curY = Math.round(H * (isPortrait ? 0.09 : 0.10));

  if (cfg.subtitleHook) {{
    var shH = drawFittedCentered(cfg.subtitleHook, W, curY, maxW, isPortrait ? 38 : 36, [0.85, 0.89, 0.94, 0.92], 2.5);
    curY += shH + (isPortrait ? 26 : 18);
  }}

  if (cfg.titleLine2) {{
    var t2H = drawFittedCentered(cfg.titleLine2, W, curY, maxW, isPortrait ? 104 : 96, cfg.accentColor, 4.0);
    curY += t2H + (isPortrait ? 16 : 12);
  }}

  drawFittedCentered(cfg.titleLine1, W, curY, maxW, isPortrait ? 114 : 104, cfg.titleColor, 4.5);

  ctx.flushGraphics;
  $.NSGraphicsContext.restoreGraphicsState;

  var props = $.NSMutableDictionary.dictionary;
  props.setObjectForKey($(0.94), $.NSImageCompressionFactor);
  var jpg = rep.representationUsingTypeProperties($.NSBitmapImageFileTypeJPEG, props);
  jpg.writeToFileAtomically($(outPath), true);
}}

renderVariant(1200, 1600, cfg.out34, true);
renderVariant(1920, 1080, cfg.out169, false);
"""
        run_jxa(jxa)

        if args.update_pipeline:
            p_json = find_pipeline_for(spec_path)
            if p_json and p_json.exists():
                pdata = load_json(p_json)
                ep_root = p_json.parent
                arts = pdata.setdefault("artifacts", {})
                arts["cover_3x4_path"] = rel_posix(out_34, ep_root)
                arts["cover_16x9_path"] = rel_posix(out_169, ep_root)
                pdata["updated_at"] = now_iso()
                save_json(p_json, pdata)

        print(f"Cover 3:4  : {out_34}")
        print(f"Cover 16:9 : {out_169}")
        return 0
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
