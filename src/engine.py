import os
import json
import re
import time
import hashlib
import smtplib
import subprocess
import urllib.request
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.mime.text import MIMEText

STATE_PATH = "state/state.json"
PUBLISHED_PATH = "state/published.json"
OUTPUTS_DIR = "outputs"

CONTENT_LANG = "en"
LLM_DELAY_SECONDS = 2
MAX_RETRIES_PER_MODEL = 2

AGENTS = {
    1: {"name": "باحث سوق الرعب", "team": "horror", "approve": False},
    2: {"name": "كاتب قصص الرعب", "team": "horror", "approve": False},
    3: {"name": "منتج ومقيّم جودة الرعب", "team": "horror", "approve": True},
    4: {"name": "باحث أفكار الأطفال", "team": "kids", "approve": False},
    5: {"name": "كاتب سيناريوهات الأطفال", "team": "kids", "approve": False},
    6: {"name": "منتج ومقيّم جودة الأطفال", "team": "kids", "approve": True},
    7: {"name": "مستكشف وكاتب أغاني الأطفال", "team": "songs", "approve": False},
    8: {"name": "منتج Suno", "team": "songs", "approve": False},
    9: {"name": "مراجع الجودة الصوتية والأصالة", "team": "songs", "approve": True},
    10: {"name": "مجهز حزمة التوزيع", "team": "distribution", "approve": False},
    11: {"name": "ناشر DistroKid", "team": "distribution", "approve": False},
    12: {"name": "محلل استماع DistroKid", "team": "distribution", "approve": True},
    13: {"name": "باحث فرص KDP", "team": "kdp", "approve": False},
    14: {"name": "مؤلف ومصمم KDP", "team": "kdp", "approve": False},
    15: {"name": "مدقق جودة KDP", "team": "kdp", "approve": True},
    16: {"name": "محسّن SEO والتسويق", "team": "marketing", "approve": False},
    17: {"name": "مدير التسويق العضوي", "team": "marketing", "approve": False},
    18: {"name": "محلل النمو والأرباح", "team": "marketing", "approve": True},
    19: {"name": "مراقب الامتثال والملكية (Veto)", "team": "oversight", "approve": True},
    20: {"name": "مهندس الأتمتة", "team": "oversight", "approve": False},
    21: {"name": "المدقق المستقل", "team": "oversight", "approve": True},
    22: {"name": "المدير العام", "team": "executive", "approve": True},
}

TASKS = [
    {
        "id": "kids_01",
        "team": "kids",
        "researcher": 4,
        "producer": 5,
        "reviewers": [6, 9, 19],
        "query": "educational stories for kids youtube",
        "brief": "An original English educational kids YouTube episode: original characters, one clear learning objective, 4 complete, safe, engaging scenes with dialogue and visual descriptions.",
        "upload_target": "YouTube Kids",
        "voice": "en-US-AnaNeural",
        "made_for_kids": True,
    },
    {
        "id": "horror_01",
        "team": "horror",
        "researcher": 1,
        "producer": 2,
        "reviewers": [3, 9, 19],
        "query": "creepy horror stories youtube trending",
        "brief": "An original English short horror story for YouTube: strong title, hook, 5 detailed scenes with suspense, dialogue, sensory details, and a chilling ending.",
        "upload_target": "YouTube",
        "voice": "en-US-GuyNeural",
        "made_for_kids": False,
    },
    {
        "id": "songs_01",
        "team": "songs",
        "researcher": 7,
        "producer": 7,
        "reviewers": [9, 3, 19],
        "query": "popular kids nursery songs youtube",
        "brief": "An original English kids song: title, Suno style (Genre, BPM, Key, Mood, Instruments), and complete structured lyrics (Verse 1, Chorus, Verse 2, Chorus, Bridge, Final Chorus).",
        "upload_target": "Suno then DistroKid",
        "voice": "en-US-AnaNeural",
        "made_for_kids": True,
    },
    {
        "id": "kdp_01",
        "team": "kdp",
        "researcher": 13,
        "producer": 14,
        "reviewers": [15, 3, 19],
        "query": "best selling children books amazon kdp",
        "brief": "An original complete English children's book for Amazon KDP: title, 8 short pages (text + illustration description per page), and a marketing description.",
        "upload_target": "Amazon KDP",
        "voice": "en-US-JennyNeural",
        "made_for_kids": True,
    },
    {
        "id": "marketing_01",
        "team": "marketing",
        "researcher": 16,
        "producer": 17,
        "reviewers": [18, 19, 21],
        "query": "organic youtube growth SEO strategy",
        "brief": "An original English SEO and organic marketing plan: titles, descriptions, keywords, and a 100% organic promotion schedule with zero fake engagement.",
        "upload_target": "Organic platforms",
        "voice": "en-US-GuyNeural",
        "made_for_kids": False,
    },
]

GROQ_MODELS = ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]
GEMINI_MODELS = ["gemini-flash-latest"]


def default_state():
    return {
        "content_lang": CONTENT_LANG,
        "next_index": 0,
        "history": [],
        "seen_signatures": [],
        "evaluated_agents": [],
        "agent_scores": {str(i): 100 for i in AGENTS},
    }


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def post_json(url, payload, headers, timeout=40):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        retry_after = e.headers.get("Retry-After") if e.headers else None
        if e.code == 429 and retry_after:
            try:
                time.sleep(min(int(retry_after), 25))
            except Exception:
                time.sleep(8)
        raise


def call_groq(prompt):
    key = os.environ["GROQ_API_KEY"].strip()
    last_error = None
    for model in GROQ_MODELS:
        for attempt in range(1, MAX_RETRIES_PER_MODEL + 1):
            try:
                url = "https://api.groq.com/openai/v1/chat/completions"
                payload = {
                    "model": model,
                    "temperature": 0.55,
                    "messages": [{"role": "user", "content": prompt}],
                }
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {key}",
                    "User-Agent": "Mozilla/5.0 (AgentSystem/11.0)",
                }
                res = post_json(url, payload, headers, timeout=40)
                text = res["choices"][0]["message"]["content"]
                if text and text.strip():
                    print(f"Groq OK ({model})")
                    return text
            except Exception as e:
                print(f"Groq failed ({model}): {e}")
                last_error = e
                time.sleep(4 * attempt)
    raise RuntimeError(f"All Groq failed: {last_error}")


def call_gemini(prompt):
    key = os.environ["GEMINI_API_KEY"].strip()
    last_error = None
    for model in GEMINI_MODELS:
        for attempt in range(1, MAX_RETRIES_PER_MODEL + 1):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.55},
                }
                headers = {
                    "Content-Type": "application/json",
                    "User-Agent": "Mozilla/5.0 (AgentSystem/11.0)",
                }
                res = post_json(url, payload, headers, timeout=40)
                text = res["candidates"][0]["content"]["parts"][0]["text"]
                if text and text.strip():
                    print(f"Gemini OK ({model})")
                    return text
            except Exception as e:
                print(f"Gemini failed ({model}): {e}")
                last_error = e
                time.sleep(5 * attempt)
    raise RuntimeError(f"All Gemini failed: {last_error}")


def ask_llm(prompt):
    time.sleep(LLM_DELAY_SECONDS)
    try:
        return call_groq(prompt)
    except Exception as e:
        print("Switching to Gemini:", e)
    return call_gemini(prompt)


def fetch_web_context(query):
    items = []
    try:
        url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(query) + "&hl=en-US&gl=US&ceid=US:en"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            xml_data = resp.read()
        root = ET.fromstring(xml_data)
        for item in root.findall(".//item")[:6]:
            title = item.findtext("title") or ""
            if title:
                items.append(title.strip())
    except Exception as e:
        print("RSS failed:", e)
    if not items:
        try:
            url = "https://en.wikipedia.org/w/api.php?action=query&list=search&srlimit=5&format=json&srsearch=" + urllib.parse.quote(query)
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for row in data.get("query", {}).get("search", []):
                items.append(row.get("title", ""))
        except Exception as e:
            print("Wiki failed:", e)
    return items


def extract_json(text):
    if not text:
        return None
    cleaned = re.sub(r"```json|```", "", text, flags=re.IGNORECASE).strip()
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except Exception:
        return None


def build_signature(text):
    norm = re.sub(r"\s+", " ", text.strip().lower())[:300]
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def generate_docx(text, out_path, title):
    try:
        from docx import Document
        doc = Document()
        doc.add_heading(title, level=0)
        for para in text.split("\n"):
            doc.add_paragraph(para)
        doc.save(out_path)
        return True
    except Exception as e:
        print("DOCX failed:", e)
        return False


def make_cover_image(title, team, out_path):
    try:
        from PIL import Image, ImageDraw, ImageFont

        if team in ("songs", "distribution"):
            size = (3000, 3000)
            top_c, bottom_c = (30, 20, 80), (120, 40, 140)
            accent = (255, 220, 80)
        elif team == "kdp":
            size = (1600, 2560)
            top_c, bottom_c = (255, 245, 230), (240, 220, 190)
            accent = (60, 90, 160)
        else:
            size = (1280, 720)
            top_c, bottom_c = (10, 10, 25), (40, 10, 50)
            accent = (255, 80, 80)

        img = Image.new("RGB", size, top_c)
        draw = ImageDraw.Draw(img)
        w, h = size
        for y in range(h):
            ratio = y / h
            r = int(top_c[0] * (1 - ratio) + bottom_c[0] * ratio)
            g = int(top_c[1] * (1 - ratio) + bottom_c[1] * ratio)
            b = int(top_c[2] * (1 - ratio) + bottom_c[2] * ratio)
            draw.line([(0, y), (w, y)], fill=(r, g, b))

        draw.rectangle([w * 0.05, h * 0.05, w * 0.95, h * 0.95], outline=accent, width=max(6, w // 150))
        draw.ellipse([w * 0.72, h * 0.12, w * 0.88, h * 0.28], fill=accent)

        font_paths = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
        font_size = int(min(size) * 0.065)
        font = ImageFont.load_default()
        for fp in font_paths:
            if os.path.exists(fp):
                try:
                    font = ImageFont.truetype(fp, font_size)
                    break
                except Exception:
                    pass

        text_title = title[:60]
        bbox = draw.textbbox((0, 0), text_title, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = (w - tw) / 2
        ty = (h - th) / 2 - h * 0.05
        draw.rectangle(
            [tx - 30, ty - 20, tx + tw + 30, ty + th + 20],
            fill=(0, 0, 0) if team != "kdp" else (255, 255, 255),
        )
        draw.text((tx, ty), text_title, fill=accent if team == "kdp" else (255, 255, 255), font=font)

        small_font_size = int(font_size * 0.45)
        small_font = ImageFont.load_default()
        for fp in font_paths:
            if os.path.exists(fp):
                try:
                    small_font = ImageFont.truetype(fp, small_font_size)
                    break
                except Exception:
                    pass
        tag = "AI-Assisted Original" if team != "kdp" else "Amazon KDP Edition"
        draw.text((w * 0.08, h * 0.88), tag, fill=accent, font=small_font)

        img.save(out_path)
        return True
    except Exception as e:
        print("Cover failed:", e)
        return False


def generate_voiceover(text, out_mp3, voice):
    try:
        clean = re.sub(r"[#*_`>]", "", text)[:2500]
        cmd = ["edge-tts", "--voice", voice, "--text", clean, "--write-media", out_mp3]
        subprocess.run(cmd, check=True, timeout=120)
        return os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 1000
    except Exception as e:
        print("TTS failed:", e)
        return False


def build_mp4(image_path, audio_path, out_mp4):
    try:
        cmd = [
            "ffmpeg", "-y", "-loop", "1", "-i", image_path, "-i", audio_path,
            "-c:v", "libx264", "-tune", "stillimage", "-c:a", "aac", "-b:a", "128k",
            "-pix_fmt", "yuv420p", "-shortest", out_mp4
        ]
        subprocess.run(cmd, check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return os.path.exists(out_mp4) and os.path.getsize(out_mp4) > 10000
    except Exception as e:
        print("MP4 failed:", e)
        return False


def upload_to_youtube(video_path, thumb_path, title, description, tags, made_for_kids):
    client_id = (os.environ.get("YOUTUBE_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("YOUTUBE_CLIENT_SECRET") or "").strip()
    refresh_token = (os.environ.get("YOUTUBE_REFRESH_TOKEN") or "").strip()

    if not (client_id and client_secret and refresh_token):
        return None, "No YouTube OAuth secrets"

    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload

        creds = Credentials(
            None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
            scopes=["https://www.googleapis.com/auth/youtube.upload"],
        )
        creds.refresh(Request())
        youtube = build("youtube", "v3", credentials=creds)

        cat_id = "27" if made_for_kids else "24"
        body = {
            "snippet": {
                "title": title[:100],
                "description": description[:5000],
                "tags": [str(t)[:40] for t in tags][:15],
                "categoryId": cat_id,
            },
            "status": {
                "privacyStatus": "private",
                "selfDeclaredMadeForKids": bool(made_for_kids),
            },
        }
        media = MediaFileUpload(video_path, chunksize=-1, resumable=True)
        insert_request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        response = insert_request.execute()
        video_id = response.get("id")
        if not video_id:
            return None, "Upload returned no video ID"

        thumb_err = None
        if thumb_path and os.path.exists(thumb_path):
            try:
                youtube.thumbnails().set(videoId=video_id, media_body=thumb_path).execute()
            except Exception as te:
                thumb_err = str(te)
                print("Thumbnail upload failed:", te)

        note = f"Uploaded private: https://youtu.be/{video_id}"
        if thumb_err:
            note += f" | thumbnail warn: {thumb_err}"
        return video_id, note

    except Exception as e:
        print("YouTube upload failed:", e)
        return None, str(e)


def build_package(task, draft, title):
    pkg_dir = os.path.join(OUTPUTS_DIR, task["id"])
    os.makedirs(pkg_dir, exist_ok=True)

    with open(os.path.join(pkg_dir, "content.md"), "w", encoding="utf-8") as f:
        f.write(draft)

    first_line = ""
    for line in draft.split("\n"):
        if line.strip():
            first_line = re.sub(r"[#*_`]", "", line.strip())
            break
    final_title = (title or first_line or task["id"])[:70]

    seo = {
        "title": final_title,
        "description": task["brief"][:180],
        "tags": [task["team"], "english", "original", "ai-assisted"],
        "keywords": [task["team"], "original content", "ai disclosure"],
    }
    save_json(os.path.join(pkg_dir, "seo_pack.json"), seo)

    docx_ok = generate_docx(draft, os.path.join(pkg_dir, "manuscript.docx"), final_title)

    if task["team"] in ("songs", "distribution"):
        img_name = "cover_3000.png"
    elif task["team"] == "kdp":
        img_name = "cover_book.png"
    else:
        img_name = "thumbnail_1280x720.png"
    img_ok = make_cover_image(final_title, task["team"], os.path.join(pkg_dir, img_name))

    audio_name = None
    video_name = None
    if task["team"] in ("horror", "kids"):
        voice = task.get("voice", "en-US-GuyNeural")
        audio_name = "voiceover.mp3"
        audio_ok = generate_voiceover(draft, os.path.join(pkg_dir, audio_name), voice)
        if not audio_ok:
            audio_name = None
        if img_ok and audio_name:
            video_name = "video.mp4"
            video_ok = build_mp4(
                os.path.join(pkg_dir, img_name),
                os.path.join(pkg_dir, audio_name),
                os.path.join(pkg_dir, video_name),
            )
            if not video_ok:
                video_name = None

    if task["team"] == "songs":
        with open(os.path.join(pkg_dir, "suno_style.txt"), "w", encoding="utf-8") as f:
            f.write("English kids pop, cheerful, C Major, 90 BPM, acoustic instruments, warm vocals")
        with open(os.path.join(pkg_dir, "suno_lyrics.txt"), "w", encoding="utf-8") as f:
            f.write(draft)

    yt_id = None
    yt_note = None
    if video_name and task["team"] in ("horror", "kids"):
        yt_id, yt_note = upload_to_youtube(
            os.path.join(pkg_dir, video_name),
            os.path.join(pkg_dir, img_name) if img_ok else None,
            final_title,
            seo["description"],
            seo["tags"],
            bool(task.get("made_for_kids", False)),
        )

    meta = {
        "task_id": task["id"],
        "team": task["team"],
        "language": "en",
        "title": final_title,
        "approved_3_of_3": True,
        "upload_target": task["upload_target"],
        "manual_upload_required": True,
        "ai_disclosure_required": True,
        "youtube_video_id": yt_id,
        "youtube_note": yt_note,
        "files": {
            "content_md": "content.md",
            "manuscript_docx": "manuscript.docx" if docx_ok else None,
            "cover_image": img_name if img_ok else None,
            "audio": audio_name,
            "video": video_name,
            "seo_pack": "seo_pack.json",
        },
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    save_json(os.path.join(pkg_dir, "metadata.json"), meta)

    with open(os.path.join(pkg_dir, "README_UPLOAD.md"), "w", encoding="utf-8") as f:
        f.write(
            f"# Upload Package — {task['id']} (English)\n\n"
            f"- Title: {final_title}\n"
            f"- Target: {task['upload_target']}\n"
            f"- DOCX: {'ready' if docx_ok else 'not available'}\n"
            f"- Image: {img_name if img_ok else 'not available'}\n"
            f"- Audio: {audio_name if audio_name else 'not available'}\n"
            f"- Video: {video_name if video_name else 'not available'}\n"
            f"- YouTube: {yt_note if yt_note else 'not uploaded'}\n"
            "- AI disclosure is mandatory when uploading.\n"
        )

    return f"{pkg_dir}/content.md", final_title, img_name if img_ok else None, docx_ok, audio_name, video_name, yt_id, yt_note


def send_email(subject, body):
    sender = os.environ["GMAIL_USER"].strip()
    password = os.environ["GMAIL_APP_PASSWORD"].replace(" ", "").strip()
    msg = MIMEText(body, "plain", "utf-8")
    msg["From"] = sender
    msg["To"] = sender
    msg["Subject"] = subject
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as server:
        server.login(sender, password)
        server.sendmail(sender, sender, msg.as_string())


def run_cycle():
    if os.path.exists("state/EMERGENCY_STOP"):
        print("EMERGENCY_STOP detected.")
        return

    state = load_json(STATE_PATH, default_state())
    base = default_state()
    for k, v in base.items():
        if k not in state or state[k] is None:
            state[k] = v

    if state.get("content_lang") != CONTENT_LANG:
        state["content_lang"] = CONTENT_LANG
        state["next_index"] = 0
        state["seen_signatures"] = []

    if not isinstance(state.get("next_index"), int):
        state["next_index"] = 0
    if not isinstance(state.get("history"), list):
        state["history"] = []
    if not isinstance(state.get("seen_signatures"), list):
        state["seen_signatures"] = []
    if not isinstance(state.get("evaluated_agents"), list):
        state["evaluated_agents"] = []
    if not isinstance(state.get("agent_scores"), dict):
        state["agent_scores"] = {str(i): 100 for i in AGENTS}
    for i in range(1, 23):
        state["agent_scores"].setdefault(str(i), 100)

    published = load_json(PUBLISHED_PATH, {"items": []})
    if not isinstance(published, dict) or not isinstance(published.get("items"), list):
        published = {"items": []}

    task = TASKS[state["next_index"] % len(TASKS)]
    researcher_id = task["researcher"]
    producer_id = task["producer"]
    reviewers = task["reviewers"]
    worked_ids = set()

    try:
        web_titles = fetch_web_context(task["query"])
        web_note = "\n".join(f"- {t}" for t in web_titles) if web_titles else "No web titles available."

        research_note = ""
        if researcher_id != producer_id:
            worked_ids.add(researcher_id)
            r_prompt = (
                f"You are Agent {researcher_id} ({AGENTS[researcher_id]['name']}).\n"
                f"Trending web titles:\n{web_note}\n\n"
                f"Propose 3 original, non-cliché angles IN ENGLISH for this task: {task['brief']}"
            )
            research_note = ask_llm(r_prompt)

        worked_ids.add(producer_id)
        attempt = 1
        max_attempts = 3
        feedback = ""
        draft = ""
        votes = []
        approvals = 0
        approved = False
        dedup_ok = True

        reviewer_focus = [
            "Evaluate artistic quality, engagement, completeness of scenes, and sensory details. Award 85+ for strong complete work.",
            "Evaluate originality, no similarity to copyrighted works, audience safety, and age-appropriateness.",
            "Evaluate compliance with platform policies, AI disclosure, and intellectual property. Reply in English JSON.",
        ]

        while attempt <= max_attempts:
            prod_prompt = (
                f"You are Agent {producer_id} ({AGENTS[producer_id]['name']}).\n"
                f"Task: {task['brief']}\n"
                f"Trending web context:\n{web_note}\n"
                f"Research notes:\n{research_note}\n\n"
            )
            if feedback:
                prod_prompt += f"Fix these exact issues with high quality:\n{feedback}\n\n"
            prod_prompt += (
                "Mandatory quality rules to score 90+:\n"
                "1) Write the ENTIRE deliverable in natural, native-level ENGLISH.\n"
                "2) Must be 100% complete with rich sensory details, dialogue, and clear structure (scenes/pages/verses).\n"
                "3) Start with a clear 'Title: ...' line.\n"
                "4) 100% original. No copyrighted characters or lyrics.\n"
                "5) End with this exact line: AI Disclosure: Yes\n"
            )

            draft = ask_llm(prod_prompt)
            dedup_ok = build_signature(draft) not in state.get("seen_signatures", [])

            votes = []
            for idx, rev_id in enumerate(reviewers):
                worked_ids.add(rev_id)
                focus = reviewer_focus[idx % 3]
                rev_prompt = (
                    f"You are independent reviewer Agent {rev_id} ({AGENTS[rev_id]['name']}).\n"
                    f"Your criterion: {focus}\n"
                    f"Task: {task['brief']}\n"
                    f"Proposed work:\n{draft}\n\n"
                    'Reply ONLY with valid JSON: {"score": 0-100, "pass": true, "reason": "brief reason", "fixes": "specific fixes if any"}'
                )
                raw = ask_llm(rev_prompt)
                parsed = extract_json(raw) or {}
                try:
                    score = int(parsed.get("score", 0))
                except Exception:
                    score = 0
                passed = bool(parsed.get("pass", False)) and score >= 80
                votes.append({
                    "agent_id": rev_id,
                    "score": score,
                    "pass": passed,
                    "reason": str(parsed.get("reason", "")).strip()[:500] or "reason",
                    "fixes": str(parsed.get("fixes", "")).strip()[:500],
                })

            approvals = sum(1 for v in votes if v["pass"])
            approved = (approvals == 3) and dedup_ok

            if approved or attempt == max_attempts:
                break

            feedback = "\n".join(
                f"- Agent {v['agent_id']}: {v['fixes'] or v['reason']}" for v in votes if not v["pass"]
            )
            attempt += 1

        worked_ids.add(21)
        rubber_stamp = (
            len(set(v["score"] for v in votes)) == 1
            and len(set(v["reason"] for v in votes)) == 1
        )
        audit_note = "تنبيه: موافقة شكلية محتملة" if rubber_stamp else "تقييمات مستقلة طبيعية"
        if rubber_stamp:
            approved = False

        pkg_rel = None
        title_used = task["id"]
        img_used = None
        docx_ok = False
        audio_used = None
        video_used = None
        yt_id = None
        yt_note = None
        if approved:
            pkg_rel, title_used, img_used, docx_ok, audio_used, video_used, yt_id, yt_note = build_package(task, draft, title_used)
            state.setdefault("seen_signatures", []).append(build_signature(draft))

            if yt_id:
                published.setdefault("items", []).append({
                    "task_id": task["id"],
                    "title": title_used,
                    "platform": "YouTube (auto-private)",
                    "url": f"https://youtu.be/{yt_id}",
                    "published_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    "status": "private_ready_to_publish",
                })
                save_json(PUBLISHED_PATH, published)

        worked_ids.add(22)
        record = {
            "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "task_id": task["id"],
            "team": task["team"],
            "language": "en",
            "attempts": attempt,
            "votes": votes,
            "approvals": approvals,
            "approved": approved,
            "audit_note": audit_note,
            "output_path": pkg_rel,
            "youtube_video_id": yt_id,
        }
        state["history"].append(record)
        state["next_index"] = int(state.get("next_index", 0)) + 1
        eval_set = set(state.get("evaluated_agents", []))
        eval_set.update(worked_ids)
        state["evaluated_agents"] = sorted(eval_set)

        for v in votes:
            state["agent_scores"][str(v["agent_id"])] = v["score"]
        state["agent_scores"][str(producer_id)] = 95 if approved else 70

        save_json(STATE_PATH, state)

        external = {8, 11, 12, 15, 18}
        dash = []
        for aid in range(1, 23):
            if aid in worked_ids:
                st = "✅ خدام اليوم"
            elif aid in external:
                st = "🔌 رفع/ربط خارجي يدوي"
            elif aid == 20:
                st = "🛠️ مراقبة تقنية"
            else:
                st = "⏳ في الانتظار"
            sc = state["agent_scores"].get(str(aid), 100)
            dash.append(f"- {aid:02d}. {AGENTS[aid]['name']}: {st} | {sc}/100")

        lines = [
            "📊 تقرير Agent 22 — النسخة v7 (إنجليزية + رفع YouTube اختياري)",
            f"🕒 {record['timestamp_utc']}",
            f"📌 المهمة: {task['id']} ({task['team']}) | اللغة: English | المحاولات: {attempt}",
            f"🌐 عناوين ويب مستعملة: {len(web_titles)}",
            "",
            "🗳️ التصويت الثلاثي:",
        ]
        for v in votes:
            st = "موافق ✅" if v["pass"] else "رافض ❌"
            lines.append(f"- وكيل {v['agent_id']}: {v['score']}/100 — {st} | {v['reason']}")

        lines += [
            "",
            f"⚖️ القرار: {approvals}/3 — {'معتمد ✅' if approved else 'مرفوض ❌'}",
            f"🔍 Agent 21: {audit_note}",
            f"📦 الحزمة: {pkg_rel if pkg_rel else 'لا يوجد'}",
            f"📄 DOCX: {'جاهز ✅' if docx_ok else 'غير متوفر'}",
            f"🖼️ الصورة: {img_used if img_used else 'غير متوفرة'}",
            f"🎙️ الصوت (EN): {audio_used if audio_used else 'غير متوفر'}",
            f"🎬 الفيديو (EN): {video_used if video_used else 'غير متوفر'}",
            f"▶️ YouTube: {('Private: https://youtu.be/' + yt_id) if yt_id else ('لم يتم الرفع التلقائي (' + str(yt_note) + ')')}",
            "",
            "🤖 لوحة الـ 22 وكيلاً:",
            *dash,
            "",
            f"🚀 منتجات منشورة مسجلة: {len(published.get('items', []))}",
            "📈 الأرباح: غير متاح (0 اختلاق).",
            "💸 المصاريف: 0 درهم.",
            f"🎯 المهمة القادمة: {TASKS[state['next_index'] % len(TASKS)]['id']}",
            "",
            "🔎 مقتطف (EN):",
            draft[:350],
        ]
        send_email(f"📊 Agent 22 v7 [EN] — {task['id']} ({approvals}/3)", "\n".join(lines))
        print("CYCLE COMPLETED v7 (EN)")

    except Exception as e:
        err_body = (
            "⚠️ تنبيه تقني من Agent 22\n"
            f"🕒 {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n"
            f"📌 المهمة: {task['id']}\n"
            f"❌ السبب: {e}\n"
        )
        try:
            send_email("⚠️ [Agent 22] خطأ تقني", err_body)
        except Exception as mail_err:
            print("Failed to send error email:", mail_err)
        print("CYCLE FAILED GRACEFULLY:", e)


if __name__ == "__main__":
    run_cycle()
