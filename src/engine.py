import os
import json
import re
import hashlib
import smtplib
import urllib.request
from datetime import datetime, timezone
from email.mime.text import MIMEText

STATE_PATH = "state/state.json"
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
        "brief": "قصة رعب أصلية قصيرة بالعربية (فكرة، عنوان، هوك، سيناريو كامل للمشاهد).",
        "upload_target": "YouTube (يدوي/نصف آلي)",
    },
    {
        "id": "kids_01",
        "team": "kids",
        "researcher": 4,
        "producer": 5,
        "reviewers": [6, 9, 19],
        "brief": "فكرة حلقة أطفال تعليمية أصلية بالعربية (شخصيات أصلية، هدف تعليمي، سيناريو مبسط).",
        "upload_target": "YouTube Kids (يدوي/نصف آلي)",
    },
    {
        "id": "songs_01",
        "team": "songs",
        "researcher": 7,
        "producer": 7,
        "reviewers": [9, 3, 19],
        "brief": "أغنية أطفال أصلية بالعربية (كلمات كاملة + وصف اللحن والستايل المناسب لـ Suno + إفصاح AI).",
        "upload_target": "Suno (حسابك) ثم DistroKid (يدوي)",
    },
    {
        "id": "kdp_01",
        "team": "kdp",
        "researcher": 13,
        "producer": 14,
        "reviewers": [15, 3, 19],
        "brief": "فكرة كتاب أصلي لـ Amazon KDP (العنوان، الفكرة، مخطط الفصول، وصف التسويق، كلمات مفتاحية).",
        "upload_target": "Amazon KDP (يدوي)",
    },
    {
        "id": "marketing_01",
        "team": "marketing",
        "researcher": 16,
        "producer": 17,
        "reviewers": [18, 19, 21],
        "brief": "خطة SEO وتسويق عضوي أصلية (عناوين، أوصاف، كلمات مفتاحية، استراتيجية نشر عضوي بلا أي وسائل وهمية).",
        "upload_target": "YouTube/منصات عضوية (يدوي)",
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
        "seen_signatures": [],
        "seen_titles": [],
        "agent_scores": {str(i): 100 for i in AGENTS},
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
                "generationConfig": {"temperature": 0.6},
            }
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (AgentSystem/4.0)",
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
                "messages": [{"role": "user", "content": prompt}],
            }
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
                "User-Agent": "Mozilla/5.0 (AgentSystem/4.0)",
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


def build_signature(text):
    norm = re.sub(r"\s+", " ", text.strip().lower())[:300]
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def run_cycle():
    # إيقاف طارئ
    if os.path.exists("state/EMERGENCY_STOP"):
        print("EMERGENCY_STOP detected. All agents halted.")
        return

    state = load_state()
    task = TASKS[state["next_index"] % len(TASKS)]
    researcher_id = task["researcher"]
    producer_id = task["producer"]
    reviewers = task["reviewers"]
    worked_ids = set()

    # 1) مرحلة البحث (إن وجد باحث مختلف عن الكاتب)
    research_note = ""
    if researcher_id != producer_id:
        worked_ids.add(researcher_id)
        r_prompt = (
            f"أنت الوكيل {researcher_id} ({AGENTS[researcher_id]['name']}). "
            f"المطلوب: بحث مختصر واقتراح 3 زوايا/أفكار أصلية لمهمة: {task['brief']}. "
            "اذكر زوايا مبتكرة غير مستهلكة، بلا اختلاق أرقام أو روابط وهمية."
        )
        research_note = ask_llm(r_prompt)

    # 2) مرحلة الإنتاج مع إمكانية إعادة التصحيح (محاولتان)
    worked_ids.add(producer_id)
    attempt = 1
    max_attempts = 2
    feedback = ""
    draft = ""
    votes = []
    approvals = 0
    approved = False
    audit_note = ""
    dedup_ok = True

    reviewer_focus = [
        "قيّم الجودة الفنية والجاذبية والاحترافية والالتزام بالمطلوب.",
        "قيّم الأصالة وعدم التشابه مع أعمال محمية والملاءمة للجمهور والسلامة.",
        "قيّم الامتثال لسياسات المنصات (YouTube/KDP/DistroKid) وإفصاح الذكاء الاصطناعي والملكية الفكرية.",
    ]

    while attempt <= max_attempts:
        prod_prompt = (
            f"أنت الوكيل {producer_id} ({AGENTS[producer_id]['name']}).\n"
            f"المهمة: {task['brief']}\n"
            f"ملاحظات البحث:\n{research_note}\n\n"
        )
        if feedback:
            prod_prompt += (
                "هذه المحاولة الثانية بعد الرفض. صلّح النقاط التالية بدقة:\n"
                f"{feedback}\n\n"
            )
        prod_prompt += (
            "اكتب النتيجة النهائية بالعربية بأسلوب احترافي وأصلي 100%. "
            "في آخر النص أضف سطراً واضحاً: 'إفصاح الذكاء الاصطناعي: نعم' أو 'لا'."
        )

        draft = ask_llm(prod_prompt)

        # فحص التكرار
        sig = build_signature(draft)
        dedup_ok = sig not in state.get("seen_signatures", [])

        # تصويت 3/3
        votes = []
        for idx, rev_id in enumerate(reviewers):
            worked_ids.add(rev_id)
            focus = reviewer_focus[idx % len(reviewer_focus)]
            rev_prompt = (
                f"أنت المراجع المستقل {rev_id} ({AGENTS[rev_id]['name']}).\n"
                f"معيارك: {focus}\n"
                f"المهمة: {task['brief']}\n"
                f"العمل المقترح:\n{draft}\n\n"
                "أجب حصراً بـ JSON صالح فقط بلا أي كلام إضافي:\n"
                '{"score": 0-100, "pass": true, "reason": "سبب مختصر", "fixes": "إصلاح مطلوب إن وجد"}'
            )
            raw = ask_llm(rev_prompt)
            parsed = extract_json(raw) or {}
            try:
                score = int(parsed.get("score", 0))
            except Exception:
                score = 0
            passed = bool(parsed.get("pass", False)) and score >= 80
            reason = str(parsed.get("reason", "")).strip()[:200] or "لا يوجد سبب"
            fixes = str(parsed.get("fixes", "")).strip()[:200]
            votes.append({
                "agent_id": rev_id,
                "score": score,
                "pass": passed,
                "reason": reason,
                "fixes": fixes,
            })

        approvals = sum(1 for v in votes if v["pass"])
        approved = (approvals == 3) and dedup_ok

        if approved or attempt == max_attempts:
            break

        feedback = "\n".join(
            f"- من الوكيل {v['agent_id']}: {v['fixes'] or v['reason']}"
            for v in votes if not v["pass"]
        )
        if not dedup_ok:
            feedback += "\n- تنبيه: المحتوى مكرر؛ اقترح زاوية وعنواناً مختلفين تماماً."
        attempt += 1

    # 3) تدقيق Agent 21 (مستقل)
    worked_ids.add(21)
    scores_only = [v["score"] for v in votes]
    reasons_only = [v["reason"] for v in votes]
    rubber_stamp = (len(set(scores_only)) == 1 and len(set(reasons_only)) == 1)
    if rubber_stamp:
        audit_note = "تنبيه: تشابه غير طبيعي في تقييمات المراجعين (احتمال موافقة شكلية)"
        approved = False
    elif not dedup_ok:
        audit_note = "رفض بسبب التكرار (Dedup)"
    else:
        audit_note = "تقييمات مستقلة طبيعية، ولا تكرار."

    # 4) تجهيز حزمة الرفع اليدوي إذا تمت الموافقة
    pkg_dir = os.path.join(OUTPUTS_DIR, task["id"])
    pkg_rel = f"{pkg_dir}/content.md"
    if approved:
        os.makedirs(pkg_dir, exist_ok=True)
        with open(os.path.join(pkg_dir, "content.md"), "w", encoding="utf-8") as f:
            f.write(draft)
        meta = {
            "task_id": task["id"],
            "team": task["team"],
            "approved_3_of_3": True,
            "attempts": attempt,
            "ai_disclosure_required": True,
            "upload_target": task["upload_target"],
            "manual_upload_required": True,
            "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "next_step": "حمّل content.md من GitHub، ارفعه يدوياً للمنصة، ثم سجل الرابط.",
        }
        with open(os.path.join(pkg_dir, "metadata.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        with open(os.path.join(pkg_dir, "README_UPLOAD.md"), "w", encoding="utf-8") as f:
            f.write(
                f"# حزمة الرفع اليدوي — {task['id']}\n\n"
                f"- الفريق: {task['team']}\n"
                f"- القرار: 3/3 معتمد\n"
                f"- الوجهة: {task['upload_target']}\n"
                "- الملفات: content.md + metadata.json\n"
                "- ملاحظة: الإفصاح عن الذكاء الاصطناعي إلزامي عند الرفع.\n"
            )
        state.setdefault("seen_signatures", []).append(build_signature(draft))

    # 5) تحديث الذاكرة والتقييمات
    worked_ids.add(22)
    record = {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "task_id": task["id"],
        "team": task["team"],
        "researcher_id": researcher_id,
        "producer_id": producer_id,
        "attempts": attempt,
        "votes": votes,
        "approvals": approvals,
        "approved": approved,
        "dedup_ok": dedup_ok,
        "audit_note": audit_note,
        "output_path": pkg_rel if approved else None,
        "status": "APPROVED_3_OF_3" if approved else "REJECTED_NEEDS_REVISION",
    }
    state["history"].append(record)
    state["next_index"] += 1

    for v in votes:
        state["agent_scores"][str(v["agent_id"])] = v["score"]
    state["agent_scores"][str(producer_id)] = 95 if approved else 65
    state["agent_scores"]["21"] = 100

    save_state(state)

    # 6) لوحة الـ 22 وكيلاً
    external_agents = {8, 11, 12, 15, 18}
    dashboard_lines = []
    for aid in range(1, 23):
        if aid in worked_ids:
            st = "✅ خدام اليوم"
        elif aid in external_agents:
            st = "🔌 يحتاج رفع/ربط خارجي يدوي"
        elif aid == 20:
            st = "🛠️ مراقبة تقنية (GitHub Actions)"
        else:
            st = "⏳ في الانتظار (دورته لاحقاً)"
        sc = state["agent_scores"].get(str(aid), 100)
        dashboard_lines.append(f"- {aid:02d}. {AGENTS[aid]['name']}: {st} | تقييم {sc}/100")

    # 7) التقرير اليومي
    lines = [
        "📊 تقرير المدير العام (Agent 22) — النسخة v2",
        f"🕒 الوقت: {record['timestamp_utc']}",
        f"📌 المهمة: {task['id']} — الفريق: {task['team']}",
        f"✍️ الباحث: {researcher_id} | الكاتب: {producer_id} | المحاولات: {attempt}",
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
        f"⚖️ القرار النهائي: {approvals}/3 — {'معتمد ✅' if approved else 'مرفوض ❌'}",
        f"🔁 فحص التكرار: {'نظيف ✅' if dedup_ok else 'مكرر ❌'}",
        f"🔍 تدقيق Agent 21: {audit_note}",
        f"📦 مسار الحزمة الجاهزة للرفع اليدوي: {pkg_rel if approved else 'لا يوجد (لم يعتمد)'}",
        "",
        "🤖 حالة الـ 22 وكيلاً:",
        *dashboard_lines,
        "",
        "📈 الإحصائيات والأرباح: غير متاح (0 اختلاق أرقام).",
        "💸 مصاريف إضافية: 0 درهم.",
        f"🎯 الخطة القادمة: المهمة التالية في الدور هي {TASKS[state['next_index'] % len(TASKS)]['id']}.",
        "",
        "🔎 مقتطف من العمل:",
        draft[:500],
    ]
    body = "\n".join(lines)

    # 8) إرسال الإيميل
    sender = os.environ["GMAIL_USER"].strip()
    password = os.environ["GMAIL_APP_PASSWORD"].replace(" ", "").strip()
    msg = MIMEText(body, "plain", "utf-8")
    msg["From"] = sender
    msg["To"] = sender
    msg["Subject"] = f"📊 Agent 22 v2 — {task['id']} ({approvals}/3)"
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as server:
        server.login(sender, password)
        server.sendmail(sender, sender, msg.as_string())

    print("CYCLE COMPLETED:", record["status"])


if __name__ == "__main__":
    run_cycle()
