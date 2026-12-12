#!/usr/bin/env python3
"""Data-driven pure-script video editor, audio normalizer, and macOS CoreText subtitle burner."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from common import (
    find_pipeline_for,
    fmt_srt_time,
    hex_to_rgba,
    load_json,
    now_iso,
    probe_media,
    rel_posix,
    resolve_path,
    run_cmd,
    run_jxa,
    save_json,
)


def resolve_base_dir(spec_path: Path) -> Path:
    parent = spec_path.resolve().parent
    if parent.name == "05-edit":
        return parent.parent
    return parent


def build_normalized_segment(
    src_path: Path,
    out_mp4: Path,
    width: int,
    height: int,
    fps: int,
    start_sec: float,
    end_sec: Optional[float],
    volume: float,
    fade_in_a: float,
    fade_out_a: float,
    fade_in_v: float,
    fade_out_v: float,
) -> float:
    info = probe_media(src_path)
    src_dur = float(info["duration_sec"])
    actual_end = min(src_dur, end_sec) if end_sec is not None else src_dur
    clip_len = max(0.05, actual_end - start_sec)

    vf_parts = [
        f"scale={width}:{height}:force_original_aspect_ratio=increase",
        f"crop={width}:{height}",
        "setsar=1",
        f"fps={fps}",
        "format=yuv420p",
    ]
    if fade_in_v > 0:
        vf_parts.append(f"fade=t=in:st=0:d={fade_in_v:.3f}")
    if fade_out_v > 0:
        st_v = max(0.0, clip_len - fade_out_v)
        vf_parts.append(f"fade=t=out:st={st_v:.3f}:d={fade_out_v:.3f}")
    vf = ",".join(vf_parts)

    cmd = ["ffmpeg", "-v", "error", "-y"]
    if start_sec > 0:
        cmd += ["-ss", f"{start_sec:.3f}"]
    if end_sec is not None:
        cmd += ["-to", f"{actual_end:.3f}"]
    cmd += ["-i", str(src_path)]

    if info.get("has_audio"):
        st_a = max(0.0, clip_len - fade_out_a)
        af_parts = [f"aresample=48000", f"volume={volume:.4f}"]
        if fade_in_a > 0:
            af_parts.append(f"afade=t=in:st=0:d={fade_in_a:.3f}")
        if fade_out_a > 0:
            af_parts.append(f"afade=t=out:st={st_a:.3f}:d={fade_out_a:.3f}")
        cmd += [
            "-map", "0:v:0",
            "-map", "0:a:0",
            "-vf", vf,
            "-af", ",".join(af_parts),
        ]
    else:
        cmd += [
            "-f", "lavfi",
            "-t", f"{clip_len:.3f}",
            "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-vf", vf,
            "-shortest",
        ]

    cmd += [
        "-c:v", "libx264", "-crf", "14", "-preset", "fast",
        "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
        str(out_mp4),
    ]
    run_cmd(cmd)
    return clip_len


def mix_and_normalize_audio(
    concat_mp4: Path,
    out_mp4: Path,
    audio_cfg: Dict[str, Any],
    base_dir: Path,
    total_dur: float,
    crf: int,
) -> None:
    target_lufs = float(audio_cfg.get("target_lufs", -14.0))
    true_peak = float(audio_cfg.get("true_peak_db", -1.5))
    bgm = audio_cfg.get("bgm")
    extras = audio_cfg.get("extra_tracks") or []

    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(concat_mp4)]
    input_idx = 1
    mix_labels = ["[0:a]"]
    filter_parts: List[str] = []

    if bgm and bgm.get("source"):
        bgm_path = resolve_path(bgm["source"], base_dir)
        if not bgm_path.exists():
            raise FileNotFoundError(f"BGM file not found: {bgm_path}")
        cmd += ["-stream_loop", "-1", "-i", str(bgm_path)]
        b_start = float(bgm.get("start_sec", 0.0))
        b_vol = float(bgm.get("volume", 0.12))
        b_fi = float(bgm.get("fade_in", 0.5))
        b_fo = float(bgm.get("fade_out", 1.0))
        b_fo_st = max(0.0, total_dur - b_fo)
        lbl = f"[a_bgm]"
        filter_parts.append(
            f"[{input_idx}:a]atrim=start={b_start:.3f}:duration={total_dur:.3f},"
            f"asetpts=PTS-STARTPTS,aresample=48000,volume={b_vol:.4f},"
            f"afade=t=in:st=0:d={b_fi:.3f},afade=t=out:st={b_fo_st:.3f}:d={b_fo:.3f}{lbl}"
        )
        mix_labels.append(lbl)
        input_idx += 1

    for idx, tr in enumerate(extras):
        src = resolve_path(tr["source"], base_dir)
        if not src.exists():
            raise FileNotFoundError(f"Extra audio track not found: {src}")
        cmd += ["-i", str(src)]
        c_st = float(tr.get("clip_start_sec", 0.0))
        c_en = tr.get("clip_end_sec")
        t_st_ms = int(round(float(tr.get("timeline_start_sec", 0.0)) * 1000))
        vol = float(tr.get("volume", 1.0))
        trim = f"atrim=start={c_st:.3f}" + (f":end={float(c_en):.3f}" if c_en is not None else "")
        lbl = f"[a_ext_{idx}]"
        filter_parts.append(
            f"[{input_idx}:a]{trim},asetpts=PTS-STARTPTS,aresample=48000,volume={vol:.4f},"
            f"adelay={t_st_ms}|{t_st_ms}{lbl}"
        )
        mix_labels.append(lbl)
        input_idx += 1

    if len(mix_labels) > 1:
        filter_parts.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0[a_mixed]"
        )
        last_a = "[a_mixed]"
    else:
        last_a = "[0:a]"

    filter_parts.append(
        f"{last_a}loudnorm=I={target_lufs:.1f}:TP={true_peak:.1f}:LRA=11[a_norm]"
    )

    cmd += [
        "-filter_complex", ";".join(filter_parts),
        "-map", "0:v:0",
        "-map", "[a_norm]",
        "-c:v", "libx264", "-crf", str(crf), "-preset", "medium", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    run_cmd(cmd)


def apply_static_overlays(
    in_mp4: Path,
    out_mp4: Path,
    overlays: List[Dict[str, Any]],
    base_dir: Path,
    crf: int,
) -> Path:
    if not overlays:
        return in_mp4
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(in_mp4)]
    filters: List[str] = []
    cur = "[0:v]"
    for idx, ov in enumerate(overlays, 1):
        src = resolve_path(ov["source"], base_dir)
        if not src.exists():
            raise FileNotFoundError(f"Overlay PNG not found: {src}")
        cmd += ["-i", str(src)]
        ov_lbl = f"[{idx}:v]"
        if ov.get("scale_width"):
            filters.append(f"[{idx}:v]scale={int(ov['scale_width'])}:-1[ov_s_{idx}]")
            ov_lbl = f"[ov_s_{idx}]"
        x = ov.get("x", "(W-w)/2")
        y = ov.get("y", "(H-h)/2")
        st = float(ov["start_sec"])
        en = float(ov["end_sec"])
        nxt = f"[v_ov_{idx}]"
        filters.append(
            f"{cur}{ov_lbl}overlay=x={x}:y={y}:enable='between(t,{st:.3f},{en:.3f})'{nxt}"
        )
        cur = nxt

    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", cur,
        "-map", "0:a:0",
        "-c:v", "libx264", "-crf", str(crf), "-preset", "medium", "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    run_cmd(cmd)
    return out_mp4


def write_srt(cues: List[Dict[str, Any]], srt_path: Path) -> None:
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []
    for idx, cue in enumerate(cues, 1):
        lines.append(str(idx))
        lines.append(f"{fmt_srt_time(float(cue['start_sec']))} --> {fmt_srt_time(float(cue['end_sec']))}")
        lines.append(str(cue["text"]).strip())
        lines.append("")
    srt_path.write_text("\n".join(lines), encoding="utf-8")


def render_subtitle_plates(
    cues: List[Dict[str, Any]],
    styles_cfg: Dict[str, Any],
    video_w: int,
    video_h: int,
    work_dir: Path,
) -> List[Dict[str, Any]]:
    plate_h = max(160, int(round(video_h * 0.14)))
    default_style = styles_cfg.get("default") or {
        "cjk_font": "PingFangSC-Semibold",
        "latin_font": "AvenirNext-DemiBold",
        "font_size": 46 if video_w <= 1200 else 58,
        "color": "#F4F6F9",
        "accent_color": "#E6B84C",
        "tracking": 2.5,
        "y_margin_ratio": 0.14,
    }

    normalized_styles: Dict[str, Any] = {}
    for name, st in {**{"default": default_style}, **styles_cfg}.items():
        base_sz = float(st.get("font_size", 46))
        if video_w <= 1200 and base_sz > 54:
            base_sz = round(base_sz * (video_w / 1920.0) * 1.15, 1)
        normalized_styles[name] = {
            "cjkFont": st.get("cjk_font", "PingFangSC-Semibold"),
            "latFont": st.get("latin_font", "AvenirNext-DemiBold"),
            "cjkSize": base_sz,
            "latSize": round(base_sz * 0.94, 1),
            "kern": float(st.get("tracking", 2.5)),
            "color": hex_to_rgba(st.get("color", "#F4F6F9"), 1.0),
            "accentColor": hex_to_rgba(st.get("accent_color", "#E6B84C"), 1.0),
            "yMarginRatio": float(st.get("y_margin_ratio", 0.14)),
        }

    records: List[Dict[str, Any]] = []
    for idx, cue in enumerate(cues, 1):
        style_name = cue.get("style", "default")
        if style_name not in normalized_styles:
            style_name = "default"
        png_path = work_dir / f"sub_{idx:03d}.png"
        records.append(
            {
                "idx": idx,
                "start": float(cue["start_sec"]),
                "end": float(cue["end_sec"]),
                "style": style_name,
                "text": str(cue["text"]),
                "accent": cue.get("accent"),
                "png": str(png_path),
                "y": int(round(video_h * (1.0 - normalized_styles[style_name]["yMarginRatio"]) - plate_h * 0.5)),
            }
        )

    payload_path = work_dir / "sub_payload.json"
    payload_path.write_text(
        json.dumps(
            {"width": video_w, "height": plate_h, "styles": normalized_styles, "cues": records},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    jxa = f"""
ObjC.import("AppKit");
ObjC.import("Foundation");

var raw = $.NSString.stringWithContentsOfFileEncodingError({json.dumps(str(payload_path))}, $.NSUTF8StringEncoding, null);
var data = JSON.parse(ObjC.unwrap(raw));
var W = data.width;
var H = data.height;
var STYLES = data.styles;

function rgba(arr) {{
  return $.NSColor.colorWithCalibratedRedGreenBlueAlpha(arr[0], arr[1], arr[2], arr[3]);
}}

function safeFont(name, size) {{
  var f = $.NSFont.fontWithNameSize(name, size);
  if (!f || f.isNil()) {{
    f = $.NSFont.systemFontOfSizeWeight(size, $.NSFontWeightSemibold);
  }}
  return f;
}}

function buildAttr(text, st, accent, scale, mode) {{
  var cjkFont = safeFont(st.cjkFont, st.cjkSize * scale);
  var latFont = safeFont(st.latFont, st.latSize * scale);
  var base = $.NSMutableDictionary.dictionary;
  base.setObjectForKey(cjkFont, $.NSFontAttributeName);
  base.setObjectForKey($(st.kern * scale), $.NSKernAttributeName);

  if (mode === "stroke") {{
    base.setObjectForKey(rgba([0.02, 0.03, 0.05, 0.70]), $.NSStrokeColorAttributeName);
    base.setObjectForKey($(Math.max(2.6, 3.6 * scale)), $.NSStrokeWidthAttributeName);
    var sh1 = $.NSShadow.alloc.init;
    sh1.shadowOffset = $.NSMakeSize(0, -3);
    sh1.shadowBlurRadius = 16.0;
    sh1.shadowColor = rgba([0.0, 0.0, 0.0, 0.85]);
    base.setObjectForKey(sh1, $.NSShadowAttributeName);
  }} else {{
    base.setObjectForKey(rgba(st.color), $.NSForegroundColorAttributeName);
    var sh2 = $.NSShadow.alloc.init;
    sh2.shadowOffset = $.NSMakeSize(0, -1.5);
    sh2.shadowBlurRadius = 4.0;
    sh2.shadowColor = rgba([0.0, 0.0, 0.0, 0.78]);
    base.setObjectForKey(sh2, $.NSShadowAttributeName);
  }}

  var attr = $.NSMutableAttributedString.alloc.init;
  attr.mutableString.appendString($(text));
  attr.setAttributesRange(base, $.NSMakeRange(0, attr.length));

  var re = /[A-Za-z0-9]+/g;
  var m;
  while ((m = re.exec(text)) !== null) {{
    var rng = $.NSMakeRange(m.index, m[0].length);
    attr.addAttributeValueRange($.NSFontAttributeName, latFont, rng);
    attr.addAttributeValueRange($.NSBaselineOffsetAttributeName, $(1.5 * scale), rng);
  }}

  if (mode === "fill" && accent && accent.length > 0) {{
    var pos = 0;
    while (true) {{
      var found = text.indexOf(accent, pos);
      if (found === -1) break;
      attr.addAttributeValueRange($.NSForegroundColorAttributeName, rgba(st.accentColor), $.NSMakeRange(found, accent.length));
      pos = found + accent.length;
    }}
  }}
  return attr;
}}

for (var i = 0; i < data.cues.length; i++) {{
  var c = data.cues[i];
  var st = STYLES[c.style] || STYLES["default"];
  var maxW = W * 0.88;
  var scale = 1.0;
  var probe = buildAttr(c.text, st, c.accent, 1.0, "fill");
  if (probe.size.width > maxW && probe.size.width > 0) {{
    scale = Math.max(0.55, maxW / probe.size.width);
  }}

  var rep = $.NSBitmapImageRep.alloc.initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(
    null, W, H, 8, 4, true, false, $.NSCalibratedRGBColorSpace, 0, 0
  );
  var ctx = $.NSGraphicsContext.graphicsContextWithBitmapImageRep(rep);
  $.NSGraphicsContext.saveGraphicsState;
  $.NSGraphicsContext.setCurrentContext(ctx);
  $.NSColor.clearColor.set;
  $.NSRectFill($.NSMakeRect(0, 0, W, H));

  var attrStroke = buildAttr(c.text, st, c.accent, scale, "stroke");
  var attrFill = buildAttr(c.text, st, c.accent, scale, "fill");
  var sz = attrFill.size;
  var x = Math.round((W - sz.width) / 2.0);
  var y = Math.round((H - sz.height) / 2.0);

  attrStroke.drawAtPoint($.NSMakePoint(x, y));
  attrFill.drawAtPoint($.NSMakePoint(x, y));

  ctx.flushGraphics;
  $.NSGraphicsContext.restoreGraphicsState;

  var pngData = rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $.NSDictionary.dictionary);
  pngData.writeToFileAtomically($(c.png), true);
}}
"""
    run_jxa(jxa)
    return records


def burn_subtitle_plates(
    in_mp4: Path,
    out_mp4: Path,
    plates: List[Dict[str, Any]],
    crf: int,
    work_dir: Path,
) -> None:
    if not plates:
        shutil.copy2(in_mp4, out_mp4)
        return

    batch_size = 20
    cur_in = in_mp4
    for b_idx in range(0, len(plates), batch_size):
        batch = plates[b_idx : b_idx + batch_size]
        is_last = (b_idx + batch_size) >= len(plates)
        cur_out = out_mp4 if is_last else (work_dir / f"sub_pass_{b_idx // batch_size}.mp4")
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(cur_in)]
        filters: List[str] = []
        v_lbl = "[0:v]"
        for i, pl in enumerate(batch, 1):
            cmd += ["-i", pl["png"]]
            nxt = f"[vs_{i}]"
            filters.append(
                f"{v_lbl}[{i}:v]overlay=x=0:y={pl['y']}:enable='between(t,{pl['start']:.3f},{pl['end']:.3f})'{nxt}"
            )
            v_lbl = nxt
        cmd += [
            "-filter_complex", ";".join(filters),
            "-map", v_lbl,
            "-map", "0:a:0",
            "-c:v", "libx264",
            "-crf", str(crf if is_last else 14),
            "-preset", "medium" if is_last else "fast",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            "-movflags", "+faststart",
            str(cur_out),
        ]
        run_cmd(cmd)
        cur_in = cur_out


def main() -> int:
    parser = argparse.ArgumentParser(description="Pure-script video editor & CoreText subtitle burner.")
    parser.add_argument("--spec", required=True, help="Path to edit_spec.json")
    parser.add_argument("--out-dir", default=None, help="Output directory (default: spec parent dir)")
    parser.add_argument("--no-subtitles", action="store_true", help="Skip subtitle burning")
    parser.add_argument("--update-pipeline", action="store_true", help="Write artifact paths back to pipeline.json")
    args = parser.parse_args()

    spec_path = Path(args.spec).resolve()
    if not spec_path.exists():
        print(f"ERROR: Missing spec file: {spec_path}", file=sys.stderr)
        return 1

    spec = load_json(spec_path)
    base_dir = resolve_base_dir(spec_path)
    out_dir = Path(args.out_dir).resolve() if args.out_dir else spec_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    segments = spec.get("segments") or []
    if not segments:
        print("ERROR: edit_spec.json has no segments.", file=sys.stderr)
        return 1

    vcfg = spec.get("video", {})
    width = int(vcfg.get("width", 1080))
    height = int(vcfg.get("height", 1920))
    fps = int(vcfg.get("fps", 30))
    crf = int(vcfg.get("crf", 16))
    ep_id = spec.get("episode_id", "episode")
    ver = spec.get("version", "v01")

    work_dir = Path(tempfile.mkdtemp(prefix="drama_edit_"))
    try:
        seg_files: List[Path] = []
        total_dur = 0.0
        for idx, seg in enumerate(segments, 1):
            src = resolve_path(seg["source"], base_dir)
            if not src.exists():
                raise FileNotFoundError(f"Segment {seg.get('seg_id', idx)} source missing: {src}")
            seg_out = work_dir / f"seg_{idx:03d}.mp4"
            dur = build_normalized_segment(
                src_path=src,
                out_mp4=seg_out,
                width=width,
                height=height,
                fps=fps,
                start_sec=float(seg.get("start_sec", 0.0)),
                end_sec=float(seg["end_sec"]) if seg.get("end_sec") is not None else None,
                volume=float(seg.get("volume", 1.0)),
                fade_in_a=float(seg.get("fade_in_audio", 0.02)),
                fade_out_a=float(seg.get("fade_out_audio", 0.03)),
                fade_in_v=float(seg.get("fade_in_video", 0.0)),
                fade_out_v=float(seg.get("fade_out_video", 0.0)),
            )
            seg_files.append(seg_out)
            total_dur += dur

        concat_list = work_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{str(p)}'" for p in seg_files) + "\n",
            encoding="utf-8",
        )
        concat_mp4 = work_dir / "concat.mp4"
        run_cmd(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-c", "copy",
                str(concat_mp4),
            ]
        )

        nosub_mp4 = out_dir / f"{ep_id}_nosub_{ver}.mp4"
        mix_and_normalize_audio(
            concat_mp4=concat_mp4,
            out_mp4=nosub_mp4,
            audio_cfg=spec.get("audio", {}),
            base_dir=base_dir,
            total_dur=total_dur,
            crf=crf,
        )

        ov_mp4 = apply_static_overlays(
            in_mp4=nosub_mp4,
            out_mp4=work_dir / "with_overlays.mp4",
            overlays=spec.get("overlays") or [],
            base_dir=base_dir,
            crf=crf,
        )

        subs_cfg = spec.get("subtitles") or {}
        cues = subs_cfg.get("cues") or []
        srt_path: Optional[Path] = None
        master_mp4 = out_dir / f"{ep_id}_master_{ver}.mp4"

        if not args.no_subtitles and subs_cfg.get("enabled", True) and cues:
            srt_path = out_dir / f"{ep_id}_{ver}.srt"
            write_srt(cues, srt_path)
            plates = render_subtitle_plates(cues, subs_cfg.get("styles") or {}, width, height, work_dir)
            burn_subtitle_plates(ov_mp4, master_mp4, plates, crf, work_dir)
        else:
            shutil.copy2(ov_mp4, master_mp4)

        if args.update_pipeline:
            p_json = find_pipeline_for(spec_path)
            if p_json and p_json.exists():
                pdata = load_json(p_json)
                ep_root = p_json.parent
                arts = pdata.setdefault("artifacts", {})
                arts["edit_spec_json"] = rel_posix(spec_path, ep_root)
                arts["master_video_path"] = rel_posix(master_mp4, ep_root)
                if srt_path:
                    arts["subtitle_srt_path"] = rel_posix(srt_path, ep_root)
                pdata["updated_at"] = now_iso()
                save_json(p_json, pdata)

        print(f"Master video : {master_mp4} ({total_dur:.2f}s, {width}x{height}@{fps}fps)")
        print(f"Clean (nosub): {nosub_mp4}")
        if srt_path:
            print(f"Subtitles SRT: {srt_path} ({len(cues)} cues)")
        return 0
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
