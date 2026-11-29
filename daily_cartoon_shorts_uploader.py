#!/usr/bin/env python3
"""
=============================================================================
CHANNEL 5: DAILY CARTOON SHORTS — GOOGLE DRIVE → YOUTUBE + META AUTO-UPLOADER
Uses Google Drive API v3 DIRECTLY (OAuth token of faraznonstop62@gmail.com)
No Apps Script Bridge needed — sees cartoon files the same way the owner does
=============================================================================
"""

import os
import sys
import io
import json
import re
import datetime
from pathlib import Path

import requests
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

# ─── CONFIG ────────────────────────────────────────────────────────────────────
CARTOON_FOLDER_ID = os.environ.get("CARTOON_FOLDER_ID", "1sIaO2WhNeef3g7u-_OpzOO4DJVazAQmU")
HISTORY_FILE      = Path("history_cartoon_shorts.json")

# YouTube scopes for Toon Lore Vault (Channel 5 = faraznonstop62@gmail.com)
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/drive.readonly",
]

# ─── HISTORY ──────────────────────────────────────────────────────────────────
def load_history():
    if HISTORY_FILE.exists():
        try:
            return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []

def record_history(file_id: str, file_name: str, yt_video_id: str):
    hist = load_history()
    hist.append({
        "drive_file_id": file_id,
        "file_name":     file_name,
        "yt_video_id":   yt_video_id,
        "uploaded_at":   str(datetime.datetime.now(datetime.timezone.utc))
    })
    HISTORY_FILE.write_text(json.dumps(hist[-100:], indent=2), encoding="utf-8")

# ─── CREDENTIALS (shared for Drive + YouTube) ─────────────────────────────────
def get_credentials():
    """
    Build OAuth2 credentials from env secrets.
    Uses YT_CLIENT_ID_CH5 / YT_CH5_CLIENT_ID (Toon Lore Vault = faraznonstop62@gmail.com).
    These same creds own the cartoon Drive folder so Drive API can list its files.
    """
    client_id     = (os.environ.get("YT_CLIENT_ID_CH5")
                     or os.environ.get("YT_CH5_CLIENT_ID")
                     or os.environ.get("YT_CLIENT_ID"))
    client_secret = (os.environ.get("YT_CLIENT_SECRET_CH5")
                     or os.environ.get("YT_CH5_CLIENT_SECRET")
                     or os.environ.get("YT_CLIENT_SECRET"))
    refresh_token = (os.environ.get("YT_REFRESH_TOKEN_CH5")
                     or os.environ.get("YT_CH5_REFRESH_TOKEN")
                     or os.environ.get("YT_REFRESH_TOKEN"))

    if not (client_id and client_secret and refresh_token):
        print("[CartoonUploader] ❌ YouTube/Drive API secrets missing for Channel 5.", flush=True)
        return None

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )
    # Force token refresh so Drive API calls work immediately
    creds.refresh(Request())
    print("[CartoonUploader] ✅ OAuth2 credentials refreshed successfully.", flush=True)
    return creds

# ─── DRIVE: LIST CARTOON VIDEOS ───────────────────────────────────────────────
def list_cartoon_videos(creds):
    """
    Uses Drive API v3 to list .mp4 files directly in CARTOON_FOLDER_ID.
    This runs as the token owner (faraznonstop62@gmail.com) so it CAN see
    the cartoon files that the Apps Script Bridge couldn't.
    """
    drive = build("drive", "v3", credentials=creds)
    all_files = []
    page_token = None

    while True:
        params = {
            "q": f"'{CARTOON_FOLDER_ID}' in parents and mimeType='video/mp4' and trashed=false",
            "fields": "nextPageToken, files(id, name, size, createdTime)",
            "orderBy": "createdTime asc",
            "pageSize": 100,
        }
        if page_token:
            params["pageToken"] = page_token

        result = drive.files().list(**params).execute()
        all_files.extend(result.get("files", []))
        page_token = result.get("nextPageToken")
        if not page_token:
            break

    # Also try without mime filter as fallback (some files may have generic mime)
    if not all_files:
        print("[CartoonUploader] No video/mp4 found — retrying with name filter...", flush=True)
        params2 = {
            "q": f"'{CARTOON_FOLDER_ID}' in parents and name contains '.mp4' and trashed=false",
            "fields": "files(id, name, size, createdTime)",
            "orderBy": "createdTime asc",
            "pageSize": 100,
        }
        result2 = drive.files().list(**params2).execute()
        all_files = result2.get("files", [])

    print(f"[CartoonUploader] 📂 Drive API found {len(all_files)} cartoon MP4 files in folder.", flush=True)
    for f in all_files:
        mb = int(f.get("size", 0)) / (1024 * 1024)
        print(f"   → {f['name']} ({mb:.1f} MB) [ID: {f['id']}]", flush=True)
    return all_files

# ─── DRIVE: DOWNLOAD VIDEO ────────────────────────────────────────────────────
def download_video(creds, file_id: str, dest_path: Path):
    print(f"[CartoonUploader] ⬇️  Downloading {dest_path.name} via Drive API v3...", flush=True)
    drive = build("drive", "v3", credentials=creds)
    request = drive.files().get_media(fileId=file_id)
    fh = io.FileIO(str(dest_path), "wb")
    downloader = MediaIoBaseDownload(fh, request, chunksize=10 * 1024 * 1024)  # 10MB chunks
    done = False
    while not done:
        status, done = downloader.next_chunk()
        if status:
            print(f"[CartoonUploader]   Download {int(status.progress() * 100)}%", flush=True)
    fh.close()
    size_mb = dest_path.stat().st_size / (1024 * 1024)
    print(f"[CartoonUploader] ✅ Downloaded {size_mb:.1f} MB → {dest_path}", flush=True)

# ─── YOUTUBE UPLOAD ───────────────────────────────────────────────────────────
def format_clean_title(filename: str) -> str:
    stem = Path(filename).stem
    stem = stem.replace("-", " ").replace("_", " ").strip()
    words = stem.split()
    clean_words = []
    for w in words:
        if w.lower() == "hindi":
            clean_words.append("(Hindi)")
        else:
            clean_words.append(w.capitalize())
    return " ".join(clean_words) + " #shorts #animation"

def upload_to_youtube(creds, local_path: Path, file_name: str) -> str:
    yt   = build("youtube", "v3", credentials=creds)
    title = format_clean_title(file_name)
    description = (
        f"{title}\n\n"
        "Roz naye animated shorts ke liye subscribe karein! 🎬\n\n"
        "#shorts #animation #animatedstories #viral #cartoon #history #hindi"
    )
    tags = ["shorts", "animation", "cartoon", "story", "animated short", "history", "hindi", "toon"]

    body = {
        "snippet": {
            "title":       title[:100],
            "description": description,
            "tags":        tags,
            "categoryId":  "1",   # Film & Animation
        },
        "status": {
            "privacyStatus":          "public",
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(local_path), mimetype="video/mp4", resumable=True)
    req   = yt.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = req.next_chunk()
        if status:
            print(f"[CartoonUploader] ⬆️  YouTube upload: {int(status.progress() * 100)}%", flush=True)

    video_id = response.get("id")
    print(f"[CartoonUploader] ✅ YouTube upload SUCCESS → https://youtube.com/shorts/{video_id}", flush=True)
    return video_id

# ─── META: FACEBOOK + INSTAGRAM ──────────────────────────────────────────────
def publish_to_meta(local_path: Path, title: str):
    """Publish to Facebook Reels and Instagram Reels via Graph API."""
    access_token = os.environ.get("META_PAGE_TOKEN")
    page_id      = os.environ.get("FB_PAGE_ID", "1268457389686940")
    ig_user_id   = os.environ.get("IG_USER_ID", "17841417559445496")

    if not access_token:
        print("[Meta] ⚠️  META_PAGE_TOKEN not set — skipping Facebook/Instagram.", flush=True)
        return

    caption = (
        f"{title}\n\nRoz naye animated shorts! Subscribe karein 🎬\n"
        "#shorts #animation #cartoon #history #hindi #reels"
    )
    video_path = local_path
    file_size  = video_path.stat().st_size

    # ── FACEBOOK REEL ───────────────────────────────────────────────────────
    try:
        print(f"\n[Meta] 📤 Starting Facebook Reel upload ({file_size/(1024*1024):.1f} MB)...", flush=True)
        # Phase 1: Start
        import urllib.request, urllib.parse
        start_url = f"https://graph.facebook.com/v19.0/{page_id}/video_reels"
        payload1  = json.dumps({"upload_phase": "start", "access_token": access_token}).encode()
        req1 = urllib.request.Request(start_url, data=payload1, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req1, timeout=30) as resp:
            r1       = json.loads(resp.read())
            video_id = r1.get("video_id")
            upl_url  = r1.get("upload_url")
        print(f"[Meta] ✅ FB Phase 1 OK — video_id: {video_id}", flush=True)

        # Phase 2: Upload bytes
        with open(video_path, "rb") as f:
            vbytes = f.read()
        req2 = urllib.request.Request(
            upl_url, data=vbytes,
            headers={"Authorization": f"OAuth {access_token}", "offset": "0", "file_size": str(file_size)}
        )
        with urllib.request.urlopen(req2, timeout=180) as resp:
            print("[Meta] ✅ FB Phase 2 OK — bytes transferred.", flush=True)

        # Phase 3: Publish
        payload3 = json.dumps({
            "upload_phase": "finish",
            "access_token": access_token,
            "video_id": video_id,
            "video_state": "PUBLISHED",
            "description": caption
        }).encode()
        req3 = urllib.request.Request(start_url, data=payload3, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req3, timeout=30) as resp:
            r3 = json.loads(resp.read())
        fb_url = f"https://www.facebook.com/reel/{video_id}"
        print(f"[Meta] 🎉 FACEBOOK REEL LIVE → {fb_url}", flush=True)

    except Exception as e:
        print(f"[Meta] ⚠️  Facebook upload error: {e}", flush=True)

    # ── INSTAGRAM REEL ──────────────────────────────────────────────────────
    try:
        print(f"\n[Meta] 📤 Starting Instagram Reel upload...", flush=True)
        ig_init_url = f"https://graph.facebook.com/v19.0/{ig_user_id}/media"
        ig_payload  = urllib.parse.urlencode({
            "media_type": "REELS", "upload_type": "resumable",
            "caption": caption, "access_token": access_token
        }).encode()
        req_ig1 = urllib.request.Request(ig_init_url, data=ig_payload)
        with urllib.request.urlopen(req_ig1, timeout=30) as resp:
            ig1 = json.loads(resp.read())
            container_id = ig1.get("id")
            ig_upl_url   = ig1.get("uri")
        print(f"[Meta] ✅ IG Step 1 OK — container_id: {container_id}", flush=True)

        req_ig2 = urllib.request.Request(
            ig_upl_url, data=vbytes,
            headers={"Authorization": f"OAuth {access_token}", "offset": "0", "file_size": str(file_size)}
        )
        with urllib.request.urlopen(req_ig2, timeout=180) as resp:
            print("[Meta] ✅ IG Step 2 OK — bytes sent.", flush=True)

        # Wait for processing
        import time
        for _ in range(20):
            time.sleep(5)
            st_url = f"https://graph.facebook.com/v19.0/{container_id}?fields=status_code&access_token={access_token}"
            with urllib.request.urlopen(st_url, timeout=15) as resp:
                st = json.loads(resp.read())
                code = st.get("status_code")
            print(f"[Meta] IG Processing: {code}", flush=True)
            if code == "FINISHED":
                break
            elif code == "ERROR":
                raise RuntimeError("Instagram processing ERROR")

        pub_url     = f"https://graph.facebook.com/v19.0/{ig_user_id}/media_publish"
        pub_payload = urllib.parse.urlencode({"creation_id": container_id, "access_token": access_token}).encode()
        req_pub = urllib.request.Request(pub_url, data=pub_payload)
        with urllib.request.urlopen(req_pub, timeout=30) as resp:
            pub_res = json.loads(resp.read())
        print(f"[Meta] 🎉 INSTAGRAM REEL LIVE — Media ID: {pub_res.get('id')}", flush=True)

    except Exception as e:
        print(f"[Meta] ⚠️  Instagram upload error: {e}", flush=True)

# ─── MAIN ─────────────────────────────────────────────────────────────────────
def main():
    print("=" * 70)
    print("  DAILY CARTOON SHORTS — GOOGLE DRIVE → YOUTUBE + META UPLOADER")
    print("=" * 70)

    creds = get_credentials()
    if not creds:
        sys.exit(1)

    history             = load_history()
    uploaded_ids        = {h.get("drive_file_id") for h in history}
    uploaded_names      = {h.get("file_name") for h in history}

    files = list_cartoon_videos(creds)
    if not files:
        print("[CartoonUploader] ❌ No cartoon videos found in Drive folder. Check folder ID or sharing.", flush=True)
        sys.exit(0)

    # Filter out already-uploaded
    pending = [f for f in files if f["id"] not in uploaded_ids and f["name"] not in uploaded_names]
    if not pending:
        print("[CartoonUploader] ✅ All videos already uploaded! Nothing new today.", flush=True)
        sys.exit(0)

    # Pick oldest pending (first in line)
    target    = pending[0]
    file_id   = target["id"]
    file_name = target["name"]
    print(f"\n[CartoonUploader] 🎬 Selected: {file_name} (ID: {file_id})", flush=True)

    local_path = Path("cartoon_build") / file_name
    local_path.parent.mkdir(parents=True, exist_ok=True)

    download_video(creds, file_id, local_path)

    video_id = upload_to_youtube(creds, local_path, file_name)

    record_history(file_id, file_name, video_id)
    print(f"[CartoonUploader] 📝 History recorded.", flush=True)

    # Meta publish (Facebook + Instagram) — non-blocking
    clean_title = format_clean_title(file_name)
    publish_to_meta(local_path, clean_title)

    print("\n" + "=" * 70)
    print(f"  🎉 PIPELINE COMPLETE!")
    print(f"  YouTube Short  : https://youtube.com/shorts/{video_id}")
    print("=" * 70)

if __name__ == "__main__":
    main()
