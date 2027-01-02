#!/usr/bin/env python3
"""
=============================================================================
CHANNEL 5: DAILY CARTOON SHORTS UPLOADER (DIRECT DRIVE -> YOUTUBE)
Downloads cartoon shorts directly from Faraz Sir's shared folder
Folder: https://drive.google.com/drive/folders/1sIaO2WhNeef3g7u-_OpzOO4DJVazAQmU
Uploads to YouTube Channel 5 (Toon Lore Vault) with auto-deduplication
=============================================================================
"""

import os
import sys
import json
import re
import datetime
import urllib.request
from pathlib import Path

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

CARTOON_FOLDER_ID = os.environ.get("CARTOON_FOLDER_ID", "1sIaO2WhNeef3g7u-_OpzOO4DJVazAQmU")
HISTORY_FILE = Path(os.environ.get("HISTORY_FILE", "history_cartoon_shorts.json"))
CHANNEL_NAME = os.environ.get("CHANNEL_NAME", "Toon Lore Vault")
CHANNEL_TAGS = [t.strip() for t in os.environ.get("CHANNEL_TAGS", "shorts,animation,cartoon,story,history,hindi").split(",") if t.strip()]
CHANNEL_CATEGORY = os.environ.get("CHANNEL_CATEGORY", "1")
TITLE_SUFFIX = os.environ.get("TITLE_SUFFIX", "#shorts #animation")
CHANNEL_DESC_LINE = os.environ.get("CHANNEL_DESC_LINE", "Welcome to Toon Lore Vault! Daily animated historical shorts and cartoons.")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
UPLOAD_MODE = os.environ.get("UPLOAD_MODE", "auto").strip().lower()

def record_history(file_id: str, file_name: str, yt_video_id: str, published: bool = True, title: str = ""):
    hist = load_history()
    hist.append({
        "drive_file_id": file_id,
        "file_name": file_name,
        "title": title,
        "yt_video_id": yt_video_id,
        "published": published,
        "uploaded_at": str(datetime.datetime.now(datetime.timezone.utc))
    })
    HISTORY_FILE.write_text(json.dumps(hist[-100:], indent=2), encoding="utf-8")

def publish_pending_unlisted():
    hist = load_history()
    pending_pub = [h for h in hist if h.get("yt_video_id") and h.get("published") is False]
    if not pending_pub:
        print(f"[{CHANNEL_NAME}] No unlisted videos waiting to be made public.", flush=True)
        return
    yt = get_youtube_service()
    if not yt:
        sys.exit(1)
    published_count = 0
    failed = []
    for target in pending_pub:
        vid_id = target["yt_video_id"]
        print(f"[{CHANNEL_NAME}] Publishing unlisted video {vid_id} -> PUBLIC...", flush=True)
        last_err = None
        ok = False
        for attempt in range(1, 4):
            try:
                yt.videos().update(
                    part="status",
                    body={"id": vid_id, "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}
                ).execute()
                target["published"] = True
                HISTORY_FILE.write_text(json.dumps(hist[-100:], indent=2), encoding="utf-8")
                print(f"[{CHANNEL_NAME}] LIVE PUBLIC: https://youtube.com/shorts/{vid_id}", flush=True)
                published_count += 1
                ok = True
                break
            except Exception as e:
                err_str = str(e)
                if "404" in err_str or "videoNotFound" in err_str:
                    print(f"[{CHANNEL_NAME}] Video {vid_id} was deleted on YouTube (404). Marking published=True to skip.", flush=True)
                    target["published"] = True
                    HISTORY_FILE.write_text(json.dumps(hist[-100:], indent=2), encoding="utf-8")
                    ok = True
                    break
                last_err = e
                print(f"[{CHANNEL_NAME}] Publish retry {attempt}/3 failed for {vid_id}: {e}", flush=True)
                time.sleep(3 * attempt)
        if not ok:
            failed.append((vid_id, str(last_err)))
    print(f"[{CHANNEL_NAME}] Publish summary: {published_count} made public, {len(failed)} failed.", flush=True)
    if failed:
        for vid_id, err in failed:
            print(f"[{CHANNEL_NAME}] FAILED {vid_id}: {err}", flush=True)
        sys.exit(1)

def build_publish_status():
    if UPLOAD_MODE == "upload_unlisted":
        print(f"[{CHANNEL_NAME}] Uploading as UNLISTED (waiting for scheduled public trigger)...", flush=True)
        return {"privacyStatus": "unlisted", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
    return {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}

def generate_gemini_metadata(filename: str, channel_name: str):
    """If no Drive JSON exists and GEMINI_API_KEY is set, generate viral Title/Description/Tags via Gemini."""
    if not GEMINI_API_KEY:
        return {}
    tags_env = os.environ.get("CHANNEL_TAGS", "").lower()
    is_hindi = ("hindi" in tags_env) or ("hindi" in filename.lower()) or ("hindi" in channel_name.lower())
    lang_rule = (
        "STRICT LANGUAGE RULE: Write title, description, and tags in natural Hindi/Hinglish."
        if is_hindi
        else "STRICT LANGUAGE RULE: Write title, description, and tags in ENGLISH ONLY. NEVER use Hindi or Devanagari."
    )
    prompt = (
        f"Generate JSON only (keys: title, description, tags array of 6 strings) for a YouTube Short.\n"
        f"Channel: {channel_name}\nVideo filename: {filename}\n"
        f"{lang_rule}\n"
        f"Title max 90 chars with #shorts. Return raw JSON only."
    )
    for model in ["gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-1.5-flash"]:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
            req = urllib.request.Request(
                url,
                data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST"
            )
            resp = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
            txt = resp["candidates"][0]["content"]["parts"][0]["text"].strip()
            txt = re.sub(r"^```json\s*|\s*```$", "", txt)
            return json.loads(txt)
        except Exception as e:
            print(f"[CartoonUploader] Gemini ({model}) skipped: {e}", flush=True)
    return {}

def load_history():
    if HISTORY_FILE.exists():
        try:
            return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []

def get_youtube_service():
    client_id = (os.environ.get("YT_CLIENT_ID_CH5")
                 or os.environ.get("YT_CH5_CLIENT_ID")
                 or os.environ.get("YT_CLIENT_ID"))
    client_secret = (os.environ.get("YT_CLIENT_SECRET_CH5")
                     or os.environ.get("YT_CH5_CLIENT_SECRET")
                     or os.environ.get("YT_CLIENT_SECRET"))
    refresh_token = (os.environ.get("YT_REFRESH_TOKEN_CH5")
                     or os.environ.get("YT_CH5_REFRESH_TOKEN")
                     or os.environ.get("YT_REFRESH_TOKEN"))

    if not (client_id and client_secret and refresh_token):
        print("[CartoonUploader] Error: YouTube API secrets missing for Channel 5.", flush=True)
        return None

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)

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
    clean_title = " ".join(clean_words)
    return f"{clean_title} {TITLE_SUFFIX}".strip()

def fetch_drive_json_metadata(folder_html: str, stem: str):
    """Only match metadata JSON or Google Doc belonging to THIS exact video stem (never reuse another video's doc)."""
    clean_stem = re.sub(r'\.mp4.*$', '', str(stem), flags=re.IGNORECASE).strip()
    stem_low = clean_stem.lower()
    base_stem = re.sub(r'[-_](shorts?|video)$', '', stem_low).strip()
    candidates = {
        f"{stem_low}.json", f"{stem_low}-meta.json", f"{stem_low}-metadata.json",
        f"{stem_low}_meta.json", f"{stem_low}_metadata.json",
        f"{base_stem}.json", f"{base_stem}-meta.json", f"{base_stem}-metadata.json",
        f"{base_stem}_meta.json", f"{base_stem}_metadata.json",
    }
    for item in re.finditer(r'aria-label="([^"]*\.json)[^"]*"', folder_html):
        raw_name = item.group(1).strip()
        norm_name = re.sub(r'\s+(Shared folder|Video Shared).*$', '', raw_name, flags=re.IGNORECASE).strip().lower()
        if norm_name in candidates:
            snippet = folder_html[item.start():item.start()+600]
            m_id = re.search(r'data-id="([a-zA-Z0-9_-]+)"', snippet)
            if m_id:
                try:
                    url = f"https://drive.usercontent.google.com/download?id={m_id.group(1)}&export=download&confirm=t"
                    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                    return json.loads(urllib.request.urlopen(req, timeout=20).read().decode('utf-8'))
                except Exception:
                    pass

    # Strict Fallback: Check ONLY for a Google Doc whose name matches THIS video's own stem words
    stem_words = [w for w in re.split(r'[-_\s]+', stem_low) if len(w) >= 3 and w not in ("hindi", "english", "shorts", "short", "video", "9x16", "16x9", "the", "and", "for")]
    stem_clean = re.sub(r'[-_]+', ' ', stem_low).strip()
    for item in re.finditer(r'aria-label="([^"]+)"', folder_html):
        name = item.group(1).strip()
        name_low = name.lower()
        if any(ext in name_low for ext in (".mp4", ".png", ".jpg", ".jpeg", ".json", ".zip", "storyboard", "shotlist", "shot_list", "shot-list")):
            continue
        name_clean = re.sub(r'[-_]+', ' ', name_low)
        match_prefix = len(stem_clean) >= 8 and stem_clean[:12] in name_clean
        match_words = len(stem_words) >= 2 and sum(1 for w in stem_words if w in name_clean) >= 2
        if not (match_prefix or match_words):
            continue
        snippet = folder_html[item.start():item.start()+700]
        m_id = re.search(r'data-id="([a-zA-Z0-9_-]{15,})"', snippet)
        if m_id:
            try:
                doc_url = f"https://docs.google.com/document/d/{m_id.group(1)}/export?format=txt"
                txt = urllib.request.urlopen(urllib.request.Request(doc_url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=20).read().decode('utf-8', errors='ignore')
                lines = [l.strip() for l in txt.splitlines() if l.strip()]
                if lines:
                    m_t = re.search(r'(?:^|\n)Title\s*[:\n]\s*([^\n]+)', txt, flags=re.I)
                    title_line = m_t.group(1).strip() if m_t else lines[0]
                    tags_line = next((re.sub(r'^tags\s*:\s*', '', l, flags=re.I) for l in lines if l.lower().startswith("tags:")), "")
                    m_d = re.search(r'(?:^|\n)Description\s*[:\n]\s*([\s\S]+)$', txt, flags=re.I)
                    if m_d:
                        desc_text = m_d.group(1).strip()
                    else:
                        clean_lines = [l for l in lines if not l.lower().startswith(("video assets", "* video file", "* video link", "https://drive.google.com"))]
                        desc_text = "\n".join(clean_lines[:15])
                    tags_list = [t.strip().lstrip("#") for t in tags_line.split(",") if t.strip()] if tags_line else None
                    print(f"[CartoonUploader] Loaded MATCHING Title & Description from Google Doc: {name}", flush=True)
                    return {"title": title_line[:95], "description": desc_text, "tags": tags_list}
            except Exception:
                pass
    return {}

def list_cartoon_videos_from_drive():
    folder_ids = [fid.strip() for fid in CARTOON_FOLDER_ID.split(",") if fid.strip()]
    files = []
    for fid_dir in folder_ids:
        url = f"https://drive.google.com/drive/folders/{fid_dir}"
        emb_url = f"https://drive.google.com/embeddedfolderview?id={fid_dir}#list"
        print(f"[CartoonUploader] Fetching full folder index from: {emb_url}", flush=True)
        html = ""
        emb_html = ""
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
            html = urllib.request.urlopen(req, timeout=30).read().decode('utf-8', errors='ignore')
        except Exception as e:
            print(f"[CartoonUploader] Standard Drive HTML skipped ({fid_dir}): {e}", flush=True)

        # Primary: embeddedfolderview lists ALL items beyond the ~50-item cap on /drive/folders/
        try:
            req_emb = urllib.request.Request(emb_url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
            emb_html = urllib.request.urlopen(req_emb, timeout=30).read().decode('utf-8', errors='ignore')
        except Exception as e:
            print(f"[CartoonUploader] embeddedfolderview failed ({fid_dir}): {e}", flush=True)

        # Enrich metadata HTML so fetch_drive_json_metadata also sees files past item #50
        combined_html = html
        if emb_html:
            emb_entries = re.findall(
                r'href="https://(?:drive|docs)\.google\.com/[^"]*/d/([a-zA-Z0-9_-]+)/[^"]*"[^>]*>.*?<div class="flip-entry-title">([^<]+)</div>',
                emb_html,
                re.S,
            )
            extra_tags = []
            for fid, raw_name in emb_entries:
                name = raw_name.strip()
                extra_tags.append(f'<div aria-label="{name}" data-id="{fid}"></div>')
                if name.lower().endswith('.mp4') and not any(f['id'] == fid for f in files):
                    files.append({'name': name, 'id': fid, 'html': ''})
            combined_html = html + "\n" + "\n".join(extra_tags)

        # Fallback / merge from standard folder HTML
        for item in re.finditer(r'aria-label="([^"]*\.mp4)[^"]*"', html):
            name = item.group(1).strip()
            snippet = html[item.start():item.start()+600]
            m_id = re.search(r'data-id="([a-zA-Z0-9_-]+)"', snippet)
            if m_id:
                fid = m_id.group(1)
                if not any(f['id'] == fid for f in files):
                    files.append({'name': name, 'id': fid, 'html': combined_html})

        for f in files:
            if not f['html']:
                f['html'] = combined_html

    print(f"[CartoonUploader] Found {len(files)} MP4 files across {len(folder_ids)} folder(s):", flush=True)
    for f in files:
        print(f"   -> {f['name']} (ID: {f['id']})", flush=True)
    return files

def download_video(file_id: str, dest_path: Path):
    print(f"[CartoonUploader] Downloading {dest_path.name} from Google Drive...", flush=True)
    url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    import time
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=120) as resp:
                with open(dest_path, "wb") as f_out:
                    while True:
                        chunk = resp.read(1024 * 1024)
                        if not chunk:
                            break
                        f_out.write(chunk)
            break
        except Exception as e:
            print(f"[CartoonUploader] Download attempt {attempt} failed: {e}", flush=True)
            if attempt == 3:
                raise
            time.sleep(5)

    size_mb = dest_path.stat().st_size / (1024 * 1024)
    print(f"[CartoonUploader] Download complete: {size_mb:.2f} MB -> {dest_path}", flush=True)

def main():
    if UPLOAD_MODE == "make_public":
        publish_pending_unlisted()
        return
    print("======================================================================")
    print("  CHANNEL 5: DAILY CARTOON SHORTS (GOOGLE DRIVE -> TOON LORE VAULT)  ")
    print("======================================================================")

    history = load_history()
    uploaded_file_ids = {h.get("drive_file_id") for h in history}
    def _norm_ep(name: str) -> str:
        s = re.sub(r'\.mp4.*$', '', str(name), flags=re.IGNORECASE)
        s = re.sub(r'[-_\s]+v\d+$', '', s, flags=re.IGNORECASE)
        return s.strip().lower()
    uploaded_names = {h.get("file_name") for h in history}
    uploaded_eps = {_norm_ep(h.get("file_name", "")) for h in history if h.get("file_name")}

    files = list_cartoon_videos_from_drive()
    if not files:
        print("[CartoonUploader] Error: No cartoon video files found in folder.")
        sys.exit(1)

    pending = [f for f in files if f["id"] not in uploaded_file_ids and f["name"] not in uploaded_names and _norm_ep(f["name"]) not in uploaded_eps]
    if not pending:
        print("[CartoonUploader] All cartoon videos have already been uploaded! Everything up-to-date.")
        sys.exit(0)

    # Pick the next video to upload
    target = pending[0]
    file_id = target["id"]
    file_name = target["name"]
    print(f"\n[CartoonUploader] Selected next cartoon for upload: {file_name} (ID: {file_id})")

    local_path = Path("cartoon_build") / file_name
    local_path.parent.mkdir(parents=True, exist_ok=True)
    download_video(file_id, local_path)

    yt = get_youtube_service()
    if not yt:
        print("[CartoonUploader] YouTube service unavailable. Aborting upload.")
        sys.exit(1)

    drive_meta = fetch_drive_json_metadata(target.get("html", ""), re.sub(r'\.mp4.*$', '', file_name, flags=re.IGNORECASE).strip())
    if not drive_meta:
        drive_meta = generate_gemini_metadata(file_name, CHANNEL_NAME)
    title = re.sub(r'[<>]', '', str(drive_meta.get("title") or format_clean_title(file_name))).strip()[:98]
    used_titles = {str(item.get("title", "")).strip().lower() for item in history if isinstance(item, dict)}
    duplicate_meta = title.lower() in used_titles
    if duplicate_meta:
        title = re.sub(r'[<>]', '', format_clean_title(file_name)).strip()[:98]
    if "#short" not in title.lower():
        title = f"{title[:91].rstrip()} #shorts"
    raw_desc = (None if duplicate_meta else drive_meta.get("description")) or (
        f"{title}\n\n"
        f"{CHANNEL_DESC_LINE}\n\n"
        "Subscribe for daily uploads!\n\n"
        + " ".join(f"#{t}" for t in CHANNEL_TAGS[:6])
    )
    description = re.sub(r'[<>]', '', str(raw_desc)).strip()[:4500]
    tags = list(drive_meta.get("tags") or CHANNEL_TAGS)
    if not any(str(t).strip().lower() == "shorts" for t in tags):
        tags.insert(0, "shorts")

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags,
            "categoryId": str(CHANNEL_CATEGORY),
        },
        "status": build_publish_status(),
    }

    print(f"[CartoonUploader] Uploading to {CHANNEL_NAME} as: '{title}'...")
    media = MediaFileUpload(str(local_path), mimetype="video/mp4", resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = req.next_chunk()
        if status:
            print(f"[CartoonUploader] Upload progress: {int(status.progress() * 100)}%", flush=True)

    video_id = response.get("id")
    live_url = f"https://youtube.com/shorts/{video_id}"
    print(f"\n[CartoonUploader] SUCCESS! Video is live on {CHANNEL_NAME}:")
    print(f"  URL: {live_url}")

    record_history(file_id, file_name, video_id, published=(UPLOAD_MODE != "upload_unlisted"), title=title)
    print(f"[CartoonUploader] Recorded in {HISTORY_FILE}. Finished.")

    meta_token = os.environ.get("META_PAGE_TOKEN", "").strip()
    fb_page_id = os.environ.get("FB_PAGE_ID", "").strip()
    ig_user_id = os.environ.get("IG_USER_ID", "").strip()
    if meta_token and fb_page_id:
        try:
            import requests
            fb_url = f"https://graph-video.facebook.com/v19.0/{fb_page_id}/videos"
            with open(local_path, "rb") as vf:
                r = requests.post(fb_url, data={"access_token": meta_token, "title": title[:100], "description": description[:2000]}, files={"source": vf}, timeout=120)
            print(f"[Meta] Facebook upload response ({r.status_code}): {r.text[:300]}", flush=True)
        except Exception as me:
            print(f"[Meta] Facebook upload warning: {me}", flush=True)
    if meta_token and ig_user_id:
        try:
            import time, requests
            drive_video_url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
            c_res = requests.post(
                f"https://graph.facebook.com/v19.0/{ig_user_id}/media",
                data={"media_type": "REELS", "video_url": drive_video_url, "caption": f"{title}\n\n{description[:1500]}", "access_token": meta_token},
                timeout=60,
            )
            print(f"[Meta] Instagram container ({c_res.status_code}): {c_res.text[:250]}", flush=True)
            cid = c_res.json().get("id")
            if cid:
                for _ in range(12):
                    time.sleep(5)
                    st = requests.get(f"https://graph.facebook.com/v19.0/{cid}", params={"fields": "status_code", "access_token": meta_token}, timeout=20).json()
                    if st.get("status_code") == "FINISHED":
                        pub = requests.post(f"https://graph.facebook.com/v19.0/{ig_user_id}/media_publish", data={"creation_id": cid, "access_token": meta_token}, timeout=30)
                        print(f"[Meta] Instagram publish ({pub.status_code}): {pub.text[:250]}", flush=True)
                        break
        except Exception as ie:
            print(f"[Meta] Instagram upload warning: {ie}", flush=True)

if __name__ == "__main__":
    main()
