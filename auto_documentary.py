#!/usr/bin/env python3
"""
Documentary_Auto: Lossless Split-Part 1080p Joiner & YouTube Uploader
Reads manifest.json + metadata.json from Google Drive via DRIVE_BRIDGE_URL.
"""
import os
import json
import base64
import subprocess
import requests
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

BRIDGE_URL = os.environ.get("DRIVE_BRIDGE_URL", "").strip()
FOLDER_ID = os.environ.get("DOC_FOLDER_ID", "1KfsTib0zr1vRYJc_xEXjNod8hyReCa0e").strip()
UPLOAD_MODE = os.environ.get("UPLOAD_MODE", "auto").strip().lower()
DOC_STATE_FILE = "history_documentary_unlisted.json"

def bridge_get(params):
    r = requests.get(BRIDGE_URL, params=params, timeout=60)
    r.raise_for_status()
    return r.json()

def download_b64(file_id, out_path):
    res = bridge_get({"action": "get_base64", "id": file_id, "name": out_path})
    if res.get("success") and res.get("base64"):
        with open(out_path, "wb") as f:
            f.write(base64.b64decode(res["base64"]))
        return
    # Direct Drive fallback if Apps Script Web App deployment needs version update
    url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    r = requests.get(url, timeout=120)
    r.raise_for_status()
    if len(r.content) < 500 or b"<!DOCTYPE html>" in r.content[:200]:
        raise RuntimeError(f"Failed to download {file_id} ({out_path}): {res}")
    with open(out_path, "wb") as f:
        f.write(r.content)

def upload_marker(name, text_content):
    b64 = base64.b64encode(text_content.encode("utf-8")).decode("ascii")
    r = requests.post(BRIDGE_URL, json={"action": "upload_file", "name": name, "base64": b64}, timeout=60)
    print("[Doc] Marker upload:", r.text)

def upload_youtube(video_path, meta):
    cid = os.environ.get("YT_CLIENT_ID")
    csec = os.environ.get("YT_CLIENT_SECRET")
    rtok = os.environ.get("YT_REFRESH_TOKEN")
    creds = Credentials(token=None, refresh_token=rtok, token_uri="https://oauth2.googleapis.com/token", client_id=cid, client_secret=csec)
    yt = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {
            "title": meta.get("title", "AI Geek Documentary")[:99],
            "description": meta.get("description", "Automated AI Documentary"),
            "tags": meta.get("tags", ["AI", "Documentary", "Tech"]),
            "categoryId": str(meta.get("categoryId", "28")),
        },
        "status": {
            "privacyStatus": "unlisted" if UPLOAD_MODE == "upload_unlisted" else meta.get("privacyStatus", "public"),
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True,
        },
    }
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True)
    resp = yt.videos().insert(part="snippet,status", body=body, media_body=media).execute()
    vid_id = resp.get("id")
    url = f"https://youtube.com/watch?v={vid_id}"
    print(f"[Doc] UPLOADED ({'UNLISTED' if UPLOAD_MODE == 'upload_unlisted' else 'PUBLIC'}): {url}")
    if UPLOAD_MODE == "upload_unlisted":
        with open(DOC_STATE_FILE, "w", encoding="utf-8") as sf:
            json.dump({"video_id": vid_id, "published": False}, sf)
    if os.path.exists("thumbnail.jpg"):
        try:
            yt.thumbnails().set(videoId=vid_id, media_body=MediaFileUpload("thumbnail.jpg", mimetype="image/jpeg")).execute()
            print("[Doc] Thumbnail attached successfully!")
        except Exception as e:
            print(f"[Doc] Thumbnail skipped: {e}")
    return url

def publish_unlisted_doc():
    if not os.path.exists(DOC_STATE_FILE):
        print("[Doc] No unlisted documentary pending publish.")
        return
    with open(DOC_STATE_FILE, "r", encoding="utf-8") as sf:
        st = json.load(sf)
    if st.get("published") or not st.get("video_id"):
        print("[Doc] Pending documentary already published.")
        return
    creds = Credentials(token=None, refresh_token=os.environ.get("YT_REFRESH_TOKEN"), token_uri="https://oauth2.googleapis.com/token", client_id=os.environ.get("YT_CLIENT_ID"), client_secret=os.environ.get("YT_CLIENT_SECRET"))
    yt = build("youtube", "v3", credentials=creds)
    yt.videos().update(part="status", body={"id": st["video_id"], "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}).execute()
    st["published"] = True
    with open(DOC_STATE_FILE, "w", encoding="utf-8") as sf:
        json.dump(st, sf)
    print(f"[Doc] PUBLISHED PUBLIC: https://youtube.com/watch?v={st['video_id']}")

def main():
    if UPLOAD_MODE == "make_public":
        publish_unlisted_doc()
        return
    if not BRIDGE_URL:
        raise RuntimeError("DRIVE_BRIDGE_URL secret is missing.")

    listing = bridge_get({"action": "list", "folderId": FOLDER_ID})
    files = {f["name"]: f["id"] for f in listing.get("files", [])}

    if "manifest.json" not in files:
        print("[Doc] No manifest.json found in Documentary_Auto. Exiting cleanly.")
        return

    download_b64(files["manifest.json"], "manifest.json")
    with open("manifest.json", "r", encoding="utf-8") as f:
        manifest = json.load(f)

    slug = (manifest.get("slug") or "").strip()
    if not slug:
        import hashlib, re
        raw_title = (manifest.get("title") or "").strip()
        if raw_title:
            slug = re.sub(r"[^a-zA-Z0-9]+", "_", raw_title).strip("_").lower()[:48]
        else:
            parts_sig = ",".join(str(p.get("id", p.get("name", ""))) for p in manifest.get("parts", []))
            slug = "doc_" + hashlib.sha256(parts_sig.encode("utf-8")).hexdigest()[:12]
    marker_name = f"uploaded_{slug}.txt"
    if marker_name in files:
        print(f"[Doc] Already uploaded ({marker_name} exists). Skipping cleanly.")
        return

    parts = manifest.get("parts", [])
    total_parts = int(manifest.get("total_parts", len(parts)))
    if len(parts) != total_parts or not all(p in files for p in parts):
        print(f"[Doc] Waiting for all {total_parts} parts in Drive. Found {len([p for p in parts if p in files])}.")
        return

    meta = {}
    if "metadata.json" in files:
        download_b64(files["metadata.json"], "metadata.json")
        with open("metadata.json", "r", encoding="utf-8") as f:
            meta = json.load(f)

    if "thumbnail.jpg" in files:
        download_b64(files["thumbnail.jpg"], "thumbnail.jpg")

    with open("concat.txt", "w", encoding="utf-8") as cf:
        for p in parts:
            print(f"[Doc] Downloading {p}...")
            download_b64(files[p], p)
            cf.write(f"file '{p}'\n")

    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "concat.txt", "-c", "copy", "final_documentary.mp4"], check=True)
    yt_url = upload_youtube("final_documentary.mp4", meta)
    upload_marker(marker_name, yt_url)

if __name__ == "__main__":
    main()
