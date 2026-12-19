#!/usr/bin/env python3
"""Faraz Studio Cloud Worker (GitHub Actions — Zero PC, Zero Hardcoded Secrets).

Flow:
  1. GET  GOOGLE_SHEET_WEBHOOK_URL?status=QUEUED
  2. For each queued topic:
     - Generate script + shot cards via Gemini API (GEMINI_API_KEY)
     - Generate voiceover audio via edge-tts (free neural voice)
     - Render vertical 1080x1920 MP4 via Pillow + FFmpeg
     - Upload MP4 to Google Drive (DRIVE_FOLDER_ID) using Service Account
     - POST GOOGLE_SHEET_WEBHOOK_URL { action: "mark_ready", row, email, topic, videoUrl }
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import edge_tts
import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from PIL import Image, ImageDraw, ImageFont

SHEET_URL = os.environ.get("GOOGLE_SHEET_WEBHOOK_URL", "").strip()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
SA_JSON = os.environ.get("GOOGLE_DRIVE_SERVICE_ACCOUNT_JSON", "").strip()
DRIVE_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "1LZwtcx2BzOExfrBHuinYEwpNbFEytlDh").strip()

WIDTH, HEIGHT, FPS = 1080, 1920, 30
MAX_ITEMS_PER_RUN = 3


def require_env() -> None:
    missing = []
    if not SHEET_URL:
        missing.append("GOOGLE_SHEET_WEBHOOK_URL")
    if not GEMINI_KEY:
        missing.append("GEMINI_API_KEY")
    if not SA_JSON:
        missing.append("GOOGLE_DRIVE_SERVICE_ACCOUNT_JSON")
    if missing:
        print(f"ERROR: Missing required secrets: {', '.join(missing)}", file=sys.stderr)
        sys.exit(1)


def get_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    ]
    for p in candidates:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def generate_script_with_gemini(topic: str, style: str, length: str) -> dict:
    prompt = f"""You are a viral YouTube Shorts / Reels director.
Create a punchy, factual short video script for:
Topic: {topic}
Style: {style}
Target Length: {length}

Return STRICT JSON only (no markdown fences) with this exact schema:
{{
  "title": "Catchy 5-8 word title",
  "voice": "hi-IN-MadhurNeural or en-US-AndrewMultilingualNeural (pick hi-IN if topic is Hindi/Hinglish/India, else en-US)",
  "narration": "60-90 word engaging voiceover script, simple spoken language, strong hook in sentence 1",
  "scenes": [
    {{"heading": "2-4 word bold hook", "body": "One crisp line (max 12 words)", "bg": "#0f172a", "accent": "#f59e0b"}}
  ]
}}
Provide 5 to 6 scenes with varied dark cinematic bg hex colors and bright accent hex colors."""

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_KEY}"
    resp = requests.post(
        url,
        json={"contents": [{"parts": [{"text": prompt}]}]},
        timeout=45,
    )
    resp.raise_for_status()
    raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    data = json.loads(raw)
    if not data.get("scenes") or not data.get("narration"):
        raise ValueError("Gemini returned incomplete script JSON")
    return data


async def synthesize_voice(text: str, voice: str, out_mp3: Path) -> None:
    chosen = voice if voice in ("hi-IN-MadhurNeural", "hi-IN-SwaraNeural", "en-US-AndrewMultilingualNeural", "en-US-GuyNeural") else "en-US-AndrewMultilingualNeural"
    comm = edge_tts.Communicate(text, chosen, rate="+6%")
    await comm.save(str(out_mp3))


def get_audio_duration(mp3_path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(mp3_path)],
        text=True,
    ).strip()
    return max(3.0, float(out))


def hex_to_rgb(h: str, default=(15, 23, 42)) -> tuple[int, int, int]:
    h = (h or "").lstrip("#")
    if len(h) == 6:
        try:
            return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
        except ValueError:
            pass
    return default


def render_scene_card(scene: dict, idx: int, total: int, title: str, out_png: Path) -> None:
    bg = hex_to_rgb(scene.get("bg", "#0f172a"), (15, 23, 42))
    accent = hex_to_rgb(scene.get("accent", "#f59e0b"), (245, 158, 11))

    img = Image.new("RGB", (WIDTH, HEIGHT), bg)
    draw = ImageDraw.Draw(img)

    # Subtle glowing radial backdrop
    cx, cy = WIDTH // 2, HEIGHT // 2 - 120
    for r in range(520, 40, -24):
        alpha = max(0.0, (520 - r) / 520.0) * 0.14
        col = tuple(min(255, int(bg[c] + (accent[c] - bg[c]) * alpha)) for c in range(3))
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col)

    # Top brand badge
    font_small = get_font(34, bold=True)
    font_head = get_font(86, bold=True)
    font_body = get_font(54, bold=False)

    draw.rounded_rectangle((70, 90, 470, 162), radius=36, fill=accent)
    draw.text((108, 108), "FARAZ STUDIO", fill=(10, 10, 10), font=font_small)

    # Scene pill
    draw.text((WIDTH - 210, 108), f"{idx + 1} / {total}", fill=(220, 225, 235), font=font_small)

    # Card container
    draw.rounded_rectangle((70, 420, WIDTH - 70, 1460), radius=48, fill=(18, 22, 34), outline=accent, width=6)

    # Heading
    heading_lines = textwrap.wrap(str(scene.get("heading", title)), width=16)
    y = 590
    for line in heading_lines[:4]:
        draw.text((WIDTH // 2, y), line, fill=accent, font=font_head, anchor="mm")
        y += 108

    # Divider
    draw.rectangle((WIDTH // 2 - 140, y + 10, WIDTH // 2 + 140, y + 18), fill=(255, 255, 255))

    # Body text
    body_lines = textwrap.wrap(str(scene.get("body", "")), width=24)
    y += 95
    for line in body_lines[:5]:
        draw.text((WIDTH // 2, y), line, fill=(245, 247, 250), font=font_body, anchor="mm")
        y += 74

    # Progress bar at bottom
    bar_w = WIDTH - 140
    fill_w = int(bar_w * ((idx + 1) / max(1, total)))
    draw.rounded_rectangle((70, HEIGHT - 150, WIDTH - 70, HEIGHT - 126), radius=12, fill=(45, 52, 68))
    draw.rounded_rectangle((70, HEIGHT - 150, 70 + fill_w, HEIGHT - 126), radius=12, fill=accent)

    # Watermark footer
    draw.text((WIDTH // 2, HEIGHT - 82), "Made with Faraz Studio AI", fill=(180, 188, 200), font=get_font(30, bold=False), anchor="mm")
    img.save(out_png)


def build_mp4(scene_pngs: list[Path], voice_mp3: Path, duration: float, out_mp4: Path) -> None:
    per_scene = duration / max(1, len(scene_pngs))
    concat_file = out_mp4.parent / "concat.txt"
    lines = []
    for p in scene_pngs:
        lines.append(f"file '{p.resolve()}'")
        lines.append(f"duration {per_scene:.3f}")
    lines.append(f"file '{scene_pngs[-1].resolve()}'")
    concat_file.write_text("\n".join(lines), encoding="utf-8")

    cmd = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-i", str(voice_mp3),
        "-vf", f"scale={WIDTH}:{HEIGHT},fps={FPS},format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-movflags", "+faststart",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True)


def upload_to_drive(mp4_path: Path, filename: str) -> str:
    info = json.loads(SA_JSON)
    creds = service_account.Credentials.from_service_account_info(
        info,
        scopes=["https://www.googleapis.com/auth/drive"],
    )
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    media = MediaFileUpload(str(mp4_path), mimetype="video/mp4", resumable=True)
    meta = {"name": filename, "parents": [DRIVE_FOLDER_ID]}
    created = drive.files().create(body=meta, media_body=media, fields="id,webViewLink").execute()
    file_id = created["id"]
    try:
        drive.permissions().create(fileId=file_id, body={"type": "anyone", "role": "reader"}).execute()
    except Exception as exc:
        print(f"WARN: Could not set public link permission: {exc}")
    return created.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view"


def mark_sheet_ready(item: dict, video_url: str) -> None:
    payload = {
        "action": "mark_ready",
        "row": item["row"],
        "email": item.get("email", ""),
        "topic": item.get("topic", ""),
        "videoUrl": video_url,
    }
    r = requests.post(SHEET_URL, json=payload, timeout=30, allow_redirects=True)
    r.raise_for_status()
    print(f"Sheet updated READY for row {item['row']} -> {r.text[:120]}")


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
    return s[:48] or "faraz_short"


def main() -> None:
    require_env()
    sep = "&" if "?" in SHEET_URL else "?"
    r = requests.get(f"{SHEET_URL}{sep}status=QUEUED", timeout=30, allow_redirects=True)
    r.raise_for_status()
    data = r.json()
    items = data.get("items") or []
    print(f"Found {len(items)} QUEUED topic(s).")
    if not items:
        return

    for item in items[:MAX_ITEMS_PER_RUN]:
        row = item.get("row")
        topic = str(item.get("topic", "")).strip()
        style = str(item.get("style", "3D Cartoon Facts")).strip()
        length = str(item.get("length", "60s Short")).strip()
        if not topic or not row:
            continue

        print(f"--- Processing row {row}: {topic} ---")
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            script = generate_script_with_gemini(topic, style, length)
            voice_mp3 = work / "vo.mp3"
            asyncio.run(synthesize_voice(script["narration"], script.get("voice", ""), voice_mp3))
            duration = get_audio_duration(voice_mp3)

            scenes = script["scenes"]
            pngs: list[Path] = []
            for idx, sc in enumerate(scenes):
                out_png = work / f"scene_{idx:02d}.png"
                render_scene_card(sc, idx, len(scenes), script.get("title", topic), out_png)
                pngs.append(out_png)

            mp4_name = f"{slugify(topic)}_row{row}.mp4"
            out_mp4 = work / mp4_name
            build_mp4(pngs, voice_mp3, duration, out_mp4)
            print(f"Rendered {mp4_name} ({out_mp4.stat().st_size // 1024} KB, {duration:.1f}s)")

            video_url = upload_to_drive(out_mp4, mp4_name)
            print(f"Uploaded to Drive: {video_url}")
            mark_sheet_ready(item, video_url)


if __name__ == "__main__":
    main()
