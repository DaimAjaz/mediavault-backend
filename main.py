import os
import uuid
import glob
import yt_dlp
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

app = FastAPI(title="MediaVault Downloader API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

TEMP_DIR = "/tmp/mediavault"
os.makedirs(TEMP_DIR, exist_ok=True)
COOKIE_FILE = "/tmp/yt_cookies.txt"


def setup_cookies():
    cookies_data = os.environ.get("YOUTUBE_COOKIES", "").strip()
    if cookies_data:
        with open(COOKIE_FILE, "w", encoding="utf-8") as f:
            f.write(cookies_data + "\n")
        return COOKIE_FILE
    return None


def get_base_ydl_opts():
    opts = {
        "quiet": True,
        "no_warnings": True,
        "geo_bypass": True,
        "nocheckcertificate": True,
    }
    cookie_path = setup_cookies()
    if cookie_path:
        opts["cookiefile"] = cookie_path
    else:
        opts["extractor_args"] = {
            "youtube": {
                "player_client": ["ios", "tv", "mweb"]
            }
        }
    return opts


class MediaRequest(BaseModel):
    url: str
    type: str = "video"
    quality: str = "720p"


def cleanup_files(file_prefix: str):
    for f in glob.glob(f"{file_prefix}*"):
        try:
            os.remove(f)
        except Exception:
            pass


def detect_platform(url: str) -> str:
    u = url.lower()
    if "youtube.com" in u or "youtu.be" in u:
        return "YouTube"
    if "instagram.com" in u:
        return "Instagram"
    if "facebook.com" in u or "fb.watch" in u:
        return "Facebook"
    if "twitter.com" in u or "x.com" in u:
        return "X"
    return "Social Media"


@app.get("/")
def health_check():
    has_cookies = bool(os.environ.get("YOUTUBE_COOKIES", "").strip())
    return {
        "status": "online",
        "message": "MediaVault API ready hai!",
        "youtube_cookies_configured": has_cookies,
    }


@app.post("/api/info")
def get_media_info(req: MediaRequest):
    ydl_opts = get_base_ydl_opts()
    ydl_opts["skip_download"] = True

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(req.url, download=False)
            duration_sec = info.get("duration") or 0
            mins, secs = divmod(int(duration_sec), 60)
            return {
                "title": info.get("title", "Downloaded Media"),
                "thumbnail": info.get("thumbnail", ""),
                "duration": f"{mins}:{secs:02d}" if duration_sec else "0:30",
                "platform": detect_platform(req.url),
            }
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Link fetch nahi ho saka: {str(e)}")


@app.post("/api/download")
def download_media(req: MediaRequest, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())
    file_prefix = os.path.join(TEMP_DIR, job_id)
    out_template = f"{file_prefix}.%(ext)s"
    ydl_opts = get_base_ydl_opts()
    ydl_opts["outtmpl"] = out_template

    if req.type == "audio":
        ydl_opts["format"] = "bestaudio/best"
        ydl_opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
        media_type = "audio/mpeg"
        ext = "mp3"
    else:
        height = req.quality.replace("p", "") if req.quality else "720"
        ydl_opts["format"] = (
            f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/"
            f"best[height<={height}][ext=mp4]/best"
        )
        ydl_opts["merge_output_format"] = "mp4"
        media_type = "video/mp4"
        ext = "mp4"

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(req.url, download=True)
            title = info.get("title", "media")

        downloaded_files = glob.glob(f"{file_prefix}*")
        if not downloaded_files:
            raise HTTPException(status_code=500, detail="File generate nahi ho saki.")

        final_file = downloaded_files[0]
        safe_title = "".join(c for c in title if c.isalnum() or c in (" ", "-", "_")).strip() or "media"

        background_tasks.add_task(cleanup_files, file_prefix)
        return FileResponse(
            path=final_file,
            media_type=media_type,
            filename=f"{safe_title}.{ext}",
        )
    except Exception as e:
        cleanup_files(file_prefix)
        raise HTTPException(status_code=400, detail=f"Download error: {str(e)}")
