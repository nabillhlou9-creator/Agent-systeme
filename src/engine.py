import os
import re
import json
import time
import hashlib
import smtplib
import imaplib
import email
import html as html_lib
import urllib.request
import xml.etree.ElementTree as ET
from email.header import decode_header
from email.mime.text import MIMEText
from datetime import datetime, timezone

STATE_PATH = "state/state.json"
ARTICLES_REG = "state/articles.json"
REVENUE_PATH = "state/revenue.json"
DOCS_DIR = "docs"
ARTICLES_DIR = os.path.join(DOCS_DIR, "articles")
SYSTEM_VERSION = "autosite_v2"

LLM_DELAY_SECONDS = 2
MAX_ATTEMPTS = 2

AGENTS = {
    1: {"name": "Agent 1 - Buying Guides Producer", "role": "producer"},
    2: {"name": "Agent 2 - Buying Guides QA", "role": "qa"},
    3: {"name": "Agent 3 - Buying Guides Compliance", "role": "compliance"},
    4: {"name": "Agent 4 - Comparisons Producer", "role": "producer"},
    5: {"name": "Agent 5 - Comparisons QA", "role": "qa"},
    6: {"name": "Agent 6 - Comparisons Compliance", "role": "compliance"},
    7: {"name": "Agent 7 - Top Lists Producer", "role": "producer"},
    8: {"name": "Agent 8 - Top Lists QA", "role": "qa"},
    9: {"name": "Agent 9 - Top Lists Compliance", "role": "compliance"},
    10: {"name": "Agent 10 - Trend Hunter + Revenue Watcher + Manager", "role": "manager"},
}

PROJECTS = [
    {
        "id": "p1_guides",
        "domain": "SEO Product Reviews and Buying Guides",
        "agents": {"producer": 1, "qa": 2, "compliance": 3},
        "brief": (
            "Write a 900+ word SEO buying-guide article in English targeting a high-buyer-intent keyword "
            "related to one of the trending topics. Structure: Title, 3-5 H2 sections, at least one H3, "
            "FAQ section with 3 questions. Include a clear recommendation and mention where to buy. "
            "Be specific, useful, and original. No false claims."
        ),
    },
    {
        "id": "p2_comparisons",
        "domain": "X vs Y Comparison Articles",
        "agents": {"producer": 4, "qa": 5, "compliance": 6},
        "brief": (
            "Write an 800+ word English comparison article: X vs Y for two real popular products or services "
            "related to a trending topic. Include: intro, comparison table as text, pros and cons of each, "
            "which one to pick and for whom, verdict. Be factual, no false claims, no brand bashing."
        ),
    },
    {
        "id": "p3_lists",
        "domain": "Top 10 Best Tools and Resources Lists",
        "agents": {"producer": 7, "qa": 8, "compliance": 9},
        "brief": (
            "Write an 800+ word English listicle: Top 10 Best Tools, Apps, or Resources for a specific audience. "
            "Each item: name, short description, key features, who it is for, price range approximate. "
            "End with a short verdict and recommendation. No false claims."
        ),
    },
]

ROLE_INSTRUCTIONS = {
    "producer": (
        "You are the Producer Agent. Write in natural, native English. "
        "Start with 'Title: <article title>' on line 1. "
        "Then 'Description: <meta description max 160 chars>' on line 2. "
        "Then the full article body with markdown headings (## H2, ### H3) and paragraphs. "
        "End with the exact line: AI Disclosure: Yes"
    ),
    "qa": (
        "You are an independent QA Reviewer. Evaluate clarity, structure, buyer intent, usefulness, "
        "completeness, and readability. Score 0-100. Award 85+ only for genuinely strong publish-ready articles. "
        "Reply ONLY valid JSON: {\"score\": 0-100, \"pass\": true, \"reason\": \"short reason\"}"
    ),
    "compliance": (
        "You are an independent Compliance Reviewer. Check: no false claims, no medical/legal/financial promises, "
        "no copyright violations, no fabricated facts, and AI disclosure present. "
        "Reply ONLY valid JSON: {\"score\": 0-100, \"pass\": true, \"reason\": \"short reason\"}"
    ),
}

REVENUE_SENDERS = [
    "gumroad", "paypal", "stripe", "payhip", "etsy", "amazon", "kdp",
    "aliexpress", "hotmart", "clickbank", "awin", "impact", "cj", "shareasale",
    "distrokid", "wise", "bank", "cih", "attijari", "affiliate", "commission"
]

REVENUE_KEYWORDS = [
    "sale", "new sale", "payment received", "payout", "commission", "you earned",
    "royalty", "order", "paid", "invoice paid", "affiliate", "referral",
    "virement", "paiement", "vente", "earning"
]


def default_state():
    return {
        "system_version": SYSTEM_VERSION,
        "next_project_index": 0,
        "history": [],
        "seen_signatures": [],
        "agent_scores": {str(i): 100 for i in range(1, 11)},
    }


def default_revenue():
    return {"seen_message_ids": [], "sales": [], "last_checked_utc": None}


def default_articles():
    return {"articles": []}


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


def call_llm_groq(prompt):
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        raise RuntimeError("No GROQ_API_KEY")
    models = ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "llama-3.1-8b-instant"]
    last_error = None
    for model in models:
        for attempt in range(1, 3):
            try:
                url = "https://api.groq.com/openai/v1/chat/completions"
                payload = {
                    "model": model,
                    "temperature": 0.55,
                    "messages": [{"role": "user", "content": prompt}],
                }
                data = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {key}",
                        "User-Agent": "Mozilla/5.0 (AutoSite/2.0)",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=45) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
                text = res["choices"][0]["message"]["content"]
                if text and text.strip():
                    print(f"Groq OK ({model})")
                    return text
            except Exception as e:
                print(f"Groq failed ({model}): {e}")
                last_error = e
                time.sleep(4 * attempt)
    raise RuntimeError(f"All Groq failed: {last_error}")


def call_llm_gemini(prompt):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("No GEMINI_API_KEY")
    models = ["gemini-flash-latest", "gemini-2.0-flash"]
    last_error = None
    for model in models:
        for attempt in range(1, 3):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.55},
                }
                data = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers={
                        "Content-Type": "application/json",
                        "User-Agent": "Mozilla/5.0 (AutoSite/2.0)",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=45) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
                text = res["candidates"][0]["content"]["parts"][0]["text"]
                if text and text.strip():
                    print(f"Gemini OK ({model})")
                    return text
            except Exception as e:
                print(f"Gemini failed ({model}): {e}")
                last_error = e
                time.sleep(4 * attempt)
    raise RuntimeError(f"All Gemini failed: {last_error}")


def ask_llm(prompt):
    time.sleep(LLM_DELAY_SECONDS)
    try:
        return call_llm_groq(prompt)
    except Exception as e:
        print("Switching to Gemini:", e)
    return call_llm_gemini(prompt)


def fetch_rss(url, limit=5):
    items = []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (AutoSite/2.0)"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
        root = ET.fromstring(data)
        for item in root.findall(".//item")[:limit]:
            title = item.findtext("title") or ""
            if title.strip():
                items.append({"title": title.strip()[:140], "source": url.split("/")[2]})
    except Exception as e:
        print("RSS error:", url, e)
    return items


def hunt_traffic_opportunities():
    sources = [
        "https://trends.google.com/trending/rss?geo=US",
        "https://www.producthunt.com/feed",
        "https://hnrss.org/frontpage",
        "https://news.google.com/rss/search?q=best+tools+buy+guide+2026&hl=en-US&gl=US&ceid=US:en",
    ]
    opps = []
    for url in sources:
        opps.extend(fetch_rss(url, limit=4))
    return opps[:12]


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


def check_revenue_in_gmail():
    user = os.environ["GMAIL_USER"].strip()
    password = os.environ["GMAIL_APP_PASSWORD"].replace(" ", "").strip()
    rev = load_json(REVENUE_PATH, default_revenue())
    seen_ids = set(rev.get("seen_message_ids", []))
    new_sales = []
    try:
        mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
        mail.login(user, password)
        mail.select("INBOX")
        status, messages = mail.search(None, "(UNSEEN)")
        if status != "OK":
            return new_sales, rev
        msg_ids = messages[0].split()
        for num in msg_ids[-20:]:
            status, data = mail.fetch(num, "(RFC822)")
            if status != "OK":
                continue
            msg = email.message_from_bytes(data[0][1])
            message_id = msg.get("Message-ID", str(num))
            if message_id in seen_ids:
                continue
            subject_raw, encoding = decode_header(msg.get("Subject", ""))[0]
            if isinstance(subject_raw, bytes):
                subject = subject_raw.decode(encoding or "utf-8", errors="ignore")
            else:
                subject = str(subject_raw)
            sender = str(msg.get("From", ""))
            combined = (subject + " " + sender).lower()
            if any(s in combined for s in REVENUE_SENDERS) and any(k in combined for k in REVENUE_KEYWORDS):
                sale = {
                    "message_id": message_id,
                    "from": sender,
                    "subject": subject,
                    "detected_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                }
                new_sales.append(sale)
                rev.setdefault("sales", []).append(sale)
            seen_ids.add(message_id)
        rev["seen_message_ids"] = list(seen_ids)[-200:]
        rev["last_checked_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        save_json(REVENUE_PATH, rev)
        mail.logout()
    except Exception as e:
        print("IMAP error:", e)
    return new_sales, rev


def slugify(text):
    s = re.sub(r"[^a-zA-Z0-9\s-]", "", text.lower())
    s = re.sub(r"\s+", "-", s.strip())
    s = re.sub(r"-+", "-", s).strip("-")
    return s[:60] or f"article-{int(time.time())}"


def md_to_html(md):
    lines = md.split("\n")
    out = []
    para = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if para:
                out.append("<p>" + " ".join(para) + "</p>")
                para = []
            continue
        if stripped.startswith("### "):
            if para:
                out.append("<p>" + " ".join(para) + "</p>")
                para = []
            out.append(f"<h3>{html_lib.escape(stripped[4:])}</h3>")
        elif stripped.startswith("## "):
            if para:
                out.append("<p>" + " ".join(para) + "</p>")
                para = []
            out.append(f"<h2>{html_lib.escape(stripped[3:])}</h2>")
        elif stripped.startswith("# "):
            if para:
                out.append("<p>" + " ".join(para) + "</p>")
                para = []
            out.append(f"<h1>{html_lib.escape(stripped[2:])}</h1>")
        else:
            esc = html_lib.escape(stripped)
            esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
            para.append(esc)
    if para:
        out.append("<p>" + " ".join(para) + "</p>")
    return "\n".join(out)


def site_base_url():
    env = os.environ.get("SITE_BASE_URL", "").strip()
    if env:
        return env.rstrip("/")
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if "/" in repo:
        user, name = repo.split("/", 1)
        return f"https://{user.lower()}.github.io/{name}"
    return "https://example.github.io/auto-site"


def article_page_html(title, description, body_html, affiliate_link, base_url, slug):
    canonical = f"{base_url}/articles/{slug}.html"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>{html_lib.escape(title)}</title>
<meta name="description" content="{html_lib.escape(description[:160])}">
<link rel="canonical" href="{canonical}">
<style>
body{{font-family:-apple-system,Arial,sans-serif;margin:0;background:#f8fafc;color:#0f172a;line-height:1.7}}
header{{background:#0f172a;color:#fff;padding:16px 20px}}
header a{{color:#fff;text-decoration:none;font-weight:bold}}
main{{max-width:760px;margin:auto;padding:32px 20px;background:#fff}}
h1{{font-size:2rem;color:#0f172a}}
h2{{font-size:1.4rem;color:#1e293b;margin-top:2rem}}
h3{{font-size:1.15rem;color:#334155}}
.cta-box{{margin-top:2rem;padding:20px;background:#f0fdf4;border-radius:10px;text-align:center}}
.cta{{display:inline-block;padding:14px 28px;background:#16a34a;color:#fff;text-decoration:none;border-radius:8px;font-weight:bold;font-size:1.05rem}}
.disclosure{{color:#64748b;font-size:0.85rem;margin-top:16px}}
footer{{max-width:760px;margin:auto;padding:20px;text-align:center;color:#94a3b8;font-size:0.85rem}}
</style>
</head>
<body>
<header><a href="../index.html">Back to all guides</a></header>
<main>
<h1>{html_lib.escape(title)}</h1>
{body_html}
<div class="cta-box">
<a class="cta" href="{html_lib.escape(affiliate_link)}" target="_blank" rel="nofollow sponsored">See Best Offer</a>
<p class="disclosure">Affiliate disclosure: we may earn a commission if you buy through this link. AI-assisted content.</p>
</div>
</main>
<footer>AutoSite - AI-assisted original content</footer>
</body>
</html>"""


def index_page_html(site_title, articles, base_url):
    items = []
    for a in sorted(articles, key=lambda x: x.get("date", ""), reverse=True):
        items.append(
            f'<li><a href="articles/{a["slug"]}.html">{html_lib.escape(a["title"])}</a>'
            f'<p>{html_lib.escape(a.get("description", "")[:180])}</p></li>'
        )
    list_html = "\n".join(items) if items else "<li>No articles yet.</li>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>{html_lib.escape(site_title)}</title>
<meta name="description" content="{html_lib.escape(site_title)} - honest buying guides, comparisons, and top lists.">
<style>
body{{font-family:-apple-system,Arial,sans-serif;margin:0;background:#0f172a;color:#e2e8f0}}
main{{max-width:800px;margin:auto;padding:40px 20px}}
h1{{color:#facc15}}
ul{{list-style:none;padding:0}}
li{{padding:16px;border-bottom:1px solid #1e293b}}
li a{{color:#facc15;font-weight:bold;text-decoration:none;font-size:1.15rem}}
li p{{color:#94a3b8;margin:8px 0 0;font-size:0.9rem}}
footer{{text-align:center;padding:20px;color:#64748b;font-size:0.85rem}}
</style>
</head>
<body>
<main>
<h1>{html_lib.escape(site_title)}</h1>
<p style="color:#94a3b8">Honest buying guides, comparisons, and top lists. Updated automatically.</p>
<ul>{list_html}</ul>
</main>
<footer>Affiliate disclosure: we may earn commissions. AI-assisted content.</footer>
</body>
</html>"""


def sitemap_xml(base_url, articles):
    urls = [f"<url><loc>{base_url}/</loc></url>"]
    for a in articles:
        urls.append(f"<url><loc>{base_url}/articles/{a['slug']}.html</loc></url>")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls)
        + "\n</urlset>"
    )


def save_article(slug, title, description, body_html, affiliate_link, base_url):
    os.makedirs(ARTICLES_DIR, exist_ok=True)
    page = article_page_html(title, description, body_html, affiliate_link, base_url, slug)
    with open(os.path.join(ARTICLES_DIR, f"{slug}.html"), "w", encoding="utf-8") as f:
        f.write(page)


def rebuild_site(articles_reg, base_url):
    site_title = os.environ.get("SITE_TITLE", "Smart Buyer Guides").strip() or "Smart Buyer Guides"
    os.makedirs(DOCS_DIR, exist_ok=True)
    with open(os.path.join(DOCS_DIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(index_page_html(site_title, articles_reg.get("articles", []), base_url))
    with open(os.path.join(DOCS_DIR, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write(sitemap_xml(base_url, articles_reg.get("articles", [])))
    with open(os.path.join(DOCS_DIR, "robots.txt"), "w", encoding="utf-8") as f:
        f.write(f"User-agent: *\nAllow: /\nSitemap: {base_url}/sitemap.xml\n")


def parse_title_description(draft, fallback_title):
    title = fallback_title
    desc = ""
    body_lines = []
    for line in draft.split("\n"):
        if line.strip().lower().startswith("title:"):
            title = line.split(":", 1)[1].strip()[:90]
        elif line.strip().lower().startswith("description:"):
            desc = line.split(":", 1)[1].strip()[:180]
        else:
            body_lines.append(line)
    return title, desc, "\n".join(body_lines)


def run_project(project, state, opportunities, articles_reg, base_url, affiliate_link):
    producer_id = project["agents"]["producer"]
    qa_id = project["agents"]["qa"]
    comp_id = project["agents"]["compliance"]

    trend_text = "\n".join(f"- {o['title']} ({o['source']})" for o in opportunities[:6]) or "No trending topics."

    print(f"=== {project['id']} | Agents {producer_id},{qa_id},{comp_id} ===")
    prod_prompt = (
        f"{ROLE_INSTRUCTIONS['producer']}\n\n"
        f"Project: {project['domain']}\n"
        f"Brief: {project['brief']}\n\n"
        f"Trending topics to pick from:\n{trend_text}\n\n"
        "Pick the topic with the highest buyer intent and write the full article."
    )
    draft = ask_llm(prod_prompt)
    dedup_ok = build_signature(draft) not in state.get("seen_signatures", [])

    attempt = 1
    votes = []
    approved = False

    while attempt <= MAX_ATTEMPTS:
        votes = []
        for rev_id, role in [(qa_id, "qa"), (comp_id, "compliance")]:
            rev_prompt = (
                f"You are Agent {rev_id} ({AGENTS[rev_id]['name']}).\n"
                f"{ROLE_INSTRUCTIONS[role]}\n\n"
                f"Project: {project['domain']}\nArticle:\n{draft}\n\n"
                "Reply ONLY valid JSON."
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
                "role": role,
                "score": score,
                "pass": passed,
                "reason": str(parsed.get("reason", ""))[:250],
            })

        approved = all(v["pass"] for v in votes) and dedup_ok
        if approved or attempt == MAX_ATTEMPTS:
            break

        feedback = "\n".join(f"- Agent {v['agent_id']}: {v['reason']}" for v in votes if not v["pass"])
        draft = ask_llm(
            f"You are Agent {producer_id}. Fix these issues and return the complete final article:\n{feedback}\n\n{draft}"
        )
        attempt += 1

    result = {
        "project_id": project["id"],
        "domain": project["domain"],
        "agents": [producer_id, qa_id, comp_id],
        "attempts": attempt,
        "votes": votes,
        "approved": approved,
        "status": "APPROVED_3_OF_3" if approved else "REJECTED",
        "published_url": None,
        "slug": None,
    }

    if approved:
        title, desc, body_md = parse_title_description(draft, project["domain"])
        slug = slugify(title)
        if any(a.get("slug") == slug for a in articles_reg.get("articles", [])):
            slug = f"{slug}-{int(time.time())}"
        body_html = md_to_html(body_md)
        save_article(slug, title, desc, body_html, affiliate_link, base_url)
        articles_reg.setdefault("articles", []).append({
            "slug": slug,
            "title": title,
            "description": desc,
            "project": project["id"],
            "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        })
        save_json(ARTICLES_REG, articles_reg)
        result["slug"] = slug
        result["published_url"] = f"{base_url}/articles/{slug}.html"
        state.setdefault("seen_signatures", []).append(build_signature(draft))

    state["agent_scores"][str(producer_id)] = 95 if approved else 70
    for v in votes:
        state["agent_scores"][str(v["agent_id"])] = v["score"]

    return result


def run_cycle():
    state = load_json(STATE_PATH, default_state())
    if state.get("system_version") != SYSTEM_VERSION:
        state = default_state()
    for i in range(1, 11):
        state.setdefault("agent_scores", {}).setdefault(str(i), 100)

    articles_reg = load_json(ARTICLES_REG, default_articles())
    base_url = site_base_url()
    affiliate_link = os.environ.get("AFFILIATE_LINK", "").strip() or "https://example.com/REPLACE-WITH-YOUR-AFFILIATE-LINK"

    new_sales, rev = check_revenue_in_gmail()
    if new_sales:
        alert = ["💰 دخلات فلوس/عمولات جديدة! 🎉", ""]
        for s in new_sales:
            alert.append(f"- {s['from']}\n  {s['subject']}\n  {s['detected_utc']}")
        try:
            send_email("💰 [Agent 10] فلوس جديدة!", "\n".join(alert))
        except Exception as e:
            print("Alert mail error:", e)

    opps = hunt_traffic_opportunities()
    print(f"Traffic opportunities found: {len(opps)}")

    idx = int(state.get("next_project_index", 0)) % len(PROJECTS)
    project = PROJECTS[idx]
    result = run_project(project, state, opps, articles_reg, base_url, affiliate_link)

    rebuild_site(articles_reg, base_url)

    state["next_project_index"] = (idx + 1) % len(PROJECTS)
    state.setdefault("history", []).append({
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        **result,
        "opportunities_used": [o["title"] for o in opps[:3]],
    })
    state["agent_scores"]["10"] = 100
    save_json(STATE_PATH, state)

    total_articles = len(articles_reg.get("articles", []))
    lines = [
        "📊 تقرير Agent 10 - موقع SEO الأوتوماتيكي",
        f"🕒 {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "🎯 فرص ترند مستعملة:",
    ]
    for o in opps[:5]:
        lines.append(f"- [{o['source']}] {o['title']}")
    lines += [
        "",
        f"💰 مبيعات/عمولات جديدة: {len(new_sales)} | المجموع: {len(rev.get('sales', []))}",
        "",
        f"📝 المشروع المنفذ: {project['domain']}",
        f"- القرار: {'3/3 ✅' if result['approved'] else 'مرفوض ❌'} | محاولات: {result['attempts']}",
    ]
    for v in result["votes"]:
        lines.append(f"  - Agent {v['agent_id']}: {v['score']}/100 {'✅' if v['pass'] else '❌'} | {v['reason']}")
    if result["published_url"]:
        lines.append(f"\n🌐 المقالة الجديدة: {result['published_url']}")
    else:
        lines.append("\n⚠️ لم يُنشر مقال هاد الدورة (لم يعتمد 3/3).")
    lines += [
        f"\n📚 مجموع المقالات فالموقع: {total_articles}",
        f"🏠 الصفحة الرئيسية: {base_url}/",
        f"🔁 المشروع القادم: {PROJECTS[state['next_project_index']]['domain']}",
        "",
        f"⚠️ تنبيه: {'رابط الأفلييت مضبوط ✅' if 'example.com' not in affiliate_link else 'AFFILIATE_LINK ماشي مضبوط! زيدو فـ GitHub Secrets'}"
    ]

    try:
        send_email(
            f"📊 Agent 10 - {project['id']} ({'3/3' if result['approved'] else '❌'}) + 🎯 {len(opps)} فرصة",
            "\n".join(lines)
        )
        print("Report sent.")
    except Exception as e:
        print("Report mail error:", e)

    print("CYCLE COMPLETED:", result["status"])


if __name__ == "__main__":
    run_cycle()
