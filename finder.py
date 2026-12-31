"""
החלק שגולש באינטרנט:
- משלים שם חברה מתוך קישור, וקישור מתוך שם חברה.
- מוצא את עמוד הקריירה של חברה ואוסף ממנו משרות.
"""
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from html import unescape
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urljoin, urlparse

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Accept-Language": "he,en;q=0.8",
}
TIMEOUT = 12

# מילים שמסמנות קישור לעמוד קריירה. אפשר להוסיף כאן מילים חדשות.
CAREER_WORDS = ["קריירה", "דרושים", "דרושות", "משרות", "משרות פתוחות", "הצטרפו", "הצטרפי",
                "בואו לעבוד", "בואו לעבוד איתנו", "עבודה אצלנו", "עבודה בחברה", "גיוס",
                "careers", "career", "jobs", "join us", "join our team", "join the team",
                "work with us", "work at", "open positions", "openings", "vacancies",
                "we're hiring", "we are hiring", "hiring"]


# ---------- אזורי החיפוש ----------
# שומרים רק משרות באזורים האלה. אפשר להוסיף כאן ערים או כתיבים נוספים.
MY_AREAS = [
    # תל אביב והסביבה
    "תל אביב", "tel aviv", "tlv", "רמת גן", "ramat gan", "גבעתיים", "givatayim",
    "בני ברק", "bnei brak", "bene beraq",
    "ראשון לציון", "rishon lezion", "rishon le zion",
    "חולון", "holon", "בת ים", "bat yam", "אור יהודה", "or yehuda",
    # ירושלים
    "ירושלים", "jerusalem", "מבשרת ציון", "mevaseret zion", "בית שמש", "beit shemesh", "bet shemesh",
    # מודיעין
    "מודיעין", "modiin", "שוהם", "shoham", "לוד", "lod", "רמלה", "ramla", "ramle",
    "איירפורט סיטי", "airport city",
]

# ערים בישראל שלא רוצים. משרה ב-"Haifa, Israel" תסונן, למרות שכתוב בה Israel.
NOT_MY_AREAS = [
    # על קו הרכבת של כפר סבא ופתח תקווה
    "פתח תקווה", "פתח תקוה", "petah tikva", "petach tikva", "petah tiqva",
    "כפר סבא", "kfar saba", "kefar sava", "רעננה", "raanana",
    "הוד השרון", "hod hasharon", "ראש העין", "rosh haayin", "rosh ha ayin",
    "הרצליה", "herzliya", "herzliyya", "herzelia",
    "חיפה", "haifa", "יוקנעם", "yokneam", "yoqneam", "באר שבע", "beer sheva", "beersheba", "be er sheva",
    "נתניה", "netanya", "קיסריה", "caesarea", "רחובות", "rehovot", "נס ציונה", "ness ziona", "nes ziona",
    "מגדל העמק", "migdal haemek", "כרמיאל", "karmiel", "carmiel", "אשדוד", "ashdod", "אשקלון", "ashkelon",
    "קריית גת", "kiryat gat", "נצרת", "nazareth", "עכו", "acre", "טבריה", "tiberias", "אילת", "eilat",
    "יבנה", "yavne", "חדרה", "hadera", "עפולה", "afula", "דימונה", "dimona",
]

# משרות שכתוב בהן רק "ישראל" (כולל עבודה מהבית בישראל)
ISRAEL_WORDS = ["ישראל", "israel"]


def _normalize(text):
    """אותיות קטנות, בלי גרשיים, ומקפים הופכים לרווח. כך 'Modi'in' = 'modiin'."""
    text = re.sub(r"['’`\"״׳]", "", (text or "").lower())
    return " ".join(re.sub(r"[-–_/,]", " ", text).split())


def _words_re(words):
    return re.compile(r"\b(" + "|".join(re.escape(_normalize(w)) for w in words) + r")\b")


# מקומות מחוץ לישראל. משרה שאחד מהם כתוב בשם שלה (ולא כתוב בה גם ישראל) נזרקת.
ABROAD_WORDS = [
    "united states", "north america", "americas", "east coast", "west coast", "mountain states",
    "california", "texas", "new york", "nyc", "ohio", "ohio valley", "florida", "boston", "chicago",
    "seattle", "san francisco", "austin", "denver", "atlanta", "canada", "toronto", "vancouver",
    "mexico", "brazil", "argentina", "united kingdom", "england", "london", "ireland", "dublin",
    "europe", "france", "paris", "germany", "berlin", "munich", "spain", "madrid", "barcelona",
    "italy", "milan", "netherlands", "amsterdam", "portugal", "lisbon", "poland", "warsaw", "krakow",
    "czech", "prague", "romania", "bucharest", "bulgaria", "sofia", "serbia", "belgrade", "ukraine",
    "kyiv", "switzerland", "zurich", "sweden", "stockholm", "india", "bangalore", "bengaluru",
    "china", "japan", "tokyo", "singapore", "australia", "sydney", "asia", "emea", "apac", "latam",
]
# קיצורים שבודקים רק באותיות גדולות, כדי ש-"us" (אנחנו) לא ייחשב כארה"ב
ABROAD_UPPER_RE = re.compile(r"\b(US|USA|UK|NA)\b")

_AREAS_RE = _words_re(MY_AREAS)
_NOT_AREAS_RE = _words_re(NOT_MY_AREAS)
_ISRAEL_RE = _words_re(ISRAEL_WORDS)
_ABROAD_RE = _words_re(ABROAD_WORDS)


def abroad_in_title(title):
    """האם בשם המשרה כתוב מקום מחוץ לישראל? למשל 'Account Executive Texas'."""
    t = _normalize(title)
    if _ISRAEL_RE.search(t) or _AREAS_RE.search(t):
        return False                    # כתוב גם ישראל או עיר שלי -> נשארת
    return bool(_ABROAD_RE.search(t) or ABROAD_UPPER_RE.search(title or ""))


def in_my_area(location):
    """האם המשרה באזור שלי? משרה בלי מיקום נשארת, כדי לא לפספס."""
    if not (location or "").strip():
        return True
    loc = _normalize(location)
    if _AREAS_RE.search(loc):          # עיר שאני רוצה
        return True
    if _NOT_AREAS_RE.search(loc):      # עיר שאני לא רוצה
        return False
    return bool(_ISRAEL_RE.search(loc))  # רק "ישראל", בלי עיר


# ---------- כלים בסיסיים ----------

def fetch(url):
    """מוריד עמוד ומחזיר (הכתובת הסופית, הטקסט)."""
    # אותיות בעברית בכתובת (למשל /דרושים) צריך לקודד לפני השליחה
    url = quote(url, safe=":/?#[]@!$&'()*+,;=%~")
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.geturl(), resp.read().decode(charset, errors="replace")


def fetch_json(url):
    return json.loads(fetch(url)[1])


class PageParser(HTMLParser):
    """אוסף מעמוד HTML: כותרת, שם האתר וכל הקישורים."""

    def __init__(self):
        super().__init__()
        self.title = ""
        self.site_name = ""
        self.links = []          # [(href, text)]
        self._in_title = False
        self._link_href = None
        self._link_text = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "meta" and a.get("property") == "og:site_name":
            self.site_name = (a.get("content") or "").strip()
        elif tag == "a" and a.get("href"):
            self._link_href = a["href"]
            self._link_text = [a.get("aria-label") or a.get("title") or ""]
        elif tag in ("iframe", "frame") and a.get("src"):
            self.links.append((a["src"], ""))

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "a" and self._link_href is not None:
            text = " ".join(" ".join(self._link_text).split())
            self.links.append((self._link_href, text))
            self._link_href = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._link_href is not None:
            self._link_text.append(data)


def parse(html):
    p = PageParser()
    try:
        p.feed(html)
    except Exception:
        pass
    return p


def slugify(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


# ---------- השלמה אוטומטית: שם <-> קישור ----------

def url_from_name(name):
    """מנחש את אתר החברה לפי השם, ובודק שהאתר באמת קיים."""
    slug = slugify(name)
    if not slug:
        return None
    for candidate in [f"https://www.{slug}.com", f"https://{slug}.com",
                      f"https://www.{slug}.co.il", f"https://www.{slug}.io",
                      f"https://{slug}.ai"]:
        try:
            final_url, _ = fetch(candidate)
            return final_url
        except Exception:
            continue
    return None


def name_from_url(url):
    """מוציא את שם החברה מהאתר שלה."""
    if not url.startswith("http"):
        url = "https://" + url
    try:
        _, html = fetch(url)
        page = parse(html)
        name = page.site_name
        title = " ".join(page.title.split())
        if not name and title:
            parts = [p.strip() for p in re.split(r"\s[|\-–—:·]\s", title) if p.strip()]
            if parts:
                name = min(parts, key=len)   # בדרך כלל החלק הקצר הוא שם החברה
        if name:
            return _clean_name(name)
    except Exception:
        pass
    return _clean_name(urlparse(url).netloc)


def _clean_name(name):
    """'www.wix.com' -> 'Wix'. שם רגיל נשאר כמו שהוא."""
    name = re.sub(r"^(careers?|jobs|work)\s+(at|@)\s+|\s+(careers?|jobs)$|^קריירה ב-?|^דרושים ב-?", "",
                  name.strip(), flags=re.I).strip()
    if " " not in name and "." in name:
        name = name.lower().removeprefix("www.").split(".")[0].capitalize()
    return name


# ---------- מערכות גיוס מוכרות (API) ----------

ATS_PATTERNS = [
    ("greenhouse", re.compile(r"(?:job-boards|boards)(?:-api)?\.greenhouse\.io/(?:v1/boards/|embed/job_board(?:/js)?\?for=)?([A-Za-z0-9_-]+)")),
    ("lever", re.compile(r"jobs\.lever\.co/([A-Za-z0-9_.-]+)")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)")),
    ("comeet", re.compile(r"comeet\.com/jobs/([A-Za-z0-9_.-]+/[A-Za-z0-9.]+)")),
    # Workday: למשל nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite
    ("workday", re.compile(r"([a-z0-9-]+\.wd\d+\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?(?!wday\b)[A-Za-z0-9_-]{3,})")),
]
BAD_SLUGS = {"embed", "v1", "js", "jobs", "boards"}

# חברות שמשתמשות ב-Workday. בעמוד הקריירה שלהן הקישור נטען מאוחר, אז התוכנית לא רואה אותו לבד.
# כל הכתובות נבדקו ועבדו. אפשר להוסיף כאן עוד: האתר של החברה -> הכתובת שלה ב-Workday.
WORKDAY_SITES = {
    "nvidia.com": "nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite",
    "medtronic.com": "medtronic.wd1.myworkdayjobs.com/MedtronicCareers",
    "intel.com": "intel.wd1.myworkdayjobs.com/External",
    "salesforce.com": "salesforce.wd12.myworkdayjobs.com/External_Career_Site",
    "appliedmaterials.com": "amat.wd1.myworkdayjobs.com/External",
    "marvell.com": "marvell.wd1.myworkdayjobs.com/MarvellCareers",
    "philips.com": "philips.wd3.myworkdayjobs.com/jobs-and-careers",
    "gehealthcare.com": "gehc.wd5.myworkdayjobs.com/GEHC_ExternalSite",
    "hp.com": "hp.wd5.myworkdayjobs.com/ExternalCareerSite",
    "kla.com": "kla.wd1.myworkdayjobs.com/Search",
    "paypal.com": "paypal.wd1.myworkdayjobs.com/jobs",
    "motorolasolutions.com": "motorolasolutions.wd5.myworkdayjobs.com/Careers",
    "mastercard.com": "mastercard.wd1.myworkdayjobs.com/CorporateCareers",
}


# Comeet שמוטמע באתר של החברה: בדף יש COMEET.init עם מספר חברה ומפתח ציבורי
COMEET_UID = re.compile(r"""['"]?company-uid['"]?\s*[:=]\s*['"]([0-9A-F]{2}\.[0-9A-F]{3})['"]""", re.I)
COMEET_TOKEN = re.compile(r"""['"]?token['"]?\s*[:=]\s*['"]([0-9A-F]{20,})['"]""", re.I)


def detect_ats(html):
    if "comeet" in html.lower():
        uid, token = COMEET_UID.search(html), COMEET_TOKEN.search(html)
        if uid and token:
            return "comeet_api", f"{uid.group(1)}|{token.group(1)}"
    for kind, pattern in ATS_PATTERNS:
        for slug in pattern.findall(html):
            if slug.lower() not in BAD_SLUGS:
                return kind, slug
    return None


def jobs_from_ats(kind, slug):
    if kind == "greenhouse":
        data = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
        return [{"title": j["title"],
                 "location": (j.get("location") or {}).get("name", ""),
                 "url": j["absolute_url"]} for j in data.get("jobs", [])]
    if kind == "lever":
        data = fetch_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
        return [{"title": j["text"],
                 "location": (j.get("categories") or {}).get("location", ""),
                 "url": j["hostedUrl"]} for j in data]
    if kind == "ashby":
        data = fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
        return [{"title": j["title"],
                 "location": j.get("location", ""),
                 "url": j["jobUrl"]} for j in data.get("jobs", [])]
    if kind == "comeet":
        _, html = fetch(f"https://www.comeet.com/jobs/{slug}")
        m = re.search(r"COMPANY_POSITIONS_DATA\s*=\s*(\[.*?\]);", html, re.S)
        if not m:
            return generic_jobs(html, f"https://www.comeet.com/jobs/{slug}")
        jobs = []
        for p in json.loads(m.group(1)):
            loc = p.get("location") or {}
            jobs.append({"title": p.get("name", ""),
                         "location": loc.get("name") or loc.get("city") or "",
                         "url": p.get("url_comeet_hosted_page") or p.get("url_active_page") or ""})
        return [j for j in jobs if j["url"]]
    if kind == "comeet_api":
        return comeet_api_jobs(slug)
    if kind == "workday":
        return workday_jobs(slug)
    if kind == "amazon":
        return amazon_jobs()
    if kind == "microsoft":
        return microsoft_jobs()
    if kind == "apple":
        return apple_jobs()
    return []


def comeet_api_jobs(slug):
    """קורא משרות מ-Comeet דרך המפתח הציבורי שבאתר החברה. slug = "מספר חברה|מפתח"."""
    uid, token = slug.split("|", 1)
    data = fetch_json(f"https://www.comeet.co/careers-api/2.0/company/{uid}/positions?token={token}")
    jobs, seen = [], set()
    for p in data:
        url = p.get("url_active_page") or p.get("url_comeet_hosted_page") or ""
        loc = p.get("location") or {}
        location = loc.get("name") or loc.get("city") or ""
        key = (url, location)          # אותה משרה יכולה להופיע בכמה מקומות
        if url and key not in seen:
            seen.add(key)
            jobs.append({"title": p.get("name", ""), "location": location, "url": url})
    return jobs


# ---------- אתרי משרות של חברות גדולות ----------

def amazon_jobs(max_jobs=400):
    """משרות אמזון בישראל, מאתר amazon.jobs."""
    jobs, offset = [], 0
    while offset < max_jobs:
        data = fetch_json("https://www.amazon.jobs/en/search.json?loc_query=Israel&country=ISR"
                          f"&result_limit=100&offset={offset}")
        page = data.get("jobs") or []
        for j in page:
            jobs.append({"title": j.get("title", ""),
                         "location": j.get("normalized_location") or j.get("location") or "",
                         "url": "https://www.amazon.jobs" + j.get("job_path", "")})
        offset += 100
        if len(page) < 100 or offset >= (data.get("hits") or 0):
            break
        time.sleep(1)
    return jobs


def microsoft_jobs(max_jobs=300):
    """משרות מיקרוסופט בישראל, מאתר apply.careers.microsoft.com."""
    jobs, start = [], 0
    while start < max_jobs:
        data = fetch_json("https://apply.careers.microsoft.com/api/pcsx/search?domain=microsoft.com"
                          f"&query=&location=Israel&start={start}")["data"]
        page = data.get("positions") or []
        for p in page:
            jobs.append({"title": p.get("name", ""),
                         "location": "; ".join(p.get("locations") or []),
                         "url": "https://apply.careers.microsoft.com" + p.get("positionUrl", "")})
        start += len(page)
        if not page or start >= (data.get("count") or 0):
            break
        time.sleep(1)
    return jobs


def apple_jobs(max_pages=10):
    """משרות אפל בישראל. המשרות כתובות בתוך העמוד עצמו, 20 בכל עמוד."""
    jobs = []
    for page_no in range(1, max_pages + 1):
        _, html = fetch(f"https://jobs.apple.com/en-il/search?location=israel-ISR&page={page_no}")
        m = re.search(r"__staticRouterHydrationData\s*=\s*JSON\.parse\((\".*?\")\);", html, re.S)
        if not m:
            break
        search = json.loads(json.loads(m.group(1)))["loaderData"]["search"]
        page = search.get("searchResults") or []
        for p in page:
            cities = [loc.get("name", "") for loc in p.get("locations") or []]
            jobs.append({"title": p.get("postingTitle", ""),
                         "location": ", ".join(cities + ["Israel"]),
                         "url": f"https://jobs.apple.com/en-il/details/{p.get('positionId')}/"
                                f"{p.get('transformedPostingTitle', '')}"})
        if len(page) < 20 or len(jobs) >= (search.get("totalRecords") or 0):
            break
        time.sleep(1)
    return jobs


def post_json_with_curl(url, payload):
    """שולח בקשה דרך curl (מובנה בווינדוס). Workday חוסם בקשות שמגיעות ישר מפייתון, אבל לא את curl."""
    curl = "curl.exe" if os.name == "nt" else "curl"
    result = subprocess.run(
        [curl, "-s", "--fail", "--max-time", str(TIMEOUT), "-X", "POST",
         "-H", "Content-Type: application/json", "-H", "Accept: application/json",
         "--data-binary", "@-", url],
        input=json.dumps(payload).encode(), capture_output=True)
    if result.returncode != 0:
        raise OSError(f"curl נכשל (קוד {result.returncode})")
    return json.loads(result.stdout.decode("utf-8"))


def workday_jobs(slug, max_jobs=400):
    """קורא משרות בישראל מאתר Workday של חברה. slug נראה כך: 'nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite'."""
    host, site = slug.split("/")[0], slug.split("/")[-1]
    tenant = host.split(".")[0]
    api = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    jobs, offset = [], 0
    while offset < max_jobs:
        data = post_json_with_curl(api, {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": "Israel"})
        postings = data.get("jobPostings") or []
        for p in postings:
            loc = p.get("locationsText") or ""
            path = p.get("externalPath", "")
            if re.fullmatch(r"\d+ Locations?", loc):
                # כמה מיקומים: המשרה נמצאה בחיפוש "Israel", אבל לא יודעים איפה בדיוק. משאירים אותה, כדי לא לפספס.
                loc = "Israel (כמה מיקומים)"
            elif loc.strip().lower() == "israel":
                # לפעמים העיר מופיעה רק בקישור: /job/Israel-Yokneam/...
                m = re.match(r"/job/([^/]+)/", path)
                if m:
                    loc = m.group(1).replace("-", " ")
            jobs.append({"title": p.get("title", ""), "location": loc,
                         "url": f"https://{host}/{site}{path}"})
        offset += 20
        if len(postings) < 20 or offset >= (data.get("total") or 0):
            break
        time.sleep(1)   # לאט, כדי ש-Workday לא יחסום
    return jobs


# ---------- חיפוש כללי בעמוד קריירה ----------

JOB_LINK = re.compile(r"/(jobs?|positions?|careers?|openings?|vacanc\w*|roles?|apply|משרה|משרות)/[^/?#]+", re.I)


# בכתובת של משרה אמיתית יש בדרך כלל מספר מזהה (1008758) או קוד כמו 56.371
HAS_ID = re.compile(r"\d{3,}|\b[0-9A-F]{2}\.[0-9A-F]{3}\b", re.I)
# מילים שמופיעות בשם של משרה. בלי מספר מזהה, הקישור נשמר רק אם יש בשם אחת מהן.
JOB_TITLE = re.compile(
    r"\b(engineers?|developers?|programmers?|managers?|lead|leader|architects?|designers?|analysts?|"
    r"specialists?|researchers?|scientists?|consultants?|directors?|vp|head of|intern|internship|"
    r"administrator|admin|devops|devsecops|sre|qa|tester|technician|coordinator|officer|counsel|"
    r"accountant|controller|recruiter|writer|expert|student|cto|ciso|cfo|executive|partner|"
    r"operator|supervisor|representative|assistant)\b"
    r"|מפתח|מהנדס|מנהל|ראש צוות|אנליסט|מומחה|רכז|מתכנת|בודק|ארכיטקט|יועץ|יועצת|חוקר|"
    r"טכנאי|סטודנט|מעצב|איש|אשת|נציג",
    re.I)
# קישורים של תפריט, שאף פעם לא משרות
NAV_TITLES = {"press", "blog", "faq", "faqs", "about", "about us", "contact", "contact us", "home",
              "menu", "locations", "benefits", "teams", "students", "culture", "life at"}
# ביטויים שמסמנים קישור של אווירה, מידע או תפריט, גם כשהם חלק משם ארוך יותר
NAV_PHRASES = re.compile(
    r"navigation|learn more|read more about|explore|watch|our culture|life at|how we|"
    r"privacy|policy|cookie|benefits|talent community|job alert|faq|blog|podcast|"
    r"diversity|inclusion|our story|our values|meet the team|meet our|choose your country|"
    r"sign in|log in|privacy|accessibility|terms of|"
    r"תרבות ארגונית|הסיפור שלנו|הערכים שלנו|מדיניות|פרטיות|נגישות|תנאי שימוש|כניסה|"
    r"קראו עוד|למידע נוסף|הכירו את|בלוג|כתבות",
    re.I)
# כתובות של משתמשים, פרופילים ותגיות. למשל /member/123/career הוא פרופיל של משתמש, לא עמוד קריירה.
NOT_CAREER_PATH = re.compile(r"/(member|members|user|users|profile|author|tag|tags|category|forum|community)/", re.I)
FILE_LINK = re.compile(r"\.(pdf|mp4|mov|jpe?g|png|gif|svg|zip|docx?)$", re.I)
# שמות שלא אומרים כלום. במקומם ננסה לקחת את שם המשרה מהכתובת.
VAGUE_TITLES = {"apply", "apply now", "read more", "learn more", "more", "details", "view job",
                "למשרה", "לפרטים", "הגש מועמדות", "הגישו מועמדות", "קרא עוד", "קראו עוד"}


def _clean_title(text):
    """מנקה שם משרה: מוריד "קישור לעמוד המשרה:" ושם שחוזר פעמיים."""
    text = re.sub(r"^קישור לעמוד המשרה:\s*", "", text).strip()
    half = len(text) // 2
    if len(text) % 2 == 1 and text[:half] == text[half + 1:]:
        text = text[:half]            # "devops devops" -> "devops"
    return text


def _title_from_url(path):
    """לוקח שם משרה מהכתובת, למשל /hr/61.F6D/human-resources-manager/all -> Human Resources Manager"""
    for part in reversed([p for p in path.split("/") if p]):
        if "-" in part and not re.search(r"\d", part):
            return part.replace("-", " ").title()
    return ""


def is_job_link(title, url):
    """האם הקישור נראה כמו משרה, ולא כמו קישור בתפריט?"""
    p = urlparse(url)
    if FILE_LINK.search(p.path) or NOT_CAREER_PATH.search(p.path):
        return False
    if title.lower() in NAV_TITLES or NAV_PHRASES.search(title):
        return False
    if HAS_ID.search(unquote(p.path + "?" + p.query)):
        return True
    return bool(JOB_TITLE.search(title))


def generic_jobs(html, base_url):
    """מנחש אילו קישורים בעמוד הם משרות."""
    jobs, seen = [], set()
    for href, text in parse(html).links:
        url = urljoin(base_url, href).split("#")[0]
        if url in seen or not JOB_LINK.search(urlparse(url).path):
            continue
        text = _clean_title(text)
        if not (2 <= len(text) <= 120) or text.lower() in CAREER_WORDS:
            continue
        if not is_job_link(text, url):
            continue
        if text.lower() in VAGUE_TITLES:
            text = _title_from_url(urlparse(url).path) or text
        seen.add(url)
        jobs.append({"title": text, "location": "", "url": url})
    return jobs


# ---------- כרטיסי משרה ----------
# יש אתרים (כמו קבוצת יעל) שבהם שם המשרה הוא כותרת ולא לינק, והלינק מסתתר בכפתור "שיתוף".
CARD_START = re.compile(r"""<(?:div|li|article)\b[^>]*class=["'][^"']*\bjob[_-]?(?:item|card)\b[^"']*["'][^>]*>""", re.I)
# כל כתובת עד סימן השאלה. כך מתוך ...facebook.com/sharer.php?u=https://site/jobs/123 נקבל גם את כתובת המשרה עצמה.
CARD_ANY_URL = re.compile(r"""https?://[^\s"'<>&?]+""", re.I)
CARD_JOB_PATH = re.compile(r"/(?:jobs?|positions?|careers?|משרות)/\S*\d", re.I)
SOCIAL_HOSTS = re.compile(r"facebook|linkedin|whatsapp|twitter|x\.com|telegram|instagram|google", re.I)
CARD_LOCATION = re.compile(r"(?:מיקום|location|עיר)\s*:\s*([^|]{2,60})", re.I)


def _strip_tags(html):
    """טקסט בלי תגיות. כל תגית הופכת ל-'|' כדי לדעת איפה נגמר כל חלק."""
    text = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", html)
    text = re.sub(r"<[^>]+>", " | ", text)
    return " ".join(unescape(text).split())


def card_jobs(html, base_url):
    """קורא משרות מכרטיסים: שם מ-data-title או מהכותרת, לינק מתוך הכרטיס, ומיקום מהשורה 'מיקום:'."""
    starts = [m.start() for m in CARD_START.finditer(html)]
    jobs, seen = [], set()
    for i, start in enumerate(starts):
        card = html[start:starts[i + 1] if i + 1 < len(starts) else start + 20000]
        m = re.search(r"""data-title=["']([^"']+)["']""", card) or \
            re.search(r"(?s)<h[1-4][^>]*>(.*?)</h[1-4]>", card)
        title = " ".join(unescape(re.sub(r"<[^>]+>", " ", m.group(1))).split()) if m else ""
        url = ""
        for u in CARD_ANY_URL.findall(unquote(card)):
            p = urlparse(u)
            if CARD_JOB_PATH.search(p.path) and not SOCIAL_HOSTS.search(p.netloc):
                url = u
                break
        if not title or not url:
            continue
        loc = CARD_LOCATION.search(_strip_tags(card))
        if url in seen:
            continue
        seen.add(url)
        jobs.append({"title": title, "location": loc.group(1).strip(" |") if loc else "", "url": url})
    return jobs


CAREER_IN_URL = re.compile(r"career|jobs|positions|vacanc|hiring|join|work-with-us|"
                           r"קריירה|דרושים|משרות|הצטרפו", re.I)
OPEN_POSITIONS_WORDS = ["open positions", "all jobs", "view jobs", "see jobs", "view openings",
                        "all positions", "current openings", "job openings", "see all jobs",
                        "view all jobs", "explore jobs", "search jobs", "browse jobs",
                        "משרות פתוחות", "לכל המשרות", "כל המשרות", "צפו במשרות", "למשרות", "positions"]
COMMON_PATHS = ["/careers", "/jobs", "/career", "/careers/", "/about/careers", "/company/careers",
                "/join-us", "/join", "/work-with-us", "/positions", "/open-positions",
                "/he/careers", "/en/careers", "/דרושים", "/משרות", "/קריירה"]
MAX_PAGES = 8      # כמה עמודים לבדוק בכל אתר לפני שמוותרים


def _url_text(url):
    """הכתובת בלי קידוד, כדי שמילים בעברית כמו 'דרושים' יימצאו."""
    p = urlparse(url)
    return unquote(p.netloc + p.path)


def find_careers_links(html, base_url):
    """מחזיר קישורים שנראים כמו עמוד קריירה, הטובים ביותר קודם."""
    good, ok = [], []
    for href, text in parse(html).links:
        url = urljoin(base_url, href).split("#")[0]
        if not url.startswith("http") or NOT_CAREER_PATH.search(urlparse(url).path):
            continue
        if CAREER_IN_URL.search(_url_text(url)):
            good.append(url)                      # המילה מופיעה בכתובת עצמה
        elif any(word in text.lower() for word in CAREER_WORDS):
            ok.append(url)                        # המילה מופיעה רק בטקסט
    return list(dict.fromkeys(good + ok))


def jobs_from_source(source):
    """קורא משרות ממקום ששמרנו בחיפוש קודם."""
    if source["kind"] == "page":
        page_url, html = fetch(source["url"])
        return generic_jobs(html, page_url)
    if source["kind"] == "cards":
        page_url, html = fetch(source["url"])
        return card_jobs(html, page_url)
    return jobs_from_ats(source["kind"], source["slug"])


# חברות גדולות עם אתר משרות משלהן: האתר של החברה -> סוג הקורא
OWN_JOB_SITES = {"amazon.com": "amazon", "amazon.jobs": "amazon",
                 "microsoft.com": "microsoft", "apple.com": "apple"}


def known_source(url):
    """אם אנחנו כבר יודעים איפה המשרות של החברה (טבלת Workday, או אתר משרות משלה), מחזיר את המקום."""
    host = urlparse(url if url.startswith("http") else "https://" + url).netloc.lower()

    def matches(domain):
        return host == domain or host.endswith("." + domain)

    for domain, kind in OWN_JOB_SITES.items():
        if matches(domain):
            return {"kind": kind, "slug": ""}
    for domain, slug in WORKDAY_SITES.items():
        if matches(domain):
            return {"kind": "workday", "slug": slug}
    return None


def find_jobs(company):
    """מחזיר (רשימת משרות, הודעה קצרה, המקום שבו נמצאו המשרות או None).
    קודם מנסה את המקום ששמרנו בחיפוש הקודם, כדי לא לבדוק שוב את כל האפשרויות."""
    source = company.get("source")
    if source:
        try:
            jobs = jobs_from_source(source)
            if jobs:
                return jobs, f"נמצא במקום השמור ({source['kind']})", source
        except Exception:
            pass   # המקום השמור לא עובד יותר. מחפשים מחדש.

    known = known_source(company["url"])
    if known:
        try:
            jobs = jobs_from_source(known)
            if jobs:
                return jobs, f"נמצא דרך {known['kind']}", known
        except Exception:
            pass

    return _search_jobs(company)


def _search_jobs(company):
    """מחפש את המשרות מאפס: עמוד הבית, עמודי קריירה, ומערכות גיוס מוכרות."""
    try:
        home_url, home_html = fetch(company["url"])
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429, 503):
            return [], f"האתר חוסם תוכניות אוטומטיות (שגיאה {e.code}). אפשר לבדוק בו משרות בעצמך.", None
        return [], f"לא הצלחתי לפתוח את האתר (שגיאה {e.code})", None
    except Exception:
        return [], "לא הצלחתי לפתוח את האתר. אולי הכתובת לא נכונה, או שהאתר לא עונה.", None

    # מי יכול להיות עמוד הקריירה? קודם קישורים מהעמוד, ואחר כך כתובות נפוצות.
    candidates = find_careers_links(home_html, home_url)[:5]
    root = f"{urlparse(home_url).scheme}://{urlparse(home_url).netloc}"
    candidates += [root + p for p in COMMON_PATHS]

    pages = [(home_url, home_html)]
    visited = {home_url}
    found_careers = bool(CAREER_IN_URL.search(_url_text(home_url)))

    def try_page(page_url, page_html):
        # 1. מערכת גיוס מוכרת (Greenhouse, Lever, Comeet, Ashby)?
        ats = detect_ats(page_html)
        if ats:
            try:
                jobs = jobs_from_ats(*ats)
                if jobs:
                    return jobs, f"נמצא דרך {ats[0]}", {"kind": ats[0], "slug": ats[1]}
            except Exception:
                pass
        # 2. קישורים שנראים כמו משרות?
        if CAREER_IN_URL.search(_url_text(page_url)):
            jobs = card_jobs(page_html, page_url)
            if jobs:
                return jobs, "נמצא בכרטיסי משרה", {"kind": "cards", "url": page_url}
            jobs = generic_jobs(page_html, page_url)
            if jobs:
                return jobs, "נמצא בעמוד הקריירה", {"kind": "page", "url": page_url}
        return None

    result = try_page(home_url, home_html)
    if result:
        return result

    for url in candidates:
        if len(pages) >= MAX_PAGES:
            break
        if url in visited:
            continue
        visited.add(url)
        try:
            page_url, page_html = fetch(url)
        except Exception:
            continue
        if page_url in visited and page_url != url:
            continue          # הכתובת הפנתה לעמוד שכבר בדקנו (למשל לעמוד הבית)
        visited.add(page_url)
        if CAREER_IN_URL.search(_url_text(page_url)):
            found_careers = True
        pages.append((page_url, page_html))
        result = try_page(page_url, page_html)
        if result:
            return result
        # צעד נוסף: אולי בעמוד הקריירה יש קישור "משרות פתוחות"
        for href, text in parse(page_html).links:
            if any(w in text.lower() for w in OPEN_POSITIONS_WORDS):
                inner = urljoin(page_url, href).split("#")[0]
                if inner in visited or not inner.startswith("http"):
                    continue
                visited.add(inner)
                try:
                    result = try_page(*fetch(inner))
                except Exception:
                    result = None
                if result:
                    return result
                break

    # 3. ניסיון אחרון: אולי יש לחברה לוח משרות ב-Greenhouse או Lever בשם שלה
    host_parts = urlparse(home_url).netloc.lower().removeprefix("www.").split(".")
    domain_slug = host_parts[-2] if len(host_parts) >= 2 else host_parts[0]
    for slug in dict.fromkeys([slugify(company["name"]), domain_slug]):
        for kind in ("greenhouse", "lever"):
            try:
                jobs = jobs_from_ats(kind, slug)
                if jobs:
                    return jobs, f"נמצא דרך {kind}", {"kind": kind, "slug": slug}
            except Exception:
                pass

    if not found_careers:
        return [], "לא מצאתי עמוד קריירה", None
    return [], "מצאתי עמוד קריירה, אבל המשרות נטענות בדרך שהתוכנית עוד לא יודעת לקרוא", None
