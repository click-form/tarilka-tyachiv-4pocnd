#!/usr/bin/env python3
"""Booking backend: receives a table reservation from the site and sends it to Telegram.

Standard library only. NOT used on GitHub Pages (static hosting only).
Run it on your own hosting:  python3 server.py
See README.md for setup.
"""
import hmac
import html
import json
import os
import re
import threading
import time
import datetime
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
SITE_NAME = os.environ.get("SITE_NAME", "Сайт")
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
PORT = int(os.environ.get("PORT", "8080"))
TRUST_PROXY = os.environ.get("TRUST_PROXY", "0") == "1"
RATE_LIMIT = int(os.environ.get("RATE_LIMIT", "5"))
RATE_WINDOW = int(os.environ.get("RATE_WINDOW_SECONDS", "600"))
MAX_BODY = 4096
BOOKINGS_FILE = os.environ.get("BOOKINGS_FILE", "bookings.jsonl")
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
MAX_GUESTS = int(os.environ.get("MAX_GUESTS", "20"))
MIN_ADVANCE_MINUTES = int(os.environ.get("MIN_ADVANCE_MINUTES", "0"))
MAX_DAYS_AHEAD = int(os.environ.get("MAX_DAYS_AHEAD", "180"))
log_lock = threading.Lock()

hits = defaultdict(deque)
PHONE_RE = re.compile(r"^[0-9+()\- ]{7,20}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{2}:\d{2}$")


def clean(value, limit):
    value = str(value or "")
    value = "".join(ch for ch in value if ch.isprintable())
    return value.strip()[:limit]


def rate_limited(ip):
    now = time.time()
    q = hits[ip]
    while q and now - q[0] > RATE_WINDOW:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        return True
    q.append(now)
    return False


# Generated from this site's selectable menu. Never accept client-provided dish names.
DISHES = {"0":"Домашня тепла · 46 грн.","1":"Язик відварний з хріном · 100 г · 66 грн.","2":"Гастрономічна тарілка м'ясна · салямі, московська, балик, 100 г · 46 грн.","3":"Сало · біле морожене, копчене, перчене, 100 г · 46 грн.","4":"Сирне асорті · 100 г · 46 грн.","5":"Оселедець з маринованою цибулею · 100/50 г · 46 грн.","6":"Гриби білі мариновані з цибулею · 100 г · 60 грн.","7":"Сир овечий · 100 г · 46 грн.","8":"Бринза гуцульська · 100 г · 46 грн.","9":"Бурда · 100 г · 46 грн.","10":"Бутерброд з маслом, сиром і ковбасою · 20/10/10/10 г · 15 грн.","11":"Лиман · 100 г · 15 грн.","12":"Мисливські ковбаски з гірчичним соусом · 100/50 г · 46 грн.","13":"Ковбаса домашня (копчена) з гірчичним соусом · 100/50 г · 46 грн.","14":"Яєчня · 1 шт. · 10 грн.","15":"Яєчня з шинкою · 150/50 г · 36 грн.","16":"Яєчня гуцульська (з бринзою) · 150/50 г · 36 грн.","17":"Білі гриби в сметанному соусі · 100/100 г · 46 грн.","18":"Сир фрі · 100/20 г · 60 грн.","19":"Грінки на олії з часником · 1 шт. · 5 грн.","20":"Кремзлики · 250 г · 35 грн.","21":"Кремзлики (фаршировані сиром) · 250 г · 40 грн.","22":"Кремзлики з м'ясом · 250 г · 45 грн.","23":"Свинячі вуха · 100 г · 45 грн.","24":"Спагетті з курячим філе · 200 г · 50 грн.","25":"Картопля пюре · 200 г · 25 грн.","26":"Картопля відварна з маслом · 200 г · 25 грн.","27":"Картопля «Фрі» · 200 г · 25 грн.","28":"Картопля по-селянськи · цибуля, сало, картопля, 200 г · 25 грн.","29":"Риж з овочами · 200 г · 25 грн.","30":"Гречка · 200 г · 25 грн.","31":"Овочеве рагу · 100 г · 25 грн.","32":"Вареники з картоплею · 200 г · 36 грн.","33":"Пельмені домашні · 250 г · 42 грн.","34":"Вареники з сиром та родзинками · 250 г · 40 грн.","35":"Токан з сиром · маслом та сметаною, 300 г · 45 грн.","36":"Токан з сиром, бринзою та шкварками · 300 г · 45 грн.","37":"Банош · гуцульська страва, 300 г · 46 грн.","38":"Бограч · свинина, телятина, 400 г · 60 грн.","39":"Борщ український · 300 г · 40 грн.","40":"Суп квасолевий з копченим м'ясом · 300 г · 60 грн.","41":"Суп з курчачими фрикадельками · 300 г · 40 грн.","42":"Бульйон з пельменями · 300 г · 40 грн.","43":"Бульйон з локшиною · 300 г · 40 грн.","44":"Окрошка · 300 г · 55 грн.","45":"Шашлик свинячий · 100 г · 46 грн.","46":"Шашлик із свинячих ребер · 100 г · 46 грн.","47":"Шашличок із курячого філе · 100 г · 42 грн.","48":"Курячі крильця · 100 г · 30 грн.","49":"Лаваш з курною сиром та зеленню · 100 г · 40 грн.","50":"Овочі на грилі (по сезону) · 100 г · 42 грн.","51":"Шампіньйони на вогні · 100 г · 42 грн.","52":"Картопля на мангалі · 100 г · 36 грн.","53":"Сало на рожні · 100 г · 44 грн.","54":"Ковбаса «Домашня» · 100 г · 46 грн.","55":"Короп на вогні · 100 г · 36 грн.","56":"Стейк з лосося на грилі (ELIT) · 100 г · 110 грн.","57":"Стейк свинячий з шиї без кістки · 100 г · 45 грн.","58":"Стейк з телятини · 100 г · 66 грн.","59":"Стейк корейки на кістці · 100 г · 46 грн.","60":"Форель річкова · 100 г · 55 грн.","61":"Відбивна з сиром · 100 г · 42 грн.","62":"Котлета по-київськи · 100 г · 46 грн.","63":"Тушковане куряче філе · 100 г · 42 грн.","64":"Шніцель по-пражському · 100 г · 55 грн.","65":"Лангет під гірчичним соусом · 100 г · 65 грн.","66":"Ніжний бефстроганов · 100 г · 65 грн.","67":"Апетитна відбивна з сиром · 100 г · 42 грн.","68":"М'ясо по-французьки · гриби, корейка, майонез, цибуля, сир, 100 г · 45 грн.","69":"М'ясо пікантне · корейка, цибуля, сир, майонез, 100 г · 42 грн.","70":"Лоці-печене · 100 г · 42 грн.","71":"Свинина смажена · 100 г · 42 грн.","72":"Свинина в горщику «Гуляш по-Закарпатськи» · свинина, картопля, морква, сир, 60 грн. · 60 грн.","73":"Свинина рулька (під замовлення) · 100 г · 36 грн.","74":"Відбивна (корейка в яйці) · 100 г · 42 грн.","75":"Котлета по-домашньому · 100 г · 42 грн.","76":"Короп смажений · 100 г · 32 грн.","77":"Риба хек · 100 г · 38 грн.","78":"Салат «Полонинський» · капуста, огірки, помідори, зелень, 150 г · 30 грн.","79":"Салат з свіжої капусти · 100 г · 20 грн.","80":"Помідори з бринзою · 100 г · 20 грн.","81":"Морква по-корейськи · 100 г · 20 грн.","82":"Буряк червоний з хріном · 100 г · 15 грн.","83":"Салат з квашеної капусти · 100 г · 20 грн.","84":"Салат з малосольних огірків · 250 г · 50 грн.","85":"Салат «Грецький» · 50 грн.","86":"Салат «Шинковий» · 50 грн.","87":"Салат «Мукачівський» · капуста свіжа, ковбаса, горошок, 250 г · 45 грн.","88":"Салат «Цезарь» з куркою · 150 г · 30 грн.","89":"Піца «Тарантелла» · Уточнити в закладі","90":"Піца «Британія» · 300/400 г, (шинка, гриби, сир фета, помідори) · Уточнити в закладі","91":"Піца «По-гавайські» · 300/400 г, (шинка, ананас, сир, оливки) · Уточнити в закладі","92":"Піца «Маргарита» · Уточнити в закладі","93":"Піца овочева «Пісна» · Уточнити в закладі","94":"Піца «Максі + » · 500 г · Уточнити в закладі","95":"Соус грузинський «Сацебеллі» · 100 г · 20 грн.","96":"Соус «Ранч» · 20 грн.","97":"Соус гірчичний (до м'яса) · 50 г · 30 грн.","98":"Соус оливково-часниковий · 100 г, (до риби, картоплі) · 30 грн.","99":"Сметана · 100 г · 25 грн.","100":"Майонез · 100 г · 25 грн.","101":"Кетчуп до шашлика · 100 г · 20 грн.","102":"Соус шашличний гострий · 100 г · 25 грн.","103":"Шоколадне суфле · 1 шт. · 45 грн.","104":"Фрукти з морозивом · 1 шт. · 30 грн.","105":"Домашня тарілка · 40 грн.","106":"Язик відварний з хріном · 100 г · 46 грн.","107":"Гастрономічна тарілка м'ясна · салямі, московська, балик, 100 г · 40 грн.","108":"Сало · біле морожене, копчене, перчене, 100 г · 34 грн.","109":"Сирне асорті · 100 г · 40 грн.","110":"Сир «Російський» · 100 г · 40 грн.","111":"Оселедець з маринованою цибулею · 100/50 г · 40 грн.","112":"Гриби білі мариновані з цибулею · 100 г · 50 грн.","113":"Сир овечий · 100 г · 28 грн.","114":"Бринза гуцульська · 100 г · 28 грн.","115":"Вурда · 100 г · 28 грн.","116":"Бутерброд з маслом, сиром і ковбасою · 20/10/10/10 г · 10 грн.","117":"Лимон · 100 г · 12 грн.","118":"Свинні реберця з соусом «Социбеллі» · 100/50 г · 42 грн.","119":"Мисливські ковбаски з гірчичним соусом · 100/50 г · 40 грн.","120":"Ковбаса домашня (копчена) з гірчичним соусом · 100/50 г · 40 грн.","121":"Теляча печінка з цибулею · 100/50 г · 50 грн.","122":"Яєчня з шинкою · 150/50 г · 30 грн.","123":"Яєчня гуцульська (з бринзою) · 150/50 г · 25 грн.","124":"Білі гриби в сметанному соусі · 100/100 г · 40 грн.","125":"Сир фрі · 100/20 г · 40 грн.","126":"Грінки на олії з часником · 1 шт. · 3 грн.","127":"Кремзлики · 250 г · 36 грн.","128":"Кремзлики з м'ясом з грибним соусом · 300/100 г · 50 грн.","129":"Свинячі вуха · 100 г · 36 грн.","130":"Спагетті з курячим філе · 200 г · 40 грн.","131":"Картопля п'юре · 200 г · 20 грн.","132":"Картопля відварна з маслом · 200 г · 20 грн.","133":"Картопля «Фрі» · 200 г · 20 грн.","134":"Картопля по-селянськи · цибуля, сало, картопля, 200 г · 20 грн.","135":"Рис з овочами · 200 г · 20 грн.","136":"Панкейки з топінгом · 3 шт. · 30 грн.","137":"Вареники з картоплею · 200 г · 26 грн.","138":"Пельмені домашні · 250 г · 30 грн.","139":"Вареники з сиром та родзинками · 250 г · 30 грн.","140":"Токан з сиром · маслом та сметаною, 300 г · 30 грн.","141":"Токан з сиром, бринзою та шкварками · 300 г · 36 грн.","142":"Відбивна з сиром · 100 г · 36 грн.","143":"Котлета по-київськи · 100 г · 42 грн.","144":"Тушковане куряче філе з грибами · 100 г · 32 грн.","145":"Шніцель по-Празьки · 100 г · 50 грн.","146":"Лангет під гірчичним соусом · 100 г · 50 грн.","147":"Ніжний бефстроганов · 100 г · 50 грн.","148":"Апетитна відбивна з сиром · 100 г · 36 грн.","149":"М'ясо по-французьки · гриби, корейка, майонез, цибуля, сир, 100 г · 38 грн.","150":"М'ясо пікантне · корейка, цибуля, сир, майонез, 100 г · 38 грн.","151":"Лоці-печене · 100 г · 38 грн.","152":"Свинина смажена · 100 г · 36 грн.","153":"Свинина в горщику «Гуляш по-Закарпатські» · свинина, картопля, морква, сир · 46 грн.","154":"Відбивна (корейка в яйці) · 100 г · 36 грн.","155":"Котлета по-домашньому · 100 г · 36 грн.","156":"Короп смажений · 100 г · 28 грн.","157":"Риба хек · 100 г · 24 грн.","158":"Салат «Полонинський» · капуста, огірки, помідори, зелень, 150 г · 20 грн.","159":"Салат з свіжої капусти · 150 г · 12 грн.","160":"Морква по-корейські · 100 г · 15 грн.","161":"Салат з квашеної капусти · 150 г · 15 грн.","162":"Салат з малосольних огірків · 100 г · 20 грн.","163":"Салат «Грецький» · 40 грн.","164":"Салат «Шинковий» · 34 грн.","165":"Салат «Мукачівський» · капуста свіжа, ковбаса, горошок, 150 г · 34 грн.","166":"Салат «Цезарь» з куркою · 300 г · 40 грн.","167":"Квашене асорті · 100 г · 20 грн.","168":"Бограч · свинина, телятина, 400 г · 45 грн.","169":"Борщ український · 300 г · 35 грн.","170":"Суп квасолевий з копченим м'ясом · 300 г · 45 грн.","171":"Суп з курячими фрикадельками · 300 г · 28 грн.","172":"Бульйон з пельменями · 300 г · 30 грн.","173":"Бульйон з лапшою · 300 г · 30 грн.","174":"Окрошка · 300 г · 45 грн.","175":"Шашлик свинний · 100 г · 42 грн.","176":"Шашлик із свинних ребер · 100 г · 42 грн.","177":"Шашличок із курячого філе · 100 г · 36 грн.","178":"Курячі крильця · 100 г · 25 грн.","179":"Овочі на грилі (по сезону) · 100 г · 28 грн.","180":"Шампіньйони на вогні · 100 г · 28 грн.","181":"Картопля на мангалі · 100 г · 10 грн.","182":"Сало на рожні · 100 г · 36 грн.","183":"Короп на вогні · 100 г · 28 грн.","184":"Стейк з лосося на грилі (ELIT) · 100 г · 80 грн.","185":"Стейк свинний з шиї без кістки · 100 г · 42 грн.","186":"Стейк з телятини · 100 г · 50 грн."}

def order_details(data):
    mode = data.get("mode", "menu")
    cutlery = data.get("cutlery", 0)
    if mode not in ("callback", "onsite", "menu", "pickup") or type(cutlery) is not int or not 0 <= cutlery <= 99:
        raise ValueError("invalid order")
    result = {"mode": mode, "cutlery": cutlery, "items": []}
    if mode in ("callback", "onsite"):
        return result
    items = data.get("items", [])
    if (mode == "pickup" and not items) or not isinstance(items, list) or len(items) > 40:
        raise ValueError("invalid items")
    seen = set()
    for entry in items:
        if not isinstance(entry, dict):
            raise ValueError("invalid entry")
        idx, qty = entry.get("id"), entry.get("qty")
        if type(idx) is not int or str(idx) not in DISHES or idx in seen or type(qty) is not int or not 1 <= qty <= 99:
            raise ValueError("invalid selection")
        seen.add(idx)
        result["items"].append({"id":idx, "name":DISHES[str(idx)], "qty":qty})
    return result

def order_message(order):
    text = "\nКомплектів приборів: %d" % order["cutlery"]
    if order["mode"] == "onsite":
        return text + "\nГість обере страви в закладі."
    if order["mode"] == "callback":
        return text + "\n☎ Передзвоніть гостю, щоб узгодити страви телефоном. Кошик не передано."
    if not order["items"]:
        return text + "\nБез попереднього вибору страв."
    return text + "\nСтрави:\n" + "\n".join("%d × %s" % (i["qty"], html.escape(i["name"])) for i in order["items"])

def save_booking(rec):
    try:
        with log_lock, open(BOOKINGS_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as exc:
        print("save error:", exc)


def read_bookings(limit=100):
    if not os.path.exists(BOOKINGS_FILE):
        return []
    with open(BOOKINGS_FILE, encoding="utf-8") as fh:
        rows = [json.loads(x) for x in fh if x.strip()]
    return rows[-limit:][::-1]


def date_ok(date, time_):
    try:
        when = datetime.datetime.strptime(date + " " + time_, "%Y-%m-%d %H:%M")
    except ValueError:
        return False
    now = datetime.datetime.now()
    if when < now + datetime.timedelta(minutes=MIN_ADVANCE_MINUTES):
        return False
    return when <= now + datetime.timedelta(days=MAX_DAYS_AHEAD)


def send_telegram(text):
    url = "https://api.telegram.org/bot%s/sendMessage" % BOT_TOKEN
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status == 200


class Handler(BaseHTTPRequestHandler):
    server_version = "Booking"
    sys_version = ""

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.client_address[0], fmt % args))

    def client_ip(self):
        if TRUST_PROXY:
            fwd = self.headers.get("X-Forwarded-For", "")
            if fwd:
                return fwd.split(",")[0].strip()
        return self.client_address[0]

    def cors_origin(self):
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin and origin in ALLOWED_ORIGINS:
            return origin
        return ""

    def reply(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"ok": True})
        if self.path.split("?")[0] == "/api/bookings":
            auth = self.headers.get("Authorization", "")
            if not ADMIN_TOKEN or not hmac.compare_digest(auth, "Bearer " + ADMIN_TOKEN):
                return self.reply(401, {"ok": False, "error": "unauthorized"})
            return self.reply(200, {"ok": True, "bookings": read_bookings()})
        self.reply(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        if self.path != "/api/booking":
            return self.reply(404, {"ok": False, "error": "not_found"})
        if ALLOWED_ORIGINS and not self.cors_origin():
            return self.reply(403, {"ok": False, "error": "origin_not_allowed"})
        if rate_limited(self.client_ip()):
            return self.reply(429, {"ok": False, "error": "too_many_requests"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return self.reply(413, {"ok": False, "error": "bad_size"})
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError
        except Exception:
            return self.reply(400, {"ok": False, "error": "bad_json"})

        # Honeypot: real users never fill this hidden field. Pretend success to bots.
        if data.get("website"):
            return self.reply(200, {"ok": True})

        name = clean(data.get("name"), 80)
        phone = clean(data.get("phone"), 20)
        date = clean(data.get("date"), 10)
        time_ = clean(data.get("time"), 5)
        try:
            guests = int(clean(data.get("guests"), 3) or 2)
        except ValueError:
            guests = 0
        try:
            order = order_details(data)
        except ValueError:
            return self.reply(422, {"ok": False, "error": "invalid_order"})
        comment = clean(data.get("comment"), 300)
        pickup = order["mode"] == "pickup"
        if pickup:
            guests = None
        if (not pickup and not 1 <= guests <= MAX_GUESTS) or not date_ok(date, time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not name or not PHONE_RE.match(phone) or not DATE_RE.match(date) or not TIME_RE.match(time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not BOT_TOKEN or not CHAT_ID:
            return self.reply(500, {"ok": False, "error": "server_not_configured"})

        title = "Самовивіз · без бронювання столика" if pickup else "Нове бронювання столика"
        text = f"<b>{title}</b>\n{html.escape(SITE_NAME)}\n\nІм'я: {html.escape(name)}\nТелефон: {html.escape(phone)}\n"
        if pickup:
            text += f"Дата отримання: {date}\nЧас отримання: {time_}\n"
        else:
            text += f"Дата: {date}\nЧас: {time_}\nГостей: {guests}\n"
        text += "Коментар: " + html.escape(comment or "-")
        text += order_message(order)
        if len(text) > 4000:
            return self.reply(422, {"ok": False, "error": "order_too_long"})
        save_booking({"order": order, "created": datetime.datetime.now().isoformat(timespec="seconds"), "name": name, "phone": phone, "date": date, "time": time_, "guests": guests, "comment": comment, "ip": self.client_ip()})
        try:
            send_telegram(text)
        except Exception as exc:
            print("telegram error:", exc)
            return self.reply(502, {"ok": False, "error": "telegram_failed"})
        self.reply(200, {"ok": True})


if __name__ == "__main__":
    print("Booking backend on port %d" % PORT)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
