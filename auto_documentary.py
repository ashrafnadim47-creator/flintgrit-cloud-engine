#!/usr/bin/env python3
"""
=============================================================================
DAILY AI GEEK DOCUMENTARY FAST DRIVE -> YOUTUBE UPLOADER
Gemini generates voiceover and renders final_documentary.mp4 directly
into Google Drive (1KfsTib0zr1vRYJc_xEXjNod8hyReCa0e).
GitHub Actions acts primarily as a fast uploader (~30-60s).
Handles >45MB files via direct Drive API v3 chunked download.
=============================================================================
"""

import os
import sys
import json
import base64
import datetime
from pathlib import Path
import requests
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
import io

BRIDGE_URL = os.environ.get("DRIVE_BRIDGE_URL", "")
BRIDGE_SECRET = os.environ.get("DRIVE_BRIDGE_SECRET", "")
DRIVE_FOLDER_ID = os.environ.get("DOC_DRIVE_FOLDER_ID", "1KfsTib0zr1vRYJc_xEXjNod8hyReCa0e")
WORKDIR = Path("doc_build")
HISTORY_FILE = Path("history_documentary.json")


def load_doc_history():
    if HISTORY_FILE.exists():
        try:
            return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def record_doc_history(vid_id: str, title: str, filename: str):
    history = load_doc_history()
    history.append({
        "video_id": vid_id,
        "title": title,
        "file_name": filename,
        "uploaded_at": str(datetime.datetime.now(datetime.timezone.utc))
    })
    HISTORY_FILE.write_text(json.dumps(history[-50:], indent=2), encoding="utf-8")


def bridge_params(extra=None):
    params = dict(extra or {})
    if BRIDGE_SECRET:
        params["secret"] = BRIDGE_SECRET
    return params


def get_drive_service():
    client_id = (
        os.environ.get("CHRONICLE_CLIENT_ID")
        or os.environ.get("YT_CLIENT_ID_DOC")
        or os.environ.get("YT_CLIENT_ID")
    )
    client_secret = (
        os.environ.get("CHRONICLE_CLIENT_SECRET")
        or os.environ.get("YT_CLIENT_SECRET_DOC")
        or os.environ.get("YT_CLIENT_SECRET")
    )
    refresh_token = (
        os.environ.get("DRIVE_REFRESH_TOKEN")
        or os.environ.get("CHRONICLE_REFRESH_TOKEN")
        or os.environ.get("YT_REFRESH_TOKEN_DOC")
        or os.environ.get("YT_REFRESH_TOKEN")
    )
    if not (client_id and client_secret and refresh_token):
        return None

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=["https://www.googleapis.com/auth/drive"],
    )
    return build("drive", "v3", credentials=creds)


def get_youtube_service():
    client_id = (
        os.environ.get("CHRONICLE_CLIENT_ID")
        or os.environ.get("YT_CLIENT_ID_DOC")
        or os.environ.get("YT_CLIENT_ID")
    )
    client_secret = (
        os.environ.get("CHRONICLE_CLIENT_SECRET")
        or os.environ.get("YT_CLIENT_SECRET_DOC")
        or os.environ.get("YT_CLIENT_SECRET")
    )
    refresh_token = (
        os.environ.get("CHRONICLE_REFRESH_TOKEN")
        or os.environ.get("YT_REFRESH_TOKEN_DOC")
        or os.environ.get("YT_REFRESH_TOKEN")
    )
    if not (client_id and client_secret and refresh_token):
        print("[AutoDoc] YouTube credentials missing.", flush=True)
        return None

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    return build("youtube", "v3", credentials=creds)


def list_drive_files():
    if not BRIDGE_URL:
        print("[AutoDoc] Error: DRIVE_BRIDGE_URL is not set.", flush=True)
        return []
    try:
        resp = requests.get(
            BRIDGE_URL,
            params=bridge_params({"action": "list", "folderId": DRIVE_FOLDER_ID}),
            timeout=60
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("files", [])
    except Exception as e:
        print(f"[AutoDoc] Error listing Drive files: {e}", flush=True)
        return []


def download_file_direct_drive(file_id: str, dest: Path) -> bool:
    drive = get_drive_service()
    if not drive:
        print("[AutoDoc] Drive API v3 service not available; trying fallback.", flush=True)
        return False
    try:
        print(f"[AutoDoc] Downloading via Drive API v3 (File ID: {file_id})...", flush=True)
        request = drive.files().get_media(fileId=file_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "wb") as f:
            downloader = MediaIoBaseDownload(f, request, chunksize=10 * 1024 * 1024)
            done = False
            while not done:
                status, done = downloader.next_chunk()
                if status:
                    print(f"[AutoDoc] Download progress: {int(status.progress() * 100)}%", flush=True)
        print(f"[AutoDoc] Successfully downloaded: {dest.name} ({dest.stat().st_size} bytes)", flush=True)
        return True
    except Exception as e:
        print(f"[AutoDoc] Drive API direct download failed: {e}", flush=True)
        return False


def download_file_bridge(name: str, file_id: str, dest: Path, size_bytes: int = 0) -> bool:
    # Important: Apps Script Utilities.base64Encode hits ~50MB limit. If >45MB, use direct Drive API
    if size_bytes > 45 * 1024 * 1024 or not BRIDGE_URL:
        if download_file_direct_drive(file_id, dest):
            return True

    # Try Apps Script get_base64
    try:
        resp = requests.get(
            BRIDGE_URL,
            params=bridge_params({"action": "get_base64", "name": name, "id": file_id}),
            timeout=180,
        )
        resp.raise_for_status()
        payload = resp.json()
        b64 = payload.get("base64")
        if b64:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(base64.b64decode(b64))
            print(f"[AutoDoc] Downloaded via Bridge: {name} ({dest.stat().st_size} bytes)", flush=True)
            return True
    except Exception as e:
        print(f"[AutoDoc] Bridge download error for {name}: {e}", flush=True)

    # Fallback to direct Drive API
    return download_file_direct_drive(file_id, dest)


def rename_drive_file(file_id: str, new_name: str) -> bool:
    # Try direct Drive API first
    drive = get_drive_service()
    if drive:
        try:
            drive.files().update(fileId=file_id, body={"name": new_name}).execute()
            print(f"[AutoDoc] Renamed file via Drive API: {new_name}", flush=True)
            return True
        except Exception as e:
            print(f"[AutoDoc] Drive API rename warning: {e}", flush=True)

    # Fallback to Apps Script Bridge
    if BRIDGE_URL:
        try:
            payload = {
                "action": "rename_file",
                "fileId": file_id,
                "newName": new_name,
            }
            if BRIDGE_SECRET:
                payload["secret"] = BRIDGE_SECRET
            r = requests.post(BRIDGE_URL, json=payload, timeout=60)
            if r.ok:
                print(f"[AutoDoc] Renamed file via Bridge: {new_name}", flush=True)
                return True
        except Exception as e:
            print(f"[AutoDoc] Bridge rename error: {e}", flush=True)
    return False


def upload_to_youtube(video_path: Path, meta: dict) -> str:
    youtube = get_youtube_service()
    if not youtube:
        return ""

    title = meta.get("title", "AI Documentary")
    description = meta.get("description", "Daily in-depth documentary.\n\nSubscribe for daily deep dives.")
    tags = meta.get("tags", ["documentary", "history", "geopolitics", "investigation"])
    privacy_status = meta.get("privacyStatus", "public")

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags,
            "categoryId": meta.get("categoryId", "27"),  # Education
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=10 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"[AutoDoc] YouTube upload: {int(status.progress() * 100)}%", flush=True)

    vid_id = response.get("id")
    print(f"[AutoDoc] SUCCESS! Uploaded video ID: {vid_id} -> https://youtube.com/watch?v={vid_id}", flush=True)
    return vid_id


def cross_post_meta(video_path: Path, meta: dict):
    token = os.environ.get("META_ACCESS_TOKEN") or os.environ.get("META_PAGE_TOKEN")
    if not token:
        return
    ig_id = os.environ.get("INSTAGRAM_ACCOUNT_ID") or os.environ.get("IG_USER_ID", "")
    fb_id = os.environ.get("FACEBOOK_PAGE_ID") or os.environ.get("FB_PAGE_ID", "")
    caption = f"{meta.get('title', 'Documentary')}\n\n{' '.join(['#' + t for t in meta.get('tags', ['Documentary', 'History'])])}"

    try:
        from meta_reels_publisher import publish_facebook_reel, publish_instagram_reel
        if fb_id:
            print(f"[Facebook Reels] Publishing to Page {fb_id}...", flush=True)
            publish_facebook_reel(str(video_path), caption=caption, page_id=fb_id, access_token=token)
        if ig_id:
            print(f"[Instagram Reels] Publishing to Instagram {ig_id}...", flush=True)
            publish_instagram_reel(str(video_path), caption=caption, ig_user_id=ig_id, access_token=token)
    except Exception as e:
        print(f"[Meta Cross-Post Notice]: {e}", flush=True)


def main():
    print("=== DAILY AI GEEK DOCUMENTARY FAST DRIVE -> YOUTUBE UPLOADER ===", flush=True)
    WORKDIR.mkdir(parents=True, exist_ok=True)

    files = list_drive_files()
    print(f"[AutoDoc] Total files in folder ({DRIVE_FOLDER_ID}): {len(files)}", flush=True)

    # Find active documentary MP4: prefers latest YYYY-MM-DD_*.mp4, or final_documentary.mp4
    doc_file = None
    meta_file = None
    dated_mp4s = []
    
    for f in files:
        name = f.get("name", "")
        if name.startswith("archive_") or name.startswith("temp_"):
            continue
        # Check for YYYY-MM-DD_*.mp4 pattern
        import re
        if re.match(r'^\d{4}-\d{2}-\d{2}_.*\.mp4$', name, re.IGNORECASE):
            dated_mp4s.append(f)
        elif name in ("final_documentary.mp4", "final.mp4") or (name.endswith(".mp4") and "documentary" in name.lower()):
            if not doc_file:
                doc_file = f
        elif name in ("metadata.json", "youtube_meta.json"):
            meta_file = f

    # If dated MP4s exist, sort to pick the newest one
    if dated_mp4s:
        dated_mp4s.sort(key=lambda x: x.get("name", ""), reverse=True)
        doc_file = dated_mp4s[0]
        print(f"[AutoDoc] Picked latest dated MP4: {doc_file.get('name')}", flush=True)

    if not doc_file:
        print("[AutoDoc] No active unarchived documentary MP4 (neither YYYY-MM-DD_*.mp4 nor final_documentary.mp4) found. Exiting cleanly.", flush=True)
        return

    doc_file_id = doc_file["id"]
    doc_file_name = doc_file["name"]
    doc_file_size = int(doc_file.get("size") or 0)
    print(f"[AutoDoc] Found active documentary video: {doc_file_name} (ID: {doc_file_id}, Size: {doc_file_size} bytes)", flush=True)

    # 1. Download metadata.json
    meta = {}
    if meta_file:
        meta_local = WORKDIR / "metadata.json"
        if download_file_bridge(meta_file["name"], meta_file["id"], meta_local, int(meta_file.get("size") or 0)):
            try:
                meta = json.loads(meta_local.read_text(encoding="utf-8"))
            except Exception:
                pass

    # 2. Download final_documentary.mp4
    video_local = WORKDIR / "final_documentary.mp4"
    if not download_file_bridge(doc_file_name, doc_file_id, video_local, doc_file_size):
        print("[AutoDoc] Failed to download video file. Exiting.", flush=True)
        return

    # 3. Upload to YouTube as public
    vid_id = upload_to_youtube(video_local, meta)

    # 4. Optional Meta Cross-Post
    if vid_id:
        cross_post_meta(video_local, meta)

        # 5. Archive final_documentary.mp4 so it's not re-uploaded
        today_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
        archived_name = f"archive_{today_str}_{doc_file_name}"
        rename_drive_file(doc_file_id, archived_name)

        # Record in history
        record_doc_history(vid_id, meta.get("title", doc_file_name), doc_file_name)
        print(f"[AutoDoc] Completed! Video archived as: {archived_name}", flush=True)


if __name__ == "__main__":
    main()
