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
import re
import urllib.request
from pathlib import Path
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

BRIDGE_URL = os.environ.get("DRIVE_BRIDGE_URL", "")
BRIDGE_SECRET = os.environ.get("DRIVE_BRIDGE_SECRET", "")
HISTORY_FOLDER_ID = os.environ.get("HISTORY_FOLDER_ID", "1eOtvG_1ZyAHBi3Td8g0sgZHGKzTBoQ01")
HISTORY_JSON = Path("history_shorts_uploaded.json")
BUILD_DIR = Path("history_build")


def load_uploaded_history() -> list:
    if HISTORY_JSON.exists():
        try:
            return json.loads(HISTORY_JSON.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def save_uploaded_history(folder_id: str, folder_name: str, yt_url: str):
    hist = load_uploaded_history()
    hist.append({"folder_id": folder_id, "folder_name": folder_name, "yt_url": yt_url})
    HISTORY_JSON.write_text(json.dumps(hist[-100:], indent=2), encoding="utf-8")


def scrape_drive_folder_items(folder_id: str) -> list:
    fid = folder_id
    items, seen = [], set()
    # Primary: embeddedfolderview lists ALL items (bypasses ~50-item cap on /drive/folders/)
    try:
        emb_url = f"https://drive.google.com/embeddedfolderview?id={fid}#list"
        req = urllib.request.Request(emb_url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        emb_html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
        for m in re.finditer(
            r'href="https://(?:drive|docs)\.google\.com/(?:drive/folders/|[^"]*/d/)([a-zA-Z0-9_-]{15,})[^"]*"[^>]*>.*?<div class="flip-entry-title">([^<]+)</div>',
            emb_html,
            re.S,
        ):
            item_id, name = m.group(1), m.group(2).strip()
            if item_id not in seen:
                seen.add(item_id)
                items.append({"id": item_id, "name": name})
    except Exception:
        pass
    if items:
        return items
    # Fallback: standard folder HTML
    url = f"https://drive.google.com/drive/folders/{fid}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    for m in re.finditer(r'aria-label="([^"]+)"', html):
        name = m.group(1).strip()
        snippet = html[m.start():m.start() + 700]
        m_id = re.search(r'data-id="([a-zA-Z0-9_-]{15,})"', snippet)
        if m_id and m_id.group(1) not in seen:
            seen.add(m_id.group(1))
            items.append({"id": m_id.group(1), "name": name})
    return items


def download_drive_file_direct(file_id: str, dest_path: Path) -> bool:
    try:
        url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(req, timeout=120) as resp, open(dest_path, "wb") as out:
            out.write(resp.read())
        return dest_path.exists() and dest_path.stat().st_size > 1024
    except Exception as e:
        print(f"[HistoryShorts] Direct download failed ({file_id}): {e}", flush=True)
        return False


def list_public_history_folders() -> list:
    uploaded_ids = {h.get("folder_id") for h in load_uploaded_history()}
    top_items = scrape_drive_folder_items(HISTORY_FOLDER_ID)
    folders = []
    for item in top_items:
        name = item["name"]
        fid = item["id"]
        if fid in uploaded_ids or name.startswith("[UPLOADED]") or name.startswith("_OLD_"):
            continue
        if re.match(r"20\d{2}-\d{2}-\d{2}", name):
            try:
                sub_items = scrape_drive_folder_items(fid)
                folders.append({"id": fid, "name": name, "files": sub_items, "direct": True})
            except Exception:
                pass
    folders.sort(key=lambda x: x.get("name", ""), reverse=True)
    return folders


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
        scopes=[
            "https://www.googleapis.com/auth/youtube",
            "https://www.googleapis.com/auth/youtube.upload",
        ],
    )
    return build("youtube", "v3", credentials=creds)


def upload_short_to_youtube(video_path: Path, meta: dict, topic_title: str) -> str:
    youtube = get_youtube_service()
    if not youtube:
        return ""

    raw_title = (meta.get("title") or "").strip()
    raw_desc = (meta.get("description") or "").strip()
    if raw_desc and ("Video Assets" in raw_desc or "\nTitle\n" in raw_desc):
        m_t = re.search(r'(?:^|\n)Title\s*\n+([^\n]+)', raw_desc)
        if m_t and (not raw_title or raw_title.lower().startswith("youtube short:")):
            raw_title = m_t.group(1).strip()
        m_d = re.search(r'(?:^|\n)Description\s*\n+([\s\S]+)$', raw_desc)
        if m_d:
            raw_desc = m_d.group(1).strip()
    title = raw_title or f"{topic_title} #shorts #history"
    description = (
        raw_desc
        or f"Historical Animated Short: {topic_title}.\n\nSubscribe for daily animated history stories.\n\n#shorts #history #animation"
    )
    tags = meta.get("tags") or ["history", "shorts", "animation", "documentary"]
    upload_mode = os.environ.get("UPLOAD_MODE", "auto").strip().lower()
    if upload_mode == "upload_unlisted":
        privacy_status = "unlisted"
    else:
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
            "containsSyntheticMedia": True,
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


def publish_pending_unlisted():
    youtube = get_youtube_service()
    if not youtube:
        print("[HistoryShorts] YouTube service unavailable for make_public.", flush=True)
        return
    vid_ids = []
    try:
        ch_res = youtube.channels().list(part="contentDetails", mine=True).execute()
        items = ch_res.get("items", [])
        if not items:
            print("[HistoryShorts] No channel found.", flush=True)
            return
        uploads_pl = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        pl_res = youtube.playlistItems().list(part="contentDetails", playlistId=uploads_pl, maxResults=10).execute()
        vid_ids = [it["contentDetails"]["videoId"] for it in pl_res.get("items", [])]
    except Exception as e:
        print(f"[HistoryShorts] channels.list unavailable ({e}); falling back to history_shorts_uploaded.json", flush=True)
        try:
            hist = json.loads(HISTORY_JSON.read_text(encoding="utf-8"))
            for row in hist[-5:]:
                u = str(row.get("yt_url", ""))
                if "/shorts/" in u:
                    vid_ids.append(u.split("/shorts/")[-1].split("?")[0].strip())
                elif "v=" in u:
                    vid_ids.append(u.split("v=")[-1].split("&")[0].strip())
        except Exception as he:
            print(f"[HistoryShorts] Could not read history fallback: {he}", flush=True)
            return
    if not vid_ids:
        print("[HistoryShorts] No recent videos found.", flush=True)
        return
    try:
        vids_res = youtube.videos().list(part="status,snippet", id=",".join(vid_ids)).execute()
    except Exception as e:
        print(f"[HistoryShorts] videos.list unavailable (upload-only token scope): {e}", flush=True)
        print("[HistoryShorts] Note: regenerate YT_REFRESH_TOKEN with https://www.googleapis.com/auth/youtube scope to enable make_public.", flush=True)
        return
    published = 0
    for v in vids_res.get("items", []):
        if v.get("status", {}).get("privacyStatus") == "unlisted":
            vid = v["id"]
            title = v.get("snippet", {}).get("title", vid)
            youtube.videos().update(part="status", body={"id": vid, "status": {"privacyStatus": "public"}}).execute()
            print(f"[HistoryShorts] Made PUBLIC: {title} ({vid})", flush=True)
            published += 1
    if published == 0:
        print("[HistoryShorts] No unlisted videos found to publish.", flush=True)

def main():
    if os.environ.get("UPLOAD_MODE", "auto").strip().lower() == "make_public":
        print("=== HISTORY SHORTS: MAKE_PUBLIC MODE ===", flush=True)
        publish_pending_unlisted()
        return
    print("=== HISTORY SHORTS DRIVE -> YOUTUBE FAST UPLOADER ===", flush=True)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    folders = list_history_folders()
    print(f"[HistoryShorts] Retrieved {len(folders)} folders from Drive Bridge.", flush=True)
    if not folders:
        print(f"[HistoryShorts] Drive Bridge returned 0 folders; scanning public Drive {HISTORY_FOLDER_ID}...", flush=True)
        folders = list_public_history_folders()
        print(f"[HistoryShorts] Retrieved {len(folders)} folders via direct Drive scan.", flush=True)

    target_folder = None
    for f in folders:
        name = f.get("name", "")
        if name.startswith("[UPLOADED]") or name.startswith("_OLD_"):
            continue
        files = f.get("files", [])
        if any("uploaded.txt" in x.get("name", "").lower() for x in files):
            continue
        mp4_file = next((x for x in files if ".mp4" in x.get("name", "").lower()), None)
        if mp4_file:
            target_folder = f
            print(f"[HistoryShorts] Found ready target folder: {name} (ID: {f.get('id')})", flush=True)
            break

    if not target_folder:
        print("[HistoryShorts] No pending folder with final_short.mp4 found. Clean exit.", flush=True)
        return

    folder_id = target_folder["id"]
    folder_name = target_folder["name"]
    is_direct = bool(target_folder.get("direct"))
    files_list = target_folder.get("files", [])

    # 1. Download final_short.mp4
    video_path = BUILD_DIR / "final_short.mp4"
    mp4_entry = next((x for x in files_list if ".mp4" in x.get("name", "").lower()), None)
    ok_vid = download_drive_file_direct(mp4_entry["id"], video_path) if (is_direct and mp4_entry) else download_base64_file(folder_id, "final_short.mp4", video_path)
    if not ok_vid:
        print(f"[HistoryShorts] Failed to download video from {folder_name}. Exiting.", flush=True)
        return

    # 2. Download youtube_meta.json or metadata.json
    meta = {}
    meta_path = BUILD_DIR / "youtube_meta.json"
    meta_entry = next((x for x in files_list if "youtube_meta.json" in x.get("name", "").lower() or "metadata.json" in x.get("name", "").lower()), None)
    if is_direct and meta_entry:
        if download_drive_file_direct(meta_entry["id"], meta_path):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                pass
    elif download_base64_file(folder_id, "youtube_meta.json", meta_path) or download_base64_file(folder_id, "metadata.json", meta_path):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    topic_title = folder_name.split("_", 1)[-1].replace("-", " ").replace("_", " ").strip()

    # 3. Upload to YouTube
    yt_url = upload_short_to_youtube(video_path, meta, topic_title)

    # 4. Optional Meta Cross-Post + Save history
    if yt_url:
        save_uploaded_history(folder_id, folder_name, yt_url)
        cross_post_meta_reels(video_path, meta, topic_title)

        # 5. Rename Drive folder with [UPLOADED] prefix
        new_folder_name = f"[UPLOADED] {folder_name}"
        rename_drive_folder(folder_id, new_folder_name)
        print(f"[HistoryShorts] Finished pipeline for: {new_folder_name}", flush=True)


if __name__ == "__main__":
    main()
