import os
import json
import re
import time
import hashlib
import smtplib
import urllib.request
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.mime.text import MIMEText

STATE_PATH = "state/state.json"
PUBLISHED_PATH = "state/published.json"
OUTPUTS_DIR = "outputs"

LLM_DELAY_SECONDS = 4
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
        "id": "horror_01",
        "team": "horror",
        "researcher": 1,
        "producer": 2,
        "reviewers": [3, 9, 19],
        "query": "قصص رعب يوتيوب",
        "brief": "قصة رعب أصلية قصيرة بالعربية: عنوان، هوك، سيناريو كامل للمشاهد، ونهاية قوية.",
        "upload_target": "YouTube (يدوي)",
    },
    {
        "id": "kids_01",
        "team": "kids",
        "researcher": 4,
        "producer": 5,
        "reviewers": [6, 9, 19],
        "query": "قصص أطفال تعليمية",
        "brief": "حلقة أطفال تعليمية أصلية بالعربية: شخصيات أصلية، هدف تعليمي واحد، سيناريو مشاهد كامل ومبسط وآمن.",
        "upload_target": "YouTube Kids (يدوي)",
    },
    {
        "id": "songs_01",
        "team": "songs",
        "researcher": 7,
        "producer": 7,
        "reviewers": [9, 3, 19],
        "query": "أغاني أطفال",
        "brief": "أغنية أطفال أصلية بالعربية كاملة: عنوان، ستايل Suno (Genre, BPM, Key, Mood, Instruments)، كلمات كاملة ومنظمة (مقطع 1، كورس، مقطع 2، كورس، جسر، كورس نهائي) بلا رموز غريبة.",
        "upload_target": "Suno (حسابك) ثم DistroKid (يدوي)",
    },
    {
        "id": "kdp_01",
        "team": "kdp",
        "researcher": 13,
        "producer": 14,
        "reviewers": [15, 3, 19],
        "query": "كتب أطفال Amazon KDP",
        "brief": "كتاب أصلي لـ Amazon KDP: العنوان، الفكرة، مخطط الفصول كاملاً، الوصف التسويقي، والكلمات المفتاحية.",
        "upload_target": "Amazon KDP (يدوي)",
    },
    {
        "id": "marketing_01",
        "team": "marketing",
        "researcher": 16,
        "producer": 17,
        "reviewers": [18, 19, 21],
        "query": "تسويق رقمي عضوي",
        "brief": "خطة SEO وتسويق عضوي أصلية: عناوين، أوصاف، كلمات مفتاحية، واستراتيجية نشر عضوي 100% بلا وسائل وهمية.",
        "upload_target": "منصات عضوية (يدوي)",
    },
]

GROQ_MODELS = ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]
GEMINI_MODELS = ["gemini-flash-latest"]


def default_state():
    return {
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
                time.sleep(min(int(retry_after), 30))
            except Exception:
                time.sleep(10)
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
                    "temperature": 0.5,
                    "messages": [{"role": "user", "content": prompt}],
                }
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {key}",
                    "User-Agent": "Mozilla/5.0 (AgentSystem/8.0)",
                }
                res = post_json(url, payload, headers, timeout=40)
                text = res["choices"][0]["message"]["content"]
                if text and text.strip():
                    print(f"Groq OK ({model}) attempt {attempt}")
                    return text
            except Exception as e:
                print(f"Groq failed ({model}) attempt {attempt}: {e}")
                last_error = e
                wait_s = 5 * attempt
                print(f"Waiting {wait_s}s before retry...")
                time.sleep(wait_s)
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
                    "generationConfig": {"temperature": 0.5},
                }
                headers = {
                    "Content-Type": "application/json",
                    "User-Agent": "Mozilla/5.0 (AgentSystem/8.0)",
                }
                res = post_json(url, payload, headers, timeout=45)
                text = res["candidates"][0]["content"]["parts"][0]["text"]
                if text and text.strip():
                    print(f"Gemini OK ({model}) attempt {attempt}")
                    return text
            except Exception as e:
                print(f"Gemini failed ({model}) attempt {attempt}: {e}")
                last_error = e
                time.sleep(6 * attempt)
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
        url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(query) + "&hl=ar&gl=MA&ceid=MA:ar"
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
            url = "https://ar.wikipedia.org/w/api.php?action=query&list=search&srlimit=5&format=json&srsearch=" + urllib.parse.quote(query)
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
        doc.add_heading(title, level=1)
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
        try:
            import arabic_reshaper
            from bidi.algorithm import get_display
            reshape_ok = True
        except Exception:
            reshape_ok = False

        if team in ("songs", "distribution"):
            size = (3000, 3000)
            bg = (25, 35, 70)
            fg = (255, 215, 0)
        elif team == "kdp":
            size = (1600, 2560)
            bg = (250, 240, 220)
            fg = (40, 40, 40)
        else:
            size = (1280, 720)
            bg = (20, 20, 30)
            fg = (255, 255, 255)

        img = Image.new("RGB", size, bg)
        draw = ImageDraw.Draw(img)

        font_paths = [
            "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
        font_size = int(min(size) * 0.06)
        font = ImageFont.load_default()
        for fp in font_paths:
            if os.path.exists(fp):
                try:
                    font = ImageFont.truetype(fp, font_size)
                    break
                except Exception:
                    pass

        if reshape_ok:
            try:
                shaped = get_display(arabic_reshaper.reshape(title[:80]))
            except Exception:
                shaped = title[:80]
        else:
            shaped = title[:80]

        bbox = draw.textbbox((0, 0), shaped, font=font)
        w = bbox[2] - bbox[0]
        h = bbox[3] - bbox[1]
        draw.text(((size[0] - w) / 2, (size[1] - h) / 2), shaped, fill=fg, font=font)
        img.save(out_path)
        return True
    except Exception as e:
        print("Cover failed:", e)
        return False


def local_seo(title_candidate, brief, team):
    return {
        "title": title_candidate[:80],
        "description": brief[:180],
        "tags": [team, "original", "arabic", "ai-assisted"],
        "keywords": [team, "محتوى أصلي", "ذكاء اصطناعي"],
    }


def build_package(task, draft):
    pkg_dir = os.path.join(OUTPUTS_DIR, task["id"])
    os.makedirs(pkg_dir, exist_ok=True)

    with open(os.path.join(pkg_dir, "content.md"), "w", encoding="utf-8") as f:
        f.write(draft)

    first_line = ""
    for line in draft.split("\n"):
        if line.strip():
            first_line = re.sub(r"[#*_`]", "", line.strip())
            break
    title = (first_line or task["id"])[:80]

    seo = local_seo(title, task["brief"], task["team"])
    save_json(os.path.join(pkg_dir, "seo_pack.json"), seo)

    docx_ok = generate_docx(draft, os.path.join(pkg_dir, "manuscript.docx"), title)
    if task["team"] in ("songs", "distribution"):
        img_name = "cover_3000.png"
    elif task["team"] == "kdp":
        img_name = "cover_book.png"
    else:
        img_name = "thumbnail.png"
    img_ok = make_cover_image(title, task["team"], os.path.join(pkg_dir, img_name))

    meta = {
        "task_id": task["id"],
        "team": task["team"],
        "title": title,
        "approved_3_of_3": True,
        "upload_target": task["upload_target"],
        "manual_upload_required": True,
        "ai_disclosure_required": True,
        "files": {
            "content_md": "content.md",
            "manuscript_docx": "manuscript.docx" if docx_ok else None,
            "cover_image": img_name if img_ok else None,
            "seo_pack": "seo_pack.json",
        },
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    save_json(os.path.join(pkg_dir, "metadata.json"), meta)

    if task["team"] == "songs":
        with open(os.path.join(pkg_dir, "suno_prompt.txt"), "w", encoding="utf-8") as f:
            f.write("Style: Arabic kids pop, cheerful, C Major, 90 BPM, acoustic\n")
            f.write("Lyrics:\n" + draft)

    with open(os.path.join(pkg_dir, "README_UPLOAD.md"), "w", encoding="utf-8") as f:
        f.write(
            f"# حزمة الرفع — {task['id']}\n\n"
            f"- العنوان: {title}\n"
            f"- الوجهة: {task['upload_target']}\n"
            f"- manuscript.docx: {'جاهز' if docx_ok else 'غير متوفر'}\n"
            f"- cover: {img_name if img_ok else 'غير متوفر'}\n"
            "- الإفصاح عن AI إلزامي.\n"
            "- بعد الرفع سجل الرابط في state/published.json\n"
        )

    return f"{pkg_dir}/content.md", title, img_name if img_ok else None, docx_ok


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
        web_note = "\n".join(f"- {t}" for t in web_titles) if web_titles else "لا توجد عناوين متاحة."

        research_note = ""
        if researcher_id != producer_id:
            worked_ids.add(researcher_id)
            r_prompt = (
                f"أنت الوكيل {researcher_id} ({AGENTS[researcher_id]['name']}).\n"
                f"عناوين رائجة من الويب:\n{web_note}\n\n"
                f"اقترح 3 زوايا أصلية لمهمة: {task['brief']}"
            )
            research_note = ask_llm(r_prompt)

        worked_ids.add(producer_id)
        attempt = 1
        max_attempts = 2
        feedback = ""
        draft = ""
        votes = []
        approvals = 0
        approved = False
        dedup_ok = True

        reviewer_focus = [
            "قيّم الجودة الفنية والجاذبية والالتزام الكامل بالمطلوب (اكتمال النص).",
            "قيّم الأصالة وعدم التشابه مع أعمال محمية والسلامة.",
            "قيّم الامتثال لسياسات المنصات وإفصاح الذكاء الاصطناعي والملكية الفكرية.",
        ]

        while attempt <= max_attempts:
            prod_prompt = (
                f"أنت الوكيل {producer_id} ({AGENTS[producer_id]['name']}).\n"
                f"المهمة: {task['brief']}\n"
                f"عناوين ويب حديثة:\n{web_note}\n"
                f"ملاحظات البحث:\n{research_note}\n\n"
            )
            if feedback:
                prod_prompt += f"صلّح النقاط التالية:\n{feedback}\n\n"
            prod_prompt += (
                "شروط إلزامية:\n"
                "1) نص مكتمل 100% وجاهز.\n"
                "2) أصلية 100% وبالعربية.\n"
                "3) اختم بالسطر: إفصاح الذكاء الاصطناعي: نعم\n"
            )

            draft = ask_llm(prod_prompt)
            dedup_ok = build_signature(draft) not in state.get("seen_signatures", [])

            votes = []
            for idx, rev_id in enumerate(reviewers):
                worked_ids.add(rev_id)
                focus = reviewer_focus[idx % 3]
                rev_prompt = (
                    f"أنت المراجع {rev_id} ({AGENTS[rev_id]['name']}).\n"
                    f"المعيار: {focus}\n"
                    f"العمل:\n{draft}\n\n"
                    'أجب بـ JSON فقط: {"score": 0-100, "pass": true, "reason": "سبب", "fixes": "إصلاح"}'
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
                    "reason": str(parsed.get("reason", "")).strip()[:200] or "سبب",
                    "fixes": str(parsed.get("fixes", "")).strip()[:200],
                })

            approvals = sum(1 for v in votes if v["pass"])
            approved = (approvals == 3) and dedup_ok

            if approved or attempt == max_attempts:
                break

            feedback = "\n".join(
                f"- وكيل {v['agent_id']}: {v['fixes'] or v['reason']}" for v in votes if not v["pass"]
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
        if approved:
            pkg_rel, title_used, img_used, docx_ok = build_package(task, draft)
            state.setdefault("seen_signatures", []).append(build_signature(draft))

        worked_ids.add(22)
        record = {
            "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "task_id": task["id"],
            "team": task["team"],
            "attempts": attempt,
            "votes": votes,
            "approvals": approvals,
            "approved": approved,
            "audit_note": audit_note,
            "output_path": pkg_rel,
        }
        state["history"].append(record)
        state["next_index"] = int(state.get("next_index", 0)) + 1
        eval_set = set(state.get("evaluated_agents", []))
        eval_set.update(worked_ids)
        state["evaluated_agents"] = sorted(eval_set)

        for v in votes:
            state["agent_scores"][str(v["agent_id"])] = v["score"]
        state["agent_scores"][str(producer_id)] = 95 if approved else 65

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
            "📊 تقرير Agent 22 — النسخة v4.2 (مع حماية Rate Limit)",
            f"🕒 {record['timestamp_utc']}",
            f"📌 المهمة: {task['id']} ({task['team']}) | المحاولات: {attempt}",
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
            "",
            "🤖 لوحة الـ 22 وكيلاً:",
            *dash,
            "",
            f"🚀 منتجات منشورة مسجلة يدوياً: {len(published.get('items', []))}",
            "📈 الأرباح: غير متاح (0 اختلاق).",
            "💸 المصاريف: 0 درهم.",
            f"🎯 المهمة القادمة: {TASKS[state['next_index'] % len(TASKS)]['id']}",
            "",
            "🔎 مقتطف:",
            draft[:350],
        ]
        send_email(f"📊 Agent 22 v4.2 — {task['id']} ({approvals}/3)", "\n".join(lines))
        print("CYCLE COMPLETED v4.2")

    except Exception as e:
        err_body = (
            "⚠️ تنبيه تقني من Agent 22\n"
            f"🕒 {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n"
            f"📌 المهمة: {task['id']}\n"
            f"❌ السبب: {e}\n\n"
            "تم إيقاف الدورة بسلام بلا اختلاق نتائج. غادي نعاود المحاولة فـ الدورة القادمة."
        )
        try:
            send_email("⚠️ [Agent 22] خطأ تقني فـ الدورة", err_body)
        except Exception as mail_err:
            print("Failed to send error email:", mail_err)
        print("CYCLE FAILED GRACEFULLY:", e)


if __name__ == "__main__":
    run_cycle()
