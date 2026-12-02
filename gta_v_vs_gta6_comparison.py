#!/usr/bin/env python3
"""
Vice City Pulse (Channel 2): Daily GTA V vs GTA 6 Split-Screen Comparison Short
Top: GTA V | Bottom: GTA 6 | Edge-TTS Hindi Voiceover | Unique Non-Repeating Topics
"""
import os
import json
import asyncio
import subprocess
import random
from datetime import datetime
import edge_tts
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

HISTORY_FILE = "history_channel2_clips.json"
OUT_DIR = "output_channel2"
os.makedirs(OUT_DIR, exist_ok=True)

TOPICS = [
    ("GTA V vs GTA 6: Water & Ocean Physics Comparison!", "GTA 5 aur GTA 6 ke paani aur samundar ki physics mein zameen aasmaan ka farq dekho! GTA 6 mein har lehar real lagti hai."),
    ("GTA V vs GTA 6: Night City & Neon Reflections!", "Raat ke waqt Vice City ki neon lights aur car reflections dekho! GTA 6 ne ray tracing ko next level par pahuncha diya hai."),
    ("GTA V vs GTA 6: Police Chase & AI Realism!", "GTA 5 ki police aur GTA 6 ki smart police AI ka comparison dekho! Ab police gher kar arrest karti hai."),
    ("GTA V vs GTA 6: Car Crash & Damage Physics!", "Gaadi takrane par GTA 5 aur GTA 6 mein kya farq hai? GTA 6 ka har dent aur sheesha real life jaisa toot-ta hai!"),
    ("GTA V vs GTA 6: NPC Crowd & Beach Realism!", "Vice City ke beach par log kaise react karte hain? GTA 6 mein har NPC ka apna alag behaviour hai!"),
    ("GTA V vs GTA 6: Rain, Storm & Weather Effects!", "Baarish aur toofan mein GTA 5 aur GTA 6 ka graphics comparison dekho! Sadak par paani aur bijli bilkul asli lagti hai."),
    ("GTA V vs GTA 6: Explosion & Fire Details!", "Dhamake aur aag ke effects mein GTA 6 ne sabko peeche chhod diya hai! Dhuen aur roshni ka farq khud dekho."),
    ("GTA V vs GTA 6: Driving & Interior Details!", "Car ke andar ka dashboard aur driving feel GTA 6 mein kitna badal gaya hai? Yeh comparison miss mat karna!")
]

def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            pass
    return []

def save_history(hist):
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(hist, f, indent=2)

async def make_tts(text, out_mp3):
    comm = edge_tts.Communicate(text, "hi-IN-MadhurNeural", rate="+8%")
    await comm.save(out_mp3)

def download_clip(category_slug, out_path):
    try:
        import urllib.request
        req = urllib.request.Request(
            f"https://kick.com/api/v2/clips?category={category_slug}&sort=view&time=week",
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
        )
        data = json.loads(urllib.request.urlopen(req, timeout=15).read().decode())
        clips = data.get("clips") or []
        if clips:
            clip_url = clips[0].get("clip_url") or clips[0].get("video_url")
            if clip_url:
                subprocess.run(["yt-dlp", clip_url, "-o", out_path, "--quiet"], check=False, timeout=90)
                if os.path.exists(out_path) and os.path.getsize(out_path) > 10000:
                    return True
    except Exception as e:
        print(f"[Kick] {category_slug} fetch error: {e}")
    return False

def build_split_video(top_mp4, bot_mp4, voice_mp3, final_mp4):
    vf = (
        "[0:v]scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960,"
        "drawtext=text='GTA V':fontsize=54:fontcolor=white:borderw=4:bordercolor=black:x=40:y=40[top];"
        "[1:v]scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960,"
        "drawtext=text='GTA 6':fontsize=54:fontcolor=yellow:borderw=4:bordercolor=black:x=40:y=40[bot];"
        "[top][bot]vstack=inputs=2[v]"
    )
    cmd = [
        "ffmpeg", "-y",
        "-i", top_mp4, "-i", bot_mp4, "-i", voice_mp3,
        "-filter_complex", vf,
        "-map", "[v]", "-map", "2:a",
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-shortest", "-t", "20", final_mp4
    ]
    subprocess.run(cmd, check=True)

def upload_youtube(video_path, title, desc):
    cid = os.environ.get("YT_CLIENT_ID_CH2")
    csec = os.environ.get("YT_CLIENT_SECRET_CH2")
    rtok = os.environ.get("YT_REFRESH_TOKEN_CH2")
    if not (cid and csec and rtok):
        print("[GTA] Missing YouTube CH2 credentials, skipping upload.")
        return None
    creds = Credentials(token=None, refresh_token=rtok, token_uri="https://oauth2.googleapis.com/token", client_id=cid, client_secret=csec)
    yt = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {"title": title[:99], "description": desc, "tags": ["GTA6", "GTAV", "GTAComparison", "Shorts"], "categoryId": "20"},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
    }
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = req.execute()
    vid_id = resp.get("id")
    url = f"https://youtube.com/shorts/{vid_id}"
    print(f"[GTA] UPLOADED: {url}")
    return url

def main():
    hist = load_history()
    used_titles = {h.get("title") for h in hist if isinstance(h, dict)}
    available = [t for t in TOPICS if t[0] not in used_titles]
    if not available:
        available = TOPICS
    title, narration = random.choice(available)

    voice_mp3 = os.path.join(OUT_DIR, "gta_voice.mp3")
    top_mp4 = os.path.join(OUT_DIR, "gtav.mp4")
    bot_mp4 = os.path.join(OUT_DIR, "gta6.mp4")
    final_mp4 = os.path.join(OUT_DIR, f"gta_vs_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4")

    asyncio.run(make_tts(narration, voice_mp3))
    ok1 = download_clip("grand-theft-auto-v", top_mp4)
    ok2 = download_clip("grand-theft-auto-vi", bot_mp4)

    if not (ok1 and ok2):
        print("[GTA] Kick dual-clip unavailable, falling back to gta_speed_stream_clipper.py...")
        subprocess.run(["python", "gta_speed_stream_clipper.py"], check=True)
        return

    build_split_video(top_mp4, bot_mp4, voice_mp3, final_mp4)
    url = upload_youtube(final_mp4, f"{title} #shorts", f"{narration}\n\n#GTA6 #GTAV #ViceCityPulse #Shorts")

    hist.append({"title": title, "url": url, "date": datetime.now().isoformat()})
    save_history(hist[-50:])

if __name__ == "__main__":
    main()
