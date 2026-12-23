import os
import re
import json
import time
import hashlib
import smtplib
import imaplib
import email
import html as html_lib
import urllib.parse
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
SYSTEM_VERSION = "kitchen_niche_v5"

LLM_DELAY_SECONDS = 2
MAX_ATTEMPTS = 2

AGENTS = {
    1: {"name": "Agent 1 - Kitchen Buying Guides Producer", "role": "producer"},
    2: {"name": "Agent 2 - Kitchen Guides QA", "role": "qa"},
    3: {"name": "Agent 3 - Kitchen Guides Compliance", "role": "compliance"},
    4: {"name": "Agent 4 - Kitchen Comparisons Producer", "role": "producer"},
    5: {"name": "Agent 5 - Kitchen Comparisons QA", "role": "qa"},
    6: {"name": "Agent 6 - Kitchen Comparisons Compliance", "role": "compliance"},
    7: {"name": "Agent 7 - Kitchen Top Lists Producer", "role": "producer"},
    8: {"name": "Agent 8 - Kitchen Top Lists QA", "role": "qa"},
    9: {"name": "Agent 9 - Kitchen Top Lists Compliance", "role": "compliance"},
    10: {"name": "Agent 10 - Trend Hunter + Revenue Watcher + Manager", "role": "manager"},
}

KITCHEN_SUB_NICHES = [
    "Air Fryers (best size for families, easy cleaning, crispy results)",
    "Blenders (smoothies, crushing ice, quiet motors, budget vs premium)",
    "Espresso and Coffee Machines (beginners, home baristas, milk frothers)",
    "Meal Prep Containers and Kitchen Organizers (BPA-free, stackable, freezer-safe)",
    "Electric Kettles and Toasters (fast boiling, temperature control, retro styles)",
    "Food Processors and Stand Mixers (baking, chopping, dough)",
    "Kitchen Scales and Smart Thermometers (baking accuracy, meat cooking)",
    "Knife Sets and Cutting Boards (stainless steel, wood, sharpening)",
    "Juicers and Soda Makers (fresh juice, sparkling water at home)",
    "Slow Cookers and Multi-Cookers (weeknight dinners, one-pot meals)",
]

PROJECTS = [
    {
        "id": "p1_kitchen_guides",
        "domain": "Kitchen Gadgets Buying Guides",
        "agents": {"producer": 1, "qa": 2, "compliance": 3},
        "brief": (
            "Write a 900+ word SEO buying-guide article in English about ONE specific kitchen gadget "
            "(choose from the trending kitchen sub-niches provided). "
            "Structure: Title, 3-5 H2 sections, at least one H3, an FAQ section with 3 questions. "
            "Include practical buying criteria (size, power, cleaning, price range), who it is for, "
            "and a clear final recommendation. End with a strong CTA to check the offer. "
            "Do NOT invent fake product specs; keep advice general and helpful."
        ),
    },
    {
        "id": "p2_kitchen_comparisons",
        "domain": "Kitchen Gadget Comparisons (X vs Y)",
        "agents": {"producer": 4, "qa": 5, "compliance": 6},
        "brief": (
            "Write an 800+ word English comparison article: 'X vs Y' for two popular types or models "
            "of kitchen gadgets within ONE sub-niche (for example: air fryer vs convection oven, "
            "blender vs food processor, drip coffee maker vs espresso machine). "
            "Include: intro, comparison criteria as a text table, pros/cons, who should buy which, "
            "and a clear verdict. No brand bashing, no fake claims."
        ),
    },
    {
        "id": "p3_kitchen_lists",
        "domain": "Top Kitchen Gadgets Lists",
        "agents": {"producer": 7, "qa": 8, "compliance": 9},
        "brief": (
            "Write an 800+ word English listicle: 'Top 10 Best Kitchen Gadgets for [Target Audience]' "
            "(e.g., small kitchens, meal prep beginners, coffee lovers, healthy cooking). "
            "Each item: gadget type/name category, why it matters, key features to look for, "
            "who it is for, approximate price range. End with a short verdict and recommendation."
        ),
    },
]

ROLE_INSTRUCTIONS = {
    "producer": (
        "You are the Producer Agent. Write in natural, native English. "
        "Line 1 must be exactly: Title: <clear article title, max 12 words> "
        "Line 2 must be exactly: Description: <plain meta description, max 155 chars, DO NOT write character counts> "
        "Then write the full article body with markdown headings (## H2, ### H3), bullet lists (- item), and clean paragraphs. "
        "Stay strictly inside the Kitchen Gadgets niche. Do not write about unrelated topics. "
        "End with the exact line: AI Disclosure: Yes"
    ),
    "qa": (
        "You are an independent QA Reviewer for a Kitchen Gadgets affiliate site. "
        "Evaluate clarity, structure, buyer intent, usefulness, completeness, and readability. "
        "Reject if the topic is not about kitchen gadgets or looks generic. "
        "Score 0-100. Award 85+ only for genuinely strong publish-ready articles. "
        "Reply ONLY valid JSON: {\"score\": 0-100, \"pass\": true, \"reason\": \"short reason\"}"
    ),
    "compliance": (
        "You are an independent Compliance Reviewer. Check: no false claims, no medical/health promises, "
        "no fabricated stats, no copyright violations, and AI disclosure present. "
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
        "used_sub_niches": [],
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
                    "temperature": 0.6,
                    "messages": [{"role": "user", "content": prompt}],
                }
                data = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {key}",
                        "User-Agent": "Mozilla/5.0 (KitchenSite/5.0)",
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
                    "generationConfig": {"temperature": 0.6},
                }
                data = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers={
                        "Content-Type": "application/json",
                        "User-Agent": "Mozilla/5.0 (KitchenSite/5.0)",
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


def pick_sub_niche(state):
    used = state.get("used_sub_niches", [])
    remaining = [s for s in KITCHEN_SUB_NICHES if s not in used]
    if not remaining:
        state["used_sub_niches"] = []
        remaining = KITCHEN_SUB_NICHES[:]
    chosen = remaining[0]
    state.setdefault("used_sub_niches", []).append(chosen)
    return chosen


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


def inline_md(text):
    esc = html_lib.escape(text)
    esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"__(.+?)__", r"<strong>\1</strong>", esc)
    esc = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", esc)
    esc = re.sub(r"`(.+?)`", r"<code>\1</code>", esc)
    return esc


def md_to_html(md):
    lines = md.split("\n")
    out = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i].rstrip()
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if re.match(r"^[-*_]{3,}$", stripped):
            out.append("<hr>")
            i += 1
            continue

        if stripped.startswith("### "):
            out.append(f"<h3>{inline_md(stripped[4:])}</h3>")
            i += 1
            continue
        if stripped.startswith("## "):
            out.append(f"<h2>{inline_md(stripped[3:])}</h2>")
            i += 1
            continue
        if stripped.startswith("# "):
            out.append(f"<h2>{inline_md(stripped[2:])}</h2>")
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < n and re.match(r"^\|[\s:\-\|]+\|?$", lines[i + 1].strip()):
            table_lines = [stripped]
            j = i + 2
            while j < n and lines[j].strip().startswith("|"):
                table_lines.append(lines[j].strip())
                j += 1

            def parse_row(r):
                cells = [c.strip() for c in r.strip().strip("|").split("|")]
                return [inline_md(c) for c in cells]

            header_cells = parse_row(table_lines[0])
            html_t = ["<table><thead><tr>"]
            for c in header_cells:
                html_t.append(f"<th>{c}</th>")
            html_t.append("</tr></thead><tbody>")
            for row in table_lines[1:]:
                cells = parse_row(row)
                html_t.append("<tr>")
                for c in cells:
                    html_t.append(f"<td>{c}</td>")
                html_t.append("</tr>")
            html_t.append("</tbody></table>")
            out.append("".join(html_t))
            i = j
            continue

        if re.match(r"^[-*•]\s+", stripped):
            items = []
            j = i
            while j < n and re.match(r"^[-*•]\s+", lines[j].strip()):
                items.append(re.sub(r"^[-*•]\s+", "", lines[j].strip()))
                j += 1
            out.append("<ul>" + "".join(f"<li>{inline_md(it)}</li>" for it in items) + "</ul>")
            i = j
            continue

        if re.match(r"^\d+\.\s+", stripped):
            items = []
            j = i
            while j < n and re.match(r"^\d+\.\s+", lines[j].strip()):
                items.append(re.sub(r"^\d+\.\s+", "", lines[j].strip()))
                j += 1
            out.append("<ol>" + "".join(f"<li>{inline_md(it)}</li>" for it in items) + "</ol>")
            i = j
            continue

        para = [inline_md(stripped)]
        j = i + 1
        while j < n and lines[j].strip() and not re.match(r"^(#|\||[-*•]\s|\d+\.\s|---)", lines[j].strip()):
            para.append(inline_md(lines[j].strip()))
            j += 1
        out.append("<p>" + " ".join(para) + "</p>")
        i = j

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


def parse_affiliate_link(link):
    default_tag = "smartkitch034-20"
    default_base = "https://www.amazon.ae"
    if not link:
        return default_base, default_tag
    try:
        parsed = urllib.parse.urlparse(link)
        qs = urllib.parse.parse_qs(parsed.query)
        tag = (qs.get("tag") or [default_tag])[0]
        base = f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc else default_base
        return base, tag
    except Exception:
        return default_base, default_tag


def extract_search_query(sub_niche, title):
    text = f"{sub_niche or ''} {title or ''}".lower()
    mapping = [
        (["air fryer"], "air fryer"),
        (["blender"], "blender"),
        (["espresso", "coffee machine"], "espresso machine"),
        (["meal prep", "food container", "organizer"], "meal prep containers"),
        (["kettle"], "electric kettle"),
        (["toaster"], "toaster"),
        (["food processor"], "food processor"),
        (["stand mixer", "mixer"], "stand mixer"),
        (["scale"], "kitchen scale"),
        (["thermometer"], "kitchen thermometer"),
        (["knife", "knives"], "knife set"),
        (["cutting board"], "cutting board"),
        (["juicer"], "juicer"),
        (["soda maker"], "soda maker"),
        (["slow cooker", "multi-cooker"], "slow cooker"),
    ]
    for keys, query in mapping:
        if any(k in text for k in keys):
            return query
    words = re.sub(r"[^a-z0-9\s]", " ", (title or "kitchen gadgets").lower()).split()
    stop = {"the", "and", "for", "with", "best", "top", "guide", "ultimate", "vs", "your", "you", "which", "is", "right", "a", "to", "of", "in", "on"}
    filtered = [w for w in words if w not in stop][:3]
    return " ".join(filtered) if filtered else "kitchen gadgets"


def make_affiliate_url(base, tag, query):
    return f"{base}/s?k={urllib.parse.quote_plus(query)}&tag={tag}"


def extract_faq_schema(body_html):
    pairs = re.findall(r"<h3[^>]*>(.*?\?)</h3>\s*<p[^>]*>(.*?)</p>", body_html, flags=re.DOTALL | re.IGNORECASE)
    entities = []
    for q, a in pairs[:6]:
        q_clean = re.sub(r"<[^>]+>", "", q).strip()
        a_clean = re.sub(r"<[^>]+>", "", a).strip()
        if q_clean and a_clean:
            entities.append({
                "@type": "Question",
                "name": q_clean,
                "acceptedAnswer": {"@type": "Answer", "text": a_clean}
            })
    if not entities:
        return None
    return {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": entities}


def article_schema(title, desc, date_str, base_url, slug):
    return {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": title,
        "description": desc,
        "datePublished": date_str or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "author": {"@type": "Organization", "name": "Smart Kitchen Gear"},
        "publisher": {"@type": "Organization", "name": "Smart Kitchen Gear"},
        "mainEntityOfPage": f"{base_url}/articles/{slug}.html"
    }


def inject_inline_cta(body_html, affiliate_url):
    cta = (
        f'<div class="cta-inline">'
        f'<a href="{html_lib.escape(affiliate_url)}" target="_blank" rel="nofollow sponsored">'
        f'Check Top Picks on Amazon →</a></div>'
    )
    parts = body_html.split("</p>", 1)
    if len(parts) == 2:
        return parts[0] + "</p>\n" + cta + "\n" + parts[1]
    return cta + "\n" + body_html


def related_articles_html(current_slug, all_articles, limit=3):
    others = [a for a in all_articles if a.get("slug") and a.get("slug") != current_slug]
    others = sorted(others, key=lambda x: x.get("date", ""), reverse=True)[:limit]
    if not others:
        return ""
    lis = "".join(
        f'<li><a href="{html_lib.escape(a["slug"])}.html">{html_lib.escape(a["title"])}</a></li>'
        for a in others
    )
    return f'<div class="related"><h3>Related Kitchen Guides</h3><ul>{lis}</ul></div>'


def article_page_html(title, description, body_html, affiliate_link, base_url, slug, date_str="", all_articles=None):
    canonical = f"{base_url}/articles/{slug}.html"
    body_with_cta = inject_inline_cta(body_html, affiliate_link)
    related = related_articles_html(slug, all_articles or [])
    article_ld = article_schema(title, description, date_str, base_url, slug)
    faq_ld = extract_faq_schema(body_html)
    ld_scripts = [f'<script type="application/ld+json">{json.dumps(article_ld, ensure_ascii=False)}</script>']
    if faq_ld:
        ld_scripts.append(f'<script type="application/ld+json">{json.dumps(faq_ld, ensure_ascii=False)}</script>')

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>{html_lib.escape(title)}</title>
<meta name="description" content="{html_lib.escape(description[:160])}">
<link rel="canonical" href="{canonical}">
<link rel="sitemap" type="application/xml" title="Sitemap" href="{base_url}/sitemap.xml">
{''.join(ld_scripts)}
<style>
body{{font-family:-apple-system,Arial,sans-serif;margin:0;background:#f8fafc;color:#0f172a;line-height:1.7}}
header{{background:#0f172a;color:#fff;padding:16px 20px}}
header a{{color:#fff;text-decoration:none;font-weight:bold}}
main{{max-width:760px;margin:auto;padding:32px 20px;background:#fff}}
h1{{font-size:2rem;color:#0f172a}}
h2{{font-size:1.4rem;color:#1e293b;margin-top:2rem}}
h3{{font-size:1.15rem;color:#334155}}
p{{margin:1rem 0}}
ul,ol{{padding-left:1.5rem;margin:1rem 0}}
li{{margin:0.4rem 0}}
table{{width:100%;border-collapse:collapse;margin:1.5rem 0;font-size:0.95rem}}
th,td{{border:1px solid #cbd5e1;padding:10px;text-align:left;vertical-align:top}}
th{{background:#f1f5f9;font-weight:bold}}
code{{background:#f1f5f9;padding:2px 6px;border-radius:4px;font-size:0.9em}}
hr{{border:none;border-top:1px solid #cbd5e1;margin:2rem 0}}
.cta-inline{{margin:1.5rem 0;padding:14px;background:#eff6ff;border-left:4px solid #2563eb;border-radius:6px}}
.cta-inline a{{color:#1d4ed8;font-weight:bold;text-decoration:none;font-size:1rem}}
.cta-box{{margin-top:2rem;padding:20px;background:#f0fdf4;border-radius:10px;text-align:center}}
.cta{{display:inline-block;padding:14px 28px;background:#16a34a;color:#fff;text-decoration:none;border-radius:8px;font-weight:bold;font-size:1.05rem}}
.disclosure{{color:#64748b;font-size:0.85rem;margin-top:16px}}
.related{{margin-top:2.5rem;padding-top:1rem;border-top:1px solid #cbd5e1}}
.related h3{{margin-bottom:0.5rem}}
.related ul{{list-style:none;padding:0}}
.related li{{padding:8px 0;border-bottom:1px solid #e2e8f0}}
.related a{{color:#1d4ed8;text-decoration:none;font-weight:bold}}
footer{{max-width:760px;margin:auto;padding:20px;text-align:center;color:#94a3b8;font-size:0.85rem}}
</style>
</head>
<body>
<header><a href="../index.html">Back to Kitchen Guides</a></header>
<main>
<h1>{html_lib.escape(title)}</h1>
{body_with_cta}
{related}
<div class="cta-box">
<a class="cta" href="{html_lib.escape(affiliate_link)}" target="_blank" rel="nofollow sponsored">See Best Kitchen Offer</a>
<p class="disclosure">Affiliate disclosure: we may earn a commission if you buy through this link. AI-assisted content.</p>
</div>
</main>
<footer>Smart Kitchen Gear - AI-assisted original content</footer>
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
    website_ld = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": site_title,
        "url": f"{base_url}/"
    }
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>{html_lib.escape(site_title)}</title>
<meta name="description" content="Honest buying guides and reviews for smart kitchen gadgets: air fryers, blenders, coffee makers, and more.">
<link rel="sitemap" type="application/xml" title="Sitemap" href="{base_url}/sitemap.xml">
<script type="application/ld+json">{json.dumps(website_ld, ensure_ascii=False)}</script>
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
<p style="color:#94a3b8">Honest guides and comparisons for smart kitchen gadgets. Updated automatically.</p>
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


def save_article(slug, title, description, body_html, affiliate_link, base_url, date_str, all_articles):
    os.makedirs(ARTICLES_DIR, exist_ok=True)
    page = article_page_html(title, description, body_html, affiliate_link, base_url, slug, date_str, all_articles)
    with open(os.path.join(ARTICLES_DIR, f"{slug}.html"), "w", encoding="utf-8") as f:
        f.write(page)


def upgrade_existing_articles(articles_reg, base_url, affiliate_base, affiliate_tag):
    updated = 0
    all_articles = articles_reg.get("articles", [])
    for a in all_articles:
        slug = a.get("slug")
        if not slug:
            continue
        path = os.path.join(ARTICLES_DIR, f"{slug}.html")
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as f:
            old_html = f.read()
        m = re.search(r"<h1[^>]*>.*?</h1>(.*?)<div class=\"cta-box\"", old_html, flags=re.DOTALL | re.IGNORECASE)
        if not m:
            continue
        body_html = m.group(1)
        body_html = re.sub(r'<div class="cta-inline">.*?</div>\s*', "", body_html, flags=re.DOTALL)
        body_html = re.sub(r'<div class="related">.*?</div>\s*', "", body_html, flags=re.DOTALL)
        query = extract_search_query(a.get("sub_niche", ""), a.get("title", ""))
        aff_url = make_affiliate_url(affiliate_base, affiliate_tag, query)
        new_html = article_page_html(
            a.get("title", slug),
            a.get("description", ""),
            body_html,
            aff_url,
            base_url,
            slug,
            a.get("date", ""),
            all_articles,
        )
        if new_html != old_html:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_html)
            updated += 1
    return updated


def rebuild_site(articles_reg, base_url):
    site_title = os.environ.get("SITE_TITLE", "Smart Kitchen Gear").strip() or "Smart Kitchen Gear"
    os.makedirs(DOCS_DIR, exist_ok=True)
    with open(os.path.join(DOCS_DIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(index_page_html(site_title, articles_reg.get("articles", []), base_url))
    with open(os.path.join(DOCS_DIR, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write(sitemap_xml(base_url, articles_reg.get("articles", [])))
    with open(os.path.join(DOCS_DIR, "robots.txt"), "w", encoding="utf-8") as f:
        f.write(f"User-agent: *\nAllow: /\nSitemap: {base_url}/sitemap.xml\n")


def parse_title_description(draft, fallback_title):
    title = ""
    desc = ""
    body_lines = []
    for line in draft.split("\n"):
        clean = re.sub(r"^[#*\s]+", "", line).strip()
        clean = clean.replace("**", "").replace("__", "").strip()
        m_title = re.match(r"^(?:article\s+)?title\s*[:\-]\s*(.+)$", clean, flags=re.IGNORECASE)
        m_desc = re.match(r"^(?:meta\s+)?description\s*[:\-]\s*(.+)$", clean, flags=re.IGNORECASE)
        if m_title:
            title = m_title.group(1).strip()
        elif m_desc:
            desc = m_desc.group(1).strip()
        else:
            body_lines.append(line)

    if not title:
        for line in draft.split("\n"):
            if line.strip().startswith("# "):
                title = line.strip()[2:].strip()
                break

    if not title:
        title = fallback_title

    title = re.sub(r"[#*_`]", "", title).strip().strip('"').strip("'")
    if len(title) > 120:
        title = title[:120].rsplit(" ", 1)[0].strip()

    desc = re.sub(r"\s*\(?\s*\d+\s*(?:characters?|chars?)\s*\)?\.?\s*$", "", desc, flags=re.IGNORECASE).strip()
    desc = re.sub(r"[#*_`]", "", desc).strip()
    if len(desc) > 160:
        desc = desc[:157].rsplit(" ", 1)[0].strip() + "..."

    if not desc:
        joined = " ".join([re.sub(r"[#*_`>]", "", l).strip() for l in body_lines if l.strip() and not l.strip().startswith("---")])
        desc = joined[:160].rsplit(" ", 1)[0].strip()

    return title, desc, "\n".join(body_lines)


def run_project(project, state, articles_reg, base_url, affiliate_base, affiliate_tag):
    producer_id = project["agents"]["producer"]
    qa_id = project["agents"]["qa"]
    comp_id = project["agents"]["compliance"]

    sub_niche = pick_sub_niche(state)
    print(f"=== {project['id']} | Sub-niche: {sub_niche} | Agents {producer_id},{qa_id},{comp_id} ===")

    prod_prompt = (
        f"{ROLE_INSTRUCTIONS['producer']}\n\n"
        f"Project: {project['domain']}\n"
        f"Brief: {project['brief']}\n\n"
        f"FOCUS STRICTLY ON THIS KITCHEN SUB-NICHE: {sub_niche}\n\n"
        "Write a complete, high-value article in English that a buyer would actually use before purchasing."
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
                f"Project: {project['domain']}\nSub-niche: {sub_niche}\nArticle:\n{draft}\n\n"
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
        "sub_niche": sub_niche,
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
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        query = extract_search_query(sub_niche, title)
        aff_url = make_affiliate_url(affiliate_base, affiliate_tag, query)

        new_entry = {
            "slug": slug,
            "title": title,
            "description": desc,
            "project": project["id"],
            "sub_niche": sub_niche,
            "query": query,
            "date": date_str,
        }
        articles_reg.setdefault("articles", []).append(new_entry)
        save_json(ARTICLES_REG, articles_reg)
        save_article(slug, title, desc, body_html, aff_url, base_url, date_str, articles_reg.get("articles", []))

        result["slug"] = slug
        result["published_url"] = f"{base_url}/articles/{slug}.html"
        result["query"] = query
        state.setdefault("seen_signatures", []).append(build_signature(draft))

    state["agent_scores"][str(producer_id)] = 95 if approved else 70
    for v in votes:
        state["agent_scores"][str(v["agent_id"])] = v["score"]

    return result


def run_cycle():
    state = load_json(STATE_PATH, default_state())
    if not isinstance(state.get("next_project_index"), int):
        state["next_project_index"] = 0
    if not isinstance(state.get("history"), list):
        state["history"] = []
    if not isinstance(state.get("seen_signatures"), list):
        state["seen_signatures"] = []
    if not isinstance(state.get("used_sub_niches"), list):
        state["used_sub_niches"] = []
    if not isinstance(state.get("agent_scores"), dict):
        state["agent_scores"] = {str(i): 100 for i in range(1, 11)}
    state["system_version"] = SYSTEM_VERSION
    for i in range(1, 11):
        state["agent_scores"].setdefault(str(i), 100)

    articles_reg = load_json(ARTICLES_REG, default_articles())
    base_url = site_base_url()
    raw_affiliate = os.environ.get("AFFILIATE_LINK", "").strip() or "https://www.amazon.ae/s?k=kitchen+gadgets&tag=smartkitch034-20"
    affiliate_base, affiliate_tag = parse_affiliate_link(raw_affiliate)

    upgraded = upgrade_existing_articles(articles_reg, base_url, affiliate_base, affiliate_tag)
    print(f"Upgraded existing articles: {upgraded}")

    new_sales, rev = check_revenue_in_gmail()
    if new_sales:
        alert = ["💰 دخلات فلوس/عمولات جديدة! 🎉", ""]
        for s in new_sales:
            alert.append(f"- {s['from']}\n  {s['subject']}\n  {s['detected_utc']}")
        try:
            send_email("💰 [Agent 10] فلوس جديدة!", "\n".join(alert))
        except Exception as e:
            print("Alert mail error:", e)

    idx = int(state.get("next_project_index", 0)) % len(PROJECTS)
    project = PROJECTS[idx]
    result = run_project(project, state, articles_reg, base_url, affiliate_base, affiliate_tag)

    rebuild_site(articles_reg, base_url)

    state["next_project_index"] = (idx + 1) % len(PROJECTS)
    state.setdefault("history", []).append({
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        **result,
    })
    state["agent_scores"]["10"] = 100
    save_json(STATE_PATH, state)

    total_articles = len(articles_reg.get("articles", []))
    lines = [
        "📊 تقرير Agent 10 - Smart Kitchen Gear (v5 SEO + روابط مخصصة)",
        f"🕒 {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        f"💰 مبيعات/عمولات جديدة: {len(new_sales)} | المجموع: {len(rev.get('sales', []))}",
        f"♻️ مقالات قديمة ترقت أوتوماتيكياً (Schema + Related + CTA): {upgraded}",
        "",
        f"📝 المشروع المنفذ: {project['domain']}",
        f"🍳 النيش الفرعي: {result['sub_niche']}",
        f"- القرار: {'3/3 ✅' if result['approved'] else 'مرفوض ❌'} | محاولات: {result['attempts']}",
    ]
    for v in result["votes"]:
        lines.append(f"  - Agent {v['agent_id']}: {v['score']}/100 {'✅' if v['pass'] else '❌'} | {v['reason']}")
    if result["published_url"]:
        lines.append(f"\n🌐 المقالة الجديدة: {result['published_url']}")
        lines.append(f"🔎 كلمة البحث ديال الرابط: {result.get('query', 'kitchen gadgets')}")
    else:
        lines.append("\n⚠️ لم يُنشر مقال هاد الدورة (لم يعتمد 3/3).")
    lines += [
        f"\n📚 مجموع المقالات فالموقع: {total_articles}",
        f"🏠 الصفحة الرئيسية: {base_url}/",
        f"🔁 المشروع القادم: {PROJECTS[state['next_project_index']]['domain']}",
        "",
        f"⚠️ كود الأفلييت: {affiliate_tag}",
    ]

    try:
        send_email(
            f"📊 Agent 10 - {project['id']} ({'3/3' if result['approved'] else '❌'}) - v5",
            "\n".join(lines)
        )
        print("Report sent.")
    except Exception as e:
        print("Report mail error:", e)

    print("CYCLE COMPLETED v5:", result["status"])


if __name__ == "__main__":
    run_cycle()
