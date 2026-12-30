#!/usr/bin/env python3
"""Download a reference video for Muse replication and verify it with ffprobe.

Pure Python standard library + curl / yt-dlp / ffmpeg / ffprobe.

Routes:
  - Douyin / Bilibili / TikTok / Xiaohongshu (and other domestic platforms):
      gdSHAY/douyin-wm-downloader (/api/parse ONLY; never uses /api/download
      to avoid 502 SSL errors in Muse environments), selects highest quality
      direct URL (falling back to data.video_urls[0]), downloads directly via
      curl -fSL (with Referer headers when needed; muxes separate Bilibili
      audio track with ffmpeg -c copy).
  - YouTube:
      ~/.local/bin/yt-dlp --no-check-certificate (formats probe + best merge
      to MP4).
  - Mandatory verification:
      Runs ffprobe on ref.mp4; exits non-zero if width/height are invalid.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

YOUTUBE_RE = re.compile(
    r"(?:youtube\.com|youtu\.be|youtube-nocookie\.com)",
    re.I,
)
PLATFORM_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("youtube", YOUTUBE_RE),
    ("bilibili", re.compile(r"(?:bilibili\.com|b23\.tv|acg\.tv)", re.I)),
    ("tiktok", re.compile(r"(?:tiktok\.com|tiktokv\.com|tiktokv\.us)", re.I)),
    ("xiaohongshu", re.compile(r"(?:xiaohongshu\.com|xhslink\.(?:com|cn))", re.I)),
    ("douyin", re.compile(r"(?:douyin\.com|iesdouyin\.com)", re.I)),
]
URL_RE = re.compile(r"https?://[^\s\"'<>，。！？、；：）)】》”’]+", re.I)

PLATFORM_REFERERS: dict[str, str] = {
    "bilibili": "https://www.bilibili.com/",
    "tiktok": "https://www.tiktok.com/",
    "xiaohongshu": "https://www.xiaohongshu.com/",
    "douyin": "https://www.douyin.com/",
}
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def detect_platform(text: str, explicit: str) -> str:
    if explicit and explicit.lower() != "auto":
        return explicit.lower()
    for name, pat in PLATFORM_PATTERNS:
        if pat.search(text or ""):
            return name
    return "auto"


def extract_first_url(text: str) -> str | None:
    m = URL_RE.search(text or "")
    return m.group(0) if m else None


def find_ytdlp(explicit: str | None) -> str | None:
    if explicit:
        expanded = os.path.expanduser(explicit)
        if os.path.isfile(expanded):
            return expanded
        found = shutil.which(explicit)
        if found:
            return found
        return expanded
    local_bin = os.path.expanduser("~/.local/bin/yt-dlp")
    if os.path.isfile(local_bin):
        return local_bin
    return shutil.which("yt-dlp")


def find_curl() -> str | None:
    if os.name == "nt":
        return shutil.which("curl.exe") or shutil.which("curl")
    return shutil.which("curl")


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
            f"STDOUT: {proc.stdout.strip()}\n"
            f"STDERR: {proc.stderr.strip()}"
        )
    return proc


def is_port_open(host: str, port: int, timeout: float = 0.8) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def ensure_downloader_service(api_url: str, start_script: str, no_auto_start: bool) -> None:
    parsed = urllib.parse.urlparse(api_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    if is_port_open(host, port):
        return

    if no_auto_start:
        raise RuntimeError(
            f"douyin-wm-downloader is not listening at {api_url} "
            "and --no-auto-start was specified."
        )

    script_path = os.path.expanduser(start_script)
    if not os.path.isfile(script_path):
        raise RuntimeError(
            f"douyin-wm-downloader is not listening at {api_url} "
            f"and start script was not found: {script_path}"
        )

    bash_bin = shutil.which("bash")
    if not bash_bin:
        raise RuntimeError(
            f"Cannot run start script {script_path}: 'bash' not found in PATH."
        )

    print(f"Starting douyin-wm-downloader via: bash {script_path}")
    subprocess.Popen(
        [bash_bin, script_path],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if is_port_open(host, port):
            print(f"Service is ready at {api_url}")
            return
        time.sleep(0.5)

    raise RuntimeError(f"Timed out waiting for douyin-wm-downloader at {api_url} (20s).")


def parse_via_api(api_url: str, text: str, platform: str) -> dict[str, Any]:
    endpoint = api_url.rstrip("/") + "/api/parse"
    payload = json.dumps({"text": text, "platform": platform}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"/api/parse returned HTTP {exc.code}: {body[:400]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Failed to connect to {endpoint}: {exc}") from exc

    data = json.loads(raw)
    if not isinstance(data, dict):
        raise RuntimeError(f"Unexpected /api/parse response type: {type(data).__name__}")
    if data.get("success") is False:
        raise RuntimeError(f"/api/parse error: {data.get('error') or data.get('message') or raw[:300]}")
    return data


def _quality_score(item: dict[str, Any]) -> tuple[int, int, int, int]:
    width = int(item.get("width") or 0)
    height = int(item.get("height") or 0)
    area = width * height
    bw = int(item.get("bandwidth") or item.get("bit_rate") or item.get("bitrate") or 0)
    qn = int(item.get("qn") or 0)
    size = int(item.get("size") or 0)
    return (area, bw, qn, size)


def select_best_media(parse_resp: dict[str, Any]) -> tuple[str, dict[str, Any] | None, str | None, str]:
    """Return (video_url, chosen_quality_dict, audio_url, selection_reason)."""
    body = parse_resp.get("data") if isinstance(parse_resp.get("data"), dict) else parse_resp
    qualities = body.get("qualities") or []
    valid_q = [q for q in qualities if isinstance(q, dict) and q.get("url")]

    chosen_q: dict[str, Any] | None = None
    video_url = ""
    reason = ""
    if valid_q:
        # Preserve original order ([0]) when scores tie.
        best_idx = 0
        best_score = _quality_score(valid_q[0])
        for idx in range(1, len(valid_q)):
            sc = _quality_score(valid_q[idx])
            if sc > best_score:
                best_score = sc
                best_idx = idx
        chosen_q = valid_q[best_idx]
        video_url = str(chosen_q["url"])
        label = chosen_q.get("label") or f"{chosen_q.get('width', '?')}x{chosen_q.get('height', '?')}"
        reason = f"data.qualities[{best_idx}] ({label})"
    else:
        video_urls = body.get("video_urls") or []
        if video_urls and isinstance(video_urls[0], str) and video_urls[0].strip():
            video_url = video_urls[0].strip()
            reason = "data.video_urls[0]"
        else:
            raise RuntimeError("No downloadable direct video URL found in data.qualities or data.video_urls.")

    audio_url: str | None = None
    audio_obj = body.get("audio")
    if isinstance(audio_obj, dict) and audio_obj.get("url"):
        audio_url = str(audio_obj["url"]).strip() or None

    return video_url, chosen_q, audio_url, reason


def download_direct(url: str, dest: Path, referer: str | None) -> str:
    curl_bin = find_curl()
    if curl_bin:
        cmd = [curl_bin, "-fSL", "--retry", "2", "--connect-timeout", "15", "-A", DEFAULT_UA]
        if referer:
            cmd += ["-H", f"Referer: {referer}"]
        cmd += ["-o", str(dest), url]
        run_cmd(cmd)
        return f"curl ({curl_bin})"

    headers = {"User-Agent": DEFAULT_UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as resp, dest.open("wb") as fh:
        shutil.copyfileobj(resp, fh)
    return "python-urllib"


def verify_ref_video(ffprobe: str, path: Path) -> dict[str, Any]:
    if not path.exists() or path.stat().st_size == 0:
        raise RuntimeError(f"Verification failed: file missing or empty: {path}")

    cmd = [
        ffprobe,
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,bit_rate",
        "-of", "default=noprint_wrappers=1",
        str(path),
    ]
    proc = run_cmd(cmd, check=False)
    output = (proc.stdout or "").strip()
    if proc.returncode != 0 or not output:
        raise RuntimeError(
            f"Verification failed: ffprobe could not read video stream from {path}. "
            f"The downloaded file may be an HTML error page or corrupted.\n"
            f"STDERR: {(proc.stderr or '').strip()}"
        )

    kv: dict[str, str] = {}
    for line in output.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()

    try:
        width = int(kv.get("width", "0"))
        height = int(kv.get("height", "0"))
    except ValueError:
        width, height = 0, 0

    if width <= 0 or height <= 0:
        raise RuntimeError(
            f"Verification failed: invalid video dimensions ({width}x{height}) in {path}."
        )

    # Also check whether an audio stream is present for metadata transparency.
    a_proc = run_cmd(
        [
            ffprobe, "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "stream=codec_name",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        check=False,
    )
    audio_codec = (a_proc.stdout or "").strip() or None

    print("=== ffprobe verification (ref.mp4) ===")
    print(output)
    return {
        "width": width,
        "height": height,
        "r_frame_rate": kv.get("r_frame_rate"),
        "bit_rate": kv.get("bit_rate"),
        "audio_codec": audio_codec,
        "size_bytes": path.stat().st_size,
        "raw_ffprobe": output,
    }


def download_youtube(source: str, out_dir: Path, ytdlp_bin: str) -> dict[str, Any]:
    url = extract_first_url(source) or source.strip()
    print("=== yt-dlp format list ===")
    fmt_proc = run_cmd([ytdlp_bin, "--no-check-certificate", "-F", url], check=False)
    if fmt_proc.stdout:
        print(fmt_proc.stdout.strip())
    if fmt_proc.returncode != 0:
        print(
            f"Warning: format listing returned exit {fmt_proc.returncode}: {fmt_proc.stderr.strip()}",
            file=sys.stderr,
        )

    output_tpl = str(out_dir / "ref.%(ext)s")
    dl_cmd = [
        ytdlp_bin,
        "--no-check-certificate",
        "--no-playlist",
        "-f", "bv*+ba/b",
        "--merge-output-format", "mp4",
        "-o", output_tpl,
        url,
    ]
    print(f"Downloading YouTube video via: {' '.join(dl_cmd)}")
    run_cmd(dl_cmd)

    ref_mp4 = out_dir / "ref.mp4"
    if not ref_mp4.exists():
        matches = sorted(out_dir.glob("ref.*"))
        if matches:
            raise RuntimeError(f"Expected ref.mp4 after merge, found: {[m.name for m in matches]}")
        raise RuntimeError("yt-dlp exited 0 but ref.mp4 was not created.")
    return {"method": "yt-dlp", "url": url, "ytdlp_bin": ytdlp_bin}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch a reference video link for Muse replication and verify with ffprobe."
    )
    parser.add_argument("source", help="Video URL or full share text (e.g. Douyin share copy).")
    parser.add_argument(
        "-o", "--output-dir",
        default="./video_replica_ref",
        help="Target project directory where ref.mp4 will be saved (default: ./video_replica_ref).",
    )
    parser.add_argument(
        "--platform",
        default="auto",
        choices=["auto", "douyin", "bilibili", "tiktok", "xiaohongshu", "youtube"],
        help="Platform hint (default: auto).",
    )
    parser.add_argument(
        "--api-url",
        default="http://127.0.0.1:8787",
        help="douyin-wm-downloader base URL (default: http://127.0.0.1:8787).",
    )
    parser.add_argument(
        "--start-script",
        default="~/workspace/start-douyin-wm-downloader.sh",
        help="On-demand start script for douyin-wm-downloader.",
    )
    parser.add_argument(
        "--no-auto-start",
        action="store_true",
        help="Do not auto-launch start-script if api-url is not listening.",
    )
    parser.add_argument(
        "--ytdlp-bin",
        default=None,
        help="Path to yt-dlp binary (defaults to ~/.local/bin/yt-dlp, then PATH).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print detected platform and planned download commands without downloading.",
    )
    args = parser.parse_args()

    platform = detect_platform(args.source, args.platform)
    out_dir = Path(os.path.expanduser(args.output_dir)).resolve()
    ref_mp4 = out_dir / "ref.mp4"

    if args.dry_run:
        print(f"Detected platform: {platform}")
        print(f"Output path: {ref_mp4}")
        if platform == "youtube":
            url = extract_first_url(args.source) or args.source.strip()
            ytdlp = find_ytdlp(args.ytdlp_bin) or "~/.local/bin/yt-dlp"
            print("Planned commands:")
            print(f'  {ytdlp} --no-check-certificate -F "{url}"')
            print(
                f'  {ytdlp} --no-check-certificate --no-playlist '
                f'-f "bv*+ba/b" --merge-output-format mp4 '
                f'-o "{out_dir / "ref.%(ext)s"}" "{url}"'
            )
        else:
            print("Planned flow:")
            print(f"  1. Ensure service at {args.api_url} (on-demand via {args.start_script})")
            print(f"  2. POST {args.api_url.rstrip('/')}/api/parse (platform={platform})")
            print("  3. Select highest data.qualities URL (fallback: data.video_urls[0])")
            print(f"  4. curl -L '<direct_url>' -o '{ref_mp4}' (never /api/download)")
        print(
            f'  ffprobe -v error -select_streams v:0 '
            f'-show_entries stream=width,height,r_frame_rate,bit_rate '
            f'-of default=noprint_wrappers=1 "{ref_mp4}"'
        )
        return 0

    ffprobe = require_tool("ffprobe")
    out_dir.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {
        "source": args.source,
        "detected_platform": platform,
        "output_video": str(ref_mp4),
    }

    if platform == "youtube":
        ytdlp = find_ytdlp(args.ytdlp_bin)
        if not ytdlp or not (os.path.isfile(ytdlp) or shutil.which(ytdlp)):
            raise RuntimeError("yt-dlp not found (~/.local/bin/yt-dlp or PATH).")
        meta["download"] = download_youtube(args.source, out_dir, ytdlp)
    else:
        ensure_downloader_service(args.api_url, args.start_script, args.no_auto_start)
        parse_resp = parse_via_api(args.api_url, args.source, platform)
        resolved_platform = str(parse_resp.get("platform") or platform).lower()
        video_url, chosen_q, audio_url, reason = select_best_media(parse_resp)
        referer = PLATFORM_REFERERS.get(resolved_platform)

        print(f"Resolved platform: {resolved_platform} | Selected: {reason}")
        if resolved_platform == "bilibili" and audio_url:
            ffmpeg = require_tool("ffmpeg")
            tmp_v = out_dir / "_tmp_v.m4s"
            tmp_a = out_dir / "_tmp_a.m4s"
            try:
                dl_v = download_direct(video_url, tmp_v, referer)
                dl_a = download_direct(audio_url, tmp_a, referer)
                run_cmd([
                    ffmpeg, "-y", "-v", "error",
                    "-i", str(tmp_v),
                    "-i", str(tmp_a),
                    "-c", "copy",
                    str(ref_mp4),
                ])
            finally:
                for p in (tmp_v, tmp_a):
                    if p.exists():
                        p.unlink()
            meta["download"] = {
                "method": f"{dl_v} + ffmpeg-copy-mux",
                "resolved_platform": resolved_platform,
                "selection_reason": reason,
                "chosen_quality": chosen_q,
                "used_audio_track": True,
                "audio_fetcher": dl_a,
            }
        else:
            dl_method = download_direct(video_url, ref_mp4, referer)
            meta["download"] = {
                "method": dl_method,
                "resolved_platform": resolved_platform,
                "selection_reason": reason,
                "chosen_quality": chosen_q,
                "used_audio_track": False,
            }

    probe_info = verify_ref_video(ffprobe, ref_mp4)
    meta["ffprobe"] = probe_info

    meta_path = out_dir / "download_meta.json"
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved & verified: {ref_mp4}")
    print(f"Metadata: {meta_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
