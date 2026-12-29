"""
השרת הקטן שמחבר בין הדף שרואים בדפדפן לבין שאר התוכנית.
הפעלה:   python server.py          ואז לפתוח http://localhost:8765
חיפוש בלבד (למשל להרצה יומית):   python server.py --scan
  (מדלג על חברות שכבר נבדקו היום. כדי לחפש שוב בכולן:   python server.py --scan --force)
"""
import datetime
import json
import os
import socket
import sys
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import finder
import storage

PORT = 8765
HERE = os.path.dirname(os.path.abspath(__file__))


def scan_all(force=False):
    """מחפש משרות ושומר. מדלג על חברות שכבר חיפשנו בהן היום, אלא אם force=True.
    מחזיר {"results": סיכום לכל חברה שחיפשנו בה, "skipped": כמה חברות דילגנו}."""
    today = datetime.date.today().isoformat()
    all_companies = storage.get_companies()
    companies = [c for c in all_companies if force or c.get("last_scan") != today]

    def scan_one(company):
        jobs, message, source = finder.find_jobs(company)
        if source:
            storage.set_company_source(company["name"], source)
        # רק משרות באזור שלי, ובלי משרות שכתוב בשם שלהן מקום בחו"ל
        jobs = [j for j in jobs if finder.in_my_area(j.get("location"))
                and not finder.abroad_in_title(j.get("title"))]
        new_count = storage.save_company_jobs(company["name"], jobs, today)
        if not jobs and message.startswith("נמצא"):
            message = "נמצאו משרות, אבל אף אחת לא באזור שלך"
        storage.mark_scanned(company["name"], today, message)
        return {"company": company["name"], "found": len(jobs),
                "new": new_count, "message": message}

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(scan_one, companies))
    return {"results": results, "skipped": len(all_companies) - len(companies)}


def find_in_israel_list(name):
    """מחפש חברה ברשימת "חברות בישראל" לפי שם בעברית או באנגלית. קודם התאמה מלאה, ואחר כך חלקית."""
    with open(os.path.join(HERE, "israel_companies.json"), encoding="utf-8") as f:
        companies = json.load(f)
    term = name.strip().lower()
    if not term:
        return None
    for c in companies:
        if term in (c["name"].lower(), c.get("he", "").lower()):
            return c
    for c in companies:   # למשל "Elbit" מוצא את "Elbit Systems", ו"אלביט" מוצא את "אלביט מערכות"
        if term in c["name"].lower() or term in c.get("he", "").lower():
            return c
    return None


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, content_type="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif path in ("/israel", "/israel.html"):
            with open(os.path.join(HERE, "israel.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif path in ("/company", "/company.html"):
            with open(os.path.join(HERE, "company.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif path == "/api/israel-companies":
            with open(os.path.join(HERE, "israel_companies.json"), encoding="utf-8") as f:
                data = json.load(f)
            for c in data:   # האם המשרד הראשי באזור שלי? לפי אותו כלל של סינון המשרות
                c["in_area"] = bool(c.get("city")) and finder.in_my_area(c["city"])
            self._send(200, data)
        elif path == "/api/companies":
            self._send(200, storage.get_companies())
        elif path == "/api/jobs":
            self._send(200, storage.get_jobs())
        else:
            self._send(404, {"error": "לא נמצא"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/companies":
            body = self._body()
            name = (body.get("name") or "").strip()
            url = (body.get("url") or "").strip()
            he_name = (body.get("he_name") or "").strip()
            if not name and not url:
                return self._send(400, {"error": "צריך שם או קישור"})
            if url and not url.startswith("http"):
                url = "https://" + url
            if not url:
                # קודם מחפשים ברשימת "חברות בישראל", בעברית ובאנגלית. רק אם לא נמצא, מנחשים.
                known = find_in_israel_list(name)
                if known:
                    url = known["url"]
                    he_name = he_name or known.get("he", "")
            if not url:
                url = finder.url_from_name(name)
                if not url:
                    return self._send(400, {"error": f"לא מצאתי אתר בשם {name}. נסי להזין קישור."})
            if not name:
                name = finder.name_from_url(url)
            if not storage.add_company(name, url, he_name):
                return self._send(409, {"error": f"{name} כבר ברשימה"})
            self._send(200, {"name": name, "url": url, "he_name": he_name})
        elif path == "/api/companies/update":
            body = self._body()
            name = body.get("name") or ""
            new_name = (body.get("new_name") or "").strip()
            he_name = (body.get("he_name") or "").strip()
            if not new_name:
                return self._send(400, {"error": "השם לא יכול להיות ריק"})
            error = storage.update_company(name, new_name, he_name)
            if error:
                return self._send(400, {"error": error})
            self._send(200, {"ok": True})
        elif path == "/api/scan":
            self._send(200, scan_all(force=bool(self._body().get("force"))))
        else:
            self._send(404, {"error": "לא נמצא"})

    def do_DELETE(self):
        query = parse_qs(urlparse(self.path).query)
        if urlparse(self.path).path == "/api/companies" and "name" in query:
            storage.delete_company(query["name"][0])
            self._send(200, {"ok": True})
        else:
            self._send(404, {"error": "לא נמצא"})

    def log_message(self, *args):
        pass  # שקט בחלון הפקודות


if __name__ == "__main__":
    if "--scan" in sys.argv:
        summary = scan_all(force="--force" in sys.argv)
        for row in summary["results"]:
            print(f"{row['company']}: {row['found']} משרות, {row['new']} חדשות ({row['message']})")
        if summary["skipped"]:
            print(f"דילגתי על {summary['skipped']} חברות שכבר נבדקו היום (להוסיף --force כדי לחפש שוב)")
        sys.exit()
    # אם התוכנית כבר פועלת, לא פותחים עותק נוסף. רק פותחים את הדפדפן.
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
        print("התוכנית כבר פועלת! פותחת את הדפדפן.")
        print("אם הקוד התעדכן: סגרי את החלון השחור הישן, ואז הפעילי שוב.")
        webbrowser.open(f"http://localhost:{PORT}")
        sys.exit()
    except OSError:
        pass   # אין תוכנית פועלת, אפשר להתחיל

    # בווינדוס, בלי השורה הזאת כמה עותקים יכולים לרוץ על אותה כתובת
    ThreadingHTTPServer.allow_reuse_address = False
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"התוכנית רצה! פתחי בדפדפן: http://localhost:{PORT}")
    print("כדי לעצור: Ctrl+C")
    webbrowser.open(f"http://localhost:{PORT}")
    server.serve_forever()
