import os
import json
import re
import hashlib
import smtplib
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.mime.text import MIMEText

STATE_PATH = "state/state.json"
PUBLISHED_PATH = "state/published.json"
OUTPUTS_DIR = "outputs"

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
        "brief": (
            "أغنية أطفال أصلية بالعربية كاملة: عنوان، ستايل Suno (Genre, BPM, Key, Mood, Instruments)، "
            "كلمات كاملة ومنظمة (مقطع 1، كورس، مقطع 2، كورس، جسر، كورس نهائي) بلا رموز غريبة."
        ),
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

GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
]
GEMINI_MODELS = ["gemini-flash-latest"]


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def post_json(url, payload, headers, timeout=35):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def call_groq(prompt):
    key = os.environ["GROQ_API_KEY"].strip()
    last_error = None
    for model in GROQ_MODELS:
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
                "User-Agent": "Mozilla/5.0 (AgentSystem/6.0)",
            }
            res = post_json(url, payload, headers, timeout=35)
            text = res["choices"][0]["message"]["content"]
            if text and text.strip():
                print(f"Groq OK ({model})")
                return text
        except Exception as e:
            print(f"Groq failed ({model}): {e}")
            last_error = e
    raise RuntimeError(f"All Groq failed: {last_error}")


def call_gemini(prompt):
    key = os.environ["GEMINI_API_KEY"].strip()
    last_error = None
    for model in GEMINI_MODELS:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.5},
            }
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (AgentSystem/6.0)",
            }
            res = post_json(url, payload, headers, timeout=25)
            text = res["candidates"][0]["content"]["parts"][0]["text"]
            if text and text.strip():
                print(f"Gemini OK ({model})")
                return text
        except Exception as e:
            print(f"Gemini failed ({model}): {e}")
            last_error = e
    raise RuntimeError(f"All Gemini failed: {last_error}")


def ask_llm(prompt):
    try:
        return call_groq(prompt)
    except Exception as e:
        print("Switching to Gemini:", e)
    return call_gemini(prompt)


def fetch_web_context(query):
    # أداة بحث مجانية بلا مفتاح: Google News RSS ثم Wikipedia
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


def build_package(task, draft):
    pkg_dir = os.path.join(OUTPUTS_DIR, task["id"])
    os.makedirs(pkg_dir, exist_ok=True)
    with open(os.path.join(pkg_dir, "content.md"), "w", encoding="utf-8") as f:
        f.write(draft)

    # استخراج عنوان وSEO بطلب صغير (اختياري)
    seo_raw = ask_llm(
        f"من النص التالي، استخرج JSON فقط فيه: title, description, tags (list), keywords (list):\n\n{draft[:1500]}"
    )
    seo = extract_json(seo_raw) or {
        "title": task["id"],
        "description": task["brief"],
        "tags": task["team"],
        "keywords": [task["team"]],
    }

    with open(os.path.join(pkg_dir, "seo_pack.json"), "w", encoding="utf-8") as f:
        json.dump(seo, f, ensure_ascii=False, indent=2)

    meta = {
        "task_id": task["id"],
        "team": task["team"],
        "approved_3_of_3": True,
        "upload_target": task["upload_target"],
        "manual_upload_required": True,
        "ai_disclosure_required": True,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    with open(os.path.join(pkg_dir, "metadata.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    if task["team"] == "songs":
        with open(os.path.join(pkg_dir, "suno_prompt.txt"), "w", encoding="utf-8") as f:
            f.write("Style: Arabic kids pop, cheerful, C Major, 90 BPM, acoustic instruments\n")
            f.write("Lyrics:\n" + draft)

    with open(os.path.join(pkg_dir, "README_UPLOAD.md"), "w", encoding="utf-8") as f:
        f.write(
            f"# حزمة الرفع اليدوي — {task['id']}\n\n"
            f"- الوجهة: {task['upload_target']}\n"
            "- الملفات: content.md + seo_pack.json + metadata.json\n"
            "- يجب الإفصاح عن استخدام الذكاء الاصطناعي عند الرفع.\n"
            "- بعد الرفع: سجل الرابط في state/published.json.\n"
        )
    return f"{pkg_dir}/content.md"


def run_cycle():
    if os.path.exists("state/EMERGENCY_STOP"):
        print("EMERGENCY_STOP detected.")
        return

    state = load_json(STATE_PATH, {
        "next_index": 0,
        "history": [],
        "seen_signatures": [],
        "evaluated_agents": [],
        "agent_scores": {str(i): 100 for i in AGENTS},
    })
    published = load_json(PUBLISHED_PATH, {"items": []})

    task = TASKS[state["next_index"] % len(TASKS)]
    researcher_id = task["researcher"]
    producer_id = task["producer"]
    reviewers = task["reviewers"]
    worked_ids = set()

    # 1) بحث حقيقي من الويب (RSS/Wiki)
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

    # 2) إنتاج ومراجعة 3/3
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

    # 3) تدقيق Agent 21
    worked_ids.add(21)
    rubber_stamp = (
        len(set(v["score"] for v in votes)) == 1
        and len(set(v["reason"] for v in votes)) == 1
    )
    audit_note = "تنبيه: موافقة شكلية محتملة" if rubber_stamp else "تقييمات مستقلة طبيعية"
    if rubber_stamp:
        approved = False

    # 4) حزمة الرفع
    pkg_rel = None
    if approved:
        pkg_rel = build_package(task, draft)
        state.setdefault("seen_signatures", []).append(build_signature(draft))

    # 5) حفظ الذاكرة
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
    state["next_index"] += 1
    eval_set = set(state.get("evaluated_agents", []))
    eval_set.update(worked_ids)
    state["evaluated_agents"] = sorted(eval_set)

    for v in votes:
        state["agent_scores"][str(v["agent_id"])] = v["score"]
    state["agent_scores"][str(producer_id)] = 95 if approved else 65

    save_json(STATE_PATH, state)

    # 6) لوحة الـ 22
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

    # 7) الإيميل
    lines = [
        "📊 تقرير Agent 22 — النسخة v3 (بحث ويب + حزم نشر)",
        f"🕒 {record['timestamp_utc']}",
        f"📌 المهمة: {task['id']} ({task['team']}) | المحاولات: {attempt}",
        f"🌐 عناوين ويب مستعملة فـ البحث: {len(web_titles)}",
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
        f"📦 حزمة النشر: {pkg_rel if pkg_rel else 'لا يوجد'}",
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
        draft[:400],
    ]
    body = "\n".join(lines)

    sender = os.environ["GMAIL_USER"].strip()
    password = os.environ["GMAIL_APP_PASSWORD"].replace(" ", "").strip()
    msg = MIMEText(body, "plain", "utf-8")
    msg["From"] = sender
    msg["To"] = sender
    msg["Subject"] = f"📊 Agent 22 v3 — {task['id']} ({approvals}/3)"
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as server:
        server.login(sender, password)
        server.sendmail(sender, sender, msg.as_string())

    print("CYCLE COMPLETED v3")


if __name__ == "__main__":
    run_cycle()
