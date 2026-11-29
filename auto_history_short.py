#!/usr/bin/env python3
"""
=============================================================================
HISTORY SHORTS FAST DRIVE -> YOUTUBE UPLOADER
Gemini now generates voiceover.mp3 and renders final_short.mp4 directly
into Google Drive. GitHub Actions acts primarily as a fast uploader (~30s).
=============================================================================
"""

import os
import sys
import json
import base64
import requests
from pathlib import Path
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

BRIDGE_URL = os.environ.get("DRIVE_BRIDGE_URL", "")
BRIDGE_SECRET = os.environ.get("DRIVE_BRIDGE_SECRET", "")
BUILD_DIR = Path("history_build")


def bridge_params(extra=None):
    params = dict(extra or {})
    if BRIDGE_SECRET:
        params["secret"] = BRIDGE_SECRET
    return params


def list_history_folders():
    if not BRIDGE_URL:
        print("[HistoryShorts] Error: DRIVE_BRIDGE_URL is not set.", flush=True)
        return []
    try:
        r = requests.get(
            BRIDGE_URL,
            params=bridge_params({"action": "list_folders"}),
            timeout=60,
        )
        r.raise_for_status()
        data = r.json()
        return data.get("folders", [])
    except Exception as e:
        print(f"[HistoryShorts] Error querying list_folders: {e}", flush=True)
        return []


def download_base64_file(folder_id: str, filename: str, dest_path: Path) -> bool:
    if not BRIDGE_URL:
        return False
    try:
        r = requests.get(
            BRIDGE_URL,
            params=bridge_params({
                "action": "get_base64",
                "folderId": folder_id,
                "name": filename,
            }),
            timeout=180,
        )
        r.raise_for_status()
        res = r.json()
        b64 = res.get("base64")
        if b64:
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            dest_path.write_bytes(base64.b64decode(b64))
            print(f"[HistoryShorts] Downloaded {filename} ({dest_path.stat().st_size} bytes)", flush=True)
            return True
        else:
            print(f"[HistoryShorts] Notice: No base64 data for {filename}: {res.get('error', 'empty')}", flush=True)
            return False
    except Exception as e:
        print(f"[HistoryShorts] Error downloading {filename}: {e}", flush=True)
        return False


def rename_drive_folder(folder_id: str, new_name: str) -> bool:
    if not BRIDGE_URL:
        return False
    try:
        payload = {
            "action": "rename_folder",
            "folderId": folder_id,
            "newName": new_name,
        }
        if BRIDGE_SECRET:
            payload["secret"] = BRIDGE_SECRET
        r = requests.post(BRIDGE_URL, json=payload, timeout=60)
        r.raise_for_status()
        print(f"[HistoryShorts] Folder renamed to: {new_name}", flush=True)
        return True
    except Exception as e:
        print(f"[HistoryShorts] Error renaming folder {folder_id} -> {new_name}: {e}", flush=True)
        return False


def get_youtube_service():
    client_id = (
        os.environ.get("CHRONICLE_CLIENT_ID")
        or os.environ.get("YT_CLIENT_ID")
        or os.environ.get("YOUTUBE_CLIENT_ID")
    )
    client_secret = (
        os.environ.get("CHRONICLE_CLIENT_SECRET")
        or os.environ.get("YT_CLIENT_SECRET")
        or os.environ.get("YOUTUBE_CLIENT_SECRET")
    )
    refresh_token = (
        os.environ.get("CHRONICLE_REFRESH_TOKEN")
        or os.environ.get("YT_REFRESH_TOKEN")
        or os.environ.get("YOUTUBE_REFRESH_TOKEN")
    )
    if not (client_id and client_secret and refresh_token):
        print("[HistoryShorts] YouTube API secrets missing; skipping YouTube upload.", flush=True)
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


def upload_short_to_youtube(video_path: Path, meta: dict, topic_title: str) -> str:
    youtube = get_youtube_service()
    if not youtube:
        return ""

    title = meta.get("title") or f"{topic_title} #shorts #history"
    description = (
        meta.get("description")
        or f"Historical Animated Short: {topic_title}.\n\nSubscribe for daily animated history stories.\n\n#shorts #history #animation"
    )
    tags = meta.get("tags") or ["history", "shorts", "animation", "documentary"]
    privacy_status = meta.get("privacyStatus", "public")

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags,
            "categoryId": "27",  # Education
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"[HistoryShorts] Upload progress: {int(status.progress() * 100)}%", flush=True)

    video_id = response.get("id")
    yt_url = f"https://youtube.com/shorts/{video_id}"
    print(f"[HistoryShorts] SUCCESS! Video is live: {yt_url}", flush=True)
    return yt_url


def cross_post_meta_reels(video_path: Path, meta: dict, topic_title: str):
    token = os.environ.get("META_ACCESS_TOKEN") or os.environ.get("META_PAGE_TOKEN")
    if not token:
        return
    ig_id = os.environ.get("INSTAGRAM_ACCOUNT_ID") or os.environ.get("IG_USER_ID", "")
    fb_id = os.environ.get("FACEBOOK_PAGE_ID") or os.environ.get("FB_PAGE_ID", "")
    caption = f"{meta.get('title', topic_title)}\n\n{' '.join(['#' + t for t in meta.get('tags', ['Shorts', 'History'])])}"

    try:
        from meta_reels_publisher import publish_facebook_reel, publish_instagram_reel
        if fb_id:
            print(f"[Facebook Reels] Cross-posting Reel to Page {fb_id}...", flush=True)
            publish_facebook_reel(str(video_path), caption=caption, page_id=fb_id, access_token=token)
        if ig_id:
            print(f"[Instagram Reels] Cross-posting Reel to Instagram {ig_id}...", flush=True)
            publish_instagram_reel(str(video_path), caption=caption, ig_user_id=ig_id, access_token=token)
    except Exception as e:
        print(f"[Meta Cross-Post Notice]: {e}", flush=True)


def main():
    print("=== HISTORY SHORTS DRIVE -> YOUTUBE FAST UPLOADER ===", flush=True)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    folders = list_history_folders()
    print(f"[HistoryShorts] Retrieved {len(folders)} folders from Drive Bridge.", flush=True)

    target_folder = None
    for f in folders:
        name = f.get("name", "")
        # Filter out already uploaded or old folders
        if name.startswith("[UPLOADED]") or name.startswith("_OLD_"):
            continue

        files = f.get("files", [])
        # Check if folder has both final_short.mp4 and youtube_meta.json
        has_mp4 = any(x.get("name") == "final_short.mp4" for x in files)
        has_meta = any(x.get("name") in ("youtube_meta.json", "metadata.json") for x in files)

        if has_mp4:
            target_folder = f
            print(f"[HistoryShorts] Found ready target folder: {name} (ID: {f.get('id')})", flush=True)
            break

    if not target_folder:
        print("[HistoryShorts] No pending folder with final_short.mp4 found. Clean exit.", flush=True)
        return

    folder_id = target_folder["id"]
    folder_name = target_folder["name"]

    # 1. Download final_short.mp4
    video_path = BUILD_DIR / "final_short.mp4"
    if not download_base64_file(folder_id, "final_short.mp4", video_path):
        print(f"[HistoryShorts] Failed to download final_short.mp4 from {folder_name}. Exiting.", flush=True)
        return

    # 2. Download youtube_meta.json or metadata.json
    meta = {}
    meta_path = BUILD_DIR / "youtube_meta.json"
    if download_base64_file(folder_id, "youtube_meta.json", meta_path):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    elif download_base64_file(folder_id, "metadata.json", meta_path):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    topic_title = folder_name.split("_", 1)[-1].replace("-", " ").replace("_", " ").strip()

    # 3. Upload to YouTube
    yt_url = upload_short_to_youtube(video_path, meta, topic_title)

    # 4. Optional Meta Cross-Post
    if yt_url:
        cross_post_meta_reels(video_path, meta, topic_title)

        # 5. Rename Drive folder with [UPLOADED] prefix
        new_folder_name = f"[UPLOADED] {folder_name}"
        rename_drive_folder(folder_id, new_folder_name)
        print(f"[HistoryShorts] Finished pipeline for: {new_folder_name}", flush=True)


if __name__ == "__main__":
    main()
