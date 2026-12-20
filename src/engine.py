import os
import json
import re
import smtplib
import urllib.request
import urllib.error
from datetime import datetime, timezone
from email.mime.text import MIMEText

STATE_PATH = "state/state.json"

AGENTS = {
    1: {"name": "باحث سوق الرعب", "team": "horror", "approve": False},
    2: {"name": "كاتب قصص الرعب", "team": "horror", "approve": False},
    3: {"name": "منتج ومقيّم جودة الرعب", "team": "horror", "approve": True},
    4: {"name": "باحث أفكار الأطفال", "team": "kids", "approve": False},
    5: {"name": "كاتب سيناريوهات الأطفال", "team": "kids", "approve": False},
    6: {"name": "منتج ومقيّم جودة الأطفال", "team": "kids", "approve": True},
    7: {"name": "كاتب كلمات الأغاني", "team": "songs", "approve": False},
    8: {"name": "منتج Suno", "team": "songs", "approve": False},
    9: {"name": "مراجع الجودة الصوتية والأصالة", "team": "songs", "approve": True},
    10: {"name": "مجهز حزمة التوزيع", "team": "distribution", "approve": False},
    11: {"name": "ناشر DistroKid", "team": "distribution", "approve": False},
    12: {"name": "محلل استماع DistroKid", "team": "distribution", "approve": True},
    13: {"name": "باحث فرص KDP", "team": "kdp", "approve": False},
    14: {"name": "مؤلف ومصمم KDP", "team": "kdp", "approve": False},
    15: {"name": "مدقق جودة KDP", "team": "kdp", "approve": True},
    16: {"name": "محسّن SEO", "team": "marketing", "approve": False},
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
        "producer": 2,
        "reviewers": [3, 9, 19],
        "brief": "اقترح فكرة قصة رعب أصلية قصيرة بالعربية مع العنوان والهوك وملخص السيناريو."
    },
    {
        "id": "kids_01",
        "team": "kids",
        "producer": 5,
        "reviewers": [6, 9, 19],
        "brief": "اقترح فكرة حلقة أطفال تعليمية أصلية بالعربية مع الشخصيات والهدف التعليمي."
    },
    {
        "id": "songs_01",
        "team": "songs",
        "producer": 7,
        "reviewers": [9, 3, 19],
        "brief": "اقترح فكرة أغنية أطفال أصلية بالعربية مع الكلمات واللحن المقترح لـ Suno."
    },
    {
        "id": "kdp_01",
        "team": "kdp",
        "producer": 14,
        "reviewers": [15, 3, 19],
        "brief": "اقترح فكرة كتاب أصلي لـ Amazon KDP مع العنوان والوصف والكلمات المفتاحية."
    },
    {
        "id": "marketing_01",
        "team": "marketing",
        "producer": 16,
        "reviewers": [18, 19, 21],
        "brief": "اقترح خطة SEO عضوية أصلية لمحتوى يوتيوب بدون أي وسائل وهمية."
    },
]

GEMINI_MODELS = [
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
    "gemini-flash-latest",
]

GROQ_MODELS = [
    "llama-3.1-8b-instant",
    "openai/gpt-oss-20b",
    "llama-3.3-70b-versatile",
]


def load_state():
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "next_index": 0,
        "history": [],
        "agent_scores": {str(i): 100 for i in AGENTS}
    }


def save_state(state):
    os.makedirs("state", exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def post_json(url, payload, headers, timeout=45):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def call_gemini(prompt):
    key = os.environ["GEMINI_API_KEY"].strip()
    last_error = None
    for model in GEMINI_MODELS:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.6}
            }
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (AgentSystem/3.0)"
            }
            res = post_json(url, payload, headers, timeout=45)
            text = res["candidates"][0]["content"]["parts"][0]["text"]
            if text and text.strip():
                print(f"Gemini OK ({model})")
                return text
        except Exception as e:
            print(f"Gemini failed ({model}): {e}")
            last_error = e
    raise RuntimeError(f"All Gemini models failed: {last_error}")


def call_groq(prompt):
    key = os.environ["GROQ_API_KEY"].strip()
    last_error = None
    for model in GROQ_MODELS:
        try:
            url = "https://api.groq.com/openai/v1/chat/completions"
            payload = {
                "model": model,
                "temperature": 0.6,
                "messages": [{"role": "user", "content": prompt}]
            }
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
                "User-Agent": "Mozilla/5.0 (AgentSystem/3.0)"
            }
            res = post_json(url, payload, headers, timeout=45)
            text = res["choices"][0]["message"]["content"]
            if text and text.strip():
                print(f"Groq OK ({model})")
                return text
        except Exception as e:
            print(f"Groq failed ({model}): {e}")
            last_error = e
    raise RuntimeError(f"All Groq models failed: {last_error}")


def ask_llm(prompt):
    try:
        return call_gemini(prompt)
    except Exception as e:
        print("Switching to Groq:", e)
    return call_groq(prompt)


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


def run_cycle():
    state = load_state()
    task = TASKS[state["next_index"] % len(TASKS)]
    producer_id = task["producer"]
    reviewers = task["reviewers"]

    # 1. إنتاج المسودة
    prod_prompt = (
        f"أنت الوكيل {producer_id} ({AGENTS[producer_id]['name']}). "
        f"المطلوب: {task['brief']} "
        "اكتب النتيجة بالعربية، بأسلوب احترافي وأصلي 100%، ووضح هل تحتاج إفصاح ذكاء اصطناعي (نعم/لا)."
    )
    draft = ask_llm(prod_prompt)

    # 2. تصويت 3/3 مستقل
    reviewer_focus = [
        "قيّم الجودة الفنية والجاذبية والاحترافية.",
        "قيّم الأصالة وعدم التشابه مع أعمال محمية والملاءمة للجمهور.",
        "قيّم الامتثال لسياسات المنصات (YouTube/KDP/DistroKid) والإفصاح والملكية الفكرية."
    ]

    votes = []
    for idx, rev_id in enumerate(reviewers):
        focus = reviewer_focus[idx % len(reviewer_focus)]
        rev_prompt = (
            f"أنت الوكيل المراجع المستقل {rev_id} ({AGENTS[rev_id]['name']}).\n"
            f"مهمتك: {focus}\n"
            f"المهمة الأصلية: {task['brief']}\n"
            f"العمل المقترح:\n{draft}\n\n"
            "أجب حصراً بصيغة JSON صالحة فقط بلا أي كلام إضافي:\n"
            '{"score": 0-100, "pass": true, "reason": "سبب مختصر"}'
        )
        raw = ask_llm(rev_prompt)
        parsed = extract_json(raw)

        if not parsed:
            parsed = {"score": 0, "pass": False, "reason": "فشل تحليل JSON من المراجع"}

        try:
            score = int(parsed.get("score", 0))
        except Exception:
            score = 0

        passed = bool(parsed.get("pass", False)) and score >= 80
        reason = str(parsed.get("reason", "")).strip()[:200]

        votes.append({
            "agent_id": rev_id,
            "score": score,
            "pass": passed,
            "reason": reason or "لا يوجد سبب"
        })

    approvals = sum(1 for v in votes if v["pass"])
    approved = (approvals == 3)

    # 3. تدقيق المدقق المستقل Agent 21
    scores_only = [v["score"] for v in votes]
    reasons_only = [v["reason"] for v in votes]
    if len(set(scores_only)) == 1 and len(set(reasons_only)) == 1:
        audit_note = "تنبيه: تشابه غير طبيعي في التقييمات (احتمال موافقة شكلية)"
    else:
        audit_note = "تقييمات مستقلة طبيعية"

    # 4. حفظ الذاكرة الدائمة
    record = {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "task_id": task["id"],
        "team": task["team"],
        "producer_id": producer_id,
        "draft_preview": draft[:500],
        "votes": votes,
        "approvals": approvals,
        "status": "APPROVED_3_OF_3" if approved else "REJECTED_NEEDS_REVISION",
        "audit_note": audit_note
    }

    state["history"].append(record)
    state["next_index"] += 1
    for v in votes:
        state["agent_scores"][str(v["agent_id"])] = v["score"]

    save_state(state)

    # 5. بناء التقرير اليومي
    lines = [
        "📊 تقرير المدير العام (Agent 22)",
        f"🕒 الوقت: {record['timestamp_utc']}",
        f"📌 المهمة: {task['id']} — الفريق: {task['team']}",
        f"✍️ الوكيل المنتج: {producer_id} ({AGENTS[producer_id]['name']})",
        "",
        "🗳️ نتيجة التصويت الثلاثي المستقل:",
    ]

    for v in votes:
        st = "موافق ✅" if v["pass"] else "رافض ❌"
        lines.append(
            f"- الوكيل {v['agent_id']} ({AGENTS[v['agent_id']]['name']}): "
            f"{v['score']}/100 — {st} | {v['reason']}"
        )

    lines += [
        "",
        f"⚖️ القرار النهائي: {approvals}/3 — "
        f"{'معتمد ✅' if approved else 'مرفوض وإعادة للتصحيح ❌'}",
        f"🔍 تدقيق Agent 21: {audit_note}",
        "",
        "📈 الإحصائيات والأرباح الفعلية: غير متاح حالياً (بانتظار ربط الحسابات الرسمية).",
        "💸 المصاريف الإضافية: 0 درهم.",
        "",
        "🔎 مقتطف من العمل المنتج:",
        draft[:700]
    ]

    body = "\n".join(lines)

    # 6. إرسال الإيميل
    sender = os.environ["GMAIL_USER"].strip()
    password = os.environ["GMAIL_APP_PASSWORD"].replace(" ", "").strip()

    msg = MIMEText(body, "plain", "utf-8")
    msg["From"] = sender
    msg["To"] = sender
    msg["Subject"] = (
        f"📊 تقرير Agent 22 — {task['id']} "
        f"({'3/3' if approved else str(approvals) + '/3'})"
    )

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as server:
        server.login(sender, password)
        server.sendmail(sender, sender, msg.as_string())

    print("CYCLE COMPLETED:", record["status"])


if __name__ == "__main__":
    run_cycle()
