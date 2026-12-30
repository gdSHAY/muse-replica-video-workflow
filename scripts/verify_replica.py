#!/usr/bin/env python3
"""Verify a Muse-replicated video against its source reference video.

Pure Python standard library + ffmpeg/ffprobe (Windows / macOS / Linux).
Checks:
  1. ffprobe spec diff (resolution, fps, duration, rotation, audio stream)
  2. Side-by-side timestamped alignment sheet (default every 0.5s)
  3. 3-frame start / mid / end completed-state strip for the replica
  4. Pure-Python 20ms RMS audio energy envelope onset/offset delta (<= 0.10s)
  5. Optional platform low-bitrate compression simulation & silent AAC upload copy
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any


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
        ffprobe, "-v", "error",
        "-show_format", "-show_streams",
        "-of", "json", str(path),
    ]
    data = json.loads(run_cmd(cmd).stdout)
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v_stream:
        raise RuntimeError(f"No video stream found in {path}")
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]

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

    return {
        "path": str(path),
        "width": int(v_stream.get("width", 0)),
        "height": int(v_stream.get("height", 0)),
        "rotation": rotation,
        "fps": round(parse_ratio(v_stream.get("r_frame_rate")), 4),
        "duration": round(float(data.get("format", {}).get("duration") or v_stream.get("duration") or 0.0), 4),
        "has_audio": len(a_streams) > 0,
        "audio_codec": a_streams[0].get("codec_name") if a_streams else None,
        "video_codec": v_stream.get("codec_name", ""),
        "bit_rate_kbps": round(float(data.get("format", {}).get("bit_rate") or 0) / 1000.0, 1),
    }


def find_font_for_drawtext() -> str | None:
    candidates = [
        r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def escape_ffmpeg_fontfile(path: str) -> str:
    return path.replace("\\", "/").replace(":", r"\:")


def build_drawtext_filter(text: str, font_path: str | None, x: str, y: str, size: int = 20) -> str:
    if not font_path:
        return ""
    esc_font = escape_ffmpeg_fontfile(font_path)
    esc_text = text.replace("\\", "\\\\").replace(":", r"\:").replace("'", r"\'")
    return (
        f"drawtext=fontfile='{esc_font}':text='{esc_text}':"
        f"fontsize={size}:fontcolor=white:box=1:boxcolor=black@0.65:boxborderw=5:"
        f"x={x}:y={y}"
    )


def sample_timestamps(max_dur: float, interval: float, max_samples: int = 24) -> list[float]:
    if max_dur <= 0:
        return [0.0]
    ts: list[float] = []
    t = 0.0
    end_t = max(0.0, max_dur - 0.05)
    while t < end_t and len(ts) < max_samples - 1:
        ts.append(round(t, 3))
        t += interval
    if not ts or (end_t - ts[-1]) > 0.12:
        ts.append(round(end_t, 3))
    return ts


def build_sbs_contact_sheet(
    ffmpeg: str,
    src: Path,
    rep: Path,
    src_info: dict[str, Any],
    rep_info: dict[str, Any],
    out_path: Path,
    interval: float,
    font_path: str | None,
) -> list[float]:
    shared_dur = min(src_info["duration"], rep_info["duration"])
    timestamps = sample_timestamps(shared_dur, interval, max_samples=24)

    tmp_dir = out_path.parent / "_tmp_sbs"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    is_portrait = src_info["height"] > src_info["width"]
    cell_h = 360 if is_portrait else 240
    pair_paths: list[Path] = []

    try:
        for i, t in enumerate(timestamps):
            p_out = tmp_dir / f"pair_{i:03d}.png"
            left_dt = build_drawtext_filter(f"SRC {t:.2f}s", font_path, "8", "8", 18)
            right_dt = build_drawtext_filter(f"REP {t:.2f}s", font_path, "8", "8", 18)

            l_chain = f"[0:v]scale=-2:{cell_h}:force_original_aspect_ratio=decrease"
            if left_dt:
                l_chain += f",{left_dt}"
            l_chain += "[l]"

            r_chain = f"[1:v]scale=-2:{cell_h}:force_original_aspect_ratio=decrease"
            if right_dt:
                r_chain += f",{right_dt}"
            r_chain += "[r]"

            fc = f"{l_chain};{r_chain};[l][r]hstack=inputs=2[out]"
            run_cmd([
                ffmpeg, "-y", "-v", "error",
                "-ss", f"{t:.3f}", "-i", str(src),
                "-ss", f"{t:.3f}", "-i", str(rep),
                "-filter_complex", fc,
                "-map", "[out]",
                "-frames:v", "1",
                str(p_out),
            ])
            pair_paths.append(p_out)

        cols = 3 if is_portrait else 2
        rows = max(1, math.ceil(len(pair_paths) / cols))
        run_cmd([
            ffmpeg, "-y", "-v", "error",
            "-framerate", "1",
            "-i", str(tmp_dir / "pair_%03d.png"),
            "-vf", f"tile={cols}x{rows}:padding=8:margin=8:color=0x16161a",
            "-frames:v", "1",
            "-q:v", "2",
            str(out_path),
        ])
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return timestamps


def build_three_frame_strip(
    ffmpeg: str,
    rep: Path,
    rep_info: dict[str, Any],
    out_path: Path,
    font_path: str | None,
) -> list[float]:
    dur = max(0.1, rep_info["duration"])
    ts = [0.0, round(dur * 0.5, 3), round(max(0.0, dur - 0.08), 3)]
    labels = ["START", "MID", "END"]
    tmp_dir = out_path.parent / "_tmp_sme"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    cell_h = 480 if rep_info["height"] > rep_info["width"] else 320

    try:
        for i, (t, lab) in enumerate(zip(ts, labels)):
            f_out = tmp_dir / f"f_{i}.png"
            vf = f"scale=-2:{cell_h}"
            dt = build_drawtext_filter(f"{lab} {t:.2f}s", font_path, "10", "10", 20)
            if dt:
                vf += f",{dt}"
            run_cmd([
                ffmpeg, "-y", "-v", "error",
                "-ss", f"{t:.3f}", "-i", str(rep),
                "-vf", vf,
                "-frames:v", "1",
                str(f_out),
            ])
        run_cmd([
            ffmpeg, "-y", "-v", "error",
            "-i", str(tmp_dir / "f_0.png"),
            "-i", str(tmp_dir / "f_1.png"),
            "-i", str(tmp_dir / "f_2.png"),
            "-filter_complex", "[0:v][1:v][2:v]hstack=inputs=3[out]",
            "-map", "[out]",
            "-frames:v", "1",
            "-q:v", "2",
            str(out_path),
        ])
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return ts


def extract_rms_intervals(
    ffmpeg: str,
    media_path: Path,
    tmp_wav: Path,
    silence_db: float,
    window_ms: int = 20,
    min_gap_s: float = 0.08,
    min_active_s: float = 0.08,
) -> dict[str, Any]:
    run_cmd([
        ffmpeg, "-y", "-v", "error",
        "-i", str(media_path),
        "-vn", "-ac", "1", "-ar", "16000",
        "-sample_fmt", "s16",
        str(tmp_wav),
    ])

    with wave.open(str(tmp_wav), "rb") as wf:
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    win = max(1, int(sr * window_ms / 1000))
    total_samples = len(raw) // 2
    samples = struct.unpack(f"<{total_samples}h", raw) if total_samples else ()

    active_flags: list[tuple[float, bool]] = []
    peak_db = -120.0
    for idx in range(0, total_samples, win):
        chunk = samples[idx : idx + win]
        if not chunk:
            continue
        mean_sq = sum(s * s for s in chunk) / len(chunk)
        rms = math.sqrt(mean_sq) / 32768.0
        db = 20.0 * math.log10(rms) if rms > 1e-9 else -120.0
        if db > peak_db:
            peak_db = db
        active_flags.append((idx / sr, db >= silence_db))

    raw_intervals: list[list[float]] = []
    in_seg = False
    seg_start = 0.0
    win_s = win / sr
    for t, is_act in active_flags:
        if is_act and not in_seg:
            seg_start = t
            in_seg = True
        elif not is_act and in_seg:
            raw_intervals.append([seg_start, t])
            in_seg = False
    if in_seg:
        raw_intervals.append([seg_start, total_samples / sr if sr else seg_start + win_s])

    # Merge tiny dips shorter than min_gap_s
    merged: list[list[float]] = []
    for seg in raw_intervals:
        if merged and (seg[0] - merged[-1][1]) < min_gap_s:
            merged[-1][1] = seg[1]
        else:
            merged.append(seg)

    filtered = [
        {"start_s": round(s[0], 3), "end_s": round(s[1], 3), "duration_s": round(s[1] - s[0], 3)}
        for s in merged
        if (s[1] - s[0]) >= min_active_s
    ]

    gaps = []
    for i in range(1, len(filtered)):
        g = round(filtered[i]["start_s"] - filtered[i - 1]["end_s"], 3)
        gaps.append({"after_idx": i, "start_s": filtered[i - 1]["end_s"], "end_s": filtered[i]["start_s"], "gap_s": g})

    return {
        "duration_s": round(total_samples / sr, 3) if sr else 0.0,
        "peak_rms_db": round(peak_db, 2),
        "threshold_db": silence_db,
        "active_intervals": filtered,
        "internal_gaps": gaps,
        "last_active_end_s": filtered[-1]["end_s"] if filtered else None,
        "first_active_start_s": filtered[0]["start_s"] if filtered else None,
    }


def simulate_platform_compression(
    ffmpeg: str,
    rep: Path,
    rep_info: dict[str, Any],
    out_dir: Path,
    bitrates_kbps: list[int],
) -> list[dict[str, Any]]:
    sim_dir = out_dir / "compression_sim"
    sim_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    mid_t = round(max(0.0, rep_info["duration"] * 0.5), 3)

    for kbps in bitrates_kbps:
        out_mp4 = sim_dir / f"sim_{kbps}k.mp4"
        out_png = sim_dir / f"sim_{kbps}k_mid.png"
        run_cmd([
            ffmpeg, "-y", "-v", "error",
            "-i", str(rep),
            "-c:v", "libx264", "-b:v", f"{kbps}k",
            "-maxrate", f"{int(kbps * 1.3)}k",
            "-bufsize", f"{kbps * 2}k",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            str(out_mp4),
        ])
        run_cmd([
            ffmpeg, "-y", "-v", "error",
            "-ss", f"{mid_t:.3f}", "-i", str(out_mp4),
            "-frames:v", "1",
            str(out_png),
        ])
        results.append({
            "target_kbps": kbps,
            "video_file": str(out_mp4.relative_to(out_dir)),
            "mid_frame": str(out_png.relative_to(out_dir)),
            "size_bytes": out_mp4.stat().st_size,
        })
    return results


def make_silent_aac_upload_copy(ffmpeg: str, rep: Path, rep_info: dict[str, Any], out_dir: Path) -> Path:
    out_mp4 = out_dir / f"{rep.stem}_platform_upload.mp4"
    dur = rep_info["duration"]
    run_cmd([
        ffmpeg, "-y", "-v", "error",
        "-i", str(rep),
        "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest",
        str(out_mp4),
    ])
    return out_mp4


def write_markdown_report(report: dict[str, Any], out_path: Path) -> None:
    src = report["source"]
    rep = report["replica"]
    sd = report["spec_diff"]
    lines = [
        "# Muse 复刻验货报告（qa_report）",
        "",
        "## 1. 规格对比（ffprobe）",
        "",
        "| 指标 | 原片（SOURCE） | 成片（REPLICA） | 偏差 / 判定 |",
        "| :--- | :--- | :--- | :--- |",
        f"| 分辨率 | {src['width']}×{src['height']} | {rep['width']}×{rep['height']} | {'PASS' if sd['aspect_match'] else 'WARN (aspect mismatch)'} |",
        f"| 帧率 | {src['fps']} fps | {rep['fps']} fps | delta {sd['fps_delta']:+.2f} fps |",
        f"| 时长 | {src['duration']:.3f}s | {rep['duration']:.3f}s | delta {sd['duration_delta_s']:+.3f}s ({sd['duration_status']}) |",
        f"| 旋转元数据 | {src['rotation']}° | {rep['rotation']}° | {'PASS' if abs(rep['rotation']) < 0.1 else 'WARN'} |",
        f"| 音频流 | {'有 (' + str(src['audio_codec']) + ')' if src['has_audio'] else '无'} | {'有 (' + str(rep['audio_codec']) + ')' if rep['has_audio'] else '无'} | {'PASS' if sd['audio_presence_match'] else 'WARN'} |",
        "",
        "## 2. 视觉验货产物",
        "",
        f"- **并排时间轴对比图（每 {report['interval_s']}s，左原片 / 右成片）**：`{report['sbs_sheet']}`（共 {len(report['sampled_timestamps_s'])} 帧）",
        f"- **首 / 中 / 尾完成态三帧**：`{report['three_frame_strip']}`（采样时间：{report['three_frame_timestamps_s']}）",
        "",
    ]

    ae = report.get("audio_envelope")
    lines.append("## 3. 音频能量包络核验（仅本地脚本分析文本）")
    lines.append("")
    if ae and ae.get("status") != "skipped":
        lines.append(f"- 判定：**{ae['status']}**（阈值 `{ae['threshold_db']} dB`，目标结束误差 `≤ 0.10s`）")
        if ae.get("start_delta_s") is not None:
            lines.append(f"- 首个有效声起点偏差：`{ae['start_delta_s']:+.3f}s`")
        if ae.get("end_delta_s") is not None:
            lines.append(f"- 末个有效声终点偏差：`{ae['end_delta_s']:+.3f}s`")
        if ae.get("interval_end_deltas"):
            lines.append("")
            lines.append("| 序号 | 原片起止 (s) | 成片起止 (s) | 终点偏差 (s) | 判定 |")
            lines.append("| :--- | :--- | :--- | :--- | :--- |")
            for row in ae["interval_end_deltas"]:
                lines.append(
                    f"| {row['index']} | {row['src_start_s']:.2f}–{row['src_end_s']:.2f} | "
                    f"{row['rep_start_s']:.2f}–{row['rep_end_s']:.2f} | {row['end_delta_s']:+.3f} | {row['status']} |"
                )
        if ae.get("notes"):
            lines.append("")
            for n in ae["notes"]:
                lines.append(f"- {n}")
        lines.append("")
        lines.append("> 注：本地脚本仅完成数值能量包络检查；主观听感、咬字与音色仍需人工试听确认。")
    else:
        lines.append("- 已跳过（原片或成片无音轨）。")
    lines.append("")

    if report.get("compression_sim"):
        lines.append("## 4. 平台压缩模拟")
        lines.append("")
        for item in report["compression_sim"]:
            lines.append(f"- `{item['target_kbps']} kbps`: `{item['video_file']}`（中帧：`{item['mid_frame']}`，大小：{item['size_bytes']} bytes）")
        lines.append("")

    if report.get("platform_upload_copy"):
        lines.append("## 5. 平台上传版（静音 AAC 轨）")
        lines.append("")
        lines.append(f"- 文件：`{report['platform_upload_copy']}`（视频流 `-c:v copy` 无重压，仅补 48kHz 立体声静音 AAC 轨）")
        lines.append("")

    if report.get("warnings"):
        lines.append("## 风险与待核项")
        lines.append("")
        for w in report["warnings"]:
            lines.append(f"- {w}")
        lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Muse-replicated video alignment and specs.")
    parser.add_argument("--source", required=True, help="Source reference MP4.")
    parser.add_argument("--replica", required=True, help="Muse-generated replica MP4.")
    parser.add_argument("-o", "--output-dir", default="./muse_qa", help="Output QA directory (default: ./muse_qa).")
    parser.add_argument("--interval", type=float, default=0.5, help="Seconds between side-by-side frames (default: 0.5).")
    parser.add_argument(
        "--simulate-platform-kbps",
        default=None,
        help="Optional comma-separated video bitrates (kbps) to simulate platform compression, e.g. 1500,800.",
    )
    parser.add_argument(
        "--make-upload-copy",
        action="store_true",
        help="If replica has no audio stream, stream-copy video with a silent 48kHz AAC track for platform upload.",
    )
    parser.add_argument(
        "--silence-db",
        type=float,
        default=-35.0,
        help="RMS threshold in dB for audio activity envelope (default: -35.0).",
    )
    args = parser.parse_args()

    ffmpeg = require_tool("ffmpeg")
    ffprobe = require_tool("ffprobe")

    src = Path(args.source).resolve()
    rep = Path(args.replica).resolve()
    if not src.exists():
        print(f"ERROR: source not found: {src}", file=sys.stderr)
        return 1
    if not rep.exists():
        print(f"ERROR: replica not found: {rep}", file=sys.stderr)
        return 1

    out_dir = Path(args.output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    src_info = probe_video(ffprobe, src)
    rep_info = probe_video(ffprobe, rep)
    font_path = find_font_for_drawtext()

    src_ratio = src_info["width"] / src_info["height"] if src_info["height"] else 1.0
    rep_ratio = rep_info["width"] / rep_info["height"] if rep_info["height"] else 1.0
    aspect_match = abs(src_ratio - rep_ratio) < 0.03
    dur_delta = round(rep_info["duration"] - src_info["duration"], 4)
    fps_delta = round(rep_info["fps"] - src_info["fps"], 4)
    audio_match = src_info["has_audio"] == rep_info["has_audio"]

    warnings: list[str] = []
    if not aspect_match:
        warnings.append("Aspect ratio differs between source and replica.")
    if abs(dur_delta) > 0.15:
        dur_status = "WARN"
        warnings.append(f"Duration differs by {dur_delta:+.3f}s (> 0.15s).")
    else:
        dur_status = "PASS"
    if abs(rep_info["rotation"]) >= 0.1:
        warnings.append(f"Replica carries rotation metadata: {rep_info['rotation']} deg.")
    if not font_path:
        warnings.append("No system font found for drawtext labels; contact sheet generated without overlaid text.")

    sbs_path = out_dir / "compare_sbs_0p5s.jpg"
    sme_path = out_dir / "replica_sme_3frame.jpg"
    sbs_ts = build_sbs_contact_sheet(ffmpeg, src, rep, src_info, rep_info, sbs_path, args.interval, font_path)
    sme_ts = build_three_frame_strip(ffmpeg, rep, rep_info, sme_path, font_path)

    audio_env: dict[str, Any] = {"status": "skipped", "threshold_db": args.silence_db}
    if src_info["has_audio"] and rep_info["has_audio"]:
        tmp_src_wav = out_dir / "_tmp_src_16k.wav"
        tmp_rep_wav = out_dir / "_tmp_rep_16k.wav"
        try:
            src_env = extract_rms_intervals(ffmpeg, src, tmp_src_wav, args.silence_db)
            rep_env = extract_rms_intervals(ffmpeg, rep, tmp_rep_wav, args.silence_db)
        finally:
            for p in (tmp_src_wav, tmp_rep_wav):
                if p.exists():
                    p.unlink()

        notes: list[str] = []
        status = "PASS"
        start_delta = None
        end_delta = None
        if src_env["first_active_start_s"] is not None and rep_env["first_active_start_s"] is not None:
            start_delta = round(rep_env["first_active_start_s"] - src_env["first_active_start_s"], 3)
        if src_env["last_active_end_s"] is not None and rep_env["last_active_end_s"] is not None:
            end_delta = round(rep_env["last_active_end_s"] - src_env["last_active_end_s"], 3)
            if abs(end_delta) > 0.10:
                status = "WARN"
                notes.append(f"Final sound end-time delta {end_delta:+.3f}s exceeds 0.10s threshold.")

        row_deltas: list[dict[str, Any]] = []
        pair_count = min(len(src_env["active_intervals"]), len(rep_env["active_intervals"]))
        if len(src_env["active_intervals"]) != len(rep_env["active_intervals"]):
            status = "WARN"
            notes.append(
                f"Active sound segment count differs (source={len(src_env['active_intervals'])}, "
                f"replica={len(rep_env['active_intervals'])})."
            )
        for i in range(pair_count):
            si = src_env["active_intervals"][i]
            ri = rep_env["active_intervals"][i]
            d = round(ri["end_s"] - si["end_s"], 3)
            st = "PASS" if abs(d) <= 0.10 else "WARN"
            if st == "WARN":
                status = "WARN"
            row_deltas.append({
                "index": i + 1,
                "src_start_s": si["start_s"],
                "src_end_s": si["end_s"],
                "rep_start_s": ri["start_s"],
                "rep_end_s": ri["end_s"],
                "end_delta_s": d,
                "status": st,
            })

        audio_env = {
            "status": status,
            "threshold_db": args.silence_db,
            "start_delta_s": start_delta,
            "end_delta_s": end_delta,
            "interval_end_deltas": row_deltas,
            "source_summary": src_env,
            "replica_summary": rep_env,
            "notes": notes,
        }
        if status == "WARN":
            warnings.append("Audio energy envelope check raised warning(s); inspect qa_report.md.")

    comp_results: list[dict[str, Any]] = []
    if args.simulate_platform_kbps:
        bitrates = [int(x.strip()) for x in args.simulate_platform_kbps.split(",") if x.strip()]
        comp_results = simulate_platform_compression(ffmpeg, rep, rep_info, out_dir, bitrates)

    upload_copy_rel: str | None = None
    if args.make_upload_copy:
        if not rep_info["has_audio"]:
            up = make_silent_aac_upload_copy(ffmpeg, rep, rep_info, out_dir)
            upload_copy_rel = up.name
        else:
            warnings.append("--make-upload-copy ignored because replica already contains an audio stream.")

    report = {
        "source": src_info,
        "replica": rep_info,
        "spec_diff": {
            "aspect_match": aspect_match,
            "duration_delta_s": dur_delta,
            "duration_status": dur_status,
            "fps_delta": fps_delta,
            "audio_presence_match": audio_match,
        },
        "interval_s": args.interval,
        "sampled_timestamps_s": sbs_ts,
        "sbs_sheet": sbs_path.name,
        "three_frame_strip": sme_path.name,
        "three_frame_timestamps_s": sme_ts,
        "audio_envelope": audio_env,
        "compression_sim": comp_results,
        "platform_upload_copy": upload_copy_rel,
        "warnings": warnings,
    }

    json_path = out_dir / "qa_report.json"
    md_path = out_dir / "qa_report.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    write_markdown_report(report, md_path)

    print(f"QA complete -> {out_dir}")
    print(f"  Duration delta: {dur_delta:+.3f}s ({dur_status}) | Aspect match: {aspect_match}")
    print(f"  SBS sheet: {sbs_path.name} ({len(sbs_ts)} timestamps)")
    print(f"  3-frame strip: {sme_path.name}")
    print(f"  Audio envelope: {audio_env['status']}")
    if upload_copy_rel:
        print(f"  Platform upload copy: {upload_copy_rel}")
    if warnings:
        print("Warnings:")
        for w in warnings:
            print(f"  - {w}")
    print(f"Report: {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
