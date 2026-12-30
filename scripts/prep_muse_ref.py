#!/usr/bin/env python3
"""Prepare a reference video for Meta Muse Video 2 (@Video1) 1:1 replication.

Pure Python standard library + ffmpeg/ffprobe (Windows / macOS / Linux).
Outputs pure-ASCII 24fps, zero-rotation, standard-720p segments strictly in
[4.0, 30.0] seconds, plus clean ASCII first frames, 10% coordinate grids,
2fps contact sheets, 16k mono audio WAV, and manifest.json.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

MUSE_TARGETS: list[tuple[str, int, int]] = [
    ("16:9", 1280, 720),
    ("9:16", 720, 1280),
    ("4:3", 960, 720),
    ("3:4", 720, 960),
    ("1:1", 720, 720),
    ("21:9", 1680, 720),
]

MIN_SEG = 4.0
MAX_SEG = 30.0
TARGET_FPS = 24


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"Required tool not found in PATH: {name}")
    return path


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"Command failed (exit {proc.returncode}): {' '.join(cmd)}\n"
            f"STDERR: {proc.stderr.strip()}"
        )
    return proc


def parse_ratio(value: str | None) -> float:
    if not value or value in ("0/0", "N/A"):
        return 0.0
    if "/" in value:
        num, den = value.split("/", 1)
        den_f = float(den)
        return float(num) / den_f if den_f else 0.0
    return float(value)


def probe_video(ffprobe: str, path: Path) -> dict[str, Any]:
    cmd = [
        ffprobe,
        "-v", "error",
        "-show_format",
        "-show_streams",
        "-of", "json",
        str(path),
    ]
    data = json.loads(run_cmd(cmd).stdout)
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v_stream:
        raise RuntimeError(f"No video stream found in {path}")
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]

    raw_w = int(v_stream.get("width", 0))
    raw_h = int(v_stream.get("height", 0))

    rotation = 0.0
    tags = v_stream.get("tags") or {}
    if "rotate" in tags:
        try:
            rotation = float(tags["rotate"])
        except ValueError:
            rotation = 0.0
    for sd in v_stream.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                rotation = float(sd["rotation"])
            except ValueError:
                pass

    rot_norm = int(round(abs(rotation))) % 360
    if rot_norm in (90, 270):
        disp_w, disp_h = raw_h, raw_w
    else:
        disp_w, disp_h = raw_w, raw_h

    duration = float(data.get("format", {}).get("duration") or v_stream.get("duration") or 0.0)
    fps = parse_ratio(v_stream.get("r_frame_rate"))
    avg_fps = parse_ratio(v_stream.get("avg_frame_rate"))

    return {
        "path": str(path),
        "raw_width": raw_w,
        "raw_height": raw_h,
        "display_width": disp_w,
        "display_height": disp_h,
        "rotation": rotation,
        "fps": round(fps, 4),
        "avg_fps": round(avg_fps, 4),
        "duration": round(duration, 4),
        "has_audio": len(a_streams) > 0,
        "audio_count": len(a_streams),
        "video_codec": v_stream.get("codec_name", ""),
        "pix_fmt": v_stream.get("pix_fmt", ""),
        "size_bytes": path.stat().st_size,
    }


def pick_muse_target(width: int, height: int) -> tuple[str, int, int]:
    ratio = width / height if height else 1.0
    best = min(MUSE_TARGETS, key=lambda item: abs(math.log((item[1] / item[2]) / ratio)))
    return best


def load_cuts_arg(cuts_arg: str | None, duration: float) -> list[float]:
    if not cuts_arg:
        return []
    p = Path(cuts_arg)
    if p.exists() and p.is_file():
        data = json.loads(p.read_text(encoding="utf-8"))
        cuts: list[float] = []
        shots = data.get("shots") if isinstance(data, dict) else None
        if isinstance(shots, list):
            for s in shots:
                if not isinstance(s, dict):
                    continue
                for key in ("start", "start_s", "start_time"):
                    if key in s and s[key] is not None:
                        t = float(s[key])
                        if 0.5 < t < duration - 0.5:
                            cuts.append(t)
                        break
        elif isinstance(data, dict) and isinstance(data.get("cuts"), list):
            cuts = [float(x) for x in data["cuts"] if 0.5 < float(x) < duration - 0.5]
        return sorted(set(round(c, 3) for c in cuts))

    raw = [x.strip() for x in cuts_arg.split(",") if x.strip()]
    return sorted(set(round(float(x), 3) for x in raw if 0.5 < float(x) < duration - 0.5))


def detect_scene_cuts(ffmpeg: str, path: Path, threshold: float, duration: float) -> list[float]:
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-i", str(path),
        "-vf", f"select='gt(scene,{threshold})',showinfo",
        "-f", "null",
        "-",
    ]
    proc = run_cmd(cmd, check=False)
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    matches = re.findall(r"pts_time:([0-9]+(?:\.[0-9]+)?)", combined)
    cuts = sorted(set(round(float(m), 3) for m in matches if 0.5 < float(m) < duration - 0.5))
    return cuts


def plan_segments(duration: float, cuts: list[float], pad_short: bool) -> tuple[list[tuple[float, float, bool]], list[str]]:
    warnings: list[str] = []
    if duration <= 0:
        raise RuntimeError(f"Invalid video duration: {duration}")

    if duration < MIN_SEG:
        if pad_short:
            warnings.append(
                f"Source duration {duration:.2f}s < 4.0s; freeze-padding tail to 4.00s for Muse Video 2 minimum."
            )
            return [(0.0, duration, True)], warnings
        warnings.append(
            f"Source duration {duration:.2f}s is shorter than Muse Video 2 minimum (4s). "
            "Re-run with --pad-short to freeze-pad tail to 4.0s, or combine adjacent shots."
        )
        return [(0.0, duration, False)], warnings

    if duration <= MAX_SEG:
        return [(0.0, duration, False)], warnings

    valid_cuts = sorted(c for c in cuts if 0.0 < c < duration)
    segments: list[tuple[float, float, bool]] = []
    cur = 0.0
    while cur < duration - 1e-6:
        remaining = duration - cur
        if remaining <= MAX_SEG:
            segments.append((round(cur, 3), round(duration, 3), False))
            break

        # Choose latest cut in [cur + MIN_SEG, cur + MAX_SEG] that does not leave a < MIN_SEG tail
        # (unless we still need > MAX_SEG after it, in which case we keep pushing as far as possible).
        candidates = [
            c for c in valid_cuts
            if (cur + MIN_SEG) <= c <= (cur + MAX_SEG)
            and ((duration - c) >= MIN_SEG or (duration - c) <= 1e-6)
        ]
        if candidates:
            nxt = candidates[-1]
        else:
            # Evenly cap step so the remaining tail is >= MIN_SEG
            if remaining - MAX_SEG < MIN_SEG:
                # Split remaining evenly into two valid segments
                nxt = cur + remaining / 2.0
            else:
                nxt = cur + MAX_SEG

        segments.append((round(cur, 3), round(nxt, 3), False))
        cur = nxt

    # Final safety rebalance for any rounding edge case where last segment < MIN_SEG
    if len(segments) >= 2 and (segments[-1][1] - segments[-1][0]) < MIN_SEG:
        s0, _, p0 = segments[-2]
        _, e1, p1 = segments[-1]
        mid = round((s0 + e1) / 2.0, 3)
        segments[-2] = (s0, mid, p0)
        segments[-1] = (mid, e1, p1)

    return segments, warnings


def build_video_filter(target_w: int, target_h: int, pad_to_min: float | None = None) -> str:
    vf = (
        f"fps={TARGET_FPS},"
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
        f"crop={target_w}:{target_h},"
        "setsar=1"
    )
    if pad_to_min is not None and pad_to_min > 0:
        vf += f",tpad=stop_mode=clone:stop_duration={pad_to_min:.3f}"
    return vf


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Normalize reference video into pure-ASCII Muse Video 2 (@Video1) ready segments."
    )
    parser.add_argument("input", help="Source reference video path.")
    parser.add_argument("-o", "--output-dir", default="./muse_prep", help="Output directory (default: ./muse_prep).")
    parser.add_argument(
        "--cuts",
        default=None,
        help="Optional comma-separated cut timestamps in seconds OR path to rea-video breakdown.json.",
    )
    parser.add_argument(
        "--scene-threshold",
        type=float,
        default=0.35,
        help="FFmpeg scene cut threshold used when >30s and --cuts is omitted (default: 0.35).",
    )
    parser.add_argument(
        "--pad-short",
        action="store_true",
        help="Freeze-pad videos shorter than 4.0s up to 4.0s with tpad.",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Only probe source video and write manifest plan without transcoding.",
    )
    args = parser.parse_args()

    ffmpeg = require_tool("ffmpeg")
    ffprobe = require_tool("ffprobe")

    src = Path(args.input).resolve()
    if not src.exists():
        print(f"ERROR: input file not found: {src}", file=sys.stderr)
        return 1

    out_dir = Path(args.output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    info = probe_video(ffprobe, src)
    aspect_label, target_w, target_h = pick_muse_target(info["display_width"], info["display_height"])

    cuts = load_cuts_arg(args.cuts, info["duration"])
    if not cuts and info["duration"] > MAX_SEG and not args.check_only:
        cuts = detect_scene_cuts(ffmpeg, src, args.scene_threshold, info["duration"])
    elif not cuts and info["duration"] > MAX_SEG and args.check_only:
        cuts = detect_scene_cuts(ffmpeg, src, args.scene_threshold, info["duration"])

    plan, warnings = plan_segments(info["duration"], cuts, args.pad_short)
    if any(ord(ch) > 127 for ch in src.name):
        warnings.append(
            f"Original filename '{src.name}' contains non-ASCII characters; "
            "all generated outputs use pure ASCII names to prevent Muse HTTP 400 errors."
        )
    if abs(info["rotation"]) > 0.1:
        warnings.append(
            f"Source carries rotation metadata ({info['rotation']} deg); "
            "output segments strip rotation metadata and bake upright pixels."
        )

    manifest_segments: list[dict[str, Any]] = []

    if not args.check_only and info["has_audio"]:
        audio_wav = out_dir / "source_audio_16k.wav"
        run_cmd([
            ffmpeg, "-y", "-v", "error",
            "-i", str(src),
            "-vn", "-ac", "1", "-ar", "16000",
            str(audio_wav),
        ])
    else:
        audio_wav = None

    for idx, (start_s, end_s, needs_pad) in enumerate(plan, start=1):
        raw_len = round(end_s - start_s, 3)
        pad_extra = max(0.0, round(MIN_SEG - raw_len, 3)) if needs_pad else 0.0
        final_len = round(raw_len + pad_extra, 3)
        prompt_int_sec = max(4, min(30, int(round(final_len))))

        tag = f"seg_{idx:02d}_{int(round(start_s)):03d}s_{int(round(end_s)):03d}s"
        seg_mp4 = out_dir / f"{tag}.mp4"
        first_png = out_dir / f"seg_{idx:02d}_first.png"
        grid_png = out_dir / f"seg_{idx:02d}_grid.png"
        sheet_jpg = out_dir / f"seg_{idx:02d}_sheet.jpg"

        entry: dict[str, Any] = {
            "index": idx,
            "start_s": start_s,
            "end_s": end_s,
            "source_duration_s": raw_len,
            "padded_extra_s": pad_extra,
            "target_duration_s": final_len,
            "prompt_int_seconds": prompt_int_sec,
            "video_file": seg_mp4.name,
            "first_frame": first_png.name,
            "grid_frame": grid_png.name,
            "contact_sheet": sheet_jpg.name,
        }

        if not args.check_only:
            vf = build_video_filter(target_w, target_h, pad_extra if pad_extra > 0 else None)
            cmd = [
                ffmpeg, "-y", "-v", "error",
                "-ss", f"{start_s:.3f}",
                "-t", f"{raw_len:.3f}",
                "-i", str(src),
                "-map_metadata", "-1",
                "-vf", vf,
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", "18",
                "-pix_fmt", "yuv420p",
                "-r", str(TARGET_FPS),
                "-movflags", "+faststart",
            ]
            if info["has_audio"]:
                if pad_extra > 0:
                    cmd += ["-af", f"apad=pad_dur={pad_extra:.3f}"]
                cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
            else:
                cmd += ["-an"]
            cmd += [str(seg_mp4)]
            run_cmd(cmd)

            # Extract clean ASCII first frame
            run_cmd([
                ffmpeg, "-y", "-v", "error",
                "-ss", "0.0",
                "-i", str(seg_mp4),
                "-frames:v", "1",
                str(first_png),
            ])

            # Extract 10% coordinate grid frame from first frame
            run_cmd([
                ffmpeg, "-y", "-v", "error",
                "-i", str(first_png),
                "-vf", "drawgrid=w=iw/10:h=ih/10:t=2:c=white@0.55",
                "-frames:v", "1",
                str(grid_png),
            ])

            # Build contact sheet (up to 12 frames covering the segment)
            sample_fps = max(0.4, min(2.0, 12.0 / max(final_len, 1.0)))
            tile_w = 320 if target_w >= target_h else 240
            run_cmd([
                ffmpeg, "-y", "-v", "error",
                "-i", str(seg_mp4),
                "-vf", f"fps={sample_fps:.3f},scale={tile_w}:-2,tile=4x3:padding=4:color=0x111111",
                "-frames:v", "1",
                "-q:v", "3",
                str(sheet_jpg),
            ])

            entry["measured"] = probe_video(ffprobe, seg_mp4)

        manifest_segments.append(entry)

    manifest = {
        "source": info,
        "muse_target": {
            "aspect_ratio": aspect_label,
            "width": target_w,
            "height": target_h,
            "fps": TARGET_FPS,
        },
        "detected_cuts_s": cuts,
        "source_audio_16k": audio_wav.name if audio_wav else None,
        "segment_count": len(manifest_segments),
        "segments": manifest_segments,
        "warnings": warnings,
        "check_only": args.check_only,
    }

    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Prepared {len(manifest_segments)} segment(s) -> {out_dir}")
    print(f"Muse target: {aspect_label} ({target_w}x{target_h} @ {TARGET_FPS}fps)")
    for s in manifest_segments:
        print(
            f"  [{s['index']:02d}] {s['start_s']:.2f}s -> {s['end_s']:.2f}s "
            f"(target {s['target_duration_s']:.2f}s, prompt={s['prompt_int_seconds']}s) -> {s['video_file']}"
        )
    if warnings:
        print("Warnings:")
        for w in warnings:
            print(f"  - {w}")
    print(f"Manifest: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
