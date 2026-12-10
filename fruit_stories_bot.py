"""
بوت مسلسل الفواكه الدرامي - كل قصة 10 حلقات، وكل حلقة شورت أقل من دقيقة
Gemini (القصة والحلقات) -> Pollinations (رسم الشخصيات) -> edge-tts (أصوات مصرية)
-> Pillow + ffmpeg (فيديو بشخصيات بتتحرك مع الصوت) -> Telegram

الشغل متقسم على خطوات صغيرة عشان السيرفرات اللي رامها قليل (256 ميجا):
  كتابة المسلسل -> رسم كل شخصية لوحدها -> كتابة الحلقة -> الأصوات -> كل مشهد لوحده -> التجميع والنشر
  - كل خطوة بتشتغل في عملية بايثون منفصلة، تخلص وتقفل فترجّع الرامات كلها.
  - نتيجة كل خطوة (الأصوات، المشاهد، الحالة) بتتركن في جروب التخزين على تليجرام.
  - لو السيرفر وقع أو عمل ريستارت، البوت بيكمّل من آخر خطوة خلصت، مش من الأول.
  - بعد ما الحلقة تتنشر، الملفات المؤقتة بتتمسح من جروب التخزين.

التشغيل:
  البوت بيفضل شغال على طول، وبينزل حلقة كل POST_EVERY_HOURS ساعة (افتراضي 6).
  RUN_ONCE=1 = حلقة واحدة وبعدين يقفل.

التثبيت:
    pip install -r requirements.txt   (وفيه imageio-ffmpeg لو السيرفر مفيهوش ffmpeg)
    + الخط Cairo-Bold.ttf جنب الملف

إعداد جروب التخزين:
    1) اعمل جروب خاص جديد، وضيف البوت أدمن بصلاحية "تثبيت الرسايل" و"مسح الرسايل".
    2) هات الـ chat_id بتاعه (بيبدأ بـ -100) وحطه في STORAGE_CHAT_ID.
    لو سبت STORAGE_CHAT_ID فاضي، كل حاجة بتتحفظ على الجهاز (للتجربة بس).
"""

# المكتبات التقيلة (Gemini, edge-tts, Pillow) بتتحمّل جوه الدوال بس لما الخطوة تحتاجها
import array
import gc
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
import zipfile
from urllib.parse import quote

import requests

# ===================== الإعدادات =====================
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "حط_المفتاح_هنا")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "حط_توكن_البوت_هنا")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "حط_ايدي_جروب_الفيديوهات_هنا")
STORAGE_CHAT_ID = os.getenv("STORAGE_CHAT_ID", "")  # جروب الذاكرة (اختياري للتجربة)
USE_AI_IMAGES = os.getenv("USE_AI_IMAGES", "1") == "1"  # 0 = شخصيات مرسومة بالكود بس

RUN_ONCE = os.getenv("RUN_ONCE", "0") == "1"
POST_EVERY_HOURS = float(os.getenv("POST_EVERY_HOURS", "6"))
RETRY_AFTER_ERROR_MIN = float(os.getenv("RETRY_AFTER_ERROR_MIN", "20"))

GEMINI_MODELS = [m.strip() for m in os.getenv(
    "GEMINI_MODELS",
    "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.6-flash,gemini-3.8-flash",
).split(",") if m.strip()]
_dead_models = set()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FONT_PATH = os.path.join(BASE_DIR, "Cairo-Bold.ttf")
LOCAL_STATE_FILE = os.path.join(BASE_DIR, "story_state.json")
SPRITE_DIR = os.path.join(BASE_DIR, "sprites")
CACHE_DIR = os.path.join(BASE_DIR, "cache")
EPISODE_FILE = os.path.join(BASE_DIR, "episode.mp4")
EPISODES_PER_STORY = 10

MAX_SECONDS = 58.0
MAX_ATTEMPTS = 3
FPS = int(os.getenv("FPS", "24"))
W, H = 1080, 1920            # أبعاد الفيديو النهائي (شورت)
RENDER_SCALE = float(os.getenv("RENDER_SCALE", "0.5"))   # الفريمات بتترسم أصغر وffmpeg بيكبّرها
RW, RH = int(W * RENDER_SCALE) // 2 * 2, int(H * RENDER_SCALE) // 2 * 2
SPRITE_BOTTOM = 1080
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
FFMPEG = None


# ===================== 0) فحص الإعدادات =====================
def find_ffmpeg():
    path = os.getenv("FFMPEG_PATH") or shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def check_setup(verbose=True):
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
    if verbose:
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

الأماكن من 2 لـ 4 (أماكن الأحداث). لكل مكان:
- image_prompt: وصف المكان بالإنجليزي لرسمه كخلفية كرتون من غير شخصيات
  (مثال: "a cozy cartoon kitchen with wooden shelves and a big window").

رجّع JSON بس بالشكل ده:
{{"title": "اسم المسلسل", "hashtags": "#هاشتاج1 #هاشتاج2",
  "narrator_character": {{"image_prompt": "...", "color": "#...", "gender": "male أو female", "age": "elder"}},
  "characters": [{{"name": "الاسم", "image_prompt": "...", "color": "#...",
                   "gender": "male أو female", "age": "child أو adult أو elder",
                   "role": "دورها في القصة", "personality": "طباعها"}}],
  "locations": [{{"name": "اسم المكان", "image_prompt": "..."}}],
  "outline": ["ملخص أحداث الحلقة 1", "ملخص الحلقة 2", "... لحد الحلقة {n}"]}}
"""

EPISODE_PROMPT = """
انت كاتب دراما مصري. بنكتب مسلسل فواكه من {n_total} حلقات بالعامية المصرية.

بيانات المسلسل:
{bible}

الأحداث اللي حصلت في الحلقات اللي فاتت:
{previous}

الأماكن المتاحة (location هو رقم المكان): {locations}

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
  "scenes": [{{"speaker": "الاسم", "text": "الجملة", "location": 0}}],
  "summary": "ملخص 2 لـ 3 جمل بالأحداث المهمة اللي حصلت في الحلقة دي (للذاكرة)"}}
"""


DEFAULT_LOCATIONS = [
    {"name": "البيت", "image_prompt": "a cozy cartoon living room inside a fruit family house"},
    {"name": "الجنينة", "image_prompt": "a sunny cartoon garden with fruit trees and flowers"},
    {"name": "السوق", "image_prompt": "a colorful cartoon fruit market street"},
]


def story_locations(story):
    locs = story.get("locations")
    if not isinstance(locs, list) or not locs:
        locs = [dict(l) for l in DEFAULT_LOCATIONS]
        story["locations"] = locs
    return locs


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
    from google import genai
    from google.genai import types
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
        except Exception as e:
            msg = str(e).replace("\n", " ")[:160]
            print(f"  الموديل {model} فشل: {msg}")
            errors.append(f"{model}: {msg}")
            if any(code in str(e) for code in ("404", "NOT_FOUND", "403", "PERMISSION_DENIED")):
                _dead_models.add(model)
            time.sleep(1)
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
    story["locations"] = [l for l in (story.get("locations") or [])
                          if isinstance(l, dict) and l.get("image_prompt")][:4]
    story_locations(story)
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
        locations="، ".join(f"{i}: {l.get('name', '')}" for i, l in enumerate(story_locations(story))),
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
        try:
            loc = int(s.get("location", 0))
        except (TypeError, ValueError):
            loc = 0
        loc = min(max(loc, 0), len(story_locations(story)) - 1)
        if text:
            scenes.append({"speaker": speaker, "text": text, "location": loc})
    if not scenes:
        raise ValueError("الحلقة فاضية")
    ep["scenes"] = scenes
    return ep


# ===================== 2) تليجرام: الذاكرة والملفات =====================
_last_state_msg = None   # رسالة الحالة المثبّتة القديمة (عشان نمسحها بعد ما نثبّت الجديدة)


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


def tg_post(method, data, files=None, timeout=120, retries=3):
    for attempt in range(1, retries + 1):
        try:
            if files:  # نرجّع مؤشر الملفات للأول لو بنعيد المحاولة
                for v in files.values():
                    if hasattr(v[1], "seek"):
                        v[1].seek(0)
            r = requests.post(f"{API}/{method}", data=data, files=files, timeout=timeout)
            r.raise_for_status()
            return r.json()["result"]
        except requests.exceptions.RequestException as e:
            if attempt == retries:
                raise
            print(f"  فشل {method} ({attempt}/{retries}): {e}")
            time.sleep(5 * attempt)


def tg_upload_document(chat_id, filename, raw, caption=""):
    return tg_post("sendDocument",
                   data={"chat_id": chat_id, "caption": caption,
                         "disable_notification": True,
                         "disable_content_type_detection": True},
                   files={"document": (filename, io.BytesIO(raw))})


def tg_delete(chat_id, message_id):
    try:
        requests.post(f"{API}/deleteMessage",
                      data={"chat_id": chat_id, "message_id": message_id}, timeout=30)
    except Exception:
        pass


def tg_download(file_id):
    fr = tg_get("getFile", params={"file_id": file_id}, timeout=30, retries=3)
    file_path = fr["result"]["file_path"]
    for attempt in range(1, 4):
        try:
            data = requests.get(
                f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file_path}", timeout=120)
            data.raise_for_status()
            return data.content
        except requests.exceptions.RequestException:
            if attempt == 3:
                raise
            time.sleep(3 * attempt)


def put_blob(name, raw, caption=""):
    """يركن ملف في جروب التخزين (أو على الجهاز) ويرجّع مرجع ليه."""
    if STORAGE_CHAT_ID:
        msg = tg_upload_document(STORAGE_CHAT_ID, name, raw, caption)
        doc = msg.get("document") or msg.get("video") or msg.get("audio") or msg.get("animation")
        return {"tg": doc["file_id"], "msg": msg["message_id"]}
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, name)
    with open(path, "wb") as f:
        f.write(raw)
    return {"file": path}


def get_blob(ref):
    if "tg" in ref:
        return tg_download(ref["tg"])
    with open(ref["file"], "rb") as f:
        return f.read()


def delete_blob(ref):
    if not ref:
        return
    if "msg" in ref and STORAGE_CHAT_ID:
        tg_delete(STORAGE_CHAT_ID, ref["msg"])
    elif "file" in ref:
        try:
            os.remove(ref["file"])
        except OSError:
            pass


def load_state():
    """يرجع حالة المسلسل، أو {} لو أول مرة."""
    global _last_state_msg
    if STORAGE_CHAT_ID:
        r = tg_get("getChat", params={"chat_id": STORAGE_CHAT_ID}, timeout=60, retries=3)
        pinned = r["result"].get("pinned_message")
        if not pinned or "document" not in pinned:
            return {}
        _last_state_msg = pinned["message_id"]
        return json.loads(tg_download(pinned["document"]["file_id"]))
    if os.path.exists(LOCAL_STATE_FILE):
        with open(LOCAL_STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(state):
    global _last_state_msg
    raw = json.dumps(state, ensure_ascii=False, indent=1).encode("utf-8")
    with open(LOCAL_STATE_FILE, "wb") as f:
        f.write(raw)
    if not STORAGE_CHAT_ID:
        return
    msg = tg_upload_document(STORAGE_CHAT_ID, "story_state.json", raw, "story_state")
    tg_post("pinChatMessage", data={"chat_id": STORAGE_CHAT_ID, "message_id": msg["message_id"],
                                    "disable_notification": True}, timeout=30)
    if _last_state_msg and _last_state_msg != msg["message_id"]:
        tg_delete(STORAGE_CHAT_ID, _last_state_msg)   # نمسح الحالة القديمة عشان الجروب مايتملاش
    _last_state_msg = msg["message_id"]


# ===================== 3) رسم الشخصيات =====================
def story_slug(story):
    return hashlib.md5(story["title"].encode("utf-8")).hexdigest()[:8]


def sprite_path(story, index):
    folder = os.path.join(SPRITE_DIR, story_slug(story))
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{index}.png")


def remove_white_background(img):
    """يشيل الخلفية البيضا (من الأطراف بس) ويرجع RGBA مقصوص، أو None لو فشل."""
    from PIL import ImageChops, ImageDraw, ImageFilter, ImageStat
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
    if not (0.08 < coverage < 0.9):
        return None
    out = img.convert("RGBA")
    out.putalpha(alpha)
    bbox = alpha.getbbox()
    return out.crop(bbox) if bbox else None


def generate_ai_sprite(character):
    from PIL import Image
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


def make_sprite(story, i):
    """يرسم شخصية واحدة ويركنها في جروب التخزين."""
    c = story["characters"][i]
    print(f"برسم شخصية {c['name']}...")
    img = generate_ai_sprite(c) if USE_AI_IMAGES else None
    if not img:
        c["art"] = "blob"
        return
    img.save(sprite_path(story, i))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    c["sprite_ref"] = put_blob(f"{story_slug(story)}_{i}.png", buf.getvalue(),
                               f"{story['title']} - {c['name']}")
    c["art"] = "image"


def bg_path(story, index):
    folder = os.path.join(SPRITE_DIR, story_slug(story), "bg")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{index}.jpg")


def make_background(story, i):
    """يرسم خلفية مكان واحد (طولي 9:16) ويركنها في جروب التخزين."""
    from PIL import Image
    loc = story_locations(story)[i]
    print(f"برسم مكان {loc.get('name', i)}...")
    loc["art"] = "drawn"
    if not USE_AI_IMAGES:
        return
    prompt = (f"{loc['image_prompt']}, cartoon background illustration, vertical composition, "
              "empty scene, no characters, no people, no animals, no text, soft colorful lighting")
    for attempt in range(2):
        try:
            url = (f"https://image.pollinations.ai/prompt/{quote(prompt)}"
                   f"?width=576&height=1024&model=flux&nologo=true&seed={random.randint(1, 10**6)}")
            r = requests.get(url, timeout=180)
            r.raise_for_status()
            if not r.headers.get("content-type", "").startswith("image"):
                raise ValueError("الرد مش صورة")
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            img.save(bg_path(story, i), "JPEG", quality=90)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=90)
            loc["bg_ref"] = put_blob(f"{story_slug(story)}_bg{i}.jpg", buf.getvalue(),
                                     f"{story['title']} - {loc.get('name', '')}")
            loc["art"] = "image"
            return
        except Exception as e:
            print("  تعذر رسم الخلفية:", e)
        time.sleep(3)


def load_background(story, i):
    """يرجّع صورة الخلفية بحجم 1080x1920 أو None."""
    from PIL import Image
    locs = story_locations(story)
    if not (0 <= i < len(locs)) or locs[i].get("art") != "image":
        return None
    path = bg_path(story, i)
    try:
        if not os.path.exists(path) and locs[i].get("bg_ref"):
            with open(path, "wb") as f:
                f.write(get_blob(locs[i]["bg_ref"]))
        img = Image.open(path).convert("RGB")
    except Exception as e:
        print("تعذر تحميل الخلفية:", e)
        return None
    scale = max(W / img.width, H / img.height)   # تغطية الشاشة كلها وقص الزيادة
    img = img.resize((math.ceil(img.width * scale), math.ceil(img.height * scale)), Image.LANCZOS)
    left, top = (img.width - W) // 2, (img.height - H) // 2
    return img.crop((left, top, left + W, top + H))


def hex_rgb(value):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", (value or "").strip())
    if not m:
        return (230, 70, 90)
    h = m.group(1)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def draw_blob(color, mouth, blink):
    """شخصية فاكهة مرسومة بالكود: mouth من 0 لـ 1."""
    from PIL import Image, ImageDraw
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
        from PIL import Image
        self.color, self.cache = color, {}
        first = image if image is not None else draw_blob(color, 0, False)
        scale = min(SPRITE_MAX_W / first.width, SPRITE_MAX_H / first.height) * RENDER_SCALE
        self.w, self.h = max(1, int(first.width * scale)), max(1, int(first.height * scale))
        self.image = image.resize((self.w, self.h), Image.LANCZOS) if image is not None else None
        del first

    def get(self, mouth_level, blink):
        from PIL import Image
        if self.image is not None:
            return self.image
        key = (mouth_level, blink)
        if key not in self.cache:
            self.cache[key] = draw_blob(self.color, mouth_level / 4, blink).resize(
                (self.w, self.h), Image.LANCZOS)
        return self.cache[key]


def load_sprite(story, name):
    """يحمّل شخصية واحدة بس (اللي بتتكلم في المشهد)."""
    from PIL import Image
    idx, c = next(((i, c) for i, c in enumerate(story["characters"]) if c["name"] == name),
                  (len(story["characters"]) - 1, story["characters"][-1]))
    image = None
    if c.get("art") == "image":
        ref = c.get("sprite_ref") or ({"tg": c["sprite_file_id"]} if c.get("sprite_file_id") else None)
        path = sprite_path(story, idx)
        try:
            if not os.path.exists(path) and ref:
                with open(path, "wb") as f:
                    f.write(get_blob(ref))
            if os.path.exists(path):
                image = Image.open(path).convert("RGBA")
        except Exception as e:
            print("تعذر تحميل صورة", c["name"], e)
    return Sprite(image=image, color=c.get("color"))


# ===================== 4) الصوت =====================
def voice_settings(story, speaker):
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


def make_audio(text, path, voice, pitch, rate, retries=3):
    import asyncio
    import edge_tts

    async def run():
        await edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=pitch).save(path)

    for attempt in range(1, retries + 1):
        try:
            asyncio.run(run())
            if os.path.exists(path) and os.path.getsize(path) > 0:
                return
            raise RuntimeError("ملف الصوت فاضي")
        except Exception as e:
            if attempt == retries:
                raise
            print(f"  edge-tts فشل ({attempt}/{retries}): {e}")
            time.sleep(3 * attempt)


def media_duration(path):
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
    del samples
    ref = max(sorted(rms)[int(len(rms) * 0.9)] if rms else 1.0, 1.0)
    out, smooth = [], 0.0
    for v in rms:
        a = min(1.0, v / ref)
        a = 0.0 if a < 0.08 else a
        smooth = 0.5 * smooth + 0.5 * a
        out.append(smooth)
    return out


# ===================== 5) الخلفية والنص =====================
_RAQM = None


def has_raqm():
    """لو Pillow فيه raqm، هو بيوصّل الحروف ويظبط الاتجاه لوحده."""
    global _RAQM
    if _RAQM is None:
        from PIL import features
        _RAQM = bool(features.check("raqm"))
    return _RAQM


def text_kw():
    return {"direction": "rtl", "language": "ar"} if has_raqm() else {}


def ar(text):
    # مع raqm لازم النص يتبعت زي ما هو، وإلا الحروف بتتقطع والكلام يتعكس
    if has_raqm():
        return text
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(text))


def wrap_text(text, font, max_width, draw):
    lines, current = [], ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if draw.textlength(ar(trial), font=font, **text_kw()) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def gradient_background(index):
    from PIL import Image, ImageDraw
    c1, c2 = COLORS[index % len(COLORS)]
    img = Image.new("RGB", (W, H), c1)
    draw = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        color = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
        draw.line([(0, y), (W, y)], fill=color)
    return img


def drawn_scenery(index):
    """خلفية مرسومة بالكود لو مفيش صورة: سما + شمس/قمر + تلال + أرض."""
    from PIL import ImageDraw
    img = gradient_background(index)
    d = ImageDraw.Draw(img)
    rnd = random.Random(index)
    night = rnd.random() < 0.5
    if night:
        for _ in range(60):
            x, y, r = rnd.randint(0, W), rnd.randint(0, 900), rnd.randint(2, 5)
            d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 230))
        d.ellipse((760, 220, 920, 380), fill=(250, 240, 200))
    else:
        d.ellipse((140, 200, 340, 400), fill=(255, 210, 90))
    hill1 = (60, 120, 80) if not night else (30, 60, 50)
    hill2 = (80, 150, 90) if not night else (40, 80, 60)
    d.ellipse((-300, 820, 700, 1500), fill=hill1)
    d.ellipse((400, 860, 1400, 1500), fill=hill2)
    d.rectangle((0, SPRITE_BOTTOM - 40, W, H), fill=(70, 110, 60) if not night else (35, 55, 40))
    return img


def draw_centered(draw, text, font, y, fill):
    shaped = ar(text)
    kw = text_kw()
    x = (W - draw.textlength(shaped, font=font, **kw)) / 2
    draw.text((x + 4, y + 4), shaped, font=font, fill=(0, 0, 0), **kw)
    draw.text((x, y), shaped, font=font, fill=fill, **kw)


def fit_font(draw, text, size, min_size=30):
    from PIL import ImageFont
    while size > min_size:
        font = ImageFont.truetype(FONT_PATH, size)
        if draw.textlength(ar(text), font=font, **text_kw()) <= W - 80:
            return font
        size -= 4
    return ImageFont.truetype(FONT_PATH, min_size)


def make_base(scene, ep_label, color_idx, background=None):
    """الخلفية + العنوان + اسم المتكلم + النص، وبعدين بتتصغّر لحجم الرسم."""
    from PIL import Image, ImageDraw, ImageFont
    bg = background if background is not None else drawn_scenery(color_idx)
    img = bg.convert("RGBA")
    del bg
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rectangle((0, 0, W, 230), fill=(0, 0, 0, 110))                     # شريط العنوان
    sd.rounded_rectangle((40, 1090, W - 40, 1880), radius=40, fill=(0, 0, 0, 150))  # صندوق الكلام
    sd.ellipse((W // 2 - 300, SPRITE_BOTTOM - 25, W // 2 + 300, SPRITE_BOTTOM + 35),
               fill=(0, 0, 0, 90))
    img = Image.alpha_composite(img, shadow).convert("RGB")
    del shadow
    draw = ImageDraw.Draw(img)

    draw_centered(draw, ep_label, fit_font(draw, ep_label, 52), 120, (255, 215, 120))
    draw_centered(draw, scene["speaker"], fit_font(draw, scene["speaker"], 68), 1110, (255, 215, 120))

    font = ImageFont.truetype(FONT_PATH, 64)
    lines = wrap_text(scene["text"], font, W - 160, draw)
    line_h = 105
    if len(lines) > 6:
        font = ImageFont.truetype(FONT_PATH, 50)
        lines = wrap_text(scene["text"], font, W - 160, draw)
        line_h = 82
    y = 1230 + max(0, (600 - line_h * len(lines)) // 2)
    for line in lines:
        draw_centered(draw, line, font, y, (255, 255, 255))
        y += line_h
    small = img.resize((RW, RH), Image.LANCZOS)
    del img, draw
    gc.collect()
    return small


# ===================== 6) تجميع الفيديو =====================
def render_scene(base, sprite, amps, mp3, seg_path, blink_offset):
    """يرسم كل فريم والشخصية بتتحرك مع الصوت، ويبعته لـ ffmpeg."""
    from PIL import Image
    cmd = [
        FFMPEG, "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{RW}x{RH}",
        "-r", str(FPS), "-i", "-", "-i", mp3,
        "-vf", f"scale={W}:{H}:flags=bicubic",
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


def send_to_telegram(video_path, caption):
    with open(video_path, "rb") as f:
        tg_post("sendVideo",
                data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption[:1000],
                      "supports_streaming": True, "width": W, "height": H},
                files={"video": ("episode.mp4", f)}, timeout=300)


# ===================== 7) الخطوات =====================
def new_write_job():
    return {"stage": "write", "max_words": 110, "attempt": 1, "extra_rate": 0}


def ep_label(story, n):
    return f"{story['title']} - الحلقة {n} من {EPISODES_PER_STORY}"


def step_audio(story, job):
    """يعمل أصوات كل المشاهد ويركنها كملف zip واحد. يرجّع المدة الكلية."""
    tmp = tempfile.mkdtemp()
    try:
        buf, durations = io.BytesIO(), []
        with zipfile.ZipFile(buf, "w") as z:
            for i, sc in enumerate(job["scenes"]):
                mp3 = os.path.join(tmp, f"s{i}.mp3")
                voice, pitch, rate = voice_settings(story, sc["speaker"])
                make_audio(sc["text"], mp3, voice, pitch, rate + job["extra_rate"])
                durations.append(media_duration(mp3))
                z.write(mp3, f"s{i}.mp3")
        total = sum(durations)
        print(f"  مدة الصوت: {total:.1f} ثانية")
        if total > MAX_SECONDS:
            return total
        job["durations"] = durations
        job["audio_ref"] = put_blob(f"ep{job['n']}_audio.zip", buf.getvalue(),
                                    f"أصوات الحلقة {job['n']}")
        job.update(stage="render", render_i=0, seg_refs=[])
        return total
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def step_render(story, job):
    """يعمل مشهد واحد بس ويركنه."""
    i = job["render_i"]
    sc = job["scenes"][i]
    print(f"  بعمل مشهد {i + 1}/{len(job['scenes'])}...")
    tmp = tempfile.mkdtemp()
    try:
        mp3 = os.path.join(tmp, "a.mp3")
        with zipfile.ZipFile(io.BytesIO(get_blob(job["audio_ref"]))) as z:
            with open(mp3, "wb") as f:
                f.write(z.read(f"s{i}.mp3"))
        n_frames = max(1, math.ceil(job["durations"][i] * FPS))
        amps = mouth_amplitudes(mp3, tmp, n_frames)
        background = load_background(story, sc.get("location", 0))
        base = make_base(sc, ep_label(story, job["n"]), sum(map(ord, story["title"])) + sc.get("location", 0),
                         background)
        del background
        sprite = load_sprite(story, sc["speaker"])
        gc.collect()
        seg = os.path.join(tmp, "seg.mp4")
        render_scene(base, sprite, amps, mp3, seg, blink_offset=i * 17)
        del base, sprite, amps
        gc.collect()
        with open(seg, "rb") as f:
            job["seg_refs"].append(put_blob(f"ep{job['n']}_s{i}.mp4", f.read(),
                                            f"الحلقة {job['n']} - مشهد {i + 1}"))
        job["render_i"] = i + 1
        if job["render_i"] >= len(job["scenes"]):
            job["stage"] = "publish"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def step_publish(state, story, job):
    """يجمع المشاهد وينشر الحلقة. يرجّع None لو نجح أو رسالة خطأ."""
    tmp = tempfile.mkdtemp()
    try:
        list_file = os.path.join(tmp, "list.txt")
        with open(list_file, "w", encoding="utf-8") as lf:
            for k, ref in enumerate(job["seg_refs"]):
                p = os.path.join(tmp, f"s{k}.mp4")
                with open(p, "wb") as f:
                    f.write(get_blob(ref))
                lf.write(f"file '{p}'\n")
        subprocess.run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", list_file,
                        "-c", "copy", "-movflags", "+faststart", EPISODE_FILE],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    final = media_duration(EPISODE_FILE)
    if final > 60:
        os.remove(EPISODE_FILE)
        return f"الحلقة طلعت {final:.0f} ثانية (أطول من دقيقة)"
    print(f"مدة الحلقة: {final:.1f} ثانية - برفع على تليجرام...")
    n = job["n"]
    caption = (f"🎬 {ep_label(story, n)}\n{job.get('title', '')}\n\n"
               f"{story.get('hashtags', '')} #Shorts")
    send_to_telegram(EPISODE_FILE, caption)
    try:
        os.remove(EPISODE_FILE)
    except OSError:
        pass

    # نمسح الملفات المؤقتة من جروب التخزين
    delete_blob(job.get("audio_ref"))
    for ref in job.get("seg_refs", []):
        delete_blob(ref)

    story["summaries"].append(job.get("summary", ""))
    if len(story["summaries"]) >= EPISODES_PER_STORY:
        state.setdefault("finished", []).append(story["title"])
        state["finished"] = state["finished"][-50:]
    state["last_post"] = time.time()
    print(f"تم نشر الحلقة {n} ✅")
    return None


def run_one_step():
    """بتشتغل في عملية منفصلة: تعمل خطوة واحدة، تحفظ الحالة، وتقفل."""
    state = load_state()
    story = state.get("story")
    finished = state.setdefault("finished", [])
    job = state.get("job")
    if not job:
        if not story or len(story.get("summaries", [])) >= EPISODES_PER_STORY:
            job = {"stage": "new_story"}
        else:
            job = new_write_job()

    # مسلسل اتعمل قبل ما الخلفيات تتضاف: نرسمها الأول قبل الحلقة الجاية
    if story and job["stage"] == "write" and not story.get("bg_ready"):
        job = {"stage": "backgrounds", "bg_i": 0, "next": job}

    stage = job["stage"]
    print(f"▶ الخطوة: {stage}" + (f" {job.get('render_i', 0) + 1}" if stage == "render" else ""))
    error = None

    if stage == "new_story":
        print("بكتب مسلسل جديد...")
        story = new_story(finished)
        state["story"] = story
        print("المسلسل:", story["title"])
        job = {"stage": "sprites", "sprite_i": 0}

    elif stage == "sprites":
        make_sprite(story, job["sprite_i"])
        job["sprite_i"] += 1
        if job["sprite_i"] >= len(story["characters"]):
            job = {"stage": "backgrounds", "bg_i": 0}

    elif stage == "backgrounds":
        make_background(story, job["bg_i"])
        job["bg_i"] += 1
        if job["bg_i"] >= len(story_locations(story)):
            story["bg_ready"] = True
            job = job.get("next") or new_write_job()

    elif stage == "write":
        n = len(story["summaries"]) + 1
        print(f"بكتب الحلقة {n} من {EPISODES_PER_STORY}...")
        ep = generate_episode(story, n, job["max_words"])
        job.update(stage="audio", n=n, title=ep.get("episode_title", ""),
                   summary=ep.get("summary", ""), scenes=ep["scenes"])

    elif stage == "audio":
        total = step_audio(story, job)
        if job["stage"] == "audio":  # الصوت طلع أطول من اللازم
            if job["attempt"] < MAX_ATTEMPTS:
                print(f"[{job['attempt']}/{MAX_ATTEMPTS}] الحلقة طلعت {total:.0f} ثانية - هكتبها أقصر")
                job.update(stage="write", attempt=job["attempt"] + 1,
                           max_words=int(job["max_words"] * 0.8))
            elif job["extra_rate"] == 0:
                print("بسرّع الصوت عشان تدخل في الدقيقة...")
                job["extra_rate"] = 20
            else:
                error = f"الحلقة لسه أطول من دقيقة ({total:.0f} ثانية) - هبدأها من الأول"
                job = None

    elif stage == "render":
        step_render(story, job)

    elif stage == "publish":
        error = step_publish(state, story, job)
        job = None

    else:
        job = None

    state["job"] = job
    save_state(state)
    if error:
        raise RuntimeError(error)


# ===================== التشغيل =====================
def run_step_process():
    """يشغّل خطوة واحدة في عملية بايثون جديدة، ويرجّع كود الخروج."""
    rc = subprocess.run([sys.executable, os.path.abspath(__file__), "--step"]).returncode
    if rc in (-9, 137):
        print("⚠️ السيرفر قتل الخطوة دي عشان الرامات خلصت (جرب RENDER_SCALE=0.4)")
    elif rc != 0:
        print(f"⚠️ الخطوة فشلت (code {rc})")
    return rc


def main():
    if "--step" in sys.argv:
        check_setup(verbose=False)
        run_one_step()
        return

    check_setup()
    if RUN_ONCE:
        while True:
            if run_step_process() != 0:
                sys.exit(1)
            if not load_state().get("job"):
                return

    interval = POST_EVERY_HOURS * 3600
    print(f"البوت شغال - حلقة كل {POST_EVERY_HOURS:g} ساعة")
    fails = 0
    while True:
        try:
            state = load_state()
        except Exception:
            traceback.print_exc()
            time.sleep(60)
            continue
        if not state.get("job"):
            wait = state.get("last_post", 0) + interval - time.time()
            if wait > 0:
                print(f"الحلقة الجاية بعد {wait / 60:.0f} دقيقة")
                time.sleep(min(wait, 3600))
                continue
        del state
        if run_step_process() == 0:
            fails = 0
            time.sleep(2)
            continue
        fails += 1
        if fails >= 3:
            print(f"فشلت 3 مرات ورا بعض - هستنى {RETRY_AFTER_ERROR_MIN:g} دقيقة")
            time.sleep(RETRY_AFTER_ERROR_MIN * 60)
            fails = 0
        else:
            time.sleep(30)


if __name__ == "__main__":
    main()
