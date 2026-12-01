#!/usr/bin/env python3
"""StudyPal - بوت مذاكرة تلجرام لمصطفى (@studypal_eg_bot).

- ملف واحد، بيستخدم requests بس + المكتبة القياسية.
- Long polling (من غير webhook) فيشتغل على أي استضافة أو كمبيوتر.
- التوكن بيتقري من متغير بيئة اسمه TELEGRAM_BOT_TOKEN. ماتكتبوش في الملف أبدًا.

متغيرات بيئة اختيارية:
  OWNER_CHAT_ID  رقم الشات بتاعك (ابعت /myid للبوت) عشان رسالة الصبح توصلك حتى لو السيرفر اتعمله restart.
  PORT           بتحطه الاستضافة لوحدها. البوت بيفتح سيرفر صغير على البورت ده عشان الاستضافة المجانية تفضل صاحية.
  DATA_DIR       فولدر حفظ قايمة المشتركين (الافتراضي: نفس فولدر الملف).
"""

import datetime as dt
import json
import logging
import os
import random
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import requests

# ====================== إعدادات (عدّل من هنا) ======================
PUSH_HOUR = 7          # ساعة رسالة الصبح (بتوقيت القاهرة)
PUSH_MINUTE = 30       # الدقيقة
PUSH_GRACE_HOURS = 5   # لو البوت اتأخر في الصحيان، يبعت الرسالة لحد كام ساعة بعد الميعاد
TIMEZONE_NAME = "Africa/Cairo"
# ===================================================================

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
OWNER_CHAT_ID = os.environ.get("OWNER_CHAT_ID", "").strip()
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", BASE_DIR)
SUBS_FILE = os.path.join(DATA_DIR, "subscribers.json")
QUESTIONS_FILE = os.path.join(BASE_DIR, "questions.json")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("studypal")

try:
    from zoneinfo import ZoneInfo

    TZ = ZoneInfo(TIMEZONE_NAME)
except Exception:  # لو مفيش tzdata، نستخدم UTC+2 (الشتا في مصر)
    TZ = dt.timezone(dt.timedelta(hours=2))
    log.warning("zoneinfo/tzdata not available, using fixed UTC+2")


def now_cairo():
    return dt.datetime.now(TZ)


def D(s):
    return dt.date.fromisoformat(s)


# ============================ البيانات ============================
WEEKDAYS_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]

# weekday(): الاثنين=0 ... الأحد=6
CLASSES = {
    1: [
        ("10-11", "أناتومي عملي", "قاعة 304"),
        ("11-12", "أناتومي محاضرة", "قاعة 301"),
        ("2-3", "بيولوجي", "قاعة 301"),
    ],
    2: [
        ("9-10", "هيستولوجي", "قاعة 302"),
        ("10-11", "بايوكيمستري", "قاعة 302"),
    ],
    3: [
        ("9-10", "مصطلحات طبية", "قاعة 302"),
        ("10-11", "إدارة المستشفيات", "قاعة 302"),
        ("11-12", "حقوق الإنسان", "قاعة 302"),
        ("12-1", "فيسيولوجي", "قاعة 301"),
    ],
}

# (التاريخ، النوع، المادة، الميعاد)
EXAMS = [
    ("2026-12-12", "عملي", "بايوكيمستري 1", "9-10 ص"),
    ("2026-12-14", "عملي", "أناتومي 1", "9-10 ص"),
    ("2026-12-16", "عملي", "هيستولوجي", "9-10 ص"),
    ("2026-12-17", "عملي", "فيسيولوجي 1", "9-10 ص"),
    ("2026-12-24", "تحريري", "بيولوجي", "9-11 ص"),
    ("2026-12-28", "تحريري", "أناتومي 1", "9-11 ص"),
    ("2026-12-31", "تحريري", "مصطلحات طبية", "9-11 ص"),
    ("2027-01-04", "تحريري", "فيسيولوجي 1", "9-11 ص"),
    ("2027-01-09", "تحريري", "هيستولوجي", "12-2 ظ"),
    ("2027-01-11", "تحريري", "حقوق الإنسان", "9-11 ص"),
    ("2027-01-14", "تحريري", "بايوكيمستري 1", "9-11 ص"),
    ("2027-01-18", "تحريري", "إدارة المستشفيات", "9-11 ص"),
]

# خطة المذاكرة: 23 يوم (25 نوفمبر -> 17 ديسمبر 2026)
# (التاريخ، الساعات، المهمة)
PLAN = [
    # الأسبوع 1: أساسيات
    ("2026-11-25", "1.5", "هيستولوجي: راجع محاضرة النهاردة واتعرف على أنواع الأنسجة الأساسية"),
    ("2026-11-26", "1", "فيسيولوجي: راجع محاضرة النهاردة + القياسات الأساسية (نبض، ضغط، تنفس)"),
    ("2026-11-27", "3.5", "أناتومي: عظام الجمجمة والفك السفلي، اتعرف على العينات (spotters)"),
    ("2026-11-28", "3.5", "بايوكيمستري: اختبارات الكربوهيدرات (Molisch, Benedict, Iodine)"),
    ("2026-11-29", "3.5", "هيستولوجي: الأنسجة الطلائية على الميكروسكوب"),
    ("2026-11-30", "3", "فيسيولوجي: الدم (فصيلة الدم، Hb، عد الخلايا)"),
    ("2026-12-01", "1.5", "أناتومي: راجع عينات سكشن النهاردة"),
    # الأسبوع 2: تعمّق
    ("2026-12-02", "1.5", "هيستولوجي: النسيج الضام والغضاريف"),
    ("2026-12-03", "1", "فيسيولوجي: القلب والدورة الدموية، قياس الضغط"),
    ("2026-12-04", "4", "بايوكيمستري: اختبارات البروتين (Biuret, Ninhydrin, Millon)"),
    ("2026-12-05", "4", "أناتومي: عضلات المضغ والأعصاب القحفية"),
    ("2026-12-06", "0", "يوم راحة 😴 ارتاح النهاردة وماتذاكرش"),
    ("2026-12-07", "3.5", "هيستولوجي: العظم والعضلات والأعصاب"),
    ("2026-12-08", "1.5", "أناتومي: راجع عينات سكشن النهاردة"),
    # الأسبوع 3: مراجعة بالتايمر + أول امتحانات
    ("2026-12-09", "1.5", "بايوكيمستري: اختبارات الدهون والإنزيمات"),
    ("2026-12-10", "1", "فيسيولوجي: التنفس (spirometry) ومراجعة التجارب"),
    ("2026-12-11", "4", "مراجعة نهائية بايوكيمستري: كل الاختبارات بألوانها ونتايجها + حل /quiz"),
    ("2026-12-12", "1", "امتحان بايوكيمستري عملي 9-10 🔬 بعده ارتاح، وراجع أناتومي خفيف بالليل"),
    ("2026-12-13", "4", "مراجعة نهائية أناتومي: كل العينات والأعصاب والعضلات"),
    ("2026-12-14", "1.5", "امتحان أناتومي عملي 9-10 🦴 بعده راجع سلايدات هيستولوجي"),
    ("2026-12-15", "1.5", "مراجعة نهائية هيستولوجي: السلايدات كلها على الميكروسكوب"),
    # الأسبوع 4: آخر امتحانين
    ("2026-12-16", "1.5", "امتحان هيستولوجي عملي 9-10 🔬 وبعده مراجعة نهائية فيسيولوجي"),
    ("2026-12-17", "1", "امتحان فيسيولوجي عملي 9-10 💪 آخر عملي، بالتوفيق!"),
]
PLAN_BY_DATE = {D(d): (h, t) for d, h, t in PLAN}
PLAN_START, PLAN_END = D(PLAN[0][0]), D(PLAN[-1][0])

PRACTICAL_FORMATS = (
    "📋 شكل العملي:\n"
    "• أناتومي: تعرّف على عينات (spotters)\n"
    "• هيستولوجي: سلايدات ميكروسكوب\n"
    "• بايوكيمستري: تجارب معمل\n"
    "• فيسيولوجي: تجارب وقياسات إكلينيكية\n"
    "الدرجات لكل مادة: عملي 20، شفوي 15، تحريري 50، أعمال سنة 15 (من 100)."
)

QUIZ_BUTTONS = [
    ("بايوكيمستري", "biochem"),
    ("أناتومي", "anatomy"),
    ("هيستولوجي", "histology"),
    ("فيسيولوجي", "physiology"),
    ("باقي المواد", "other"),
]

HELP_TEXT = (
    "الأوامر:\n"
    "/today اليوم: محاضرات + مهمة المذاكرة\n"
    "/plan خطة الأسبوع الجاي\n"
    "/quiz سؤال من مادة تختارها\n"
    "/next سؤال تاني\n"
    "/exams كل الامتحانات والعد التنازلي\n"
    "/stop وقف رسالة الصبح\n"
    "/myid رقم الشات بتاعك"
)

# ============================ أسئلة ============================
QUESTIONS = {}


def load_questions():
    global QUESTIONS
    try:
        with open(QUESTIONS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        subjects = data["subjects"]
        clean = {}
        for key, s in subjects.items():
            qs = [q for q in s.get("questions", []) if q.get("q") and q.get("a")]
            if qs:
                clean[key] = {"title": s.get("title", key), "questions": qs}
        QUESTIONS = clean
        log.info("loaded questions: %s", {k: len(v["questions"]) for k, v in clean.items()})
    except Exception as e:
        log.error("could not load questions.json: %s", type(e).__name__)
        QUESTIONS = {}


# ============================ منطق التاريخ ============================
def days_word(n):
    if n == 0:
        return "النهاردة"
    if n == 1:
        return "بكرة"
    if n == 2:
        return "بعد بكرة (يومين)"
    if n <= 10:
        return "فاضل %d أيام" % n
    return "فاضل %d يوم" % n


def exam_lines(today):
    lines = []
    for ds, kind, subj, tm in EXAMS:
        d = D(ds)
        n = (d - today).days
        if n < 0:
            tail = "✅ خلص"
        else:
            tail = days_word(n)
        lines.append("• %s %s: %s %s (%s) - %s" % (kind, subj, WEEKDAYS_AR[d.weekday()], d.strftime("%d/%m"), tm, tail))
    return lines


def next_exam(today):
    for ds, kind, subj, tm in EXAMS:
        d = D(ds)
        if d >= today:
            return d, kind, subj, tm
    return None


def countdown_line(today):
    ne = next_exam(today)
    if not ne:
        return "كل الامتحانات خلصت 🎉 مبروك!"
    d, kind, subj, tm = ne
    n = (d - today).days
    if n == 0:
        return "⏰ النهاردة امتحان %s %s الساعة %s. بالتوفيق يا بطل 💪" % (kind, subj, tm)
    if n == 1:
        return "⏳ بكرة امتحان %s %s الساعة %s." % (kind, subj, tm)
    if n == 2:
        return "⏳ بعد يومين امتحان %s %s." % (kind, subj)
    if n <= 10:
        return "⏳ فاضل %d أيام على أقرب امتحان: %s %s (%s)." % (n, kind, subj, d.strftime("%d/%m"))
    return "⏳ فاضل %d يوم على أقرب امتحان: %s %s (%s)." % (n, kind, subj, d.strftime("%d/%m"))


def classes_text(today):
    cl = CLASSES.get(today.weekday())
    name = WEEKDAYS_AR[today.weekday()]
    if not cl:
        return "النهاردة %s: مفيش محاضرات 🎉" % name
    rows = ["• %s: %s (%s)" % (t, s, r) for t, s, r in cl]
    return "النهاردة %s:\n%s" % (name, "\n".join(rows))


def study_task_text(today):
    item = PLAN_BY_DATE.get(today)
    if item:
        h, t = item
        hrs = "راحة" if h == "0" else "%s ساعة" % h
        return "📚 مهمة المذاكرة (%s):\n%s" % (hrs, t)
    if today < PLAN_START:
        return "📚 خطة المذاكرة بتبدأ %s." % PLAN_START.strftime("%d/%m")
    if today > PLAN_END:
        return "📚 خطة العملي خلصت. ركّز على التحريري بقى 💪"
    return ""


def morning_text(today):
    parts = ["صباح الخير يا بطل ☀️", classes_text(today)]
    st = study_task_text(today)
    if st:
        parts.append(st)
    parts.append(countdown_line(today))
    return "\n\n".join(parts)


def plan_text(today):
    days = [today + dt.timedelta(days=i) for i in range(7)]
    rows = []
    for d in days:
        item = PLAN_BY_DATE.get(d)
        if item:
            h, t = item
            hrs = "راحة" if h == "0" else "%sس" % h
            rows.append("%s %s (%s): %s" % (WEEKDAYS_AR[d.weekday()], d.strftime("%d/%m"), hrs, t))
    if not rows:
        if today > PLAN_END:
            return "خطة العملي خلصت (آخر يوم %s). ركّز على التحريري 💪" % PLAN_END.strftime("%d/%m")
        return "الخطة بتبدأ %s. استنى شوية 😉" % PLAN_START.strftime("%d/%m")
    return "📅 خطة الـ 7 أيام الجايين:\n\n" + "\n\n".join(rows)


# ============================ تيليجرام ============================
SESSION = requests.Session()


def api(method, timeout=15, **params):
    url = "https://api.telegram.org/bot%s/%s" % (TOKEN, method)
    try:
        r = SESSION.post(url, json=params, timeout=timeout)
        data = r.json()
        if not data.get("ok"):
            # ما نطبعش الـ URL عشان فيه التوكن
            log.warning("telegram %s failed: %s %s", method, r.status_code, data.get("description", ""))
            return None
        return data.get("result")
    except Exception as e:
        log.warning("telegram %s error: %s", method, type(e).__name__)
        return None


def send(chat_id, text, **kw):
    return api("sendMessage", chat_id=chat_id, text=text[:4000], **kw)


# ============================ المشتركين ============================
subs_lock = threading.Lock()
SUBS = set()
LAST_PUSH = {"date": None}


def load_subs():
    try:
        with open(SUBS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        SUBS.update(int(x) for x in data.get("subs", []))
        if data.get("last_push"):
            LAST_PUSH["date"] = data["last_push"]
    except Exception:
        pass
    if OWNER_CHAT_ID.lstrip("-").isdigit():
        SUBS.add(int(OWNER_CHAT_ID))


def save_subs():
    try:
        with open(SUBS_FILE, "w", encoding="utf-8") as f:
            json.dump({"subs": sorted(SUBS), "last_push": LAST_PUSH["date"]}, f)
    except Exception:
        pass  # الاستضافة ممكن تمنع الكتابة، عادي


# ============================ الكويز ============================
decks = {}       # chat_id -> {subject: [indexes]}
last_subject = {}  # chat_id -> subject key


def quiz_keyboard():
    row1 = [{"text": QUIZ_BUTTONS[0][0], "callback_data": "sub:biochem"}, {"text": QUIZ_BUTTONS[1][0], "callback_data": "sub:anatomy"}]
    row2 = [{"text": QUIZ_BUTTONS[2][0], "callback_data": "sub:histology"}, {"text": QUIZ_BUTTONS[3][0], "callback_data": "sub:physiology"}]
    row3 = [{"text": QUIZ_BUTTONS[4][0], "callback_data": "sub:other"}]
    return {"inline_keyboard": [row1, row2, row3]}


def pick_question(chat_id, key):
    subj = QUESTIONS.get(key)
    if not subj:
        return None
    deck = decks.setdefault(chat_id, {}).get(key)
    if not deck:
        deck = list(range(len(subj["questions"])))
        random.shuffle(deck)
        decks[chat_id][key] = deck
    idx = deck.pop()
    return idx


def question_text(key, idx):
    subj = QUESTIONS[key]
    q = subj["questions"][idx]
    head = "❓ %s" % subj["title"]
    if q.get("topic"):
        head += " - %s" % q["topic"]
    body = q["q"]
    if q.get("options"):
        body += "\n\n" + "\n".join(q["options"])
    return head + "\n\n" + body


def send_question(chat_id, key):
    idx = pick_question(chat_id, key)
    if idx is None:
        send(chat_id, "مفيش أسئلة للمادة دي دلوقتي 😅")
        return
    last_subject[chat_id] = key
    kb = {"inline_keyboard": [[{"text": "👀 الإجابة", "callback_data": "ans:%s:%d" % (key, idx)}]]}
    send(chat_id, question_text(key, idx), reply_markup=kb)


def handle_callback(cb):
    cid = cb.get("id")
    data = cb.get("data", "")
    msg = cb.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    api("answerCallbackQuery", callback_query_id=cid)
    if chat_id is None:
        return
    parts = data.split(":")
    if parts[0] == "sub" and len(parts) == 2:
        send_question(chat_id, parts[1])
    elif parts[0] == "nxt" and len(parts) == 2:
        send_question(chat_id, parts[1])
    elif parts[0] == "ans" and len(parts) == 3:
        key = parts[1]
        try:
            idx = int(parts[2])
            q = QUESTIONS[key]["questions"][idx]
        except Exception:
            send(chat_id, "السؤال ده مش موجود 😅 جرب /quiz")
            return
        text = question_text(key, idx) + "\n\n✅ الإجابة:\n" + q["a"]
        kb = {"inline_keyboard": [[{"text": "➡️ سؤال تاني", "callback_data": "nxt:%s" % key}]]}
        res = api("editMessageText", chat_id=chat_id, message_id=msg.get("message_id"), text=text[:4000], reply_markup=kb)
        if res is None:
            send(chat_id, "✅ الإجابة:\n" + q["a"], reply_markup=kb)


# ============================ الأوامر ============================
def handle_command(chat_id, cmd, args):
    today = now_cairo().date()
    if cmd == "/start":
        with subs_lock:
            SUBS.add(chat_id)
            save_subs()
        welcome = (
            "أهلاً يا مصطفى 👋 أنا StudyPal، صاحبك في المذاكرة.\n\n"
            + countdown_line(today)
            + "\n\n"
            + classes_text(today)
            + "\n\nهبعتلك رسالة كل يوم الساعة %02d:%02d الصبح. ولو مش عايزها ابعت /stop.\n\n" % (PUSH_HOUR, PUSH_MINUTE)
            + HELP_TEXT
        )
        send(chat_id, welcome)
    elif cmd == "/help":
        send(chat_id, HELP_TEXT)
    elif cmd == "/today":
        parts = [classes_text(today)]
        st = study_task_text(today)
        if st:
            parts.append(st)
        parts.append(countdown_line(today))
        send(chat_id, "\n\n".join(parts))
    elif cmd == "/plan":
        send(chat_id, plan_text(today))
    elif cmd == "/exams":
        text = "📝 جدول الامتحانات:\n\n" + "\n".join(exam_lines(today)) + "\n\n" + PRACTICAL_FORMATS
        send(chat_id, text)
    elif cmd == "/quiz":
        if not QUESTIONS:
            send(chat_id, "بنك الأسئلة مش متحمّل 😅 اتأكد إن ملف questions.json جنب bot.py")
            return
        send(chat_id, "اختار المادة 👇", reply_markup=quiz_keyboard())
    elif cmd == "/next":
        if not QUESTIONS:
            send(chat_id, "بنك الأسئلة مش متحمّل 😅")
            return
        key = last_subject.get(chat_id)
        if key not in QUESTIONS:
            send(chat_id, "اختار المادة الأول 👇", reply_markup=quiz_keyboard())
        else:
            send_question(chat_id, key)
    elif cmd == "/stop":
        with subs_lock:
            SUBS.discard(chat_id)
            save_subs()
        send(chat_id, "تمام، وقفت رسالة الصبح. ابعت /start لو عايزها ترجع.")
    elif cmd == "/myid":
        send(chat_id, "رقم الشات بتاعك: %s\nحطه في متغير OWNER_CHAT_ID على الاستضافة." % chat_id)
    else:
        send(chat_id, "مش فاهم الأمر ده 😅\n\n" + HELP_TEXT)


def handle_update(u):
    if "callback_query" in u:
        handle_callback(u["callback_query"])
        return
    m = u.get("message") or u.get("edited_message")
    if not m:
        return
    chat_id = (m.get("chat") or {}).get("id")
    if chat_id is None:
        return
    text = (m.get("text") or "").strip()
    if not text:
        send(chat_id, "ابعتلي نص أو اكتب /help 🙂")
        return
    if text.startswith("/"):
        first = text.split()[0]
        cmd = first.split("@")[0].lower()
        args = text[len(first):].strip()
        handle_command(chat_id, cmd, args)
    else:
        send(chat_id, "اكتب /help عشان تشوف اللي أقدر أعمله 🙂")


# ============================ رسالة الصبح ============================
def push_loop():
    while True:
        try:
            n = now_cairo()
            today_s = n.date().isoformat()
            target = n.replace(hour=PUSH_HOUR, minute=PUSH_MINUTE, second=0, microsecond=0)
            late_limit = target + dt.timedelta(hours=PUSH_GRACE_HOURS)
            if LAST_PUSH["date"] != today_s and target <= n <= late_limit:
                text = morning_text(n.date())
                with subs_lock:
                    targets = list(SUBS)
                    LAST_PUSH["date"] = today_s
                    save_subs()
                for cid in targets:
                    send(cid, text)
                    time.sleep(0.1)
                log.info("morning push sent to %d chats", len(targets))
        except Exception as e:
            log.warning("push loop error: %s", type(e).__name__)
        time.sleep(30)


# ============================ سيرفر صحة بسيط ============================
class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"StudyPal is running"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


def start_health_server():
    port = os.environ.get("PORT")
    if not port:
        return
    try:
        srv = HTTPServer(("0.0.0.0", int(port)), Health)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        log.info("health server on port %s", port)
    except Exception as e:
        log.warning("health server failed: %s", type(e).__name__)


# ============================ التشغيل ============================
def main():
    if not TOKEN:
        print("ERROR: set the TELEGRAM_BOT_TOKEN environment variable first (see README-ar.md).")
        sys.exit(1)
    load_questions()
    load_subs()
    start_health_server()
    threading.Thread(target=push_loop, daemon=True).start()
    # لو كان فيه webhook قديم على البوت، نشيله عشان getUpdates يشتغل
    api("deleteWebhook")
    api(
        "setMyCommands",
        commands=[
            {"command": "today", "description": "النهاردة: محاضرات ومذاكرة"},
            {"command": "plan", "description": "خطة الأسبوع"},
            {"command": "quiz", "description": "اختبر نفسك"},
            {"command": "next", "description": "سؤال تاني"},
            {"command": "exams", "description": "الامتحانات والعد التنازلي"},
            {"command": "stop", "description": "وقف رسالة الصبح"},
        ],
    )
    log.info("StudyPal started")
    offset = None
    backoff = 1
    while True:
        try:
            params = {"timeout": 30, "allowed_updates": ["message", "edited_message", "callback_query"]}
            if offset is not None:
                params["offset"] = offset
            res = api("getUpdates", timeout=45, **params)
            if res is None:
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)
                continue
            backoff = 1
            for u in res:
                offset = u["update_id"] + 1
                try:
                    handle_update(u)
                except Exception as e:  # ما نقعش بسبب رسالة غلط
                    log.warning("update handling error: %s", type(e).__name__)
        except KeyboardInterrupt:
            break
        except Exception as e:
            log.warning("main loop error: %s", type(e).__name__)
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    main()
