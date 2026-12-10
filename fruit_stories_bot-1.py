"""
بوت مسلسل الفواكه الدرامي - كل قصة 10 حلقات، وكل حلقة شورت أقل من دقيقة
Gemini (القصة والحلقات) -> Pollinations (رسم الشخصيات) -> edge-tts (أصوات مصرية)
-> Pillow + ffmpeg (فيديو بشخصيات بتتحرك مع الصوت) -> Telegram

الشخصيات:
  - بتتولّد صورة لكل شخصية مرة واحدة أول ما المسلسل يبدأ (Pollinations مجاني من غير مفتاح).
  - لو التوليد فشل، البوت بيرسم شخصية فاكهة بالكود، بعيون بترمش وبوق بيتحرك مع الكلام.
  - الصور بتتحفظ في جروب التخزين عشان نفس الشكل يتكرر في كل الحلقات.

الذاكرة: حالة المسلسل (الشخصيات + ملخصات الحلقات) ملف JSON مثبّت (pinned) في جروب تليجرام تاني.

التشغيل:
  البوت بيفضل شغال على طول، وبينزل حلقة كل POST_EVERY_HOURS ساعة (افتراضي 6).
  لو السيرفر عمل ريستارت مش هينزل حلقة زيادة، لأنه بيفتكر وقت آخر حلقة.
  لو عايز يشتغل مرة واحدة ويقفل (زي cron): RUN_ONCE=1

التثبيت:
    pip install -r requirements.txt
    (لازم requirements.txt يكون فيه imageio-ffmpeg عشان لو السيرفر مفيهوش ffmpeg)
    + الخط Cairo-Bold.ttf جنب الملف

إعداد جروب التخزين:
    1) اعمل جروب/قناة خاصة جديدة، وضيف البوت أدمن بصلاحية "تثبيت الرسايل" (Pin messages).
    2) هات الـ chat_id بتاعه (بيبدأ بـ -100) وحطه في STORAGE_CHAT_ID.
    لو سبت STORAGE_CHAT_ID فاضي، الحالة والصور بتتحفظ على الجهاز (للتجربة بس).
"""

import array
import gc
import asyncio
import hashlib
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import wave
from urllib.parse import quote

import arabic_reshaper
import edge_tts
import requests
from bidi.algorithm import get_display
from google import genai
from google.genai import types
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageStat

# ===================== الإعدادات =====================
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "حط_المفتاح_هنا")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "حط_توكن_البوت_هنا")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "حط_ايدي_جروب_الفيديوهات_هنا")
STORAGE_CHAT_ID = os.getenv("STORAGE_CHAT_ID", "")  # جروب الذاكرة (اختياري للتجربة)
USE_AI_IMAGES = os.getenv("USE_AI_IMAGES", "1") == "1"  # 0 = شخصيات مرسومة بالكود بس

RUN_ONCE = os.getenv("RUN_ONCE", "0") == "1"          # 1 = حلقة واحدة وبعدين يقفل
POST_EVERY_HOURS = float(os.getenv("POST_EVERY_HOURS", "6"))
RETRY_AFTER_ERROR_MIN = float(os.getenv("RETRY_AFTER_ERROR_MIN", "20"))

# موديلات Gemini مرتبة من الأحسن للأقل. البوت بيجرب الأول، ولو فشل (مش موجود / الكوتا خلصت / السيرفر واقع)
# بينزل للي بعده لحد ما واحد يشتغل. تقدر تغيّر الترتيب من متغير GEMINI_MODELS (أسماء بينها فاصلة).
GEMINI_MODELS = [m.strip() for m in os.getenv(
    "GEMINI_MODELS",
    "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.6-flash,gemini-3.8-flash",
).split(",") if m.strip()]
_dead_models = set()   # موديلات فشلت في التشغيل ده، منجربهاش تاني

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FONT_PATH = os.path.join(BASE_DIR, "Cairo-Bold.ttf")
LOCAL_STATE_FILE = os.path.join(BASE_DIR, "story_state.json")
SPRITE_DIR = os.path.join(BASE_DIR, "sprites")
EPISODE_FILE = os.path.join(BASE_DIR, "episode.mp4")
EPISODES_PER_STORY = 10

MAX_SECONDS = 58.0   # حد أمان تحت الدقيقة
MAX_ATTEMPTS = 3
FPS = int(os.getenv("FPS", "24"))   # 24 أخف على الـ CPU من 30
W, H = 1080, 1920            # أبعاد الفيديو النهائي (شورت)
# الفريمات بتترسم بحجم أصغر عشان الرامات والـ CPU، وffmpeg بيكبّرها لـ 1080x1920 في الآخر
RENDER_SCALE = float(os.getenv("RENDER_SCALE", "0.5"))
RW, RH = int(W * RENDER_SCALE) // 2 * 2, int(H * RENDER_SCALE) // 2 * 2
SPRITE_BOTTOM = 1080          # أرضية الشخصية
SPRITE_MAX_W, SPRITE_MAX_H = 800, 760
COLORS = [
    ((20, 30, 70), (60, 20, 90)),
    ((10, 60, 70), (20, 20, 50)),
    ((90, 30, 30), (30, 10, 40)),
    ((20, 70, 40), (10, 30, 60)),
    ((80, 50, 10), (40, 10, 30)),
]

NARRATOR = "الراوي"
API = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
FFMPEG = None  # بيتحدد في check_setup()


# ===================== 0) فحص الإعدادات =====================
def find_ffmpeg():
    path = os.getenv("FFMPEG_PATH") or shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg  # pip install imageio-ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def check_setup():
    global FFMPEG
    problems = []
    FFMPEG = find_ffmpeg()
    if not FFMPEG:
        problems.append("ffmpeg مش موجود. ضيف السطر imageio-ffmpeg في requirements.txt")
    if not os.path.exists(FONT_PATH):
        problems.append(f"الخط مش موجود: {FONT_PATH} (ارفع Cairo-Bold.ttf جنب الملف)")
    for name, value in (("GEMINI_API_KEY", GEMINI_API_KEY),
                        ("TELEGRAM_BOT_TOKEN", TELEGRAM_BOT_TOKEN),
                        ("TELEGRAM_CHAT_ID", TELEGRAM_CHAT_ID)):
        if not value or value.startswith("حط_"):
            problems.append(f"{name} لسه ماتحطش")
    if problems:
        print("❌ في مشاكل في الإعداد:\n- " + "\n- ".join(problems))
        sys.exit(1)
    print("ffmpeg:", FFMPEG)


# ===================== 1) كتابة القصة والحلقات =====================
STORY_PROMPT = """
انت كاتب دراما مصري شاطر. اكتب فكرة مسلسل قصير من {n} حلقات بالعامية المصرية
شخصياته كلها فواكه أو خضار (مثلاً: الأم فراولة، الأب بطيخ، الابن ليمونة...).
الدراما لازم تكون مشوقة وفيها صراع وأسرار وتحولات (عيلة، حب، صحوبية، غيرة، لغز...)
وكل حلقة تخلص بحاجة تشد المشاهد للحلقة اللي بعدها، والحلقة الأخيرة بتقفل القصة.
مناسبة لكل الأعمار: من غير ألفاظ خارجة أو سياسة أو دين.
القصص اللي اتعملت قبل كده (ماتكررهاش): {used}

الشخصيات من 3 لـ 5 بس (من غير الراوي). الراوي كمان شخصية فاكهة حكيمة وليها شكل.
لكل شخصية:
- image_prompt: وصف شكلها بالإنجليزي لرسمها، فاكهة كرتونية لطيفة بوش وإيدين وهدوم بسيطة تناسب دورها
  (مثال: "a cute cartoon strawberry mother wearing a small apron, kind smiling face").
- color: لون جسمها بكود hex (مثال "#e63946").

رجّع JSON بس بالشكل ده:
{{"title": "اسم المسلسل", "hashtags": "#هاشتاج1 #هاشتاج2",
  "narrator_character": {{"image_prompt": "...", "color": "#...", "gender": "male أو female", "age": "elder"}},
  "characters": [{{"name": "الاسم", "image_prompt": "...", "color": "#...",
                   "gender": "male أو female", "age": "child أو adult أو elder",
                   "role": "دورها في القصة", "personality": "طباعها"}}],
  "outline": ["ملخص أحداث الحلقة 1", "ملخص الحلقة 2", "... لحد الحلقة {n}"]}}
"""

EPISODE_PROMPT = """
انت كاتب دراما مصري. بنكتب مسلسل فواكه من {n_total} حلقات بالعامية المصرية.

بيانات المسلسل:
{bible}

الأحداث اللي حصلت في الحلقات اللي فاتت:
{previous}

اكتب الحلقة رقم {n} من {n_total}. المفروض يحصل فيها: {beat}

الشروط:
- من 5 لـ 8 مشاهد، كل مشهد جملة أو جملتين قصار، وفيه متكلم واحد.
- مجموع كلمات الحلقة كلها مايزيدش عن {max_words} كلمة عشان تفضل أقل من دقيقة.
- {opening}
- {ending}
- لازم تلتزم باللي حصل قبل كده (أسماء، أسرار، علاقات) من غير تناقض.
- speaker لازم يكون اسم شخصية من الشخصيات بالظبط، أو "{narrator}".

رجّع JSON بس:
{{"episode_title": "عنوان الحلقة",
  "scenes": [{{"speaker": "الاسم", "text": "الجملة"}}],
  "summary": "ملخص 2 لـ 3 جمل بالأحداث المهمة اللي حصلت في الحلقة دي (للذاكرة)"}}
"""


def parse_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise ValueError(f"الرد مش JSON:\n{text[:300]}")
        return json.loads(match.group(0))


def ask_json(prompt):
    """يجرب الموديلات بالترتيب لحد ما واحد يرجّع JSON سليم."""
    client = genai.Client(api_key=GEMINI_API_KEY)
    errors = []
    for model in GEMINI_MODELS:
        if model in _dead_models:
            continue
        try:
            resp = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=1.0, response_mime_type="application/json"
                ),
            )
            data = parse_json(resp.text or "")
            if not isinstance(data, dict):
                raise ValueError("الرد مش object")
            print(f"  (الموديل: {model})")
            return data
        except Exception as e:  # أي فشل: ننزل للموديل اللي بعده
            msg = str(e).replace("\n", " ")[:160]
            print(f"  الموديل {model} فشل: {msg}")
            errors.append(f"{model}: {msg}")
            # الموديل مش موجود أو مش متاح لحسابك: منجربوش تاني في التشغيل ده
            if any(code in str(e) for code in ("404", "NOT_FOUND", "403", "PERMISSION_DENIED")):
                _dead_models.add(model)
            time.sleep(1)
    _dead_models.clear()  # المرة الجاية نجرب الكل من الأول
    raise RuntimeError("كل موديلات Gemini فشلت:\n" + "\n".join(errors))


def new_story(finished_titles):
    used = "، ".join(finished_titles[-20:]) or "لا يوجد"
    story = ask_json(STORY_PROMPT.format(n=EPISODES_PER_STORY, used=used))
    if not story.get("characters") or len(story.get("outline", [])) < EPISODES_PER_STORY:
        raise ValueError("القصة ناقصة (شخصيات أو حلقات)")
    story["title"] = (story.get("title") or "مسلسل الفواكه").strip()
    story["characters"] = [c for c in story["characters"]
                           if isinstance(c, dict) and (c.get("name") or "").strip()]
    for c in story["characters"]:
        c["name"] = c["name"].strip()
    narrator = story.pop("narrator_character", None) or {
        "image_prompt": "a wise old cartoon pear storyteller wearing small glasses",
        "color": "#9acd32", "gender": "male", "age": "elder",
    }
    narrator["name"] = NARRATOR
    story["characters"].append(narrator)
    story["outline"] = story["outline"][:EPISODES_PER_STORY]
    story["summaries"] = []
    return story


def generate_episode(story, n, max_words):
    bible = json.dumps(
        {"title": story["title"],
         "characters": [{k: c.get(k) for k in ("name", "gender", "age", "role", "personality")}
                        for c in story["characters"] if c["name"] != NARRATOR]},
        ensure_ascii=False,
    )
    previous = "\n".join(
        f"حلقة {i + 1}: {s}" for i, s in enumerate(story["summaries"])
    ) or "دي أول حلقة."
    last = n == EPISODES_PER_STORY
    ep = ask_json(EPISODE_PROMPT.format(
        n=n, n_total=EPISODES_PER_STORY, bible=bible, previous=previous,
        beat=story["outline"][n - 1], max_words=max_words, narrator=NARRATOR,
        opening=("ابدأ بداية قوية تشد المشاهد من أول جملة." if n == 1 else
                 "ابدأ بتلخيص سريع جداً (جملة واحدة) للي حصل في الحلقة اللي فاتت."),
        ending=("اقفل القصة كلها بنهاية مرضية، وفي الآخر الراوي يدعو المشاهد يتابع القناة لمسلسل جديد." if last else
                "اقفل الحلقة بحاجة مفاجئة تخلي المشاهد مستني الحلقة الجاية، والراوي يقول جملة قصيرة تدعو للمتابعة."),
    ))
    names = {c["name"] for c in story["characters"]}
    scenes = []
    for s in ep.get("scenes", []):
        if not isinstance(s, dict):
            continue
        text = (s.get("text") or "").strip()
        speaker = (s.get("speaker") or NARRATOR).strip()
        if speaker not in names:
            speaker = NARRATOR
        if text:
            scenes.append({"speaker": speaker, "text": text})
    if not scenes:
        raise ValueError("الحلقة فاضية")
    ep["scenes"] = scenes
    return ep


# ===================== 2) تليجرام: الذاكرة والملفات =====================
def tg_get(method, params=None, timeout=60, retries=3):
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(f"{API}/{method}", params=params, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except requests.exceptions.RequestException as e:
            if attempt == retries:
                raise
            print(f"  بطء/فشل في الاتصال بتليجرام ({method})، محاولة {attempt}/{retries}...: {e}")
            time.sleep(2 * attempt)


def tg_upload_document(chat_id, filename, raw, caption=""):
    r = requests.post(
        f"{API}/sendDocument",
        data={"chat_id": chat_id, "caption": caption},
        files={"document": (filename, raw)},
        timeout=120,
    )
    r.raise_for_status()
    return r.json()["result"]


def tg_download(file_id):
    fr = tg_get("getFile", params={"file_id": file_id}, timeout=30, retries=3)
    file_path = fr["result"]["file_path"]
    data = requests.get(
        f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file_path}", timeout=120
    )
    data.raise_for_status()
    return data.content


def load_state():
    """يرجع حالة المسلسل، أو {} لو أول مرة."""
    if STORAGE_CHAT_ID:
        r = tg_get("getChat", params={"chat_id": STORAGE_CHAT_ID}, timeout=60, retries=3)
        pinned = r["result"].get("pinned_message")
        if not pinned or "document" not in pinned:
            return {}
        return json.loads(tg_download(pinned["document"]["file_id"]))
    if os.path.exists(LOCAL_STATE_FILE):
        with open(LOCAL_STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(state):
    raw = json.dumps(state, ensure_ascii=False, indent=1).encode("utf-8")
    with open(LOCAL_STATE_FILE, "wb") as f:  # نسخة محلية احتياطية دايماً
        f.write(raw)
    if not STORAGE_CHAT_ID:
        return
    msg = tg_upload_document(STORAGE_CHAT_ID, "story_state.json", raw, "story_state")
    p = requests.post(
        f"{API}/pinChatMessage",
        data={"chat_id": STORAGE_CHAT_ID, "message_id": msg["message_id"],
              "disable_notification": True},
        timeout=30,
    )
    p.raise_for_status()  # آخر رسالة مثبّتة هي اللي بتتقري المرة الجاية


# ===================== 3) رسم الشخصيات =====================
def story_slug(story):
    return hashlib.md5(story["title"].encode("utf-8")).hexdigest()[:8]


def sprite_path(story, index):
    folder = os.path.join(SPRITE_DIR, story_slug(story))
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{index}.png")


def remove_white_background(img):
    """يشيل الخلفية البيضا (من الأطراف بس) ويرجع RGBA مقصوص، أو None لو فشل."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    key = (255, 0, 255)
    for seed in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]:
        ImageDraw.floodfill(rgb, seed, key, thresh=45)
    r, g, b = rgb.split()
    is_key = ImageChops.multiply(
        ImageChops.multiply(r.point(lambda v: 255 if v == 255 else 0),
                            g.point(lambda v: 255 if v == 0 else 0)),
        b.point(lambda v: 255 if v == 255 else 0),
    )
    alpha = ImageChops.invert(is_key)
    alpha = alpha.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.2))
    coverage = ImageStat.Stat(alpha).mean[0] / 255
    if not (0.08 < coverage < 0.9):  # الخلفية ما اتشالتش صح أو الصورة فاضية
        return None
    out = img.convert("RGBA")
    out.putalpha(alpha)
    bbox = alpha.getbbox()
    return out.crop(bbox) if bbox else None


def generate_ai_sprite(character):
    prompt = (f"{character.get('image_prompt', 'a cute cartoon fruit character')}, full body, "
              "cute 3D cartoon character, big expressive eyes, centered, "
              "isolated on a plain pure white background, no text, no shadow")
    for attempt in range(2):
        try:
            url = (f"https://image.pollinations.ai/prompt/{quote(prompt)}"
                   f"?width=768&height=768&model=flux&nologo=true&seed={random.randint(1, 10**6)}")
            r = requests.get(url, timeout=180)
            r.raise_for_status()
            if not r.headers.get("content-type", "").startswith("image"):
                raise ValueError("الرد مش صورة")
            cut = remove_white_background(Image.open(io.BytesIO(r.content)))
            if cut:
                cut.thumbnail((800, 800), Image.LANCZOS)
                return cut
            print("  الخلفية ما اتشالتش صح - بجرب تاني")
        except Exception as e:
            print("  تعذر توليد الصورة:", e)
        time.sleep(3)
    return None


def create_sprites(story):
    """يولّد صور الشخصيات ويحفظها (ويرفعها لجروب التخزين لو متاح)."""
    for i, c in enumerate(story["characters"]):
        print(f"برسم شخصية {c['name']}...")
        img = generate_ai_sprite(c) if USE_AI_IMAGES else None
        if not img:
            c["art"] = "blob"
            continue
        path = sprite_path(story, i)
        img.save(path)
        c["art"] = "image"
        if STORAGE_CHAT_ID:
            try:
                buf = io.BytesIO()
                img.save(buf, "PNG")
                msg = tg_upload_document(STORAGE_CHAT_ID, f"{story_slug(story)}_{i}.png",
                                         buf.getvalue(), f"{story['title']} - {c['name']}")
                c["sprite_file_id"] = msg["document"]["file_id"]
            except Exception as e:
                print("  تعذر رفع الصورة لجروب التخزين:", e)
        time.sleep(2)


def hex_rgb(value):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", (value or "").strip())
    if not m:
        return (230, 70, 90)
    h = m.group(1)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def draw_blob(color, mouth, blink):
    """شخصية فاكهة مرسومة بالكود: mouth من 0 لـ 1."""
    img = Image.new("RGBA", (640, 700), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    body = hex_rgb(color)
    dark = tuple(int(v * 0.65) for v in body)
    light = tuple(min(255, int(v + (255 - v) * 0.45)) for v in body)
    d.ellipse((250, 10, 390, 110), fill=(60, 160, 70))
    d.ellipse((300, 0, 420, 70), fill=(85, 195, 95))
    d.ellipse((5, 380, 75, 520), fill=dark)
    d.ellipse((565, 380, 635, 520), fill=dark)
    d.ellipse((40, 80, 600, 680), fill=dark)
    d.ellipse((50, 90, 590, 670), fill=body)
    d.ellipse((130, 170, 230, 250), fill=light)
    for ex in (215, 425):
        d.ellipse((ex - 48, 275, ex + 48, 385), fill=(255, 255, 255))
        if blink:
            d.line((ex - 40, 330, ex + 40, 330), fill=(30, 30, 30), width=8)
        else:
            d.ellipse((ex - 20, 310, ex + 24, 358), fill=(25, 25, 25))
            d.ellipse((ex - 6, 316, ex + 6, 328), fill=(255, 255, 255))
    d.ellipse((120, 430, 190, 480), fill=(255, 150, 160))
    d.ellipse((450, 430, 520, 480), fill=(255, 150, 160))
    mh = 14 + int(100 * mouth)
    d.ellipse((260, 470, 380, 470 + mh), fill=(120, 20, 40))
    if mouth > 0.3:
        d.ellipse((285, 470 + mh - 32, 355, 470 + mh), fill=(230, 90, 100))
    return img


class Sprite:
    def __init__(self, image=None, color=None):
        self.color, self.cache = color, {}
        first = image if image is not None else draw_blob(color, 0, False)
        scale = min(SPRITE_MAX_W / first.width, SPRITE_MAX_H / first.height)
        scale *= RENDER_SCALE
        self.w, self.h = max(1, int(first.width * scale)), max(1, int(first.height * scale))
        # بنصغّر الصورة مرة واحدة بدل ما نصغّر الصورة الكبيرة في كل فريم
        self.image = image.resize((self.w, self.h), Image.LANCZOS) if image is not None else None
        del first

    def get(self, mouth_level, blink):
        if self.image is not None:
            return self.image
        key = (mouth_level, blink)
        if key not in self.cache:
            self.cache[key] = draw_blob(self.color, mouth_level / 4, blink).resize(
                (self.w, self.h), Image.LANCZOS)
        return self.cache[key]


def load_sprites(story):
    sprites = {}
    for i, c in enumerate(story["characters"]):
        image = None
        if c.get("art") == "image":
            path = sprite_path(story, i)
            try:
                if not os.path.exists(path) and c.get("sprite_file_id"):
                    with open(path, "wb") as f:
                        f.write(tg_download(c["sprite_file_id"]))
                if os.path.exists(path):
                    image = Image.open(path).convert("RGBA")
            except Exception as e:
                print("تعذر تحميل صورة", c["name"], e)
        sprites[c["name"]] = Sprite(image=image, color=c.get("color"))
    return sprites


# ===================== 4) الصوت =====================
def voice_settings(story, speaker):
    """يرجع (الصوت، pitch، rate أساسي) حسب الشخصية."""
    if speaker == NARRATOR:
        return "ar-EG-ShakirNeural", "-5Hz", 5
    c = next((c for c in story["characters"] if c["name"] == speaker), {})
    voice = "ar-EG-SalmaNeural" if c.get("gender") == "female" else "ar-EG-ShakirNeural"
    age = c.get("age", "adult")
    if age == "child":
        return voice, "+35Hz", 8
    if age == "elder":
        return voice, "-15Hz", -5
    return voice, "+0Hz", 3


async def _make_audio(text, path, voice, pitch, rate):
    await edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=pitch).save(path)


def make_audio(text, path, voice, pitch, rate, retries=3):
    for attempt in range(1, retries + 1):
        try:
            asyncio.run(_make_audio(text, path, voice, pitch, rate))
            if os.path.exists(path) and os.path.getsize(path) > 0:
                return
            raise RuntimeError("ملف الصوت فاضي")
        except Exception as e:
            if attempt == retries:
                raise
            print(f"  edge-tts فشل ({attempt}/{retries}): {e}")
            time.sleep(3 * attempt)


def media_duration(path):
    """مدة الملف بالثواني باستخدام ffmpeg بس (من غير ffprobe)."""
    out = subprocess.run([FFMPEG, "-hide_banner", "-i", path, "-vn", "-f", "null", "-"],
                         capture_output=True, text=True)
    times = re.findall(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", out.stderr)
    if not times:
        times = re.findall(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", out.stderr)
    if not times:
        raise RuntimeError(f"مش قادر أعرف مدة {path}:\n{out.stderr[-400:]}")
    h, m, s = times[-1]
    return int(h) * 3600 + int(m) * 60 + float(s)


def mouth_amplitudes(mp3, tmp, n_frames):
    """قيمة من 0 لـ 1 لكل فريم، حسب علو الصوت (بتحرّك الشخصية مع الكلام)."""
    wav_path = os.path.join(tmp, "amp.wav")
    subprocess.run([FFMPEG, "-y", "-i", mp3, "-ac", "1", "-ar", "16000", wav_path],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with wave.open(wav_path, "rb") as wf:
        samples = array.array("h")
        samples.frombytes(wf.readframes(wf.getnframes()))
    win = 16000 // FPS
    rms = []
    for f in range(n_frames):
        chunk = samples[f * win:(f + 1) * win]
        rms.append(math.sqrt(sum(x * x for x in chunk) / len(chunk)) if chunk else 0.0)
    ref = max(sorted(rms)[int(len(rms) * 0.9)] if rms else 1.0, 1.0)
    out, smooth = [], 0.0
    for v in rms:
        a = min(1.0, v / ref)
        a = 0.0 if a < 0.08 else a
        smooth = 0.5 * smooth + 0.5 * a
        out.append(smooth)
    return out


# ===================== 5) الخلفية والنص =====================
def ar(text):
    return get_display(arabic_reshaper.reshape(text))


def wrap_text(text, font, max_width, draw):
    lines, current = [], ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if draw.textlength(ar(trial), font=font) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def gradient_background(index):
    c1, c2 = COLORS[index % len(COLORS)]
    img = Image.new("RGB", (W, H), c1)
    draw = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        color = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
        draw.line([(0, y), (W, y)], fill=color)
    return img


def draw_centered(draw, text, font, y, fill):
    shaped = ar(text)
    x = (W - draw.textlength(shaped, font=font)) / 2
    draw.text((x + 4, y + 4), shaped, font=font, fill=(0, 0, 0))
    draw.text((x, y), shaped, font=font, fill=fill)


def fit_font(draw, text, size, min_size=30):
    """يصغّر الخط لو السطر أعرض من الشاشة (عشان العنوان الطويل مايتقصش)."""
    while size > min_size:
        font = ImageFont.truetype(FONT_PATH, size)
        if draw.textlength(ar(text), font=font) <= W - 80:
            return font
        size -= 4
    return ImageFont.truetype(FONT_PATH, min_size)


def make_base(scene, ep_label, color_idx):
    """الخلفية + العنوان + اسم المتكلم + النص (كل ده ثابت، الشخصية بس هي اللي بتتحرك)."""
    img = gradient_background(color_idx).convert("RGBA")
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).ellipse((W // 2 - 300, SPRITE_BOTTOM - 25, W // 2 + 300, SPRITE_BOTTOM + 35),
                                   fill=(0, 0, 0, 90))
    img = Image.alpha_composite(img, shadow).convert("RGB")
    draw = ImageDraw.Draw(img)

    draw_centered(draw, ep_label, fit_font(draw, ep_label, 52), 120, (255, 215, 120))
    draw_centered(draw, scene["speaker"], fit_font(draw, scene["speaker"], 68), 1110, (255, 215, 120))

    font = ImageFont.truetype(FONT_PATH, 64)
    lines = wrap_text(scene["text"], font, W - 160, draw)
    line_h = 105
    if len(lines) > 6:  # نص طويل: نصغّر الخط عشان مايخرجش برة الشاشة
        font = ImageFont.truetype(FONT_PATH, 50)
        lines = wrap_text(scene["text"], font, W - 160, draw)
        line_h = 82
    y = 1230 + max(0, (600 - line_h * len(lines)) // 2)
    for line in lines:
        draw_centered(draw, line, font, y, (255, 255, 255))
        y += line_h
    return img


# ===================== 6) تجميع الفيديو =====================
def render_scene(base, sprite, amps, mp3, seg_path, blink_offset):
    """يرسم كل فريم والشخصية بتتحرك مع الصوت، ويبعته لـ ffmpeg."""
    cmd = [
        FFMPEG, "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{RW}x{RH}",
        "-r", str(FPS), "-i", "-", "-i", mp3,
        "-vf", f"scale={W}:{H}:flags=bicubic",
        # إعدادات خفيفة على الرامات (ultrafast + thread واحد + من غير lookahead)
        # والفيديو بيفضل بأبعاد الشورت 1080x1920
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
        "-threads", "1", "-x264-params", "rc-lookahead=0:ref=1",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-shortest", seg_path,
    ]
    err_file = tempfile.TemporaryFile()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=err_file)
    broken = False
    try:
        for f, a in enumerate(amps):
            t = f / FPS
            mouth_level = min(4, int(a * 5))
            blink = (f + blink_offset) % (FPS * 3) < 4
            src = sprite.get(mouth_level, blink)
            w2 = max(1, int(sprite.w * (1 - 0.035 * a)))
            h2 = max(1, int(sprite.h * (1 + 0.07 * a)))
            spr = src.resize((w2, h2), Image.BICUBIC)
            angle = 2.5 * math.sin(2 * math.pi * 0.7 * t) + 1.5 * a * math.sin(2 * math.pi * 6 * t)
            spr = spr.rotate(angle, resample=Image.BICUBIC, expand=True)
            bob = (-14 * a + 5 * math.sin(2 * math.pi * 1.1 * t)) * RENDER_SCALE
            x = (RW - spr.width) // 2
            y = int(SPRITE_BOTTOM * RENDER_SCALE - spr.height + bob)
            frame = base.copy()
            frame.paste(spr, (x, y), spr)
            try:
                proc.stdin.write(frame.tobytes())
                del frame, spr
            except (BrokenPipeError, OSError):
                broken = True
                break
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        proc.wait()
    if proc.returncode != 0 or broken:
        err_file.seek(0)
        details = err_file.read().decode("utf-8", "ignore")[-500:]
        err_file.close()
        raise RuntimeError(f"ffmpeg فشل في تجميع المشهد (code {proc.returncode}):\n{details}")
    err_file.close()


def build_video(story, sprites, ep, n, out_path, extra_rate=0):
    """يرجع (نجح؟، المدة). لو الصوت أطول من الحد مبيكملش."""
    tmp = tempfile.mkdtemp()
    try:
        audios, durations = [], []
        for i, scene in enumerate(ep["scenes"]):
            mp3 = os.path.join(tmp, f"s{i}.mp3")
            voice, pitch, rate = voice_settings(story, scene["speaker"])
            make_audio(scene["text"], mp3, voice, pitch, rate + extra_rate)
            audios.append(mp3)
            durations.append(media_duration(mp3))
        total = sum(durations)
        if total > MAX_SECONDS:
            return False, total

        ep_label = f"{story['title']} - الحلقة {n} من {EPISODES_PER_STORY}"
        color_idx = sum(map(ord, story["title"]))
        segments = []
        for i, scene in enumerate(ep["scenes"]):
            print(f"  بعمل مشهد {i + 1}/{len(ep['scenes'])}...")
            seg = os.path.join(tmp, f"s{i}.mp4")
            n_frames = max(1, math.ceil(durations[i] * FPS))
            amps = mouth_amplitudes(audios[i], tmp, n_frames)
            full = make_base(scene, ep_label, color_idx)   # النص بيترسم بالحجم الكامل عشان يبقى واضح
            base = full.resize((RW, RH), Image.LANCZOS)
            del full
            sprite = sprites.get(scene["speaker"]) or next(iter(sprites.values()))
            render_scene(base, sprite, amps, audios[i], seg, blink_offset=i * 17)
            del base, amps
            gc.collect()   # نفضّي الرامات بعد كل مشهد
            segments.append(seg)

        list_file = os.path.join(tmp, "list.txt")
        with open(list_file, "w", encoding="utf-8") as f:
            for seg in segments:
                f.write(f"file '{seg}'\n")
        subprocess.run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", list_file,
                        "-c", "copy", "-movflags", "+faststart", out_path],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        final = media_duration(out_path)
        if final > 60:
            os.remove(out_path)
            return False, final
        return True, final
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ===================== 7) تليجرام: إرسال الفيديو =====================
def send_to_telegram(video_path, caption):
    for attempt in range(1, 4):
        try:
            with open(video_path, "rb") as f:
                r = requests.post(
                    f"{API}/sendVideo",
                    data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption[:1000],
                          "supports_streaming": True, "width": W, "height": H},
                    files={"video": f},
                    timeout=300,
                )
            r.raise_for_status()
            return
        except requests.exceptions.RequestException as e:
            if attempt == 3:
                raise
            print(f"  فشل رفع الفيديو ({attempt}/3): {e}")
            time.sleep(10 * attempt)


# ===================== التشغيل =====================
def post_episode(state):
    story = state.get("story")
    finished = state.get("finished", [])

    if not story or len(story.get("summaries", [])) >= EPISODES_PER_STORY:
        print("بكتب مسلسل جديد...")
        story = new_story(finished)
        print("المسلسل:", story["title"])
        create_sprites(story)
        # نحفظ المسلسل الجديد فوراً، عشان لو الحلقة فشلت مانعملش مسلسل جديد كل مرة
        state = {"story": story, "finished": finished[-50:], "last_post": state.get("last_post", 0)}
        save_state(state)

    sprites = load_sprites(story)
    n = len(story["summaries"]) + 1
    print(f"بكتب الحلقة {n} من {EPISODES_PER_STORY}...")

    max_words = 110
    ep, ok, length = None, False, 0.0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        ep = generate_episode(story, n, max_words)
        ok, length = build_video(story, sprites, ep, n, EPISODE_FILE)
        if ok:
            break
        print(f"[{attempt}/{MAX_ATTEMPTS}] الحلقة طلعت {length:.0f} ثانية - هجرب أقصر")
        max_words = int(max_words * 0.8)
    if not ok:
        print("بسرّع الصوت عشان تدخل في الدقيقة...")
        ok, length = build_video(story, sprites, ep, n, EPISODE_FILE, extra_rate=20)
    if not ok:
        raise RuntimeError(f"الحلقة لسه أطول من دقيقة ({length:.0f} ثانية)")
    print(f"مدة الحلقة: {length:.1f} ثانية")

    caption = (f"🎬 {story['title']} - الحلقة {n} من {EPISODES_PER_STORY}\n"
               f"{ep.get('episode_title', '')}\n\n{story.get('hashtags', '')} #Shorts")
    print("برفع على تليجرام...")
    send_to_telegram(EPISODE_FILE, caption)

    # نحفظ الحالة بعد ما الإرسال ينجح بس
    story["summaries"].append(ep.get("summary", ""))
    if len(story["summaries"]) >= EPISODES_PER_STORY:
        finished.append(story["title"])
    save_state({"story": story, "finished": finished[-50:], "last_post": time.time()})
    try:
        os.remove(EPISODE_FILE)
    except OSError:
        pass
    print("تم ✅")


def main():
    check_setup()
    if RUN_ONCE:
        post_episode(load_state())
        return

    interval = POST_EVERY_HOURS * 3600
    print(f"البوت شغال - حلقة كل {POST_EVERY_HOURS:g} ساعة")
    while True:
        try:
            state = load_state()
            wait = state.get("last_post", 0) + interval - time.time()
            if wait > 0:
                print(f"الحلقة الجاية بعد {wait / 60:.0f} دقيقة")
                time.sleep(min(wait, 3600))  # بنصحى كل ساعة نراجع
                continue
            post_episode(state)
        except Exception:
            traceback.print_exc()
            print(f"حصل خطأ - هجرب تاني بعد {RETRY_AFTER_ERROR_MIN:g} دقيقة")
            time.sleep(RETRY_AFTER_ERROR_MIN * 60)


if __name__ == "__main__":
    main()
