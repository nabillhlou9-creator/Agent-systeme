import os, json, re, smtplib, urllib.request
from datetime import datetime, timezone
from email.mime.text import MIMEText

STATE_PATH = "state/state.json"

# تعريف 22 وكيلاً بصلاحياتهم وأدوارهم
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

# مهام متجددة لكل المشاريع
TASKS = [
    {"id": "horror_01", "team": "horror", "producer": 2, "reviewers": [3, 9, 19],
     "brief": "اقترح فكرة قصة رعب أصلية قصيرة بالعربية مع العنوان والهوك وملخص السيناريو."},
    {"id": "kids_01", "team": "kids", "producer": 5, "reviewers": [6, 9, 19],
     "brief": "اقترح فكرة حلقة أطفال تعليمية أصلية بالعربية مع الشخصيات والهدف التعليمي."},
    {"id": "songs_01", "team": "songs", "producer": 7, "reviewers": [9, 3, 19],
     "brief": "اقترح فكرة أغنية أطفال أصلية بالعربية مع الكلمات واللحن المقترح لـ Suno."},
    {"id": "kdp_01", "team": "kdp", "producer": 14, "reviewers": [15, 3, 19],
     "brief": "اقترح فكرة كتاب أصلي لـ Amazon KDP مع العنوان والوصف والكلمات المفتاحية."},
    {"id": "marketing_01", "team": "marketing", "producer": 16, "reviewers": [18, 19, 21],
     "brief": "اقترح خطة SEO عضوية أصلية لمحتوى يوتيوب بدون أي وسائل وهمية."},
]

def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"next_index": 0, "history": [], "agent_scores": {str(i): 100 for i in AGENTS}}

def save_state(state):
    os.makedirs("state", exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def call_gemini(prompt):
    key = os.environ["GEMINI_API_KEY"]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent?key={key}"
    data = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (AgentSystem/2.0)"
    })
    with urllib.request.urlopen(req, timeout=90) as resp:
        return json.loads(resp.read().decode("utf-8"))["candidates"][0]["content"]["parts"][0]["text"]

def call_groq(prompt):
    key = os.environ["GROQ_API_KEY"]
    url = "https://api.groq.com/openai/v1/chat/completions"
    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": [{"role": "user", "content": prompt}]
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
        "User-Agent": "Mozilla/5.0 (AgentSystem/2.0)"
    })
    with urllib.request.urlopen(req, timeout=90) as resp:
        return json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]["content"]

def ask_llm(prompt):
    try:
        return call_gemini(prompt)
    except Exception as e:
        print("Gemini fallback to Groq:", e)
        return call_groq(prompt)

def extract_json(text):
    match = re.search(r"\{.*\}", text, re.DOTALL)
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

    # 1. إنتاج العمل بواسطة الوكيل المكلف
    prod_prompt = (
        f"أنت الوكيل {producer_id} ({AGENTS[producer_id]['name']}). "
        f"المطلوب: {task['brief']} "
        "أخرج النتيجة بالعربية، أصلية 100%، مع تحديد هل تحتاج إفصاح ذكاء اصطناعي (نعم/لا)."
    )
    draft = ask_llm(prod_prompt)

    # 2. تصويت 3/3 مستقل
    votes = []
    roles = [
        "قيّم الجودة والاحترافية والجاذبية.",
        "قيّم الأصالة والملاءمة للجمهور وسلامة المحتوى.",
        "قيّم الامتثال لسياسات المنصات والملكية الفكرية والإفصاح."
    ]
    for idx, rev_id in enumerate(reviewers):
        rev_prompt = (
            f"أنت الوكيل {rev_id} ({AGENTS[rev_id]['name']})، مراجع مستقل. {roles[idx % 3]}\n"
            f"المهمة: {task['brief']}\n"
            f"المقترح:\n{draft}\n\n"
            "أجب حصراً بصيغة JSON صالحة: "
            '{"score": 0-100, "pass": true/false, "reason": "سبب مختصر"}'
        )
        raw = ask_llm(rev_prompt)
        parsed = extract_json(raw)
        if not parsed or "score" not in parsed:
            parsed = {"score": 0, "pass": False, "reason": "فشل التحقق الآلي من صيغة التقييم"}
        # قاعدة صارمة: النجاح يتطلب pass=true و score>=80
        passed = bool(parsed.get("pass")) and int(parsed.get("score", 0)) >= 80
        votes.append({
            "agent_id": rev_id,
            "score": int(parsed.get("score", 0)),
            "pass": passed,
            "reason": str(parsed.get("reason", ""))[:200]
        })

    approvals = sum(1 for v in votes if v["pass"])
    approved = (approvals == 3)

    # 3. تدقيق مستقل (Agent 21) ضد الموافقة الشكلية
    scores_only = [v["score"] for v in votes]
    rubber_stamp_flag = len(set(scores_only)) == 1 and len(set(v["reason"] for v in votes)) == 1
    audit_note = "موافقة مستقلة طبيعية" if not rubber_stamp_flag else "تنبيه: تشابه غير طبيعي في التقييمات"

    # 4. تحديث الذاكرة
    record = {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "task_id": task["id"],
        "team": task["team"],
        "producer_id": producer_id,
        "draft_preview": draft[:400],
        "votes": votes,
        "approvals": approvals,
        "status": "APPROVED_3_OF_3" if approved else "REJECTED_NEEDS_REVISION",
        "audit_note": audit_note
    }
    state["history"].append(record)
    state["next_index"] += 1

    # تحديث تقييمات الوكلاء
    for v in votes:
        aid = str(v["agent_id"])
        state["agent_scores"][aid] = v["score"]

    save_state(state)

    # 5. بناء التقرير اليومي (بلا اختلاق أرقام)
    lines = [
        "📊 تقرير المدير العام (Agent 22)",
        f"🕒 الوقت: {record['timestamp_utc']}",
        f"📌 المهمة المنفذة: {task['id']} — الفريق: {task['team']}",
        f"✍️ الوكيل المنتج: {producer_id} ({AGENTS[producer_id]['name']})",
        "",
        "🗳️ نتيجة التصويت الثلاثي المستقل:",
    ]
    for v in votes:
        status_ar = "موافق ✅" if v["pass"] else "رافض ❌"
        lines.append(f"- الوكيل {v['agent_id']} ({AGENTS[v['agent_id']]['name']}): {v['score']}/100 — {status_ar} | {v['reason']}")
    lines += [
        f"⚖️ القرار النهائي: {approvals}/3 — {'معتمد للنشر/التجهيز ✅' if approved else 'مرفوض وإعادة للتصحيح ❌'}",
        f"🔍 تدقيق Agent 21: {audit_note}",
        "",
        "📈 الإحصائيات والأرباح الفعلية: غير متاح حالياً (بانتظار ربط YouTube/KDP/DistroKid APIs).",
        "💸 مصاريف إضافية: 0 درهم.",
        "",
        "🔎 مقتطف من العمل المنتج:",
        draft[:600]
    ]
    body = "\n".join(lines)

    sender = os.environ["GMAIL_USER"]
    password = os.environ["GMAIL_APP_PASSWORD"].replace(" ", "")
    msg = MIMEText(body, "plain", "utf-8")
    msg["From"] = sender
    msg["To"] = sender
    msg["Subject"] = f"📊 تقرير Agent 22 — {task['id']} ({'3/3' if approved else f'{approvals}/3'})"
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as server:
        server.login(sender, password)
        server.sendmail(sender, sender, msg.as_string())
    print("CYCLE COMPLETED:", record["status"])

if __name__ == "__main__":
    run_cycle()
