"""
Free job alert bot.
Pulls remote jobs from free public feeds, keeps the ones that match your
keywords and location rules, and sends NEW ones to your Telegram.
Needs two env vars: TELEGRAM_TOKEN and TELEGRAM_CHAT_ID.
"""
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import requests

# ---------- EDIT THESE ----------
KEYWORDS = [
    "python", "fastapi", "backend", "back-end", "api", "django", "flask",
    "node", "javascript", "frontend", "front-end", "react", "full stack",
    "full-stack", "web developer",
]
# Skip posts containing any of these
EXCLUDE = ["principal", "staff engineer", "10+ years", "8+ years", "us only", "usa only"]
# Location must contain one of these (or be empty) to count as open to Nigeria
OK_LOCATIONS = ["worldwide", "anywhere", "global", "africa", "nigeria", "emea"]
MAX_ALERTS_PER_RUN = 15
# --------------------------------

SEEN_FILE = Path("seen.json")
HEADERS = {"User-Agent": "Mozilla/5.0 (personal job alert bot)"}
TIMEOUT = 20


def fetch_remoteok():
    data = requests.get("https://remoteok.com/api", headers=HEADERS, timeout=TIMEOUT).json()
    jobs = []
    for j in data:
        if not isinstance(j, dict) or "position" not in j:
            continue
        jobs.append({
            "id": f"rok-{j.get('id')}",
            "title": j.get("position", ""),
            "company": j.get("company", ""),
            "url": j.get("url", ""),
            "location": j.get("location", ""),
            "text": " ".join([j.get("position", "")] + (j.get("tags") or [])),
        })
    return jobs


def fetch_wwr():
    url = "https://weworkremotely.com/categories/remote-programming-jobs.rss"
    root = ET.fromstring(requests.get(url, headers=HEADERS, timeout=TIMEOUT).content)
    jobs = []
    for item in root.iter("item"):
        title = item.findtext("title", "")
        company, _, role = title.partition(": ")
        jobs.append({
            "id": f"wwr-{item.findtext('guid', title)}",
            "title": role or title,
            "company": company if role else "",
            "url": item.findtext("link", ""),
            "location": item.findtext("region", ""),
            "text": title,
        })
    return jobs


def fetch_remotive():
    # Remotive asks people not to call their API more than ~4 times a day,
    # so we only call it once every 6 hours.
    now = datetime.now(timezone.utc)
    if not (now.hour % 6 == 0 and now.minute < 30):
        return []
    url = "https://remotive.com/api/remote-jobs?category=software-dev"
    data = requests.get(url, headers=HEADERS, timeout=TIMEOUT).json()
    jobs = []
    for j in data.get("jobs", []):
        jobs.append({
            "id": f"rem-{j.get('id')}",
            "title": j.get("title", ""),
            "company": j.get("company_name", ""),
            "url": j.get("url", ""),
            "location": j.get("candidate_required_location", ""),
            "text": " ".join([j.get("title", "")] + (j.get("tags") or [])),
        })
    return jobs


def has_word(text, word):
    return re.search(r"\b" + re.escape(word) + r"\b", text) is not None


def matches(job):
    text = job["text"].lower()
    if not any(has_word(text, k) for k in KEYWORDS):
        return False
    if any(x in text for x in EXCLUDE):
        return False
    loc = (job["location"] or "").lower().strip()
    if loc and not any(ok in loc for ok in OK_LOCATIONS):
        return False
    return True


def send_telegram(text):
    token = os.environ["TELEGRAM_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
        timeout=TIMEOUT,
    )


def main():
    first_run = not SEEN_FILE.exists()
    seen = set(json.loads(SEEN_FILE.read_text())) if not first_run else set()

    jobs = []
    for fetch in (fetch_remoteok, fetch_wwr, fetch_remotive):
        try:
            jobs += fetch()
        except Exception as e:  # one broken source should not stop the others
            print(f"{fetch.__name__} failed: {e}")

    new = [j for j in jobs if j["id"] not in seen]
    hits = [j for j in new if matches(j)]
    print(f"fetched {len(jobs)}, new {len(new)}, matching {len(hits)}")

    if first_run:
        send_telegram("Job bot is live. Sending a few current matches first.")
        hits = hits[:5]

    for j in hits[:MAX_ALERTS_PER_RUN]:
        msg = f"{j['title']}\n{j['company']} | {j['location'] or 'location not stated'}\n{j['url']}"
        send_telegram(msg)

    seen.update(j["id"] for j in jobs)
    SEEN_FILE.write_text(json.dumps(sorted(seen)[-3000:]))


if __name__ == "__main__":
    main()
