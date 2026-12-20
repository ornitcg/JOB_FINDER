"""
המגירה - החלק היחיד שיודע איפה המידע נשמר.
היום: קבצי JSON במחשב. בעתיד: אפשר להחליף ל-Backend בלי לגעת בשאר התוכנית.
"""
import json
import os
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
COMPANIES_FILE = os.path.join(HERE, "companies.json")
JOBS_FILE = os.path.join(HERE, "jobs.json")

_lock = threading.Lock()


def _read(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ---------- חברות ----------

def get_companies():
    with _lock:
        return _read(COMPANIES_FILE)


def add_company(name, url, he_name=""):
    with _lock:
        companies = _read(COMPANIES_FILE)
        if any(c["name"].lower() == name.lower() for c in companies):
            return False
        companies.append({"name": name, "url": url, "he_name": he_name})
        companies.sort(key=lambda c: c["name"].lower())
        _write(COMPANIES_FILE, companies)
        return True


def set_he_name(name, he_name):
    """שומר שם בעברית לחברה שכבר ברשימה. מחזיר False אם החברה לא נמצאה."""
    with _lock:
        companies = _read(COMPANIES_FILE)
        for c in companies:
            if c["name"] == name:
                c["he_name"] = he_name
                _write(COMPANIES_FILE, companies)
                return True
        return False


def delete_company(name):
    with _lock:
        companies = [c for c in _read(COMPANIES_FILE) if c["name"] != name]
        _write(COMPANIES_FILE, companies)
        jobs = [j for j in _read(JOBS_FILE) if j["company"] != name]
        _write(JOBS_FILE, jobs)


# ---------- משרות (רשימת המשרות שנצפו) ----------

def get_jobs():
    with _lock:
        return _read(JOBS_FILE)


def save_company_jobs(company, found_jobs, today):
    """מחליף את המשרות של חברה אחת ברשימה העדכנית.
    משרה שכבר הכרנו שומרת את התאריך שבו ראינו אותה לראשונה."""
    with _lock:
        jobs = _read(JOBS_FILE)
        old = {j["url"]: j for j in jobs if j["company"] == company}
        others = [j for j in jobs if j["company"] != company]
        new_count = 0
        fresh = []
        for job in found_jobs:
            if job["url"] in old:
                first_seen = old[job["url"]]["first_seen"]
            else:
                first_seen = today
                new_count += 1
            fresh.append({**job, "company": company, "first_seen": first_seen})
        _write(JOBS_FILE, others + fresh)
        return new_count
