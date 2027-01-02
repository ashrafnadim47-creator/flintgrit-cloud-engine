#!/usr/bin/env python3
"""
CHANNEL 6: KAAL VAULT HINDI (HORROR STUDIO)
- Scans Drive folder 1-eKgikPxHdet-HEEGGowH3cNCYKrjgwZ (both dated sub-folders and root MP4s)
- Merges Part 1 + Part 2 via FFmpeg into one seamless 10-11 min full horror video
- Uploads custom 16:9 thumbnail + SEO metadata (Title, Description, Tags)
- Supports upload_unlisted (06:07 AM IST) & make_public (08:00 PM IST)
"""
import os, sys, json, re, subprocess, datetime, urllib.request
from pathlib import Path
import requests
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

FOLDER_ID = os.environ.get("CARTOON_FOLDER_ID", "1-eKgikPxHdet-HEEGGowH3cNCYKrjgwZ")
HISTORY_FILE = Path(os.environ.get("HISTORY_FILE", "history_ch6_kaal_vault_horror.json"))
UPLOAD_MODE = os.environ.get("UPLOAD_MODE", "auto").strip().lower()
BUILD_DIR = Path("horror_build")


def load_history():
    if HISTORY_FILE.exists():
        try:
            return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def save_history(hist):
    HISTORY_FILE.write_text(json.dumps(hist[-100:], indent=2), encoding="utf-8")


def get_youtube_service():
    cid = os.environ.get("YT_CLIENT_ID_CH5")
    csec = os.environ.get("YT_CLIENT_SECRET_CH5")
    rtok = os.environ.get("YT_REFRESH_TOKEN_CH5")
    if not (cid and csec and rtok):
        print("[HorrorUploader] Missing YouTube OAuth secrets.", flush=True)
        return None
    creds = Credentials(token=None, refresh_token=rtok, token_uri="https://oauth2.googleapis.com/token", client_id=cid, client_secret=csec)
    return build("youtube", "v3", credentials=creds)


def publish_pending_unlisted():
    hist = load_history()
    pending = [h for h in hist if h.get("yt_video_id") and h.get("published") is False]
    if not pending:
        print("[HorrorUploader] No unlisted horror video waiting to publish.", flush=True)
        return
    yt = get_youtube_service()
    if not yt:
        sys.exit(1)
    published_count = 0
    failed = []
    for target in pending:
        vid_id = target["yt_video_id"]
        try:
            yt.videos().update(
                part="status",
                body={"id": vid_id, "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}
            ).execute()
            target["published"] = True
            save_history(hist)
            print(f"[HorrorUploader] LIVE PUBLIC: https://youtube.com/watch?v={vid_id}", flush=True)
            published_count += 1
        except Exception as e:
            err_str = str(e)
            if "404" in err_str or "videoNotFound" in err_str:
                print(f"[HorrorUploader] Video {vid_id} was deleted on YouTube (404). Marking published=True to skip.", flush=True)
                target["published"] = True
                save_history(hist)
            else:
                print(f"[HorrorUploader] FAILED publishing {vid_id}: {e}", flush=True)
                failed.append((vid_id, err_str))
    print(f"[HorrorUploader] Publish summary: {published_count} made public, {len(failed)} failed.", flush=True)
    if failed:
        sys.exit(1)


def scrape_items(fid: str):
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


def download_file(file_id: str, dest: Path):
    url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(req, timeout=180) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)


def main():
    if UPLOAD_MODE == "make_public":
        publish_pending_unlisted()
        return

    hist = load_history()
    done_ids = set()
    done_names = set()
    for h in hist:
        if h.get("drive_file_id"):
            done_ids.add(h["drive_file_id"])
        for fid in h.get("drive_file_ids", []):
            done_ids.add(fid)
        if h.get("file_name"):
            done_names.add(str(h["file_name"]).strip().lower())
    top_items = scrape_items(FOLDER_ID)

    # 1) Check dated sub-folders first (contains Part 1 + Part 2 + Thumbnail + SEO)
    chosen_unit = None
    for item in reversed(top_items):
        if item["id"] in done_ids or item["name"].strip().lower() in done_names:
            continue
        if ".mp4" not in item["name"].lower() and "." not in item["name"]:
            try:
                sub = scrape_items(item["id"])
                mp4s = [x for x in sub if ".mp4" in x["name"].lower()]
                if mp4s:
                    chosen_unit = {"id": item["id"], "name": item["name"], "mp4s": sorted(mp4s, key=lambda x: x["name"]), "sub": sub}
                    break
            except Exception:
                pass

    # 2) Fallback: group MP4s in root folder by base story name (never upload a single part alone)
    if not chosen_unit:
        root_mp4s = [x for x in top_items if ".mp4" in x["name"].lower() and x["id"] not in done_ids and x["name"].strip().lower() not in done_names]
        if root_mp4s:
            def _base_key(fname: str) -> str:
                s = re.sub(r'\.mp4$', '', fname, flags=re.IGNORECASE)
                s = re.sub(r'[-_\s]*part\s*\d+[a-z]?', '', s, flags=re.IGNORECASE)
                s = re.sub(r'\s*\(\d+p\)', '', s, flags=re.IGNORECASE)
                return s.strip().lower() or fname.lower()
            first_key = _base_key(root_mp4s[0]["name"])
            grouped = sorted([x for x in root_mp4s if _base_key(x["name"]) == first_key], key=lambda x: x["name"])
            chosen_unit = {"id": grouped[0]["id"], "name": grouped[0]["name"], "mp4s": grouped, "sub": top_items}

    if not chosen_unit:
        print("[HorrorUploader] No new horror videos/folders pending.", flush=True)
        return

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    local_mp4s = []
    for idx, m in enumerate(chosen_unit["mp4s"], 1):
        p = BUILD_DIR / f"part_{idx}.mp4"
        print(f"[HorrorUploader] Downloading {m['name']}...", flush=True)
        download_file(m["id"], p)
        local_mp4s.append(p)

    final_video = BUILD_DIR / "final_horror.mp4"
    if len(local_mp4s) > 1:
        concat_txt = BUILD_DIR / "concat.txt"
        concat_txt.write_text("\n".join(f"file '{p.resolve()}'" for p in local_mp4s), encoding="utf-8")
        print(f"[HorrorUploader] Merging {len(local_mp4s)} parts via FFmpeg...", flush=True)
        res = subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(final_video)])
        if res.returncode != 0:
            subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c:v", "libx264", "-c:a", "aac", str(final_video)], check=True)
    else:
        final_video = local_mp4s[0]

    # Metadata & Thumbnail (strict exact match first, then longest-prefix match to prevent cross-video mixups)
    def _strip_drive_label(raw_name: str) -> str:
        return re.sub(
            r'\s+(Shared folder|Video Shared|Unknown Shared|Image Shared|Text Shared|Audio Shared|PDF Shared|Google Docs Shared|Shared)\s*$',
            '',
            str(raw_name),
            flags=re.IGNORECASE,
        ).strip().lower()

    def _meta_prefix(clean_fname: str) -> str:
        s = re.sub(r'\.(json|txt)$', '', clean_fname, flags=re.IGNORECASE)
        s = re.sub(r'[-_](meta|metadata)(?:[-_]\d{8})?$', '', s, flags=re.IGNORECASE)
        s = re.sub(r'[-_](meta|metadata)(?=[-_])', '', s, flags=re.IGNORECASE)
        s = re.sub(r'[-_]\d{8}$', '', s)
        return s.strip(' _-')

    def _vid_base_prefix(stem: str) -> str:
        s = re.sub(r'[-_]\d{8}$', '', stem)
        return s.strip(' _-')

    def _thumb_prefix(clean_fname: str) -> str:
        s = re.sub(r'\.(jpg|jpeg|png|webp)$', '', clean_fname, flags=re.IGNORECASE)
        s = re.sub(r'[-_](thumbnail|thumb)(?:[-_]\d+x\d+)?$', '', s, flags=re.IGNORECASE)
        return s.strip(' _-')

    meta = {}
    vid_stem = _strip_drive_label(chosen_unit["mp4s"][0]["name"])
    vid_stem = re.sub(r'\.mp4.*$', '', vid_stem, flags=re.IGNORECASE).strip()
    vid_base = _vid_base_prefix(vid_stem)

    json_candidates = [
        (x, _strip_drive_label(x["name"]))
        for x in chosen_unit["sub"]
        if _strip_drive_label(x["name"]).endswith(".json")
    ]
    exact_json_names = {
        f"{vid_stem}_meta.json",
        f"{vid_stem}.json",
        f"{vid_stem}-metadata.json",
        f"{vid_stem}_metadata.json",
        f"{vid_base}_meta.json",
        f"{vid_base}_meta_{vid_stem.split('_')[-1]}.json",
        f"{vid_base}-meta-{vid_stem.split('-')[-1]}.json",
    }
    json_item = next((x for x, cname in json_candidates if cname in exact_json_names), None)
    if not json_item:
        prefix_matches = []
        for x, cname in json_candidates:
            mp = _meta_prefix(cname)
            if not mp:
                continue
            if (
                vid_stem == mp
                or vid_base == mp
                or vid_stem.startswith(mp + "_")
                or vid_stem.startswith(mp + "-")
                or vid_stem.startswith(mp + " ")
            ):
                prefix_matches.append((len(mp), x))
        if prefix_matches:
            prefix_matches.sort(key=lambda pair: pair[0], reverse=True)
            json_item = prefix_matches[0][1]

    if json_item:
        print(f"[HorrorUploader] Matched metadata file: {json_item['name']}", flush=True)
        jp = BUILD_DIR / "meta.json"
        download_file(json_item["id"], jp)
        try:
            meta = json.loads(jp.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"[HorrorUploader] Metadata parse warning: {e}", flush=True)
    else:
        print(f"[HorrorUploader] WARNING: No matching .json metadata found for '{vid_stem}'", flush=True)

    def _clean_title(raw_name: str) -> str:
        s = re.sub(r'\.mp4.*$', '', str(raw_name), flags=re.IGNORECASE)
        s = s.replace("_", " ").replace("-", " ")
        s = re.sub(r'\b(Shared folder|Video Shared|Shorts 9x16|9x16|16x9|Hybrid|Final)\b', '', s, flags=re.IGNORECASE)
        s = re.sub(r'^\d{4}\s+\d{2}\s+\d{2}\s*', '', s)
        s = re.sub(r'\b20\d{6}\b', ' ', s)
        s = re.sub(r'\b(khatracheck|darwaza\s*tales|kaal\s*vault)\b', ' ', s, flags=re.IGNORECASE)
        s = re.sub(r'\b(?:s\d+)?(?:ep|episode|part)\.?\s*\d{1,3}\b', ' ', s, flags=re.IGNORECASE)
        s = re.sub(r'^\d{1,3}\s+', '', s)
        return re.sub(r'\s+', ' ', s).strip()

    def _pick(d: dict, *keys):
        for k in keys:
            v = d.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
            if isinstance(v, list) and v:
                return v
        return None

    def _gemini_fallback(clean_name: str, ch_name: str, desc_hint: str = "", part_tag: str = ""):
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            return {}
        try:
            extra = f"Story context: {desc_hint[:300]}\n" if desc_hint else ""
            pt = f" Put {part_tag} at the very end." if part_tag else ""
            prompt = (
                f"Generate JSON only (keys: title, description, tags array of 6 strings) for a YouTube Short on channel '{ch_name}'.\n"
                f"Topic hint: {clean_name}\n{extra}"
                f"STRICT RULES:\n"
                f"- Title MUST be a standalone curiosity/horror hook in Roman Hinglish (max 78 chars), e.g. 'Raat 2 Baje Kuaan Se Mera Naam Kisne Pukara?'.\n"
                f"- NEVER start with series name, 'Ep 1/2/3/4', 'Episode', or 'Part'.\n"
                f"- NEVER append '| 3D Indian Horror Short' or SEO pipes.{pt}\n"
                f"Return raw JSON only."
            )
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
            r = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=20)
            if r.status_code != 200:
                return {}
            txt = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            txt = re.sub(r"^```json\s*|\s*```$", "", txt)
            return json.loads(txt)
        except Exception as ge:
            print(f"[HorrorUploader] Gemini title fallback skipped: {ge}", flush=True)
            return {}

    def _strip_ep_and_seo(raw_t: str):
        part_tag = ""
        m_ep = re.search(r'\b(?:ep|episode|part)\.?\s*(\d{1,3})\b', raw_t, flags=re.IGNORECASE)
        if m_ep:
            part_tag = f"#Part{int(m_ep.group(1))}"
        # Strip robotic SEO pipe suffixes like "| 3D Indian Horror Short"
        t = re.sub(r'\s*\|\s*(?:3d\s+)?(?:indian\s+)?(?:hindi\s+)?(?:horror|mystery|scary|thriller|animated|animation|story|stories|shorts?|darwaza\s*tales|kaal\s*vault|khatracheck).*$', '', raw_t, flags=re.IGNORECASE)
        # Strip leading "Neela Darwaza Ep 5 (Season Finale):" / "Ep 4 -" / "Part 3:" prefixes
        had_ep_prefix = bool(re.match(r'^.*?\b(?:ep|episode|part)\.?\s*\d{1,3}\b(?:\s*\([^)]*\))?\s*[:\-–—|]', t, flags=re.IGNORECASE))
        if had_ep_prefix:
            t = re.sub(r'^.*?\b(?:ep|episode|part)\.?\s*\d{1,3}\b(?:\s*\([^)]*\))?\s*[:\-–—|]\s*', '', t, flags=re.IGNORECASE)
        t = re.sub(r'\s{2,}', ' ', t).strip(" :-–—|")
        return t, part_tag, had_ep_prefix

    suffix = (os.environ.get("CHANNEL_TITLE_SUFFIX") or os.environ.get("TITLE_SUFFIX") or "").strip()
    base_title = _clean_title(chosen_unit["name"])
    meta_title = _pick(meta, "best_title", "hook_title", "title", "youtube_title", "youtubeTitle", "video_title", "headline")
    if not meta_title and isinstance(meta.get("titles"), list) and meta["titles"]:
        first_t = meta["titles"][0]
        if isinstance(first_t, str) and first_t.strip():
            meta_title = first_t.strip()
    meta_desc = _pick(meta, "description", "youtube_description", "caption", "summary")
    meta_tags = _pick(meta, "tags", "keywords", "hashtags")
    if isinstance(meta_tags, str):
        meta_tags = [t.strip().lstrip("#") for t in re.split(r"[,;\s]+", meta_tags) if t.strip()]

    part_tag = ""
    if meta_title:
        cleaned_mt, part_tag, had_ep = _strip_ep_and_seo(meta_title)
        if had_ep or len(cleaned_mt) < 18:
            gm = _gemini_fallback(cleaned_mt or base_title, os.environ.get("CHANNEL_NAME", "Stories"), meta_desc or "", part_tag)
            meta_title = (_pick(gm, "title") if isinstance(gm, dict) else None) or cleaned_mt
        else:
            meta_title = cleaned_mt

    if not meta_title:
        gm = _gemini_fallback(base_title, os.environ.get("CHANNEL_NAME", "Stories"), meta_desc or "", part_tag)
        if isinstance(gm, dict):
            meta_title = _pick(gm, "title")
            if not meta_desc:
                meta_desc = _pick(gm, "description")
            if not meta_tags:
                meta_tags = _pick(gm, "tags")

    title = meta_title or (f"{base_title} {suffix}".strip() if suffix else base_title)
    if part_tag and part_tag.lower() not in title.lower():
        title = f"{title} {part_tag}".strip()
    if "#short" not in title.lower():
        title = f"{title[:91].rstrip()} #shorts"
    def _norm_title(t: str) -> str:
        return re.sub(r'[^a-z0-9]+', ' ', re.sub(r'#\w+', '', str(t).lower())).strip()
    used_titles = {_norm_title(h.get("title", "")) for h in hist if h.get("title")}
    if _norm_title(title) and _norm_title(title) in used_titles:
        print(f"[HorrorUploader] DUPLICATE TITLE SKIP: '{title}' already uploaded! Marking Drive ID done.", flush=True)
        hist.append({"drive_file_id": chosen_unit["id"], "drive_file_ids": [m["id"] for m in chosen_unit["mp4s"]], "file_name": chosen_unit["name"], "title": title, "yt_video_id": "", "published": True, "skipped_reason": "duplicate_title", "uploaded_at": str(datetime.datetime.now(datetime.timezone.utc))})
        save_history(hist)
        return
    default_desc_line = os.environ.get("CHANNEL_DESC_LINE", "Subscribe for daily stories!").strip()
    desc = meta_desc or f"{title}\n\n{default_desc_line}"
    env_tags = [t.strip() for t in os.environ.get("CHANNEL_TAGS", "").split(",") if t.strip()]
    raw_tags = meta_tags or env_tags or ["hindi stories", "shorts", "storytelling"]
    clean_tags = []
    total_len = 0
    for t in raw_tags:
        ct = re.sub(r'[<>]', '', str(t)).strip()
        if not ct or len(ct) > 60:
            continue
        if total_len + len(ct) + 1 > 450:
            break
        clean_tags.append(ct)
        total_len += len(ct) + 1
    tags = clean_tags or ["hindi stories", "horror", "storytelling"]

    yt = get_youtube_service()
    if not yt:
        sys.exit(1)

    privacy = "unlisted" if UPLOAD_MODE == "upload_unlisted" else "public"
    body = {
        "snippet": {"title": title[:99], "description": desc, "tags": tags[:25], "categoryId": "24"},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True},
    }
    print(f"[HorrorUploader] Uploading '{title}' ({privacy})...", flush=True)
    media = MediaFileUpload(str(final_video), mimetype="video/mp4", resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"[HorrorUploader] Upload progress: {int(status.progress() * 100)}%", flush=True)
    vid_id = resp.get("id")

    thumb_candidates = [
        (x, _strip_drive_label(x["name"]))
        for x in chosen_unit["sub"]
        if any(_strip_drive_label(x["name"]).endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp"))
    ]
    thumb_item = None
    thumb_prefix_matches = []
    for x, cname in thumb_candidates:
        tp_name = _thumb_prefix(cname)
        if tp_name and (vid_stem == tp_name or vid_stem.startswith(tp_name + "_") or vid_stem.startswith(tp_name + "-") or vid_stem.startswith(tp_name + " ")):
            thumb_prefix_matches.append((len(tp_name), x))
    if thumb_prefix_matches:
        thumb_prefix_matches.sort(key=lambda pair: pair[0], reverse=True)
        thumb_item = thumb_prefix_matches[0][1]
    elif len(thumb_candidates) == 1:
        thumb_item = thumb_candidates[0][0]
    if thumb_item and vid_id:
        tp = BUILD_DIR / "thumb.jpg"
        download_file(thumb_item["id"], tp)
        try:
            yt.thumbnails().set(videoId=vid_id, media_body=MediaFileUpload(str(tp))).execute()
            print("[HorrorUploader] Custom 16:9 thumbnail uploaded!", flush=True)
        except Exception as e:
            print(f"[HorrorUploader] Thumbnail warning: {e}", flush=True)

    hist.append({"drive_file_id": chosen_unit["id"], "drive_file_ids": [m["id"] for m in chosen_unit["mp4s"]], "file_name": chosen_unit["name"], "title": title, "yt_video_id": vid_id, "published": (UPLOAD_MODE != "upload_unlisted"), "uploaded_at": str(datetime.datetime.now(datetime.timezone.utc))})
    save_history(hist)
    print(f"[HorrorUploader] SUCCESS: https://youtube.com/watch?v={vid_id}", flush=True)


if __name__ == "__main__":
    main()
