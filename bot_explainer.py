"""
CONTENT_MODE=explainer (الافتراضي): سلسلة شرح علمي مبسط بتبدأ من حاجة بسيطة في الحياة وتتراكم لحد جهاز كامل (نفس الخطوات تحت)
CONTENT_MODE=drama: مسلسل الفواكه الدرامي القديم زي ما كان

بوت مسلسل الفواكه الدرامي - كل حلقة إما شورت (30 لـ 40 ثانية) أو فيديو طويل (دقيقتين لدقيقتين ونص)
نوع الفيديو بيتختار من لوحة التحكم في تليجرام (/start) وبيتطبق على الحلقات اللي لسه ماتكتبتش
Gemini (القصة والحلقات) -> Pollinations (رسم الشخصيات) -> edge-tts (أصوات مصرية)
-> Pillow + ffmpeg (فيديو بشخصيات بتتحرك مع الصوت) -> Telegram

الشغل متقسم على خطوات صغيرة عشان السيرفرات اللي رامها قليل (256 ميجا):
  كتابة المسلسل -> رسم كل شخصية لوحدها -> كتابة الحلقة -> الأصوات -> كل مشهد لوحده -> التجميع والنشر
  - كل خطوة بتشتغل في عملية بايثون منفصلة، تخلص وتقفل فترجّع الرامات كلها.
  - نتيجة كل خطوة (الأصوات، المشاهد، الحالة) بتتركن في جروب التخزين على تليجرام.
  - لو السيرفر وقع أو عمل ريستارت، البوت بيكمّل من آخر خطوة خلصت، مش من الأول.
  - بعد ما الحلقة تتنشر، الملفات المؤقتة بتتمسح من جروب التخزين.

موافقتك على السيناريو:
  بعد ما المسلسل يتكتب، البوت بيبعتلك السيناريو كامل (الفكرة، الشخصيات، السر، أحداث كل حلقة) في الخاص
  ومعاه 3 زراير: ✅ موافق | ✏️ عدّل | ❌ ارفض. ممكن كمان تكتب ملاحظاتك كرسالة عادية على طول.
  مفيش رسم شخصيات ولا خلفيات ولا حلقات بتتعمل غير بعد ما توافق. REQUIRE_APPROVAL=0 يلغي الموافقة.
  (لازم تبعت /start للبوت في الخاص مرة، أو تحط ADMIN_ID.)

كاميرا ثلاثية الأبعاد (CAM3D=1 افتراضي، 0 يرجّع الكاميرا القديمة):
  كل مشهد ليه لقطة مختلفة: الكاميرا بتدور حوالين الشخصيات (orbit) وبتقرّب وتبعّد وتعلى وتنزل (dolly/crane/truck/vertigo)،
  والشخصيات واقفة على أعماق مختلفة (قوس، قطر، أمام وخلف) والخلفية بتتحرك بعمق حقيقي، مع ظل لكل شخصية.
  المخرج (plan_shots) بيختار اللقطة حسب الإحساس والمؤثر (صدمة/خوف/غضب/حزن...) وما بيكررش نفس الحركة ورا بعض.
  CAM_ORBIT_SHARE نسبة مشاهد الدوران (0.45)، CAM_BG_SCALE=0.7 لو السيرفر ضعيف (أسرع، خلفية أنعم شوية).
  لو لقطة 3D فشلت في مشهد، البوت بيكمّل المشهد ده بالكاميرا القديمة من غير ما يوقف الحلقة.
  ممكن تفرض لقطة لمشهد معين بكتابة حقل "cam" في المشهد: orbit, orbit_dolly, dolly_in, dolly_out, crane_down, crane_up, truck, vertigo, reveal, low_push, high_drift, hold.

لغة الواجهة:
  زرار 🌐 في لوحة التحكم (أو أمر /lang) بيبدّل واجهة البوت بين العربي والإنجليزي، والاختيار بيتحفظ.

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
# 1 = كل شخصية ليها لبس وشكل خاص بيناسب دورها (بيتحفظ في المكتبة بالشكل ده). ده بيزوّد عدد الصور اللي بتتحمّل من Pollinations
# 0 = نفس الشخصية (فاكهة + نوع + سن) بتتعاد من المكتبة في كل المسلسلات، أقل تنوع وأقل استهلاك
UNIQUE_LOOKS = os.getenv("UNIQUE_LOOKS", "1") == "1"
# مفتاح Pollinations (اختياري): من غيره البوت بيستخدم الخدمة المجانية اللي ليها حد لكل IP
POLLINATIONS_API_KEY = os.getenv("POLLINATIONS_API_KEY", "")
# نوع المحتوى: explainer = سلسلة شرح علمي مبسط | drama = مسلسل الفواكه الدرامي القديم
CONTENT_MODE = os.getenv("CONTENT_MODE", "explainer").strip().lower()
EXPLAINER = CONTENT_MODE != "drama"
# 1 = كل حلقة شرح بتتراجع علمياً مرة تانية على الحقائق الأساسية قبل الصوت والرسم، وأي غلطة بتتصلّح أو الحلقة بتتكتب تاني
FACT_CHECK = os.getenv("FACT_CHECK", "1") == "1"

RUN_ONCE = os.getenv("RUN_ONCE", "0") == "1"
# 1 = السيناريو يتبعتلك وانت توافق/تعدّل/ترفض قبل ما البوت يشتغل عليه. (في RUN_ONCE مفيش موافقة لأن مفيش تفاعل)
APPROVAL_ENABLED = os.getenv("REQUIRE_APPROVAL", "1") == "1" and not RUN_ONCE
WAITING_STAGES = ("await_approval", "await_feedback")
# نسخة مكتبة الخلفيات. تغييرها بيخلي البوت يرسم خلفيات جديدة (الأرض ظاهرة تحت). سيبها فاضية عشان تفضل على القديم
BG_VERSION = os.getenv("BG_VERSION", "v2").strip()
# الآيدي بتاعك على تليجرام (اختياري). لو فاضي، أول واحد يبعت /start للبوت في الخاص بيبقى صاحبه
ADMIN_ID = os.getenv("ADMIN_ID", "").strip()

# ---------- يوتيوب شورتس (اختياري: بيشتغل لما التلات متغيرات الأولانيين يتحطوا) ----------
YT_CLIENT_ID = os.getenv("YT_CLIENT_ID", "").strip()
YT_CLIENT_SECRET = os.getenv("YT_CLIENT_SECRET", "").strip()
YT_REFRESH_TOKEN = os.getenv("YT_REFRESH_TOKEN", "").strip()
YT_PRIVACY = os.getenv("YT_PRIVACY", "public")              # public أو unlisted أو private
YT_MADE_FOR_KIDS = os.getenv("YT_MADE_FOR_KIDS", "0") == "1"
YT_SYNTHETIC = os.getenv("YT_SYNTHETIC", "0") == "1"         # إفصاح المحتوى المعدّل/المولّد الواقعي
YT_PLAYLISTS = os.getenv("YT_PLAYLISTS", "1") == "1"         # بلاي ليست لكل مسلسل
YT_DAILY_LIMIT = int(os.getenv("YT_DAILY_LIMIT", "90"))      # الحد الافتراضي ليوتيوب 100 رفع في اليوم
YT_QUEUE_MAX = int(os.getenv("YT_QUEUE_MAX", "6"))
YT_UPLOAD_EVERY_HOURS = float(os.getenv("YT_UPLOAD_EVERY_HOURS", "6"))  # فيديو على القناة كل كام ساعة (0 = على طول)           # لو الطابور وصل كده البوت بيستنى قبل حلقات جديدة
# 1 = حركة وش أغنى (عين بتتحرك، رمش طبيعي، حواجب، أشكال بق) + المستمعين بيتنفسوا ويرمشوا ويبصوا للمتكلم. 0 = زي الأول
FACE_ANIM = os.getenv("FACE_ANIM", "1") == "1"
THUMB_ENABLED = os.getenv("THUMB_ENABLED", "1") == "1"   # صورة مصغرة جذابة لكل حلقة على يوتيوب
YT_QUEUE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "yt_queue")
# 1 = يقفل المسلسل القديم اللي اتكتب بالبرومبت القديم ويبدأ مسلسل جديد على طول
SKIP_OLD_STORY = os.getenv("SKIP_OLD_STORY", "0") == "1"
POST_EVERY_HOURS = float(os.getenv("POST_EVERY_HOURS", "6"))
# تجميع الحلقات: كل كام حلقة البوت يدمجهم في فيديو واحد ويبعته (والباقي في آخر المسلسل). 0 = من غير تجميع
COMPILE_EVERY = int(os.getenv("COMPILE_EVERY", "5"))
COMPILE_MAX_MB = float(os.getenv("COMPILE_MAX_MB", "45"))      # أقصى حجم لفيديو التجميع (حد تليجرام للبوتات 50 ميجا)
COMPILE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "compilation.mp4")
RETRY_AFTER_ERROR_MIN = float(os.getenv("RETRY_AFTER_ERROR_MIN", "20"))
# أي خطوة (رسم مشهد، تجميع، صوت...) تعدي الوقت ده بتتقتل وتتعاد بدل ما البوت يفضل معلّق للأبد
STEP_TIMEOUT_MIN = float(os.getenv("STEP_TIMEOUT_MIN", "25"))
# 1 = لو السيرفر قتل الخطوة عشان الرامات، المحاولة الجاية بتشتغل بإعدادات أخف (RENDER_SCALE=0.5) بدل ما تكرر نفس الغلطة
LOW_MEM_AFTER_OOM = os.getenv("LOW_MEM_AFTER_OOM", "1") == "1"
TTS_TIMEOUT_S = float(os.getenv("TTS_TIMEOUT_S", "90"))        # أقصى وقت لجملة واحدة في edge-tts
GEMINI_TIMEOUT_S = float(os.getenv("GEMINI_TIMEOUT_S", "150"))  # أقصى وقت لطلب واحد لـ Gemini
# حد تنزيل الملفات من تليجرام للبوتات 20 ميجا، فالفيديو النهائي اللي بيتركن في جروب التخزين لازم يبقى أقل منه
STORAGE_MAX_MB = float(os.getenv("STORAGE_MAX_MB", "19"))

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
# عدد حلقات كل مسلسل بيتختار عشوائي في المدى ده
MIN_EPISODES = int(os.getenv("MIN_EPISODES", "4" if EXPLAINER else "5"))
MAX_EPISODES = int(os.getenv("MAX_EPISODES", "6" if EXPLAINER else "7"))

# مدة الحلقة لازم تبقى بين 30 و 40 ثانية (إيقاع سريع يخلي المشاهد يكمّل للآخر). بنستهدف 32-38 عشان نسيب هامش أمان
MIN_SECONDS, MAX_SECONDS = 30.0, 40.0
TARGET_MIN, TARGET_MAX = 32.0, 38.0
SCENE_PAUSE = 0.12       # سكتة قصيرة جداً بعد كل جملة (مونتاج سريع)
MAX_PAUSE = 0.5          # أقصى سكتة بعد الجملة لما الحلقة تطلع قصيرة شوية
DEFAULT_WPS = 2.2        # تقدير مبدئي للكلمات في الثانية، وبيتظبط من الأصوات الحقيقية
MAX_ATTEMPTS = 3

# ---------- نوع الفيديو: قصير أو طويل (بيتختار من لوحة التحكم) ----------
LONG_MIN_SECONDS = float(os.getenv("LONG_MIN_SECONDS", "120"))
LONG_MAX_SECONDS = float(os.getenv("LONG_MAX_SECONDS", "150"))
# الفيديو الطويل ملفه أكبر: سقف للبت ريت عشان الملف يفضل أقل من 45 ميجا (حد تليجرام 50) ومايتعبش الرامات والمساحة
LONG_MAXRATE_K = int(os.getenv("LONG_MAXRATE_K", str(min(2500, int(44 * 8192 / LONG_MAX_SECONDS) - 140))))
# طابور يوتيوب بيخزن الفيديوهات على القرص، فمع الطويل بنقلل عدده (512 ميجا مساحة)
YT_QUEUE_MAX_LONG = int(os.getenv("YT_QUEUE_MAX_LONG", "2"))
VIDEO_MODES = {
    "short": {
        "label": "🎬 قصير", "kind": "شورت", "min": MIN_SECONDS, "max": MAX_SECONDS,
        "tmin": TARGET_MIN, "tmax": TARGET_MAX, "maxrate": 0,
        "scenes": "5 لـ 7", "scene_words": "4 لـ 9", "fx_count": "3 لـ 5", "fx_rep": "مرتين",
        "surprise": "فيه مفاجأة واحدة على الأقل في نص الحلقة، غير اللي في آخرها.",
        "expand": "",
    },
    "long": {
        "label": "🎞️ طويل", "kind": "فيديو طويل", "min": LONG_MIN_SECONDS, "max": LONG_MAX_SECONDS,
        "tmin": LONG_MIN_SECONDS + 3, "tmax": LONG_MAX_SECONDS - 3, "maxrate": LONG_MAXRATE_K,
        "scenes": "20 لـ 30", "scene_words": "5 لـ 12", "fx_count": "8 لـ 12", "fx_rep": "3 مرات",
        "surprise": "فيه مفاجأتين على الأقل في نص الحلقة (غير اللي في آخرها)، وكل ثلث من الحلقة ينتهي بتصعيد أو كشف صغير.",
        "expand": ("الحلقة دي طويلة (حوالي دقيقتين)، فوسّع الأحداث دي بمواجهات وكشف تفاصيل ومواقف جانبية "
                   "جوه نفس الخطة، من غير حشو أو تكرار ومن غير ما تحرق اللي في الحلقات اللي بعدها."),
    },
}


def vprofile(obj=None):
    """بروفايل نوع الفيديو (قصير/طويل) من الـ job. الافتراضي قصير."""
    mode = obj.get("video_mode") if isinstance(obj, dict) else obj
    p = VIDEO_MODES.get(mode) or VIDEO_MODES["short"]
    lim = obj.get("vlimits") if isinstance(obj, dict) else None
    if lim:                                   # مدة معدّلة من لوحة التحكم
        lo, hi = float(lim[0]), float(lim[1])
        m = 2 if hi - lo <= 20 else 3
        p = dict(p, min=lo, max=hi, tmin=lo + m, tmax=hi - m)
        if p["maxrate"]:
            p["maxrate"] = min(2500, int(44 * 8192 / hi) - 140)
    return p


DURATION_BOUNDS = {"short": (15, 90), "long": (60, 240)}   # المسموح بيه من البوت (ثواني)


def state_profile(state, mode=None):
    mode = mode or state.get("video_mode", "short")
    return vprofile({"video_mode": mode, "vlimits": (state.get("durations") or {}).get(mode)})


def shorts_tag(job):
    """#Shorts بس لو الفيديو ممكن يتحسب شورت على يوتيوب (لحد 3 دقايق)."""
    return " #Shorts" if vprofile(job)["max"] <= 180 else ""


FPS = int(os.getenv("FPS", "24"))
# ---------- ضغط الفيديو ----------
# ضغط كل مشهد وقت الرسم (قبل ما يتركن ويتجمع): الملفات أصغر، فالرفع والتنزيل من جروب التخزين والتجميع أسرع
SEG_CRF = int(os.getenv("SEG_CRF", "28"))                  # أعلى = أصغر حجم (27-30 كويس للكرتون)
SEG_PRESET = os.getenv("SEG_PRESET", "ultrafast")          # أبطأ = أصغر حجم لكن أكتر رامات (السيرفر 256 ميجا، فالافتراضي الأخف)
SEG_TUNE = os.getenv("SEG_TUNE", "")                       # "animation" بيصغّر الحجم أكتر بس بياكل رامات زيادة
SEG_MAXRATE_K = int(os.getenv("SEG_MAXRATE_K", "1800"))    # سقف البت ريت للمشهد لو البروفايل ملوش سقف (الشورت)
SEG_AUDIO_K = int(os.getenv("SEG_AUDIO_K", "96"))          # بت ريت الصوت
# ضغط الفيديو النهائي قبل الإرسال لتليجرام: لو الملف أكبر من الرقم ده بيتضغط لحد ما يوصله
SEND_TARGET_MB = float(os.getenv("SEND_TARGET_MB", "20"))
W, H = 1080, 1920            # أبعاد الفيديو النهائي (شورت)
RENDER_SCALE = float(os.getenv("RENDER_SCALE", "0.667"))   # الفريمات بتترسم أصغر وffmpeg بيكبّرها
RW, RH = int(W * RENDER_SCALE) // 2 * 2, int(H * RENDER_SCALE) // 2 * 2
# تخطيط الشاشة (من فوق لتحت): شريط العنوان -> المشهد والشخصية واقفة على الأرض -> صندوق كلام صغير تحت
SPRITE_BOTTOM = 1330                   # خط الأرض اللي رجل الشخصية بتلمسه
SPRITE_MAX_W, SPRITE_MAX_H = 860, 820
CAPTION_BOTTOM = 1780                  # آخر الصندوق (بعيد عن واجهة اليوتيوب شورتس اللي تحت)
CAPTION_PAD_TOP, CAPTION_NAME_H, CAPTION_PAD_BOTTOM = 22, 82, 26
CAPTION_MAX_LINES = 3                  # لو الجملة أطول، الخط بيصغر بدل ما الصندوق يكبر
COLORS = [
    ((20, 30, 70), (60, 20, 90)),
    ((10, 60, 70), (20, 20, 50)),
    ((90, 30, 30), (30, 10, 40)),
    ((20, 70, 40), (10, 30, 60)),
    ((80, 50, 10), (40, 10, 30)),
]

NARRATOR = "الراوي"

# ---------- لغة المسلسل (عربي / English) ----------
# story["lang"] بتتحدد وقت كتابة المسلسل من state["story_lang"] (زرار 🗣 أو أمر /storylang) وبتفضل ثابتة طول المسلسل.
# مسلسل قديم من غير الحقل ده = عربي.
_RENDER_LANG = "ar"

VOICES = {
    "ar": {"male": ["ar-EG-ShakirNeural"], "female": ["ar-EG-SalmaNeural"], "narrator": "ar-EG-ShakirNeural"},
    "en": {"male": ["en-US-GuyNeural", "en-US-AndrewNeural", "en-US-BrianNeural",
                    "en-US-ChristopherNeural", "en-US-EricNeural"],
           "female": ["en-US-JennyNeural", "en-US-AriaNeural", "en-US-AvaNeural",
                      "en-US-EmmaNeural", "en-US-MichelleNeural"],
           "narrator": "en-GB-RyanNeural"},
}


def story_lang(story):
    return "en" if (story or {}).get("lang") == "en" else "ar"


def set_render_lang(story):
    """بيظبط اتجاه الكتابة على الفيديو (يمين/شمال) حسب لغة المسلسل."""
    global _RENDER_LANG
    _RENDER_LANG = story_lang(story)


def _script_counts(text):
    return len(re.findall(r"[\u0600-\u06FF]", text or "")), len(re.findall(r"[A-Za-z]", text or ""))


def text_lang(text):
    """لغة النص من حروفه: ar / en / None لو مفيش حروف."""
    a, l = _script_counts(text)
    if not a and not l:
        return None
    return "ar" if a >= l else "en"


def wrong_script(texts, lang):
    """True لو كلام المشاهد مش بلغة المسلسل (مثلاً Gemini كتب عربي في مسلسل إنجليزي)."""
    a, l = _script_counts(" ".join(texts))
    if not a + l:
        return False
    return a / (a + l) > 0.15 if lang == "en" else l / (a + l) > 0.6


def voice_lang(voice):
    return "en" if str(voice).startswith("en-") else "ar"


def voice_gender(voice):
    return "female" if any(voice in v["female"] for v in VOICES.values()) else "male"


def voice_for_lang(voice, lang):
    """نفس جنس الصوت بس بلغة تانية."""
    return VOICES[lang][voice_gender(voice)][0]


def fallback_voice(voice):
    """صوت بديل بنفس اللغة (لآخر محاولة)."""
    lang, g = voice_lang(voice), voice_gender(voice)
    same = [v for v in VOICES[lang][g] if v != voice]
    return same[0] if same else VOICES[lang]["female" if g == "male" else "male"][0]


def lang_directive(lang):
    if lang != "en":
        return ""
    return (
        "\n\n=== LANGUAGE OVERRIDE (highest priority) ===\n"
        "This series is made for an English-speaking audience. Ignore every instruction above that asks for "
        "Egyptian Arabic, Egyptian colloquial dialect or Arabic wording. Write ALL human-readable text in natural, simple, "
        "vivid American English: title, logline, hashtags, character names (short English names), role, personality, "
        "secret, speech_style, outline, summary, scene text, thumb_text, board titles and labels. "
        "Do NOT use Arabic letters in any of those fields. Spoken lines must be short and sound natural when read aloud "
        "(use contractions). Keep UNCHANGED: the JSON structure and key names, enum values (emotion, gender, age, fruit kinds, "
        "location keys, effect and icon keys), the image-description fields (look, image_prompt) stay in English, and the "
        "narrator's speaker name must stay exactly as given in the instructions even if it is written in Arabic letters. "
        "The same safety rules apply (suitable for all ages, no profanity, politics, religion or graphic violence).\n")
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
انت كاتب مسلسلات مصري محترف، وشغلك إن المشاهد مايقدرش يبطّل يتفرج.
اكتب مسلسل قصير من {n} حلقات بالعامية المصرية، شخصياته فواكه وخضار.
مناسب لكل الأعمار: من غير ألفاظ خارجة أو سياسة أو دين أو عنف دموي. الإثارة تيجي من الأسرار والخيانة والمفاجآت.
نوع المسلسل ده: {genre}
القصة لازم تبدأ من الحدث ده: {hook}
البطل ماينفعش يكون فاكهة من دول (اتعملوا أبطال قبل كده): {avoid_heroes}
{owner_notes}

المسلسلات اللي اتعملت قبل كده. ممنوع تكرر فكرة أي واحد منهم أو سره أو شكل حبكته،
حتى لو غيّرت الأسماء أو الفواكه أو المكان. عايزين فكرة جديدة فعلاً:
{used}

قبل ما تكتب: فكّر في 3 أفكار مختلفة تماماً (غموض، دراما عيلة، منافسة، مغامرة، جريمة خفيفة...)
واختار الأقوى والأكتر مفاجأة. رجّع الفكرة المختارة بس.

المسلسل لازم يكون فيه:
- بطل عنده هدف واضح ومحتاجه بجد، وحاجة كبيرة هيخسرها لو فشل (بيته، حبيبه، سمعته، أخوه...).
- خصم أو عقبة قوية واقفة قصاده.
- سر كبير (central_secret) المشاهد مايعرفوش لحد الحلقة {reveal}، بس فيه تلميحات صغيرة ليه من الحلقات الأولى.
- شخصية المشاهد هيشك فيها غلط، وشخصية طيبة في الظاهر بس مخبية حاجة.
- أحداث ملموسة: حد اختفى، رسالة مجهولة، حاجة اتسرقت، وصية، مسابقة، صورة قديمة، فضيحة... مش مشاعر عامة.
- التحولات دي بالترتيب:
{schedule}
- كل عنصر في outline: إيه اللي بيحصل بالظبط في الحلقة، وبعدين " | النهاية: " والمفاجأة اللي بتقفل بيها.

الشخصيات من 4 لـ 5 بس (من غير الراوي)، ماينفعش أقل من 4. الراوي كمان شخصية فاكهة حكيمة وليها شكل.
لازم يكون فيهم شخصية كوميدية أساسية على الأقل (comic: true): خفيفة الدم، بتطلّع إفيهات ومواقف مضحكة حتى في وسط التوتر، وليها دور حقيقي
في القصة مش مجرد تهريج (ممكن تكون كوميدية وهي كمان اللي بتكشف حاجة أو بتساعد البطل). ممكن أكتر من شخصية كوميدية.
ألفاظ ممنوعة تماماً في أي حوار: سب الدين، سب الدهر والزمن والدنيا ("نهار أسود"، "يوم أسود"، "الزمن الكلب"، "الدنيا وحشة"...)، الدعاء باللعن
أو الخراب ("يلعن"، "يخرب بيتك")، أو أي شتيمة. الإفيهات تيجي من المواقف والتشبيهات والكلام الخفيف.
لكل شخصية:
- نوّع الشخصيات: أعمار مختلفة (فيهم طفل أو كبير في السن على الأقل)، ولاد وبنات، وكل شخصية بطباع وطريقة كلام غير التانية.
  ممنوع شخصيتين من نفس نوع الفاكهة في المسلسل، وممنوع شخصيتين شبه بعض في الطباع.
- fruit: نوعها بالإنجليزي، واحدة بس من دول: {fruit_kinds}.
- color: لون جسمها بكود hex (مثال "#e63946").
- look: لبس وإكسسوار الشخصية بالإنجليزي في 6 لـ 12 كلمة، يناسب دورها وطباعها
  (مثال: "wearing a detective hat and a brown trench coat" أو "wearing a chef apron and a tall white hat").
  من غير أسماء شخصيات مشهورة ومن غير أي كتابة على اللبس.
- speech_style: طريقة كلامها بالمصري في جملة قصيرة، تميزها عن غيرها
  (مثال: "بيتكلم بسرعة وبيقول يا باشا كتير" أو "هادية وكل جملة فيها تلميح").
- age: child (طفل) أو teen (مراهق) أو adult (كبير) أو elder (كبير في السن).
- التزام ثابت (مهم جداً): أي شخصية أنثى (female) سنها teen (مراهقة) أو adult أو elder لازم تبقى محجبة (حجاب مرتب
  بيغطي الشعر والرقبة كلهم) ولابسة هدوم واسعة ومحتشمة بكم طويل بتغطي الدراعين والرجلين. لازم الـ look بتاعها يوصف ده
  بوضوح (مثال: "wearing a pastel hijab and a long loose dress with long sleeves"). ممنوع تمامًا وصف شعرها أو أي لبس قصير أو ضيق.
  البنات الأطفال (child) لبس عادي مناسب لسنهم.
- secret: سر الشخصية دي أو اللي مخبياه (لو مفيش اكتب "").

الأماكن: اختار من 3 لـ 6 أماكن للأحداث من القايمة دي بس (اكتب الـ key زي ما هو):
{location_keys}

رجّع JSON بس بالشكل ده:
{{"title": "اسم مسلسل يشد", "hashtags": "#هاشتاج1 #هاشتاج2",
  "logline": "جملة واحدة: مين البطل، عايز إيه، وإيه اللي واقف قصاده",
  "hero_fruit": "نوع فاكهة البطل بالإنجليزي",
  "central_secret": "السر الكبير بالتفصيل (للكاتب بس)",
  "narrator_character": {{"fruit": "pear", "color": "#...", "gender": "male أو female", "age": "elder"}},
  "characters": [{{"name": "الاسم", "fruit": "...", "color": "#...",
                   "gender": "male أو female", "age": "child أو teen أو adult أو elder",
                   "role": "دورها في القصة", "personality": "طباعها", "secret": "...", "comic": false,
                   "look": "wearing ...", "speech_style": "..."}}],
  "locations": ["kitchen", "garden", "market"],
  "outline": ["أحداث الحلقة 1 | النهاية: ...", "... لحد الحلقة {n}"]}}
"""

REVISE_PROMPT = """
انت كاتب مسلسلات مصري محترف. ده سيناريو مسلسل فواكه انت كتبته، وصاحب القناة راجعه وعايز تعديلات.

السيناريو الحالي:
{current}

ملاحظات وتعديلات صاحب القناة (نفّذها بالحرف):
{feedback}

قواعد التعديل:
- غيّر اللي لازم عشان الملاحظات تتنفذ بس، وسيب الباقي زي ما هو.
- لو غيّرت سر أو شخصية أو حدث، عدّل كل الحلقات اللي بتتأثر عشان مايبقاش فيه تناقض بين الحلقات.
- عامية مصرية، مناسب لكل الأعمار، من غير ألفاظ خارجة أو سياسة أو دين أو عنف دموي.
- الشخصيات من 4 لـ 5 بس (من غير الراوي)، ماينفعش أقل من 4، متنوعة في السن والنوع والطباع، ومفيش اتنين من نفس الفاكهة.
- لازم تفضل فيه شخصية كوميدية أساسية على الأقل (comic: true) خفيفة الدم وبتطلّع إفيهات، وممكن أكتر. حتى لو الملاحظات طلبت غير كده.
- ممنوع أي سب للدين أو للدهر والزمن والدنيا ("نهار أسود"، "يوم أسود"، "الزمن الكلب"...) أو دعاء باللعن أو الخراب أو أي شتيمة. fruit واحدة بس من: {fruits}.
- لكل شخصية look (لبسها بالإنجليزي، 6 لـ 12 كلمة) و speech_style (طريقة كلامها بالمصري). لو غيّرت دور شخصية عدّل لبسها وكلامها معاه.
- التزام ثابت (مهم جداً): أي شخصية أنثى (female) سنها teen (مراهقة) أو adult أو elder لازم تبقى محجبة (حجاب مرتب
  بيغطي الشعر والرقبة كلهم) ولابسة هدوم واسعة ومحتشمة بكم طويل بتغطي الدراعين والرجلين. لازم الـ look بتاعها يوصف ده
  بوضوح (مثال: "wearing a pastel hijab and a long loose dress with long sleeves"). ممنوع تمامًا وصف شعرها أو أي لبس قصير أو ضيق.
  البنات الأطفال (child) لبس عادي مناسب لسنهم.
- الأماكن من القايمة دي بس (اكتب الـ key): {location_keys}
- عدد الحلقات {n} إلا لو الملاحظات طلبت عدد تاني (من 3 لـ 10). كل عنصر في outline: الأحداث، وبعدين " | النهاية: " والمفاجأة.

رجّع JSON كامل (مش بس اللي اتغير) بنفس الشكل ده بالظبط:
{{"title": "...", "hashtags": "#...", "logline": "...", "hero_fruit": "...", "central_secret": "...",
  "narrator_character": {{"fruit": "pear", "color": "#...", "gender": "male", "age": "elder"}},
  "characters": [{{"name": "...", "fruit": "...", "color": "#...", "gender": "male أو female",
                   "age": "child أو teen أو adult أو elder", "role": "...", "personality": "...", "secret": "...", "comic": false,
                   "look": "wearing ...", "speech_style": "..."}}],
  "locations": ["kitchen"],
  "outline": ["أحداث الحلقة 1 | النهاية: ...", "..."]}}
"""

EPISODE_PROMPT = """
انت كاتب مسلسلات مصري محترف. بنكتب مسلسل فواكه من {n_total} حلقات بالعامية المصرية، وكل حلقة {kind} من {min_sec} لـ {max_sec} ثانية بس.
المشاهد على الموبايل بيقرر في أول 3 ثواني يكمّل ولا يقلب، فكل جملة لازم تشده.

بيانات المسلسل:
{bible}

السر الكبير (للكاتب بس، ماتكشفوش قبل الحلقة {reveal}): {secret}

خطة المسلسل كله:
{plan}

اللي حصل فعلاً في الحلقات اللي فاتت:
{previous}

اكتب الحلقة رقم {n} من {n_total}. المفروض يحصل فيها: {beat}
{expand}
(تقدر تزوّد التوتر أو تضيف تفصيلة مفاجئة، بس من غير ما تناقض اللي فات أو تبوّظ الخطة.)

الأماكن المتاحة (location هو رقم المكان): {locations}

قواعد الشد:
- {opening}
- الحلقة حوار سريع بين الشخصيات. الراوي يتكلم مرة واحدة بس، في آخر مشهد، ومايحكيش حاجة الشخصيات تقدر تقولها.
- ممنوع تماماً أي وصف للجو أو المكان أو الوقت (زي "السوق قفل" أو "العاصفة بره" أو "الليل نزل"): الشخصيات تتكلم في قلب الحدث على طول، والمكان بيظهر في الصورة.
- من غير مشاهد هادية أو تمهيد في النص: كل جملة تحمل توتر أو مفاجأة أو إفيه، ومفيش جملة بتشرح اللي المشاهد شافه.
- كل مشهد لازم يحرّك الأحداث: اتهام، كدبة، كشف، تهديد، اعتراف، قرار، خناقة. ممنوع مشاهد ترحيب أو كلام عام.
- {surprise}
- الجمل قصيرة وحادة وفيها مشاعر حقيقية، بلهجة مصرية طبيعية زي الناس بتتكلم.
- كل شخصية تتكلم بأسلوبها (speech_style) ومفردات تناسب سنها وطباعها، بحيث المشاهد يعرف مين بيتكلم من كلامه لوحده.
- ممنوع: الحكم والمواعظ، "يا ترى إيه اللي هيحصل"، إن الشخصية تشرح مشاعرها بكلام كبير.
- الشخصية اللي comic فيها true لازم يبقى ليها مشهد على الأقل في الحلقة بإفيه أو موقف مضحك خفيف (حتى لو الحلقة متوترة)، من غير ما يبوّظ الأحداث.
- ممنوع تماماً: سب الدين، سب الدهر أو الزمن أو الدنيا (زي "نهار أسود"، "يوم أسود"، "الزمن الكلب")، الدعاء باللعن أو الخراب ("يلعن"، "يخرب بيتك")، وأي شتيمة.
- {ending}
- لازم تلتزم باللي حصل قبل كده (أسماء، أسرار، علاقات).
- من {scenes} مشاهد، كل مشهد جملة واحدة قصيرة (من {scene_words} كلمات بالكتير) بمتكلم واحد، ومجموع الكلمات كلها بين {min_words} و {max_words} كلمة (مهم جداً: الحلقة لازم تبقى بين {min_sec} و {max_sec} ثانية).
- speaker لازم يكون اسم شخصية من الشخصيات بالظبط، أو "{narrator}".
- emotion لكل مشهد واحدة من: normal, angry, sad, scared, excited, whisper, shocked.
- present: أسماء الشخصيات الظاهرة في الكادر في المشهد (من 1 لـ 3 بالكتير، ومنهم المتكلم): ضيف اللي واقف معاه أو بيسمعه أو الكلام عنه
  وهو موجود في المكان. خلي نفس الشخصيات ثابتة في المشاهد اللي في نفس المكان. لو الراوي هو المتكلم اكتب [].
- fx: مؤثر سينمائي للمشهد (صوت + صورة) عشان المشاهد يحس إنه جوه الحدث، واحد من: none,
  lights_off (النور يقطع), flicker (النور يرعش), thunder (رعد), heartbeat (دقات قلب وقت التوتر),
  spotlight (كشف سر أو اعتراف), suspense (ترقب), flashback (حد بيفتكر حاجة فاتت), knock (خبط على الباب), ring (تلفون بيرن),
  magic (فرحة أو مفاجأة حلوة), door_creak (باب بيتفتح بصرير وحد داخل), footsteps (خطوات حد بيقرب),
  glass_break (إزاز بيتكسر), sting (صدمة أو كشف مفاجئ بضربة موسيقى وزووم), record_scratch (موقف محرج أو مضحك والكل يسكت فجأة),
  photo (فلاش كاميرا), alarm (إنذار أحمر), candle (جو شمعة دافي وقت اعتراف هادي), rain (مطر), fog (ضباب غامض),
  faint (شخصية دايخة أو هتغمى عليها), confetti (احتفال ومبروك), boing (إفيه كوميدي بحركة نطّة).
  اختار المؤثر اللي يطابق اللي بيحصل في الجملة نفسها، واستخدمه من {fx_count} مشاهد في الحلقة والباقي none (أصوات المكان بتتحط لوحدها).
  ولو fx فيه صوت أو نور لازم الجملة تكون راكبة عليه. نوّع المؤثرات ومتكررش نفس المؤثر أكتر من {fx_rep} في الحلقة.
- props: حاجة واحدة بس من القايمة دي، ولازم تطابق بالظبط الحاجة اللي الجملة بتتكلم عنها في اللحظة دي (مثلاً علبة مانجو = box، عصير = juice،
  تورتة بس لو الكلام عن تورتة أو عيد ميلاد). لو الجملة بتذكر حاجة من القايمة بالاسم (تلاجة، غسالة، طيارة ورق، عربية، كاميرا...) لازم تحطها،
  وحاول تدخّل الحاجات دي في الأحداث (حد بيطلع حاجة من شنطة، ورقة طيارة بتتبعت، حاجة جوه التلاجة...) عشان الكادر يبقى مليان تفاصيل.
  لو مفيش حاجة في القايمة بتطابق الكلام، سيبها [] ومتحطش أقرب حاجة وخلاص. (اكتب الـ key بس): {props}

رجّع JSON بس:
{{"episode_title": "عنوان قصير يشد ومايحرقش المفاجأة",
  "thumb_text": "من 2 لـ 4 كلمات بس تتكتب بخط كبير على الصورة المصغرة: سؤال أو جملة صادمة تخلي المشاهد يدوس (من غير حرق المفاجأة)، زي: مين فتح التلاجة؟",
  "scenes": [{{"speaker": "الاسم", "text": "الجملة", "location": 0, "emotion": "normal", "fx": "none", "present": ["الاسم"], "props": []}}],
  "summary": "ملخص 2 لـ 3 جمل بالأحداث والأسرار اللي اتكشفت والمفاجأة اللي الحلقة خلصت بيها (للذاكرة)"}}
"""


# ===================== سلسلة الشرح المبسط (CONTENT_MODE=explainer) =====================
# مواضيع بتتختار بالتناوب (الأقل استخداماً الأول). تقدر تزوّد أو تشيل منها، أو تكتب موضوعك في ملاحظات السيناريو.
EXPLAIN_TOPICS = [
    "التلاجة بتبرّد إزاي", "المكيف بيبرّد الأوضة إزاي", "الغسالة بتنضّف الهدوم إزاي", "الميكروويف بيسخّن الأكل إزاي",
    "الغلاية الكهربا بتغلي الميه إزاي", "السخان بيسخّن الميه إزاي", "الأسانسير بيطلع وينزل إزاي",
    "الراوتر والواي فاي بيوصّلوا النت إزاي", "شاشة الموبايل بتحس بلمسة صباعك إزاي", "الـ GPS بيعرف مكانك إزاي",
    "البطارية بتشغّل الجهاز إزاي", "اللمبة بتنوّر إزاي", "المروحة بتحرّك الهوا إزاي", "الطيارة بتطير إزاي",
    "الغواصة بتغطس وتطلع إزاي", "التلفزيون بيعرض الصورة إزاي", "الميكروفون بيحوّل الصوت لإشارة كهربا إزاي",
    "الكاميرا بتصوّر الصورة إزاي", "الفريزر بيجمّد الأكل إزاي", "الإنترنت بيوصّل المعلومة لبيتك إزاي",
    "الصاروخ بيسيب الأرض إزاي", "السما زرقا ليه", "المطر بيتكوّن إزاي", "المد والجزر بيحصلوا إزاي",
    "الرعد والبرق بيحصلوا إزاي", "الفصول الأربعة بتتغير ليه", "العجلة (الدراجة) بتفضل متوازنة إزاي",
    "ماكينة القهوة بتعمل القهوة إزاي", "الشاحن بيشحن الموبايل إزاي", "السيارة الكهربا بتمشي إزاي",
    "الثلاجة والمياه الباردة: ليه الكوباية بتعرق من بره", "الصوت بيتنقل إزاي والصدى بيحصل ليه",
    "المراية بتعكس الصورة إزاي", "الألواح الشمسية بتعمل كهربا إزاي", "الباب الأوتوماتيك بيحس بيك إزاي",
    "الأكل بيتسوّي إزاي على النار", "الصابون بيشيل الوسخ إزاي", "الخميرة بتنفّخ العجين إزاي",
]
EXPLAIN_LOCATION_KEYS = ["home", "kitchen", "lab", "workshop", "school", "library", "street", "market", "cafe",
                         "garden", "bedroom", "shop", "farm"]
EXPLAIN_FX = "none, magic (لحظة فهمت), sting (معلومة مفاجئة), boing (إفيه خفيف), record_scratch (غلطة شائعة بتتصحح)"

# الرموز اللي بتترسم بالكود جوه لوحة الشرح (الـ key بس هو اللي بيتكتب)
BOARD_ICONS = {
    "flame": "نار أو حرارة", "snow": "برودة أو تلج", "drop": "ماء أو سائل", "bolt": "كهربا", "gear": "ترس أو موتور أو ماكينة",
    "fan": "مروحة أو هواء", "thermo": "ترمومتر أو درجة حرارة", "cloud": "بخار أو سحاب", "coil": "مواسير أو سلك ملفوف",
    "sun": "شمس أو ضوء", "bulb": "لمبة أو فكرة", "magnet": "مغناطيس", "battery": "بطارية", "clock": "وقت",
    "wave": "موجات أو صوت", "apple": "أكل", "home": "بيت", "pump": "ضاغط أو كباس", "check": "صح",
    "cross": "غلط", "question": "سؤال", "phone": "موبايل", "book": "كتاب", "box": "علبة أو صندوق", "magnifier": "عدسة",
}


def location_keys_text():
    keys = EXPLAIN_LOCATION_KEYS if EXPLAINER else list(LOCATION_LIBRARY)
    return "، ".join(f"{k} ({LOCATION_LIBRARY[k][0]})" for k in keys if k in LOCATION_LIBRARY)


def ladder_schedule(n):
    """خطة الصعود: من حاجة بسيطة في الحياة لحد الجهاز أو الظاهرة كاملة."""
    plan = {1: "ابدأ بحاجة بسيطة من الحياة اليومية يعرفها أي حد (من غير ولا مصطلح علمي) واربطها بأول فكرة أساسية في الموضوع"}
    for ep in range(2, n - 1):
        plan[ep] = "فكرة جديدة واحدة بتتبني على اللي فات، بمثال من الحياة، وبتتربط بالفكرة اللي قبلها"
    if n >= 3:
        plan[n - 1] = "ادمج الأفكار اللي فاتت في أهم جزء جوه الجهاز، والمشاهد يشوف القطع بتشتغل مع بعض إزاي"
    plan[n] = ("اجمع كل القطع: اشرح الجهاز أو الظاهرة كاملة خطوة بخطوة بالترتيب، ولخّص، "
               "وخلّي المشاهد يحس إنه فهمها فعلاً")
    return "\n".join(f"  حلقة {ep}: {t}." for ep, t in sorted(plan.items()))


def board_text(b):
    """وصف نصي للوحة (للمراجعة العلمية)."""
    return f"{b.get('title', '')}: " + " ← ".join(i["label"] for i in b.get("items", []))


def _clean_board(b):
    """يظبط لوحة الشرح اللي رجعت من Gemini: عنوان + من 1 لـ 4 رموز بأسماء قصيرة."""
    if not isinstance(b, dict):
        return None
    items = []
    for it in (b.get("items") if isinstance(b.get("items"), list) else [])[:4]:
        if isinstance(it, str):
            it = {"icon": "bulb", "label": it}
        if not isinstance(it, dict):
            continue
        label = str(it.get("label") or "").strip()[:28]
        icon = str(it.get("icon") or "").strip().lower()
        if icon not in BOARD_ICONS:
            icon = "bulb"
        if label and not has_bad_words(label):
            items.append({"icon": icon, "label": label})
    if not items:
        return None
    return {"title": str(b.get("title") or "").strip()[:40], "items": items,
            "flow": str(b.get("flow")).lower() != "false"}


EXPLAIN_STORY_PROMPT = """
انت صانع محتوى علمي مبسط بالعامية المصرية، بتشرح لأي حد من سن 10 لحد الكبار من غير ما تبسّط لدرجة الغلط.
المطلوب: سلسلة من {n} حلقات قصيرة (شورتس) بتشرح الموضوع ده بالتدريج: {topic}
{owner_notes}

فكرة السلسلة (ده أهم حاجة):
- كل حلقة بتبدأ من حاجة بسيطة المشاهد شافها أو حسّ بيها في حياته اليومية، وتربطها بفكرة علمية واحدة بس.
- كل حلقة بتبني على اللي قبلها وتضيف قطعة جديدة، والقطع بتتجمّع واحدة واحدة.
- في الآخر الأفكار كلها بتتدمج، والمشاهد يلاقي نفسه فاهم الموضوع كامل من غير ما يحس إنه اتعلم حاجة صعبة.
- كل حلقة لازم تتفهم لوحدها كمان (مشاهد جاي من الشورتس من النص)، وفيها معلومة واحدة واضحة يطلع بيها.

الصعود بالترتيب ده:
{ladder}

قواعد الدقة (مهمة جداً، المحتوى لازم يكون موثوق):
- ماتكتبش غير معلومة انت متأكد منها تماماً ومتفق عليها علمياً. لو مش متأكد من حاجة سيبها.
- التبسيط مسموح والغلط ممنوع. التشبيهات لازم تكون سليمة علمياً، وقول "تقريباً" أو "تشبيه" لما تبسّط.
- ماتكتبش أرقام أو نسب أو تواريخ أو أسماء مخترعين إلا لو متأكد منها 100٪. الأفضل الشرح من غير أرقام.
- ممنوع الخرافات والمعلومات من غير مصدر، وأي نصيحة طبية أو جرعات. أي حاجة فيها خطر (كهربا، غاز، كيماويات) لازم معاها تحذير أمان واضح.
- من غير سياسة ولا دين ولا ألفاظ خارجة.
- قبل ما تكتب الحلقات: حدد الحقائق الأساسية اللي الموضوع بيتبني عليها (من 6 لـ 10) في key_facts، كل واحدة جملة قصيرة صحيحة ومتفق عليها.
  الحلقات كلها هتتكتب من الحقائق دي بس، وهتتراجع عليها.

سلاسل اتعملت قبل كده، ممنوع تكرر موضوعها:
{used}

الشخصيات: 2 أو 3 بس (من غير الراوي)، وهما اللي بيشرحوا:
- "الخبير": هادي وبيشرح ببساطة بأمثلة من الحياة، سنه adult أو elder.
- "الفضولي": بيسأل الأسئلة البسيطة اللي المشاهد نفسه كان هيسألها، بيلخّص بكلامه عشان يتأكد إنه فهم، وخفيف الدم (comic: true). سنه child أو teen أو adult.
- (اختياري) شخصية تالتة بتجيب مثال من حياتها أو بتقول غلطة شائعة والخبير يصححها.
الراوي: شخصية فاكهة حكيمة بتقفل كل حلقة بسؤال للمشاهد.
ألفاظ ممنوعة تماماً في أي حوار: سب الدين، سب الدهر والزمن والدنيا، الدعاء باللعن أو الخراب، أو أي شتيمة.
لكل شخصية:
- fruit: نوعها بالإنجليزي، واحدة بس من دول: {fruit_kinds}.
- color: لون جسمها بكود hex (مثال "#e63946").
- look: لبسها بالإنجليزي في 6 لـ 12 كلمة، يناسب دورها (مثال: "wearing round glasses and a white lab coat"). من غير أسماء مشهورة ومن غير كتابة على اللبس.
- speech_style: طريقة كلامها بالمصري في جملة قصيرة.
- age: child أو teen أو adult أو elder.
- التزام ثابت (مهم جداً): أي شخصية أنثى (female) سنها teen أو adult أو elder لازم تبقى محجبة (حجاب مرتب بيغطي الشعر والرقبة كلهم)
  ولابسة هدوم واسعة ومحتشمة بكم طويل. لازم الـ look بتاعها يوصف ده بوضوح (مثال: "wearing a pastel hijab and a long loose dress with long sleeves").
  ممنوع تمامًا وصف شعرها أو أي لبس قصير أو ضيق. البنات الأطفال (child) لبس عادي مناسب لسنهم.
- secret: اكتب "" دايماً.

الأماكن: اختار من 2 لـ 4 أماكن من القايمة دي بس (اكتب الـ key زي ما هو):
{location_keys}

كل عنصر في outline بالشكل ده: "الحاجة البسيطة من الحياة | المعلومة الجديدة اللي بتتشرح | بتتربط باللي فات إزاي | النهاية: سؤال بيفتح الحلقة اللي بعدها".

رجّع JSON بس بالشكل ده:
{{"title": "اسم السلسلة بصيغة فضول، زي: التلاجة بتبرّد إزاي؟", "hashtags": "#اعرف_اكتر #علم_مبسط #معلومة",
  "logline": "جملة واحدة: هنبدأ من إيه وهنوصل لإيه",
  "topic": "الموضوع الأساسي",
  "central_secret": "الفكرة الكبيرة النهائية اللي كل الحلقات بتوصل لها، في جملتين",
  "key_facts": ["حقيقة علمية صحيحة ومختصرة", "..."],
  "narrator_character": {{"fruit": "pear", "color": "#...", "gender": "male أو female", "age": "elder"}},
  "characters": [{{"name": "الاسم", "fruit": "...", "color": "#...", "gender": "male أو female",
                   "age": "child أو teen أو adult أو elder", "role": "الخبير أو الفضولي أو غيره", "personality": "طباعها",
                   "secret": "", "comic": false, "look": "wearing ...", "speech_style": "..."}}],
  "locations": ["home", "kitchen"],
  "outline": ["... | النهاية: ...", "... لحد الحلقة {n}"]}}
"""

EXPLAIN_REVISE_PROMPT = """
انت صانع محتوى علمي مبسط بالعامية المصرية. ده خطة سلسلة شرح انت كتبتها، وصاحب القناة راجعها وعايز تعديلات.

الخطة الحالية:
{current}

ملاحظات وتعديلات صاحب القناة (نفّذها بالحرف):
{feedback}

قواعد التعديل:
- غيّر اللي لازم عشان الملاحظات تتنفذ بس، وسيب الباقي زي ما هو. لو غيّرت معلومة عدّل كل الحلقات والحقائق الأساسية اللي بتتأثر.
- الدقة العلمية أهم حاجة: ماتكتبش غير اللي متأكد منه، التشبيهات سليمة، ومفيش أرقام أو تواريخ إلا لو متأكد 100٪. لو الملاحظات طلبت معلومة انت شايفها غلط، اكتب الصح.
- كل حلقة تبدأ من حاجة بسيطة في الحياة وتضيف قطعة جديدة، والحلقة الأخيرة بتدمج كل القطع في الموضوع كامل.
- عامية مصرية، مناسب لكل الأعمار، من غير سياسة أو دين أو ألفاظ خارجة أو سب للدهر والزمن أو دعاء باللعن.
- الشخصيات 2 أو 3 بس (من غير الراوي): خبير هادي، وفضولي خفيف الدم (comic: true) بيسأل أسئلة المشاهد. fruit واحدة بس من: {fruits}.
- لكل شخصية look (لبسها بالإنجليزي، 6 لـ 12 كلمة) و speech_style (طريقة كلامها بالمصري).
- التزام ثابت (مهم جداً): أي شخصية أنثى (female) سنها teen أو adult أو elder لازم تبقى محجبة (حجاب مرتب بيغطي الشعر والرقبة كلهم)
  ولابسة هدوم واسعة ومحتشمة بكم طويل، والـ look يوصف ده بوضوح. ممنوع وصف شعرها أو أي لبس قصير أو ضيق.
- الأماكن من القايمة دي بس (اكتب الـ key): {location_keys}
- عدد الحلقات {n} إلا لو الملاحظات طلبت عدد تاني (من 3 لـ 10). كل عنصر في outline: الحاجة البسيطة | المعلومة الجديدة | الربط باللي فات | " النهاية: " السؤال اللي بيفتح الحلقة اللي بعدها.

رجّع JSON كامل (مش بس اللي اتغير) بنفس الشكل ده بالظبط:
{{"title": "...", "hashtags": "#...", "logline": "...", "topic": "...", "central_secret": "...",
  "key_facts": ["..."],
  "narrator_character": {{"fruit": "pear", "color": "#...", "gender": "male", "age": "elder"}},
  "characters": [{{"name": "...", "fruit": "...", "color": "#...", "gender": "male أو female",
                   "age": "child أو teen أو adult أو elder", "role": "...", "personality": "...", "secret": "", "comic": false,
                   "look": "wearing ...", "speech_style": "..."}}],
  "locations": ["home"],
  "outline": ["... | النهاية: ...", "..."]}}
"""

EXPLAIN_EPISODE_PROMPT = """
انت صانع محتوى علمي مبسط بالعامية المصرية. بنشرح "{topic}" في سلسلة من {n_total} حلقات، وكل حلقة {kind} من {min_sec} لـ {max_sec} ثانية بس.
المشاهد على الموبايل بيقرر في أول 3 ثواني يكمّل ولا يقلب، والمطلوب إنه يخلّص الحلقة وهو فاهم حاجة جديدة بجد.

بيانات السلسلة والشخصيات:
{bible}

الحقائق الأساسية (هي المرجع الوحيد للمعلومات. ماتكتبش معلومة بتناقضها، وماتضيفش أرقام أو تفاصيل مش متأكد منها 100٪):
{facts}

خطة السلسلة كلها:
{plan}

اللي اتشرح فعلاً في الحلقات اللي فاتت (ابني عليه ومتعيدوش):
{previous}

اكتب الحلقة رقم {n} من {n_total}. المفروض يتشرح فيها: {beat}
{expand}

الأماكن المتاحة (location هو رقم المكان): {locations}

قواعد الحلقة:
- {opening}
- فكرة جديدة واحدة بس في الحلقة. ابدأ بمثال من الحياة اليومية قبل المصطلح العلمي، وأي مصطلح جديد يتشرح في نفس الجملة بكلمة بسيطة.
- الخبير بيشرح خطوة خطوة بجمل قصيرة وبترتيب منطقي (سبب ← نتيجة). الفضولي بيسأل سؤال المشاهد ويلخّص بكلامه عشان يتأكد إنه فهم.
- ممنوع الحشو والمقدمات والتحيات. كل جملة تضيف معلومة أو تشبيه أو سؤال، ومفيش جملة بتكرر اللي اتقال.
- التشبيه لازم يكون سليم علمياً، ولو تقريبي قول "تقريباً". أي حاجة فيها خطر (كهربا، غاز، حرارة، كيماويات) اذكر معاها نصيحة أمان قصيرة.
- ممكن غلطة شائعة (الفضولي يقولها) والخبير يصححها بهدوء، بس مرة واحدة في الحلقة.
- الإفيه خفيف ومن المواقف، ومايبوّظش الدقة. ممنوع الحكم والمواعظ.
- ممنوع تماماً: سب الدين، سب الدهر أو الزمن أو الدنيا، الدعاء باللعن أو الخراب، وأي شتيمة.
- {ending}
- من {scenes} مشاهد، كل مشهد جملة واحدة قصيرة (من {scene_words} كلمات بالكتير) بمتكلم واحد، ومجموع الكلمات كلها بين {min_words} و {max_words} كلمة (مهم جداً: الحلقة لازم تبقى بين {min_sec} و {max_sec} ثانية).
- speaker لازم يكون اسم شخصية من الشخصيات بالظبط، أو "{narrator}" (في آخر مشهد بس).
- emotion لكل مشهد واحدة من: normal, angry, sad, scared, excited, whisper, shocked. (غالباً normal أو excited، والباقي للإفيهات.)
- present: أسماء الشخصيات الظاهرة في الكادر (من 1 لـ 3، ومنهم المتكلم). لو الراوي هو المتكلم اكتب [].
- fx: واحد من: {fx_list}. استخدمه في مشهدين أو تلاتة بالكتير والباقي none.
- props: سيبها [] دايماً.
- board: لوحة شرح بتظهر فوق الشخصيات وتوضح اللي بيتقال (زي رسمة على سبورة). حطها في كل مشهد فيه شرح (مش في الأسئلة أو الإفيهات)، ولما الشرح يكمّل على نفس الفكرة كرر نفس اللوحة أو زوّد عليها.
  بالشكل ده: {{"title": "عنوان من 1 لـ 3 كلمات", "flow": true لو الرموز خطوات ورا بعض وfalse لو مجرد عناصر، "items": [{{"icon": "key من القايمة", "label": "كلمة أو كلمتين"}}]}}.
  من 1 لـ 4 رموز بالكتير، والرمز لازم يناسب المعنى، والترتيب بيتقرا من اليمين للشمال. الرموز المتاحة (اكتب الـ key بس): {icons}
  لو المشهد مفيهوش حاجة تتعرض اكتب null.

رجّع JSON بس:
{{"episode_title": "عنوان قصير بصيغة فضول مايحرقش الإجابة",
  "thumb_text": "من 2 لـ 4 كلمات بس بتتكتب بخط كبير على الصورة المصغرة: سؤال بيخلي المشاهد يدوس، زي: ليه التلاجة مبتسخنش؟",
  "scenes": [{{"speaker": "الاسم", "text": "الجملة", "location": 0, "emotion": "normal", "fx": "none", "present": ["الاسم"], "props": [],
               "board": {{"title": "...", "flow": true, "items": [{{"icon": "flame", "label": "..."}}]}}}}],
  "summary": "ملخص 2 لـ 3 جمل: الأفكار والمصطلحات اللي اتشرحت في الحلقة دي بالظبط والمثال اللي استخدمته (للذاكرة)"}}
"""

FACT_CHECK_PROMPT = """
انت مراجع علمي صارم. راجع نص حلقة شرح مبسط عن "{topic}" على الحقائق الأساسية دي (هي المرجع):
{facts}

الحلقة رقم {n}. المشاهد (الرقم | المتكلم | الجملة | اللوحة):
{scenes}

دوّر على: معلومة غلط، تشبيه بيوصّل فهم غلط، رقم أو تاريخ أو اسم مش مؤكد، جملة بتقول أكتر من اللي العلم بيقوله (تعميم)،
تناقض مع الحقائق الأساسية، أو نصيحة ممكن تكون خطر على الأمان. التبسيط المقبول مش غلط.
لو لقيت مشكلة، صححها بجملة بنفس المعنى وبنفس الطول تقريباً (± 3 كلمات) وبنفس الأسلوب العامي. وممكن تصحح اللوحة لو فيها غلط.

رجّع JSON بس:
{{"ok": true لو مفيش أي مشكلة وإلا false,
  "problems": ["وصف قصير لكل مشكلة"],
  "fixes": [{{"i": رقم المشهد, "text": "الجملة المصححة"}}],
  "board_fixes": [{{"i": رقم المشهد, "board": {{"title": "...", "flow": true, "items": [{{"icon": "key", "label": "..."}}]}}}}],
  "clean_after_fixes": true لو بعد تطبيق التصحيحات دي مفيش مشاكل باقية وإلا false}}
"""


def verify_episode(story, ep, n):
    """مراجعة علمية تانية للحلقة قبل الصوت والرسم. بتصلّح الغلطات البسيطة، ولو فضل فيها مشكلة بترجّع False (الحلقة تتكتب تاني)."""
    if not (EXPLAINER and FACT_CHECK):
        return True
    scenes = ep["scenes"]
    listing = "\n".join(
        f"{i} | {s['speaker']} | {s['text']}" + (f" | لوحة: {board_text(s['board'])}" if s.get("board") else "")
        for i, s in enumerate(scenes))
    facts = "\n".join(f"- {f}" for f in story.get("key_facts", [])) or "مفيش"
    try:
        data = ask_json(FACT_CHECK_PROMPT.format(
            topic=story.get("topic") or story["title"], facts=facts, n=n, scenes=listing), lang=story_lang(story))
    except Exception as e:
        print("  تعذرت المراجعة العلمية (هكمّل من غيرها):", str(e)[:120])
        return True
    problems = [str(p) for p in (data.get("problems") or []) if p]
    if data.get("ok") is True and not problems:
        print("  المراجعة العلمية: سليمة ✓")
        return True
    for p in problems:
        print("  ⚠ مراجعة علمية:", p[:150])
    for f in data.get("fixes") or []:
        try:
            i, text = int(f.get("i")), (f.get("text") or "").strip()
        except (TypeError, ValueError, AttributeError):
            continue
        if not 0 <= i < len(scenes) or not text or has_bad_words(text):
            continue
        if abs(len(text.split()) - len(scenes[i]["text"].split())) > 4:
            continue                     # الجملة المصححة طولها بيبوّظ مدة الحلقة
        scenes[i]["text"] = text
    for f in data.get("board_fixes") or []:
        try:
            i = int(f.get("i"))
        except (TypeError, ValueError, AttributeError):
            continue
        b = _clean_board(f.get("board"))
        if b and 0 <= i < len(scenes):
            scenes[i]["board"] = b
    return data.get("clean_after_fixes") is True or not problems


def _screenplay_head(story, rev, lang="ar"):
    """بداية رسالة السيناريو اللي بتتبعت لصاحب القناة."""
    st = {"lang": lang}
    if not EXPLAINER:
        lines = [tr(st, "sp_drama_title", rev=rev), "",
                 f"🎬 {story['title']}", f"💡 {story.get('logline', '')}", ""]
        if story.get("central_secret"):
            lines += [tr(st, "sp_secret") + story["central_secret"], ""]
        return lines
    lines = [tr(st, "sp_expl_title", rev=rev), "", f"🎬 {story['title']}", f"💡 {story.get('logline', '')}", ""]
    if story.get("central_secret"):
        lines += [tr(st, "sp_final_idea") + story["central_secret"], ""]
    if story.get("key_facts"):
        lines += [tr(st, "sp_facts")]
        lines += [f"• {f}" for f in story["key_facts"]] + [""]
    return lines


def _generate_explainer_episode_once(story, n, min_words, max_words, mode="short"):
    bible = json.dumps(
        {"title": story["title"], "logline": story.get("logline", ""),
         "characters": [{k: c.get(k) for k in ("name", "gender", "age", "role", "personality", "speech_style", "comic")}
                        for c in story["characters"] if c["name"] != NARRATOR]},
        ensure_ascii=False)
    plan = "\n".join(f"حلقة {i + 1}: {o}" for i, o in enumerate(story["outline"][:story_len(story)]))
    previous = "\n".join(f"حلقة {i + 1}: {s}" for i, s in enumerate(story["summaries"])) or "دي أول حلقة."
    total_eps = story_len(story)
    last = n == total_eps
    vp = vprofile(mode)
    if n == 1:
        opening = ("أول مشهد (من أول ثانية) الفضولي بيسأل سؤال بسيط من الحياة اليومية بيخلي المشاهد يقول \"فعلاً!\" "
                   "(من 4 لـ 9 كلمات، زي: \"ليه الأكل بيفضل سليم في التلاجة؟\")، من غير ترحيب أو مقدمة.")
    else:
        opening = ("أول مشهد (من أول ثانية) جملة ربط قصيرة جداً باللي اتعرف في الحلقة اللي فاتت، وبعدها على طول سؤال بيفتح فكرة النهاردة "
                   "(لحد 10 كلمات)، من غير ترحيب أو مقدمة. لازم الحلقة تتفهم حتى لو المشاهد ماشافش اللي قبلها.")
    if last:
        ending = ("آخر حلقة: لوحة بتدمج كل القطع، والخبير يلخّص الموضوع كله في خطوات مرتبة، والفضولي يقول إنه فهم بكلامه هو، "
                  "وفي الآخر الراوي يدعو المشاهد يتابع القناة لموضوع جديد.")
    else:
        ending = ("قبل الآخر بمشهد: الفضولي يلخّص اللي فهمه في جملة. آخر مشهد الراوي يقول جملة قصيرة (حوالي 8 كلمات) بسؤال بيفتح الحلقة الجاية "
                  "ويدعو للمتابعة، من غير ما يحرق الإجابة.")
    expand = ("الحلقة دي طويلة (حوالي دقيقتين)، فوسّع الشرح بمثال إضافي وتجربة ذهنية صغيرة وسؤال وجواب، "
              "من غير حشو أو تكرار.") if vp["expand"] else ""
    ep = ask_json(EXPLAIN_EPISODE_PROMPT.format(
        n=n, n_total=total_eps, bible=bible, previous=previous, plan=plan, topic=story.get("topic") or story["title"],
        facts="\n".join(f"- {f}" for f in story.get("key_facts", [])) or "مفيش",
        beat=story["outline"][min(n, len(story["outline"])) - 1], expand=expand, kind=vp["kind"],
        min_sec=int(vp["min"]), max_sec=int(vp["max"]), scenes=vp["scenes"], scene_words=vp["scene_words"],
        min_words=min_words, max_words=max_words, narrator=NARRATOR, opening=opening, ending=ending,
        locations="، ".join(f"{i}: {l.get('name', '')}" for i, l in enumerate(story_locations(story))),
        fx_list=EXPLAIN_FX, icons="، ".join(f"{k} ({v})" for k, v in BOARD_ICONS.items())), lang=story_lang(story))
    return _normalize_scenes(story, ep)


# مكتبة أماكن ثابتة: كل مكان بيترسم مرة واحدة في عمر البوت كله وبيتعاد استخدامه في كل المسلسلات
LOCATION_LIBRARY = {
    "home": ("البيت", "a cozy cartoon living room inside a fruit family house"),
    "kitchen": ("المطبخ", "a cozy cartoon kitchen with wooden shelves and a big window"),
    "bedroom": ("أوضة النوم", "a cute cartoon bedroom with a small bed and a lamp"),
    "garden": ("الجنينة", "a sunny cartoon garden with fruit trees and flowers"),
    "market": ("السوق", "a colorful cartoon fruit market street"),
    "school": ("المدرسة", "a cartoon classroom with a blackboard and small desks"),
    "street": ("الشارع", "a cartoon neighborhood street with small colorful houses"),
    "beach": ("البحر", "a sunny cartoon beach with blue sea and golden sand"),
    "farm": ("الغيط", "a cartoon farm field with green crops and a small barn"),
    "shop": ("المحل", "a small cartoon juice shop interior with a wooden counter"),
    "clinic": ("العيادة", "a friendly cartoon clinic room with a bed and medicine shelves"),
    "rooftop": ("السطح بالليل", "a cartoon rooftop at night with stars and city lights"),
    "fridge": ("جوه التلاجة", "the inside of a giant cartoon refrigerator with shelves, cold blue light"),
    "juice_factory": ("مصنع العصير", "a big cartoon juice factory with pipes, tanks and conveyor belts"),
    "attic": ("السندرة", "a dusty cartoon attic with old boxes, a trunk and a small round window"),
    "basement": ("البدروم", "a dim cartoon basement with a single lamp and old shelves"),
    "forest": ("الغابة", "a mysterious cartoon forest with tall trees and soft fog"),
    "cave": ("المغارة", "a cartoon cave with glowing crystals"),
    "river": ("النيل", "a cartoon riverside on the Nile with a small felucca boat at sunset"),
    "desert": ("الصحرا", "a cartoon desert with sand dunes and a small oasis"),
    "palace": ("القصر", "a fancy cartoon palace hall with chandeliers and a red carpet"),
    "wedding": ("قاعة الفرح", "a cartoon wedding hall decorated with lights and flowers"),
    "cafe": ("القهوة", "a cozy cartoon Egyptian street cafe with small tables and lanterns"),
    "train": ("محطة القطر", "a cartoon train station platform with an old train"),
    "library": ("المكتبة", "a cartoon library with tall bookshelves and warm light"),
    "hospital": ("المستشفى", "a bright cartoon hospital corridor"),
    "stadium": ("الملعب", "a cartoon football stadium with green grass and stands"),
    "police": ("القسم", "a friendly cartoon police station office with a desk and a wanted board"),
    "storm_night": ("ليلة العاصفة", "a cartoon village street at night in a storm with rain and lightning"),
}
LOCATION_LIBRARY.update({
    "lab": ("المعمل", "a bright cartoon science lab with shelves, glass flasks and a big whiteboard"),
    "workshop": ("الورشة", "a tidy cartoon workshop with tools hanging on a wall and a wooden workbench"),
})
DEFAULT_LOCATION_KEYS = ["home", "garden", "market"]


def location_from_key(key):
    name, prompt = LOCATION_LIBRARY[key]
    return {"key": key, "name": name, "image_prompt": prompt}


DEFAULT_LOCATIONS = [location_from_key(k) for k in DEFAULT_LOCATION_KEYS]


def story_locations(story):
    locs = story.get("locations")
    if not isinstance(locs, list) or not locs:
        locs = [dict(l) for l in DEFAULT_LOCATIONS]
        story["locations"] = locs
    for l in locs:   # مسلسلات قديمة: نربط المكان بالمكتبة من اسمه
        if isinstance(l, dict) and not l.get("key"):
            l["key"] = next((k for k, v in LOCATION_LIBRARY.items() if v[0] == l.get("name")), "home")
    return locs


def story_len(story):
    """عدد حلقات المسلسل. المسلسلات القديمة (من غير العدد) بتخلص على 7."""
    if not story.get("n_episodes"):
        story["n_episodes"] = max(MAX_EPISODES, len(story.get("summaries", [])) + 1)
    return story["n_episodes"]


def twist_schedule(n):
    """توزيع التحولات على عدد الحلقات."""
    plan = {1: ["حدث صادم من أول ثانية يحط البطل في مشكلة"]}
    for ep, text in ((2, "مفاجأة تقلب الموازين"),
                     (math.ceil(n / 2), "كشف نص الحقيقة، ويطلع إن اللي كنا فاكرينه غلط"),
                     (n - 2, "أسوأ لحظة للبطل: يخسر حاجة مهمة أو حد قريب يخونه"),
                     (n - 1, "كشف السر الكبير"),
                     (n, "مواجهة ونهاية مرضية فيها لمسة مفاجئة")):
        ep = min(max(ep, 2), n)
        plan.setdefault(ep, []).append(text)
    return "\n".join(f"  حلقة {ep}: {' + '.join(t)}." for ep, t in sorted(plan.items()))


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


def ask_json(prompt, lang=None):
    """يجرب الموديلات بالترتيب لحد ما واحد يرجّع JSON سليم. lang="en" بيضيف أمر الكتابة بالإنجليزي."""
    prompt = prompt + lang_directive(lang)
    from google import genai
    from google.genai import types
    try:
        client = genai.Client(api_key=GEMINI_API_KEY,
                              http_options=types.HttpOptions(timeout=int(GEMINI_TIMEOUT_S * 1000)))
    except Exception:    # نسخة مكتبة قديمة مفيهاش http_options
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


# ---------- منع تكرار الأفكار ----------
GENRES = [
    "غموض وتحقيق في لغز", "دراما عيلة وأسرار قديمة", "منافسة ومسابقة كبيرة", "مغامرة ورحلة لمكان بعيد",
    "كوميديا مواقف فيها لغز", "حب خفيف وغيرة وسوء فهم", "صراع على ورث أو بيت العيلة", "هروب وإنقاذ",
    "سرقة وخطة ذكية لاسترجاع حاجة", "حرب بين محلين في نفس الشارع", "انتحال شخصية وحد بيعيش بوش تاني",
    "صحاب بيتفرقوا بسبب خيانة", "تحدي مستحيل في وقت قليل", "غريب وصل البلد وقلب حياة الكل",
]
HOOKS = [
    "رسالة مجهولة من غير توقيع", "حد مهم اختفى فجأة", "وصية غريبة اتقرت", "صورة قديمة فيها حد مش المفروض يكون فيها",
    "مسابقة جايزتها تغيّر حياة الفايز", "حاجة غالية اتسرقت في ليلة فرح", "ضيف غريب خبط على الباب بالليل",
    "خريطة قديمة لقوها في السندرة", "مفتاح مالوش باب", "إشاعة انتشرت في السوق", "أخ توأم محدش كان يعرف عنه",
    "حد صحي مش فاكر حاجة", "عقد بيع البيت اتمضى من غير ما حد يعرف", "تلاجة البيت هتتفصل والكل لازم يهرب",
    "مصنع العصير بيدوّر على فواكه جديدة", "بلاغ كاذب ضد البطل", "عاصفة قفلت الكل في مكان واحد",
    "موبايل وقع ومعاه رسايل سرية", "إعلان عن جايزة لمين يلاقي حاجة ضايعة", "خطوبة اتلغت قبل الفرح بيوم",
]
SIMILAR_LIMIT = 0.35   # أكتر من كده = الفكرة شبه فكرة قديمة


def _words(text):
    """كلمات مهمة من النص بعد توحيد شكل الحروف العربي."""
    text = re.sub(r"[\u064B-\u0652]", "", (text or "").lower())
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي")):
        text = text.replace(a, b)
    stop = {"في", "من", "علي", "الي", "عن", "مع", "اللي", "بعد", "قبل", "لما", "كان", "بيكون", "عشان",
            "وبعدين", "هو", "هي", "ان", "او", "لكن", "بس", "كل", "حد", "حاجه", "يعني", "وهو", "وهي"}
    return {w for w in re.findall(r"[\w]+", text) if len(w) > 2 and w not in stop}


def similarity(a, b):
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def story_fingerprint(story):
    return f"{story.get('title', '')} {story.get('logline', '')} {story.get('central_secret', '')}"


def pick_least_recent(options, recent):
    """يختار حاجة مااتستخدمتش، أو اللي استخدامها أقدم حاجة."""
    unused = [o for o in options if o not in recent]
    if unused:
        return random.choice(unused)
    return min(options, key=lambda o: max(i for i, r in enumerate(recent) if r == o))


def new_story(state, owner_note=""):
    """يكتب مسلسل جديد بنوع وحدث بداية مختلفين، ويتأكد إن فكرته مش شبه أي مسلسل قبل كده."""
    history = state.setdefault("history", [])
    known = {h.get("title") for h in history}
    for t in state.get("finished", []):   # مسلسلات قديمة قبل التحديث: عندنا اسمها بس
        if t not in known:
            history.insert(0, {"title": t})
            known.add(t)
    if state.get("story") and state["story"].get("title") not in known:
        old = state["story"]
        history.append({"title": old.get("title"), "logline": old.get("logline", ""),
                        "secret": old.get("central_secret", "")})

    if EXPLAINER:
        genre = "شرح مبسط"
        hook = pick_least_recent(EXPLAIN_TOPICS, [h.get("hook") for h in history])
    else:
        genre = pick_least_recent(GENRES, [h.get("genre") for h in history])
        hook = pick_least_recent(HOOKS, [h.get("hook") for h in history])
    heroes = [h.get("hero") for h in history[-6:] if h.get("hero")]
    used = "\n".join(
        f"- {h['title']}" + (f": {h['logline']}" if h.get("logline") else "")
        + (f" (السر: {h['secret'][:120]})" if h.get("secret") else "")
        for h in history[-25:]) or "لا يوجد"
    print(f"  نوع المسلسل: {genre} | البداية: {hook}")
    notes = (f"ملاحظات صاحب القناة بعد ما رفض فكرة قبل كده (التزم بيها): {owner_note}" if owner_note else "")

    lang = "en" if state.get("story_lang") == "en" else "ar"
    best, best_score = None, 2.0
    for attempt in range(1, 4):
        story = _write_story(used, genre, hook, "، ".join(heroes) or "مفيش", owner_notes=notes, lang=lang)
        story["lang"] = lang
        score = max([similarity(story_fingerprint(story), f"{h.get('title', '')} {h.get('logline', '')} "
                                f"{h.get('secret', '')}") for h in history] +
                    [1.0 if story["title"] in known else 0.0] + [0.0])
        print(f"  فكرة {attempt}: {story['title']} (تشابه مع القديم {score:.0%})")
        if score < best_score:
            best, best_score = story, score
        if score <= SIMILAR_LIMIT:
            break
        used += f"\n- {story['title']}: {story.get('logline', '')} (اترفضت لأنها شبه القديم)"
    best["genre"], best["hook"] = genre, hook
    history.append({"title": best["title"], "logline": best.get("logline", ""),
                    "secret": best.get("central_secret", "")[:200], "genre": genre, "hook": hook,
                    "hero": (best.get("hero_fruit") or "").strip().lower()})
    state["history"] = history[-60:]
    return best


def _write_story(used, genre, hook, avoid_heroes, owner_notes="", lang="ar"):
    n_eps = random.randint(MIN_EPISODES, MAX_EPISODES)
    if EXPLAINER:
        notes = (owner_notes + "\n(لو الملاحظات دي فيها موضوع محدد، اكتب عنه هو بدل الموضوع المقترح.)") if owner_notes else ""
        story = ask_json(EXPLAIN_STORY_PROMPT.format(
            n=n_eps, used=used, topic=hook, owner_notes=notes, fruit_kinds=", ".join(FRUIT_KINDS),
            ladder=ladder_schedule(n_eps), location_keys=location_keys_text()), lang=lang)
        return _normalize_story(story, n_eps)
    story = ask_json(STORY_PROMPT.format(
        n=n_eps, used=used, genre=genre, hook=hook, avoid_heroes=avoid_heroes, owner_notes=owner_notes,
        fruit_kinds=", ".join(FRUIT_KINDS),
        reveal=n_eps - 1, schedule=twist_schedule(n_eps),
        location_keys="، ".join(f"{k} ({v[0]})" for k, v in LOCATION_LIBRARY.items())), lang=lang)
    return _normalize_story(story, n_eps)


def _normalize_story(story, n_eps):
    """يظبط شكل القصة اللي رجعت من Gemini (للقصة الجديدة وللمعدّلة)."""
    if not story.get("characters") or len(story.get("outline", [])) < n_eps:
        raise ValueError("القصة ناقصة (شخصيات أو حلقات)")
    story["title"] = (story.get("title") or ("سلسلة شرح" if EXPLAINER else "مسلسل الفواكه")).strip()
    story["characters"] = [c for c in story["characters"]
                           if isinstance(c, dict) and (c.get("name") or "").strip()]
    for c in story["characters"]:
        c["name"] = c["name"].strip()
        c["comic"] = c.get("comic") is True or str(c.get("comic")).lower() == "true"
    if len(story["characters"]) < MIN_CHARACTERS:
        raise ValueError(f"الشخصيات أقل من {MIN_CHARACTERS}")
    if not EXPLAINER and not any(c["comic"] for c in story["characters"]):
        raise ValueError("مفيش شخصية كوميدية في المسلسل")
    narrator = story.pop("narrator_character", None) or {
        "image_prompt": "a wise old cartoon pear storyteller wearing small glasses",
        "color": "#9acd32", "fruit": "pear", "gender": "male", "age": "elder",
    }
    narrator["name"] = NARRATOR
    story["characters"].append(narrator)
    story["outline"] = [o if isinstance(o, str) else json.dumps(o, ensure_ascii=False)
                        for o in story["outline"][:n_eps]]
    story["n_episodes"] = n_eps
    story["central_secret"] = (story.get("central_secret") or "").strip()
    story["topic"] = (story.get("topic") or "").strip()
    story["key_facts"] = [str(x).strip() for x in (story.get("key_facts") or []) if str(x).strip()][:12]
    if EXPLAINER and len(story["key_facts"]) < 3:
        raise ValueError("الحقائق الأساسية ناقصة")
    keys = []
    for l in story.get("locations") or []:
        k = (l.get("key") if isinstance(l, dict) else str(l)).strip().lower()
        if k in LOCATION_LIBRARY and k not in keys:
            keys.append(k)
    story["locations"] = [location_from_key(k) for k in
                          (keys[:6] or (EXPLAIN_LOCATION_KEYS[:3] if EXPLAINER else DEFAULT_LOCATION_KEYS))]
    story_locations(story)
    story["summaries"] = []
    return story


def revise_story(story, feedback):
    """يعدّل السيناريو حسب ملاحظات صاحب القناة ويرجّع قصة جديدة (قبل رسم أي حاجة)."""
    current = {
        "title": story.get("title"), "hashtags": story.get("hashtags", ""), "logline": story.get("logline", ""),
        "hero_fruit": story.get("hero_fruit", ""), "central_secret": story.get("central_secret", ""),
        "narrator_character": next(({k: c.get(k) for k in ("fruit", "color", "gender", "age")}
                                    for c in story["characters"] if c["name"] == NARRATOR), {}),
        "characters": [{k: c.get(k) for k in ("name", "fruit", "color", "gender", "age", "role", "personality", "secret",
                                                  "look", "speech_style", "comic")}
                       for c in story["characters"] if c["name"] != NARRATOR],
        "locations": [l.get("key") for l in story_locations(story)],
        "outline": story["outline"],
        "topic": story.get("topic", ""), "key_facts": story.get("key_facts", []),
    }
    data = ask_json((EXPLAIN_REVISE_PROMPT if EXPLAINER else REVISE_PROMPT).format(
        current=json.dumps(current, ensure_ascii=False, indent=1), feedback=feedback,
        n=story_len(story), fruits=", ".join(FRUIT_KINDS), location_keys=location_keys_text()), lang=story_lang(story))
    n_eps = len(data.get("outline") or [])
    if not 3 <= n_eps <= 10:
        raise ValueError(f"عدد الحلقات بعد التعديل غريب ({n_eps})")
    new = _normalize_story(data, n_eps)
    new["genre"], new["hook"] = story.get("genre"), story.get("hook")
    new["lang"] = story_lang(story)
    return new


MIN_CHARACTERS = 2 if EXPLAINER else 4
# ألفاظ ممنوعة: سب الدين والدهر والزمن والدعاء باللعن (بتتفحص بعد توحيد شكل الحروف)
_BAD_WORDS = re.compile(
    r"نهار\s+(اسود|مهبب|منيل|زفت|ازرق|قطران|مطين|اغبر|كحل)|يوم\s+(اسود|مهبب|منيل|زفت|ازرق|قطران|مطين)|ليله\s+سود|"
    r"(الزمن|الدنيا|الدهر|الايام|الحياه)\s+(ال)?(كلب|كلبه|وحش|وحشه|زفت|خاين|خاينه|ندل|ندله|معفن|معفنه|قذر|قذره|زباله)|"
    r"يلعن|لعن[هةتك]|يخرب\s*بيت|يخرب\s*عقل|ربنا\s+ياخد|يا\s*ابن\s*ال|كسم|ك[سص]\s*[اأ]مك")


_BAD_WORDS_EN = re.compile(r"\b(fuck\w*|shit\w*|bitch\w*|bastard|asshole|cunt|dickhead|piss\w*)\b", re.I)


def has_bad_words(text):
    t = re.sub(r"[ً-ْـ]", "", text or "")
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي"), ("ؤ", "و"), ("ئ", "ي")):
        t = t.replace(a, b)
    return bool(_BAD_WORDS.search(t)) or bool(_BAD_WORDS_EN.search(text or ""))


def generate_episode(story, n, min_words, max_words, mode="short"):
    """بيكتب الحلقة ويعيد المحاولة (لحد 3 مرات) لو فيها ألفاظ ممنوعة."""
    for attempt in range(1, 4):
        ep = _generate_episode_once(story, n, min_words, max_words, mode)
        if wrong_script([s["text"] for s in ep["scenes"]], story_lang(story)):
            print(f"  كلام الحلقة مش بلغة المسلسل ({story_lang(story)}) (محاولة {attempt}/3) - هكتبها تاني")
            continue
        bad = [s["text"] for s in ep["scenes"] if has_bad_words(s["text"])]
        if bad or has_bad_words(ep.get("summary", "")):
            print(f"  فيه ألفاظ ممنوعة في الحلقة (محاولة {attempt}/3): {bad[:2]}")
            continue
        if ep["scenes"][0]["speaker"] == NARRATOR and attempt < 3:   # الحلقة لازم تبدأ بشخصية بتتكلم مش براوي بيوصف
            print(f"  الحلقة بدأت بالراوي (محاولة {attempt}/3) - هكتبها تاني ببداية صادمة")
            continue
        if EXPLAINER and not verify_episode(story, ep, n):
            print(f"  المراجعة العلمية رفضت الحلقة (محاولة {attempt}/3) - هكتبها تاني")
            continue
        return ep
    raise ValueError("الحلقة ماعدتش الفحص بعد 3 محاولات (ألفاظ ممنوعة أو مراجعة علمية)")


def _generate_episode_once(story, n, min_words, max_words, mode="short"):
    if EXPLAINER:
        return _generate_explainer_episode_once(story, n, min_words, max_words, mode)
    return _generate_drama_episode_once(story, n, min_words, max_words, mode)


def _generate_drama_episode_once(story, n, min_words, max_words, mode="short"):
    bible = json.dumps(
        {"title": story["title"], "logline": story.get("logline", ""),
         "characters": [{k: c.get(k) for k in ("name", "gender", "age", "role", "personality", "secret", "speech_style", "comic")}
                        for c in story["characters"] if c["name"] != NARRATOR]},
        ensure_ascii=False,
    )
    plan = "\n".join(f"حلقة {i + 1}: {o}" for i, o in enumerate(story["outline"][:story_len(story)]))
    previous = "\n".join(
        f"حلقة {i + 1}: {s}" for i, s in enumerate(story["summaries"])
    ) or "دي أول حلقة."
    total_eps = story_len(story)
    last = n == total_eps
    vp = vprofile(mode)
    ep = ask_json(EPISODE_PROMPT.format(
        n=n, n_total=total_eps, bible=bible, previous=previous, plan=plan, min_words=min_words, min_sec=int(vp["min"]), max_sec=int(vp["max"]), kind=vp["kind"], expand=vp["expand"],
        surprise=vp["surprise"], scenes=vp["scenes"], scene_words=vp["scene_words"],
        fx_count=vp["fx_count"], fx_rep=vp["fx_rep"],
        secret=story.get("central_secret") or "مش متحدد، ابنيه من الخطة",
        reveal=total_eps - 1, props="، ".join(f"{k} ({v})" for k, v in PROP_NAMES.items()),
        beat=story["outline"][min(n, len(story["outline"])) - 1], max_words=max_words, narrator=NARRATOR,
        locations="، ".join(f"{i}: {l.get('name', '')}" for i, l in enumerate(story_locations(story))),
        opening=("أول مشهد (من أول ثانية) شخصية بتتكلم، مش الراوي: جملة صدمة أو سؤال مرعب/غريب في قلب الحدث (من 4 لـ 8 كلمات، زي \"التلاجة اتفتحت لوحدها... إيه اللي بيتحرك جواها؟!\")، "
                  "من غير أي وصف للجو أو المكان ومن غير تعريف بالشخصيات، وبعدها على طول الحوار السريع." if n == 1 else
                  "أول مشهد (من أول ثانية) شخصية بتتكلم، مش الراوي: تكمل مباشرة من اللحظة اللي الحلقة اللي فاتت اتقطعت عندها بجملة توتر قصيرة (من 4 لـ 8 كلمات)، "
                  "من غير ملخص أو وصف للجو، وبعدها على طول في الأحداث."),
        ending=("اكشف كل الأسرار، واعمل مواجهة، واقفل القصة بنهاية مرضية فيها لمسة مفاجئة حلوة. "
                "في الآخر الراوي يدعو المشاهد يتابع القناة لمسلسل جديد." if last else
                "قبل الآخر بمشهد: مفاجأة من شخصية (كشف، جملة صادمة، حد يظهر فجأة، حاجة تختفي) والحلقة تتقطع عندها من غير حل. "
                "آخر مشهد الراوي يقول جملة قصيرة جداً (حوالي 8 كلمات) بتسأل المشاهد يتوقع إيه اللي هيحصل أو مين المتهم "
                "(زي: تفتكر مين الخاين؟ اكتب توقعك)، وتدعو للمتابعة من غير ما تحرق حاجة."),
    ), lang=story_lang(story))
    return _normalize_scenes(story, ep)


def _normalize_scenes(story, ep):
    order = [c["name"] for c in story["characters"]]
    names = set(order)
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
        emotion = (s.get("emotion") or "normal").strip().lower()
        if emotion not in EMOTIONS:
            emotion = "normal"
        # الشخصيات الظاهرة في الكادر: المتكلم أولاً (عشان يفضل لو زادوا عن 3)، وبعدين بترتيبهم الثابت في المسلسل
        if speaker == NARRATOR:
            present = [NARRATOR]
        else:
            present = []
            for nm in [speaker] + (s.get("present") if isinstance(s.get("present"), list) else []):
                nm = nm.strip() if isinstance(nm, str) else ""
                if nm in names and nm != NARRATOR and nm not in present:
                    present.append(nm)
            present = sorted(present[:MAX_ON_SCREEN], key=order.index)
        props = s.get("props")
        props = [props] if isinstance(props, str) else (props if isinstance(props, list) else [])
        props = [p for p in props if p in PROP_NAMES][:1]
        board = _clean_board(s.get("board")) if EXPLAINER and speaker != NARRATOR else None
        if EXPLAINER:
            props = []
        if text:
            scenes.append({"speaker": speaker, "text": text, "location": loc, "emotion": emotion,
                           "present": present, "props": props, "fx": str(s.get("fx") or "none").strip().lower(),
                           "board": board, "cam": str(s.get("cam") or "").strip().lower()})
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
            if method == "answerCallbackQuery":
                # الرد على الزرار بيفشل (400) لو عدّى وقت طويل على الضغطة (البوت كان مشغول في خطوة).
                # ده مش مهم: مانوقفش تنفيذ الزرار عشانه.
                print("  تعذر الرد على الزرار (الضغطة قديمة)، هكمّل تنفيذه:", str(e)[:80])
                return None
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


def tg_download_to(file_id, path):
    """ينزّل ملف من تليجرام على القرص على دفعات (مش بيشيله كله في الرامات)، ومابيسيبش ملف نص مكتوب لو الاتصال قطع."""
    fr = tg_get("getFile", params={"file_id": file_id}, timeout=30, retries=3)
    file_path = fr["result"]["file_path"]
    part = path + ".part"
    for attempt in range(1, 4):
        try:
            with requests.get(f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file_path}",
                              timeout=120, stream=True) as r:
                r.raise_for_status()
                with open(part, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            os.replace(part, path)
            return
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


def get_blob_to(ref, path):
    """زي get_blob بس بيكتب على القرص مباشرة (للملفات الكبيرة)."""
    if "tg" in ref:
        tg_download_to(ref["tg"], path)
    else:
        shutil.copyfile(ref["file"], path)


def put_blob_file(name, path, caption=""):
    """زي put_blob بس بياخد مسار ملف بدل bytes، عشان مانشيلش نسخة زيادة في الرامات."""
    if STORAGE_CHAT_ID:
        with open(path, "rb") as f:
            msg = tg_post("sendDocument",
                          data={"chat_id": STORAGE_CHAT_ID, "caption": caption, "disable_notification": True,
                                "disable_content_type_detection": True},
                          files={"document": (name, f)})
        doc = msg.get("document") or msg.get("video") or msg.get("audio") or msg.get("animation")
        return {"tg": doc["file_id"], "msg": msg["message_id"]}
    os.makedirs(CACHE_DIR, exist_ok=True)
    dest = os.path.join(CACHE_DIR, name)
    shutil.copyfile(path, dest)
    return {"file": dest}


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


def remove_white_background(img, reject_edge=False):
    """يشيل الخلفية البيضا (من الأطراف بس) ويرجع RGBA مقصوص، أو None لو فشل.
    reject_edge: يرفض الصورة لو الشخصية ملزقة في حافة الصورة (يعني اتقصّت إيدها أو رجلها)."""
    from PIL import ImageChops, ImageDraw, ImageFilter, ImageStat
    rgb = img.convert("RGB")
    w, h = rgb.size
    key = (255, 0, 255)
    for seed in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]:
        ImageDraw.floodfill(rgb, seed, key, thresh=90)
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
    bbox = alpha.getbbox()
    if not bbox:
        return None
    if reject_edge and (bbox[0] <= 2 or bbox[1] <= 2 or bbox[2] >= w - 2 or bbox[3] >= h - 2):
        print("  الشخصية مقصوصة من حافة الصورة")
        return None
    out = img.convert("RGBA")
    out.putalpha(alpha)
    return out.crop(bbox)


def clean_cutout(img, reach=8, erode=3):
    """بينضّف شخصية مقصوصة: يشيل الهالة/الوهج الأبيض اللي ملزق حوالين الشخصية (وتحت الرجلين)
    ويقرّب الحواف شوية عشان مايفضلش خط أبيض. بيتطبق وقت التحميل فبيصلّح الشخصيات القديمة في المكتبة كمان."""
    from PIL import Image, ImageChops, ImageFilter
    img = img.convert("RGBA")
    r, g, b, a = img.split()
    hi = ImageChops.lighter(ImageChops.lighter(r, g), b)
    lo = ImageChops.darker(ImageChops.darker(r, g), b)
    whiteish = ImageChops.multiply(lo.point(lambda v: 255 if v > 200 else 0),
                                   ImageChops.subtract(hi, lo).point(lambda v: 255 if v < 45 else 0))
    gone = a.point(lambda v: 255 if v < 128 else 0)
    allowed = ImageChops.lighter(whiteish, gone)
    for _ in range(reach):                       # الأبيض الملاصق للخلفية بس، لحد reach بكسل
        gone = ImageChops.multiply(gone.filter(ImageFilter.MaxFilter(3)), allowed)
    a2 = ImageChops.multiply(a, ImageChops.invert(gone))
    if erode > 1:
        a2 = a2.filter(ImageFilter.MinFilter(erode))
    a2 = a2.filter(ImageFilter.GaussianBlur(0.8))
    img.putalpha(a2)
    return img


class ImageRateLimited(Exception):
    pass


def pollinations_image(prompt, width, height):
    """يرسم صورة من Pollinations ويرجّع الـ bytes.
    بالمفتاح بيستخدم gen.pollinations.ai، ومن غيره الخدمة المجانية.
    لو الحد المجاني خلص (402) بيستنى الوقت اللي الخدمة بتقوله لو قصير، وإلا بيسيبها للمرة الجاية."""
    seed = random.randint(1, 10**6)
    if POLLINATIONS_API_KEY:
        url = f"https://gen.pollinations.ai/image/{quote(prompt)}"
        headers = {"Authorization": f"Bearer {POLLINATIONS_API_KEY}"}
    else:
        url = f"https://image.pollinations.ai/prompt/{quote(prompt)}"
        headers = {}
    params = {"width": width, "height": height, "model": "flux", "nologo": "true", "seed": seed}
    for attempt in range(1, 4):
        r = requests.get(url, params=params, headers=headers, timeout=180)
        if r.status_code in (402, 429):
            try:
                wait = int(float(r.headers.get("Retry-After", "60")))
            except ValueError:
                wait = 60
            if wait > 180 or attempt == 3:
                raise ImageRateLimited(f"الحد المجاني لـ Pollinations خلص (متاح تاني بعد {wait} ثانية)")
            print(f"  Pollinations: الحد المجاني خلص مؤقتاً، هستنى {wait} ثانية...")
            time.sleep(wait + 2)
            continue
        r.raise_for_status()
        if not r.headers.get("content-type", "").startswith("image"):
            raise ValueError("الرد مش صورة")
        return r.content
    raise ImageRateLimited("Pollinations مش متاح دلوقتي")


def generate_ai_sprite(character):
    from PIL import Image
    prompt = (f"{character_prompt(character)}, full body from head to feet, standing, facing the camera, "
              "friendly expressive face with big shiny eyes, glossy 3D Pixar-style cartoon render, "
              "soft studio lighting, the whole body centered with empty margin on every side, "
              "isolated on a plain pure white background, no text, no shadow, no extra characters"
              + (f", {MODEST_TAIL}" if needs_hijab(character) else ""))
    for attempt in range(3):
        try:
            raw = pollinations_image(prompt, 768, 768)
            # أول محاولتين بنرفض الصورة المقصوصة، وآخر محاولة بنقبل أي حاجة سليمة
            cut = remove_white_background(Image.open(io.BytesIO(raw)), reject_edge=attempt < 2)
            if cut:
                cut.thumbnail((900, 900), Image.LANCZOS)
                return cut
            print("  الصورة مش مظبوطة - بجرب تاني")
        except ImageRateLimited:
            raise
        except Exception as e:
            print("  تعذر توليد الصورة:", e)
        time.sleep(3)
    return None


AGES = ("child", "teen", "adult", "elder")
AGE_GENDER_WORDS = {
    ("child", "male"): "little boy", ("child", "female"): "little girl",
    ("teen", "male"): "teenage boy", ("teen", "female"): "teenage girl",
    ("adult", "male"): "young man", ("adult", "female"): "young woman",
    ("elder", "male"): "old grandfather with a small mustache",
    ("elder", "female"): "old grandmother with round glasses",
}

# الشخصيات النسائية (مراهقة، كبيرة، كبيرة في السن) محجبة ولابسة هدوم محتشمة دايماً، من غير ما نعتمد على اللي Gemini كتبه
HIJAB_CLAUSE = ("wearing a neat hijab headscarf that fully covers all her hair and neck, and long loose modest clothes "
                "with long sleeves that cover her arms and legs completely")
MODEST_TAIL = "no visible hair, no bare arms, no bare legs, no tight or short clothes"
NOT_MODEST = re.compile(r"sleeveless|short sleeve|shorts|mini|swim|bikini|tank|strapless|crop|bare|tight|hair|ponytail|"
                        r"braid|curl|\bbun\b|wig|short skirt|low.?cut|backless|halter|above the knee", re.I)
HIJAB_COLORS = [(70, 130, 150), (120, 80, 140), (45, 65, 110), (195, 105, 125), (85, 140, 95), (205, 175, 125)]


def char_age(c):
    return c.get("age") if c.get("age") in AGES else "adult"


def needs_hijab(c):
    return c.get("name") != NARRATOR and c.get("gender") == "female" and char_age(c) != "child"


def hijab_color(c):
    h = int(hashlib.md5((c.get("name") or "").encode("utf-8")).hexdigest()[:4], 16)
    return HIJAB_COLORS[h % len(HIJAB_COLORS)]


LOOK_POOL = {   # لو Gemini ماكتبش لبس للشخصية، بنختار واحد ثابت من اسمها
    "child": ["wearing a yellow raincoat and a small backpack", "wearing a school uniform with a red bow tie",
              "wearing striped pajamas and holding a teddy bear", "wearing overalls and a baseball cap",
              "wearing a superhero cape made of a towel", "wearing a knitted sweater and a woolly hat"],
    "teen": ["wearing a hoodie and a backpack", "wearing a school uniform and carrying books",
             "wearing a sports jersey and sneakers", "wearing a denim jacket and headphones around the neck"],
    "adult": ["wearing a denim jacket and a scarf", "wearing a chef apron and a tall white hat",
              "wearing a detective hat and a brown trench coat", "wearing a neat suit and a tie",
              "wearing a sports tracksuit and a headband", "wearing a long coat and round sunglasses",
              "wearing a market vendor apron and a flat cap"],
    "elder": ["wearing a knitted cardigan and holding a walking cane", "wearing a traditional galabeya and a small turban",
              "wearing a bow tie and holding a pocket watch", "wearing a patterned shawl and small round glasses",
              "wearing a vest and holding a rolled newspaper"],
}
LOOK_POOL_MODEST = {   # للبنات والستات: كلهم محجبات وبكم طويل
    "teen": ["wearing a pastel hijab, a long cardigan and a long skirt, carrying a school bag",
             "wearing a navy hijab, a long loose hoodie and long pants",
             "wearing a white hijab and a long school uniform with long sleeves",
             "wearing a rose hijab and a long denim jacket over a long dress"],
    "adult": ["wearing a teal hijab, a long coat and a satchel bag", "wearing a plum hijab and a long loose dress with long sleeves",
              "wearing a cream hijab and a long chef apron over long sleeves",
              "wearing a navy hijab and a long doctor coat", "wearing a green hijab, a long cardigan and a long skirt",
              "wearing a mustard hijab and a long market vendor apron over a long dress"],
    "elder": ["wearing a soft grey hijab, a long knitted cardigan and a long skirt",
              "wearing a white hijab and a long patterned dress with long sleeves, holding a walking cane",
              "wearing a lilac hijab and a long shawl over a long dress, with small round glasses"],
}


def character_look(c):
    """لبس الشخصية بالإنجليزي (من Gemini أو من القايمة)، أو "" لو الميزة مقفولة أو دي شخصية الراوي."""
    if not UNIQUE_LOOKS or c.get("name") == NARRATOR:
        return ""
    modest = needs_hijab(c)
    look = re.sub(r"[^A-Za-z0-9 ,'\-]", "", str(c.get("look") or "")).strip()
    if modest and NOT_MODEST.search(look):
        look = ""   # وصف مش محتشم: نتجاهله ونختار لبس محتشم من القايمة
    if 5 <= len(look) <= 140:
        return look
    pool = (LOOK_POOL_MODEST if modest else LOOK_POOL)[char_age(c)]
    h = int(hashlib.md5((c.get("name") or "").encode("utf-8")).hexdigest()[:6], 16)
    return pool[h % len(pool)]


def character_key(c):
    """مفتاح الشخصية في المكتبة: نوع الفاكهة + النوع + السن + اللبس (أو الراوي)."""
    kind = fruit_kind(c)
    if kind == "round":
        return None   # فاكهة مش معروفة: منرسمهاش بالذكاء الاصطناعي، بتترسم بالكود
    if c.get("name") == NARRATOR:
        return f"char_{kind}_narrator"
    gender = "female" if c.get("gender") == "female" else "male"
    look = character_look(c)
    suffix = "_" + hashlib.md5(look.lower().encode("utf-8")).hexdigest()[:6] if look else ""
    # _hj: صور المحجبات في المكتبة منفصلة، عشان أي صورة قديمة من غير حجاب ماتتستخدمش تاني
    return f"char_{kind}_{gender}_{char_age(c)}{suffix}" + ("_hj" if needs_hijab(c) else "")


def character_prompt(c):
    kind = fruit_kind(c)
    if c.get("name") == NARRATOR:
        return f"a wise old cartoon {kind} storyteller wearing small glasses"
    gender = "female" if c.get("gender") == "female" else "male"
    look = character_look(c)
    text = (f"a cute cartoon {kind} character as a {AGE_GENDER_WORDS[(char_age(c), gender)]}, "
            f"{look or 'simple clothes'}")
    return text + (f", {HIJAB_CLAUSE}" if needs_hijab(c) else "")


def make_sprite(story, i, library, job):
    """يجيب الشخصية من المكتبة لو موجودة، ولو لأ يرسمها مرة واحدة ويضيفها للمكتبة."""
    c = story["characters"][i]
    c["art"] = "blob"
    key = character_key(c)
    if not key:
        return
    used = job.setdefault("used_keys", [])
    if key in used:       # شخصيتين بنفس الشكل في نفس المسلسل: التانية تاخد نسخة مختلفة
        key += "_b"
    used.append(key)
    if key in library:
        print(f"شخصية {c['name']}: من المكتبة ✓")
        c["sprite_ref"], c["art"] = library[key], "image"
        return
    if not USE_AI_IMAGES or job.get("limited"):
        return
    print(f"برسم شخصية {c['name']} (أول مرة)...")
    try:
        img = generate_ai_sprite(c)
    except ImageRateLimited as e:
        print("  ", e, "- هكمل المسلسل ده بالرسم بالكود")
        job["limited"] = True
        return
    if not img:
        return
    img.save(sprite_path(story, i))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    library[key] = put_blob(f"{key}.png", buf.getvalue(), f"مكتبة الشخصيات: {key}")
    c["sprite_ref"], c["art"] = library[key], "image"


def bg_path(story, index):
    folder = os.path.join(SPRITE_DIR, story_slug(story), "bg")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{index}.jpg")


def make_background(story, i, library, job):
    """يجيب المكان من المكتبة لو موجود، ولو لأ يرسمه مرة واحدة ويضيفه للمكتبة."""
    from PIL import Image
    loc = story_locations(story)[i]
    loc["art"] = "drawn"
    key = "bg_" + (BG_VERSION + "_" if BG_VERSION else "") + (loc.get("key") or "home")
    if key in library:
        print(f"مكان {loc.get('name', '')}: من المكتبة ✓")
        loc["bg_ref"], loc["art"] = library[key], "image"
        return
    if not USE_AI_IMAGES or job.get("limited"):
        return
    print(f"برسم مكان {loc.get('name', '')} (أول مرة)...")
    prompt = (f"{loc['image_prompt']}, cartoon background illustration, vertical composition, eye-level view, "
              "a wide empty floor or ground clearly visible across the lower third of the image "
              "with open space in the center for a character to stand on, "
              "empty scene, no characters, no people, no animals, no text, high quality 3D animated movie style, "
              "rich details, depth of field, warm cinematic lighting, vibrant colors")
    for attempt in range(2):
        try:
            img = Image.open(io.BytesIO(pollinations_image(prompt, 720, 1280))).convert("RGB")
            img.save(bg_path(story, i), "JPEG", quality=90)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=90)
            library[key] = put_blob(f"{key}.jpg", buf.getvalue(), f"مكتبة الأماكن: {key}")
            loc["bg_ref"], loc["art"] = library[key], "image"
            return
        except ImageRateLimited as e:
            print("  ", e, "- هكمل المسلسل ده بالرسم بالكود")
            job["limited"] = True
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
            get_blob_to(locs[i]["bg_ref"], path)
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


# ---------- شخصيات فواكه مرسومة بالكود (لو رسم الذكاء الاصطناعي فشل) ----------
FRUIT_KEYWORDS = [  # الترتيب مهم: pineapple قبل apple و grapefruit قبل grape
    ("pineapple", ["pineapple", "أناناس"]),
    ("orange", ["grapefruit", "orange", "tangerine", "mandarin", "برتقال", "يوسف"]),
    ("strawberry", ["strawberry", "فراول"]),
    ("watermelon", ["watermelon", "melon", "بطيخ", "شمام"]),
    ("lemon", ["lemon", "lime", "ليمون"]),
    ("apple", ["apple", "تفاح"]),
    ("tomato", ["tomato", "طماطم", "قوطة"]),
    ("pear", ["pear", "كمثر"]),
    ("banana", ["banana", "موز"]),
    ("grape", ["grape", "عنب"]),
    ("carrot", ["carrot", "جزر"]),
    ("eggplant", ["eggplant", "aubergine", "باذنجان", "بتنجان"]),
    ("mango", ["mango", "apricot", "مانج", "مشمش"]),
    ("peach", ["peach", "خوخ"]),
    ("cherry", ["cherry", "كرز", "كريز"]),
    ("kiwi", ["kiwi", "كيوي"]),
    ("coconut", ["coconut", "جوز الهند", "جوز هند"]),
    ("pomegranate", ["pomegranate", "رمان"]),
    ("avocado", ["avocado", "أفوكادو", "افوكادو"]),
    ("pumpkin", ["pumpkin", "squash", "قرع"]),
    ("corn", ["corn", "ذرة"]),
    ("cucumber", ["cucumber", "خيار"]),
    ("potato", ["potato", "بطاطس", "بطاطا"]),
]
FRUIT_KINDS = [k for k, _ in FRUIT_KEYWORDS]
FRUIT_COLORS = {
    "pineapple": (235, 180, 50), "orange": (250, 150, 30), "strawberry": (225, 45, 60),
    "watermelon": (60, 160, 70), "lemon": (250, 225, 60), "apple": (220, 40, 50),
    "tomato": (230, 60, 40), "pear": (180, 210, 80), "banana": (250, 220, 70),
    "grape": (130, 60, 150), "carrot": (245, 130, 30), "eggplant": (100, 40, 120),
    "mango": (250, 170, 60), "round": (230, 70, 90),
    "peach": (255, 175, 135), "cherry": (190, 25, 55), "kiwi": (125, 160, 55), "coconut": (140, 100, 70),
    "pomegranate": (190, 40, 60), "avocado": (110, 150, 60), "pumpkin": (240, 140, 40),
    "corn": (250, 210, 60), "cucumber": (80, 170, 80), "potato": (195, 155, 105),
}
# الأنواع الجديدة لو اترسمت بالكود (لو رسم الذكاء الاصطناعي فشل) بتستخدم أقرب شكل متاح بلونها هي
SHAPE_ALIAS = {"peach": "mango", "cherry": "tomato", "kiwi": "lemon", "coconut": "orange",
               "pomegranate": "tomato", "avocado": "pear", "pumpkin": "tomato", "corn": "eggplant",
               "cucumber": "eggplant", "potato": "lemon"}


def fruit_kind(character):
    """نوع الفاكهة: من الحقل fruit، أو من وصف الصورة واسم الشخصية."""
    kind = (character.get("fruit") or "").strip().lower()
    if kind in FRUIT_KINDS:
        return kind
    text = f"{character.get('fruit', '')} {character.get('image_prompt', '')} {character.get('name', '')}".lower()
    for kind, words in FRUIT_KEYWORDS:
        if any(w in text for w in words):
            return kind
    return "round"


def _shade(c, k):
    return tuple(max(0, min(255, int(v * k))) for v in c)


def _tint(c, k):
    return tuple(min(255, int(v + (255 - v) * k)) for v in c)


def _leaf(d, x, y, w, h, color=(70, 170, 80)):
    d.ellipse((x, y, x + w, y + h), fill=color)
    d.line((x + 8, y + h // 2, x + w - 8, y + h // 2), fill=_shade(color, 0.7), width=4)


def _stem(d, x0, y0, x1, y1):
    d.line((x0, y0, x1, y1), fill=(110, 70, 40), width=16)


def fruit_shape(kind, phase, d, body):
    """بيرسم الفاكهة على 3 مراحل:
    mask = شكل الجسم (يرجّع مكان الوش وحجمه)، texture = تفاصيل جوه الجسم، top = ورق وعيدان فوقه."""
    dark = _shade(body, 0.7)
    rnd = random.Random(kind)
    if kind == "strawberry":
        if phase == "mask":
            d.ellipse((40, 150, 600, 520), fill=255)
            d.polygon([(52, 380), (588, 380), (390, 690), (250, 690)], fill=255)
            d.ellipse((250, 620, 390, 720), fill=255)
            return 320, 390, 0.95
        if phase == "texture":
            for y in range(200, 700, 62):
                for x in range(70 + (y // 62 % 2) * 31, 600, 62):
                    if 150 < x < 490 and 290 < y < 520:   # منرسمش بذور على الوش
                        continue
                    d.ellipse((x - 7, y - 11, x + 7, y + 11), fill=(255, 225, 90))
        if phase == "top":
            for ang in range(-80, 81, 32):
                a = math.radians(ang - 90)
                x2, y2 = 320 + 150 * math.cos(a), 160 + 80 * math.sin(a)
                d.polygon([(290, 165), (350, 165), (x2, y2)], fill=(60, 160, 70))
            _stem(d, 320, 150, 330, 80)
    elif kind == "watermelon":
        if phase == "mask":
            d.ellipse((20, 110, 620, 720), fill=255)
            return 320, 410, 1.0
        if phase == "texture":
            for x0 in range(-20, 680, 95):
                pts = [(x0 + 22 * math.sin(y / 45) + dx, y) for dx in (0,) for y in range(100, 730, 10)]
                pts += [(x0 + 22 * math.sin(y / 45) + 38, y) for y in range(720, 90, -10)]
                d.polygon(pts, fill=_shade(body, 0.6))
        if phase == "top":
            _stem(d, 320, 120, 330, 70)
    elif kind == "lemon":
        if phase == "mask":
            d.ellipse((40, 190, 600, 650), fill=255)
            d.ellipse((5, 375, 100, 465), fill=255)
            d.ellipse((540, 375, 635, 465), fill=255)
            return 320, 410, 0.95
        if phase == "texture":
            for _ in range(70):
                x, y = rnd.randint(60, 580), rnd.randint(210, 630)
                d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=_shade(body, 0.92))
        if phase == "top":
            _leaf(d, 330, 150, 120, 55)
    elif kind == "apple":
        if phase == "mask":
            d.ellipse((50, 130, 370, 680), fill=255)
            d.ellipse((270, 130, 590, 680), fill=255)
            d.ellipse((80, 300, 560, 720), fill=255)
            return 320, 430, 1.0
        if phase == "top":
            _stem(d, 318, 175, 335, 70)
            _leaf(d, 345, 65, 130, 60)
    elif kind == "tomato":
        if phase == "mask":
            d.ellipse((25, 160, 615, 700), fill=255)
            return 320, 440, 1.0
        if phase == "top":
            pts = []
            for k in range(10):
                a = math.radians(k * 36 - 90)
                r = 150 if k % 2 == 0 else 45
                pts.append((320 + r * math.cos(a), 185 + r * 0.45 * math.sin(a)))
            d.polygon(pts, fill=(60, 150, 60))
            _stem(d, 320, 185, 325, 125)
    elif kind == "pear":
        if phase == "mask":
            d.ellipse((175, 100, 465, 400), fill=255)
            d.ellipse((60, 290, 580, 720), fill=255)
            return 320, 490, 0.9
        if phase == "top":
            _stem(d, 320, 115, 335, 45)
            _leaf(d, 345, 45, 110, 50)
    elif kind == "banana":
        cx = lambda t: 320 + 110 * math.sin(math.pi * t) - 55
        wd = lambda t: 40 + 150 * math.sin(math.pi * t) ** 0.7
        if phase == "mask":
            ts = [i / 40 for i in range(41)]
            pts = [(cx(t) - wd(t), 70 + 640 * t) for t in ts]
            pts += [(cx(t) + wd(t), 70 + 640 * t) for t in reversed(ts)]
            d.polygon(pts, fill=255)
            return int(cx(0.45)), 360, 0.8
        if phase == "texture":
            d.ellipse((cx(0) - 50, 40, cx(0) + 50, 110), fill=(110, 80, 40))
            d.ellipse((cx(1) - 50, 680, cx(1) + 50, 740), fill=(110, 80, 40))
            d.line([(cx(t) + wd(t) * 0.55, 70 + 640 * t) for t in [i / 20 for i in range(2, 19)]],
                   fill=_shade(body, 0.85), width=6)
    elif kind == "grape":
        circles = [(320, 200), (210, 300), (430, 300), (150, 420), (320, 410), (490, 420),
                   (220, 540), (420, 540), (320, 640)]
        if phase == "mask":
            for x, y in circles:
                d.ellipse((x - 100, y - 100, x + 100, y + 100), fill=255)
            return 320, 410, 0.9
        if phase == "texture":
            for x, y in circles:
                d.arc((x - 100, y - 100, x + 100, y + 100), 20, 160, fill=_shade(body, 0.7), width=8)
                d.ellipse((x - 60, y - 70, x - 25, y - 40), fill=_tint(body, 0.35))
        if phase == "top":
            _stem(d, 320, 110, 330, 40)
            _leaf(d, 340, 55, 140, 65)
    elif kind == "carrot":
        if phase == "mask":
            d.ellipse((80, 130, 560, 250), fill=255)
            d.polygon([(82, 190), (558, 190), (345, 720), (295, 720)], fill=255)
            return 320, 340, 0.85
        if phase == "texture":
            for y in range(260, 680, 70):
                half = int(240 * (720 - y) / 530)
                x = 320 + rnd.choice((-1, 1)) * rnd.randint(0, max(1, half // 2))
                d.line((x - 35, y, x + 35, y), fill=_shade(body, 0.8), width=6)
        if phase == "top":
            for dx, h in ((-70, 120), (0, 150), (70, 120)):
                d.ellipse((320 + dx - 28, 150 - h, 320 + dx + 28, 175), fill=(70, 170, 70))
    elif kind == "eggplant":
        if phase == "mask":
            d.ellipse((150, 160, 490, 560), fill=255)
            d.ellipse((90, 330, 550, 720), fill=255)
            return 320, 470, 0.85
        if phase == "texture":
            d.ellipse((170, 260, 240, 420), fill=_tint(body, 0.25))
        if phase == "top":
            pts = []
            for k in range(12):
                a = math.radians(k * 30 + 15)
                r = 130 if k % 2 == 0 else 50
                pts.append((320 + r * math.cos(a), 185 + r * 0.5 * math.sin(a)))
            d.polygon(pts, fill=(70, 140, 60))
            d.rectangle((300, 90, 340, 190), fill=(70, 140, 60))
    elif kind == "pineapple":
        if phase == "mask":
            d.ellipse((90, 220, 550, 720), fill=255)
            return 320, 470, 0.85
        if phase == "texture":
            for k in range(-8, 9):
                d.line((90 + k * 60, 220, 90 + k * 60 + 500, 720), fill=_shade(body, 0.75), width=5)
                d.line((550 - k * 60, 220, 550 - k * 60 - 500, 720), fill=_shade(body, 0.75), width=5)
        if phase == "top":
            for ang, ln in ((-50, 150), (-25, 190), (0, 210), (25, 190), (50, 150)):
                a = math.radians(ang - 90)
                tip = (320 + ln * math.cos(a), 235 + ln * math.sin(a))
                d.polygon([(295, 240), (345, 240), tip], fill=(60, 150, 60))
    elif kind in ("orange", "mango"):
        if phase == "mask":
            if kind == "mango":
                d.ellipse((90, 90, 560, 720), fill=255)
                d.ellipse((60, 260, 520, 700), fill=255)
            else:
                d.ellipse((50, 110, 590, 690), fill=255)
            return 320, 410, 1.0
        if phase == "texture":
            if kind == "orange":
                for _ in range(110):
                    x, y = rnd.randint(70, 570), rnd.randint(130, 670)
                    d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=_shade(body, 0.9))
            else:
                d.ellipse((330, 150, 560, 420), fill=(240, 90, 70))   # حتة حمرا في المانجا
        if phase == "top":
            _stem(d, 320, 125, 325, 80)
            _leaf(d, 330, 70, 120, 55)
    else:  # round
        if phase == "mask":
            d.ellipse((50, 100, 590, 690), fill=255)
            return 320, 400, 1.0
        if phase == "top":
            _leaf(d, 250, 30, 140, 90, (60, 160, 70))
            _leaf(d, 300, 20, 120, 70, (85, 195, 95))
    return None


SS = 2   # بنرسم الشخصية بضعف الحجم وبعدين نصغّرها، عشان الحواف تبقى ناعمة


class ScaledDraw:
    """غلاف لـ ImageDraw بيضرب كل الإحداثيات والسُمك في رقم ثابت."""
    def __init__(self, draw, k):
        self.d, self.k = draw, k

    def _p(self, xy):
        if isinstance(xy[0], (tuple, list)):
            return [(x * self.k, y * self.k) for x, y in xy]
        return [v * self.k for v in xy]

    def _kw(self, kw):
        if "width" in kw:
            kw["width"] = max(1, int(kw["width"] * self.k))
        return kw

    def ellipse(self, xy, **kw):
        self.d.ellipse(self._p(xy), **self._kw(kw))

    def rectangle(self, xy, **kw):
        self.d.rectangle(self._p(xy), **self._kw(kw))

    def polygon(self, xy, **kw):
        self.d.polygon(self._p(xy), **self._kw(kw))

    def line(self, xy, **kw):
        self.d.line(self._p(xy), **self._kw(kw))

    def arc(self, xy, start, end, **kw):
        self.d.arc(self._p(xy), start, end, **self._kw(kw))

    def chord(self, xy, start, end, **kw):
        self.d.chord(self._p(xy), start, end, **self._kw(kw))


def _shaded_layer(size, body, box):
    """لون الجسم بتظليل: فاتح في النص وأغمق ناحية الأطراف."""
    from PIL import Image, ImageDraw, ImageFilter
    l, t, r, b = box
    g = Image.new("L", size, 0)
    gd = ImageDraw.Draw(g)
    cx, cy = l + (r - l) * 0.42, t + (b - t) * 0.40
    R = max(r - l, b - t) * 0.72
    steps = 24
    for i in range(steps):
        rad = R * (1 - i / steps)
        gd.ellipse((cx - rad, cy - rad * 1.1, cx + rad, cy + rad * 1.1),
                   fill=min(255, int(255 * i / (steps * 0.5))))
    g = g.filter(ImageFilter.GaussianBlur(10 * SS))
    return Image.composite(Image.new("RGBA", size, body + (255,)),
                           Image.new("RGBA", size, _shade(body, 0.66) + (255,)), g)


def build_fruit_body(color, kind, hijab=None):
    """جسم الشخصية من غير الوش (بيترسم مرة واحدة): ظل، إطار، لمعة، خدود، إيدين ورجلين."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    size = (640 * SS, 840 * SS)
    body = hex_rgb(color) if color else FRUIT_COLORS.get(kind, FRUIT_COLORS["round"])
    limb = _shade(body, 0.55)

    shape = SHAPE_ALIAS.get(kind, kind)
    mask = Image.new("L", size, 0)
    fx, fy, s = fruit_shape(shape, "mask", ScaledDraw(ImageDraw.Draw(mask), SS), body)
    box2 = mask.getbbox()
    l, t, r, b = [v / SS for v in box2]

    img = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ScaledDraw(ImageDraw.Draw(img), SS)
    # إيدين (بجوانتي أبيض كرتون) ورجلين بجزمة - ورا الجسم
    for side in (-1, 1):
        sx, sy = (l + 18 if side < 0 else r - 18), fy + 30
        hx = min(610, max(30, sx + side * 70))   # الإيد ماتخرجش برة الصورة
        hy = sy + (85 if abs(hx - sx) > 45 else 120)
        d.line((sx, sy, hx, hy), fill=limb, width=20)
        d.ellipse((hx - 26, hy - 26, hx + 26, hy + 26), fill=(250, 250, 250), outline=(70, 60, 60), width=3)
        x = 320 + side * 75
        d.line((x, b - 30, x, b + 30), fill=limb, width=18)
        sx2 = x + side * 12
        d.ellipse((sx2 - 50, b + 18, sx2 + 50, b + 62), fill=(75, 45, 35))
        d.ellipse((sx2 - 30, b + 23, sx2 + 2, b + 36), fill=(125, 90, 70))
    # إطار غامق ناعم حوالين الجسم
    outline = mask.filter(ImageFilter.GaussianBlur(6 * SS)).point(lambda v: 255 if v > 10 else 0)
    img.paste(Image.new("RGBA", size, _shade(body, 0.45) + (255,)), (0, 0), outline)
    # الجسم بالتظليل + تفاصيل الفاكهة + لمعة
    layer = _shaded_layer(size, body, box2)
    fruit_shape(shape, "texture", ScaledDraw(ImageDraw.Draw(layer), SS), body)
    hl = Image.new("L", size, 0)
    w0, h0 = r - l, b - t
    ImageDraw.Draw(hl).ellipse([v * SS for v in (l + w0 * 0.14, t + h0 * 0.08, l + w0 * 0.40, t + h0 * 0.26)], fill=170)
    hl = hl.filter(ImageFilter.GaussianBlur(9 * SS))
    layer = Image.composite(Image.new("RGBA", size, (255, 255, 255, 255)), layer, hl)
    img.paste(layer, (0, 0), mask)
    # خدود وردي ناعمة
    blush = Image.new("RGBA", size, (255, 110, 130, 0))
    bd = ScaledDraw(ImageDraw.Draw(blush), SS)
    for side in (-1, 1):
        cx, cy = fx + side * 160 * s, fy + 70 * s
        bd.ellipse((cx - 38 * s, cy - 22 * s, cx + 38 * s, cy + 22 * s), fill=(255, 110, 130, 140))
    img = Image.alpha_composite(img, blush.filter(ImageFilter.GaussianBlur(5 * SS)))
    if hijab:   # حجاب بسيط حوالين الوش ونازل تحت الدقن (للشخصيات النسائية لما الرسم بالكود)
        opening = (fx - 168 * s, fy - 148 * s, fx + 168 * s, fy + 128 * s)
        scarf = Image.new("L", size, 0)
        sdw = ScaledDraw(ImageDraw.Draw(scarf), SS)
        sdw.ellipse((fx - 212 * s, fy - 205 * s, fx + 212 * s, fy + 190 * s), fill=255)         # الإطار حوالين الوش
        sdw.polygon([(fx - 200 * s, fy + 60 * s), (fx + 200 * s, fy + 60 * s),
                     (fx + 120 * s, fy + 270 * s), (fx - 120 * s, fy + 270 * s)], fill=255)      # الجزء النازل تحت الدقن
        sdw.ellipse(opening, fill=0)
        img.paste(Image.new("RGBA", size, tuple(hijab) + (255,)), (0, 0), ImageChops.multiply(scarf, mask))
        ring = Image.new("L", size, 0)
        ScaledDraw(ImageDraw.Draw(ring), SS).ellipse(opening, outline=255, width=7)
        img.paste(Image.new("RGBA", size, _shade(tuple(hijab), 0.6) + (255,)), (0, 0), ImageChops.multiply(ring, mask))
    # ورق وعيدان فوق الجسم
    fruit_shape(shape, "top", ScaledDraw(ImageDraw.Draw(img), SS), body)
    return img, (fx, fy, s)


# (رفع الحاجب الداخلي، رفع الحاجب الخارجي) - رقم سالب = لفوق
BROWS = {"normal": (0, -4), "angry": (22, -10), "sad": (-16, 8), "scared": (-18, 4),
         "shocked": (-24, -24), "excited": (-14, -14), "whisper": (4, 0)}


def draw_face(d, fx, fy, s, mouth, blink, emotion="normal"):
    """عيون بلمعة، حواجب وبق بيتغيروا حسب الإحساس، والبق بيفتح مع الكلام."""
    S = lambda v: v * s
    wide = emotion in ("shocked", "scared")
    ink, lip = (45, 30, 30), (110, 22, 40)
    for side in (-1, 1):
        ex, ey = fx + side * S(100), fy - S(50)
        rw, rh = S(46) * (1.12 if wide else 1), S(54) * (1.12 if wide else 1)
        if blink:
            d.arc((ex - rw, ey - rh * 0.5, ex + rw, ey + rh * 0.5), 15, 165, fill=ink, width=S(8))
        else:
            d.ellipse((ex - rw, ey - rh, ex + rw, ey + rh), fill=(255, 255, 255), outline=ink, width=S(4))
            ir = S(27) * (0.8 if wide else 1)
            ix, iy = ex - side * S(5), ey + S(8)
            d.ellipse((ix - ir, iy - ir, ix + ir, iy + ir), fill=(100, 62, 35))
            pr = ir * 0.58
            d.ellipse((ix - pr, iy - pr, ix + pr, iy + pr), fill=(18, 12, 12))
            d.ellipse((ix - ir * 0.6, iy - ir * 0.75, ix - ir * 0.05, iy - ir * 0.2), fill=(255, 255, 255))
            d.ellipse((ix + ir * 0.25, iy + ir * 0.25, ix + ir * 0.52, iy + ir * 0.52), fill=(255, 255, 255))
        # الحواجب
        din, dout = BROWS.get(emotion, BROWS["normal"])
        base = ey - rh - S(16)
        inner, outer = (ex - side * S(36), base + S(din)), (ex + side * S(36), base + S(dout))
        d.line((outer[0], outer[1], inner[0], inner[1]), fill=ink, width=S(10))
        for px, py in (inner, outer):
            d.ellipse((px - S(5), py - S(5), px + S(5), py + S(5)), fill=ink)

    # البق
    mx, my, mw = fx, fy + S(88), S(58)
    if mouth < 0.12:
        if emotion in ("sad", "scared"):
            d.arc((mx - mw * 0.7, my + S(8), mx + mw * 0.7, my + S(48)), 200, 340, fill=lip, width=S(8))
        elif emotion == "shocked":
            d.ellipse((mx - S(18), my, mx + S(18), my + S(30)), fill=lip)
        elif emotion == "angry":
            d.line((mx - mw * 0.6, my + S(20), mx + mw * 0.6, my + S(12)), fill=lip, width=S(8))
        else:
            d.arc((mx - mw * 0.7, my - S(22), mx + mw * 0.7, my + S(28)), 20, 160, fill=lip, width=S(8))
        return
    oh = S(18 + 85 * mouth)
    if emotion in ("sad", "scared", "angry", "whisper"):
        d.ellipse((mx - mw * 0.75, my, mx + mw * 0.75, my + oh), fill=lip)
        d.ellipse((mx - mw * 0.4, my + oh * 0.55, mx + mw * 0.4, my + oh * 0.95), fill=(235, 100, 115))
    elif emotion == "shocked":
        d.ellipse((mx - mw * 0.55, my - S(5), mx + mw * 0.55, my + oh + S(10)), fill=lip)
    else:   # بق مبتسم مفتوح بسنان
        top = my - oh * 0.5
        d.chord((mx - mw, top, mx + mw, my + oh), 0, 180, fill=lip)
        cy = (top + my + oh) / 2
        d.chord((mx - mw * 0.8, cy - S(6), mx + mw * 0.8, cy + S(22)), 0, 180, fill=(255, 255, 255))
        d.ellipse((mx - mw * 0.45, my + oh * 0.55, mx + mw * 0.45, my + oh * 0.97), fill=(235, 100, 115))


def draw_face2(d, fx, fy, s, mouth, shape, lid, gaze, brow, emotion, lid_col):
    """وش بحركة أغنى: lid (0 مفتوحة، 1 نص مقفولة، 2 مقفولة)، gaze (-1/0/1 اتجاه النظر)،
    brow (0/1 رفع الحواجب)، shape (aa/ee/oo شكل البق مع الصوت)."""
    S = lambda v: v * s
    wide = emotion in ("shocked", "scared")
    ink, lip = (45, 30, 30), (110, 22, 40)
    for side in (-1, 1):
        ex, ey = fx + side * S(100), fy - S(50)
        k = 1.12 if wide else 1
        rw, rh = S(46) * k, S(54) * k
        if lid >= 2:
            d.arc((ex - rw, ey - rh * 0.5, ex + rw, ey + rh * 0.5), 15, 165, fill=ink, width=S(8))
        else:
            d.ellipse((ex - rw, ey - rh, ex + rw, ey + rh), fill=(255, 255, 255), outline=ink, width=S(4))
            ir = S(27) * (0.8 if wide else 1)
            ix, iy = ex - side * S(5) + gaze * S(11), ey + S(8)
            d.ellipse((ix - ir, iy - ir, ix + ir, iy + ir), fill=(100, 62, 35))
            pr = ir * 0.58
            d.ellipse((ix - pr, iy - pr, ix + pr, iy + pr), fill=(18, 12, 12))
            d.ellipse((ix - ir * 0.6, iy - ir * 0.75, ix - ir * 0.05, iy - ir * 0.2), fill=(255, 255, 255))
            d.ellipse((ix + ir * 0.25, iy + ir * 0.25, ix + ir * 0.52, iy + ir * 0.52), fill=(255, 255, 255))
            if lid == 1:   # جفن نازل: نص العين متغطي
                d.chord((ex - rw, ey - rh, ex + rw, ey + rh), 180, 360, fill=lid_col)
                d.line((ex - rw, ey, ex + rw, ey), fill=ink, width=S(7))
        din, dout = BROWS.get(emotion, BROWS["normal"])
        base = ey - rh - S(16) - S(15) * brow
        inner, outer = (ex - side * S(36), base + S(din)), (ex + side * S(36), base + S(dout))
        d.line((outer[0], outer[1], inner[0], inner[1]), fill=ink, width=S(10))
        for px, py in (inner, outer):
            d.ellipse((px - S(5), py - S(5), px + S(5), py + S(5)), fill=ink)

    mx, my, mw = fx, fy + S(88), S(58)
    if mouth < 0.12:
        if emotion in ("sad", "scared"):
            d.arc((mx - mw * 0.7, my + S(8), mx + mw * 0.7, my + S(48)), 200, 340, fill=lip, width=S(8))
        elif emotion == "shocked":
            d.ellipse((mx - S(18), my, mx + S(18), my + S(30)), fill=lip)
        elif emotion == "angry":
            d.line((mx - mw * 0.6, my + S(20), mx + mw * 0.6, my + S(12)), fill=lip, width=S(8))
        else:
            d.arc((mx - mw * 0.7, my - S(22), mx + mw * 0.7, my + S(28)), 20, 160, fill=lip, width=S(8))
        return
    if shape == "oo":      # بق مدوّر صغير (و، أو)
        r = S(15 + 22 * mouth)
        d.ellipse((mx - r, my - r * 0.1, mx + r, my + r * 1.6), fill=lip)
        d.ellipse((mx - r * 0.5, my + r * 0.7, mx + r * 0.5, my + r * 1.4), fill=(235, 100, 115))
        return
    if shape == "ee":      # بق عريض وسنان (ي، س)
        ww, hh = mw * 1.2, S(16 + 38 * mouth)
        d.ellipse((mx - ww, my - hh * 0.2, mx + ww, my + hh), fill=lip)
        d.chord((mx - ww * 0.88, my - hh * 0.12, mx + ww * 0.88, my + hh * 0.62), 180, 360, fill=(255, 255, 255))
        return
    oh = S(18 + 85 * mouth)   # aa: بق مفتوح طولي
    if emotion in ("sad", "scared", "angry", "whisper"):
        d.ellipse((mx - mw * 0.75, my, mx + mw * 0.75, my + oh), fill=lip)
        d.ellipse((mx - mw * 0.4, my + oh * 0.55, mx + mw * 0.4, my + oh * 0.95), fill=(235, 100, 115))
    elif emotion == "shocked":
        d.ellipse((mx - mw * 0.55, my - S(5), mx + mw * 0.55, my + oh + S(10)), fill=lip)
    else:
        top = my - oh * 0.5
        d.chord((mx - mw, top, mx + mw, my + oh), 0, 180, fill=lip)
        cy = (top + my + oh) / 2
        d.chord((mx - mw * 0.8, cy - S(6), mx + mw * 0.8, cy + S(22)), 0, 180, fill=(255, 255, 255))
        d.ellipse((mx - mw * 0.45, my + oh * 0.55, mx + mw * 0.45, my + oh * 0.97), fill=(235, 100, 115))


def draw_blob(color, mouth, blink, kind="round", emotion="normal"):
    """شخصية كاملة بالحجم العادي (للتجربة والمعاينة)."""
    from PIL import Image, ImageDraw
    img, (fx, fy, s) = build_fruit_body(color, kind)
    draw_face(ScaledDraw(ImageDraw.Draw(img), SS), fx, fy, s, mouth, blink, emotion)
    return img.resize((img.width // SS, img.height // SS), Image.LANCZOS)


class Sprite:
    def __init__(self, image=None, color=None, kind="round", hijab=None, max_w=None, max_h=None):
        from PIL import Image
        max_w, max_h = max_w or SPRITE_MAX_W, max_h or SPRITE_MAX_H
        self.color, self.cache, self.kind = color, {}, kind
        self.acts, self._small, self._geo = {}, None, None
        self.body = self.face = None
        if image is not None:
            fw, fh = image.size
        else:
            self.body, self.face = build_fruit_body(color, kind, hijab)
            bb = self.body.getbbox()
            if bb:   # نقص الفراغ اللي تحت الجزمة عشان الشخصية تلمس الأرض فعلاً
                self.body = self.body.crop((0, 0, self.body.width, bb[3]))
            fw, fh = self.body.width // SS, self.body.height // SS
        scale = min(max_w / fw, max_h / fh) * RENDER_SCALE
        self.w, self.h = max(1, int(fw * scale)), max(1, int(fh * scale))
        self.image = image.resize((self.w, self.h), Image.LANCZOS) if image is not None else None

    def get(self, mouth_level, blink, emotion="normal"):
        from PIL import Image, ImageDraw
        if self.image is not None:
            return self.image
        key = (mouth_level, blink, emotion)
        if key not in self.cache:
            img = self.body.copy()
            fx, fy, s = self.face
            draw_face(ScaledDraw(ImageDraw.Draw(img), SS), fx, fy, s, mouth_level / 4, blink, emotion)
            self.cache[key] = img.resize((self.w, self.h), Image.LANCZOS)
        return self.cache[key]
    def act(self, mouth, shape, lid, gaze, brow, emotion):
        """نفس get بس بوش أغنى. بنركّب طبقة الوش الصغيرة على الجسم، وبنخزّن طبقات الوش بس (رامات قليلة)."""
        if self.image is not None:
            return self.image
        from PIL import Image, ImageDraw
        if self._small is None:
            fx, fy, s = self.face
            bw, bh = self.body.width // SS, self.body.height // SS
            x0, y0 = max(0, int(fx - 190 * s)), max(0, int(fy - 205 * s))
            x1, y1 = min(bw, int(fx + 190 * s)), min(bh, int(fy + 235 * s))
            f = self.w / self.body.width
            px, py = int(x0 * SS * f), int(y0 * SS * f)
            pw, ph = max(1, min(self.w - px, round((x1 - x0) * SS * f))), max(1, min(self.h - py, round((y1 - y0) * SS * f)))
            self._small = self.body.resize((self.w, self.h), Image.LANCZOS)
            body_rgb = hex_rgb(self.color) if self.color else FRUIT_COLORS.get(self.kind, FRUIT_COLORS["round"])
            self._geo = (x0, y0, x1, y1, px, py, pw, ph, _shade(body_rgb, 0.8))
        x0, y0, x1, y1, px, py, pw, ph, lid_col = self._geo
        key = (mouth, shape if mouth else "aa", lid, gaze, brow, emotion)
        face = self.acts.get(key)
        if face is None:
            fx, fy, s = self.face
            layer = Image.new("RGBA", ((x1 - x0) * SS, (y1 - y0) * SS), (0, 0, 0, 0))
            draw_face2(ScaledDraw(ImageDraw.Draw(layer), SS), fx - x0, fy - y0, s, mouth / 4, shape, lid, gaze, brow,
                       emotion, lid_col)
            face = layer.resize((pw, ph), Image.LANCZOS)
            if len(self.acts) >= 60:
                self.acts.pop(next(iter(self.acts)))
            self.acts[key] = face
        out = self._small.copy()
        out.alpha_composite(face, (px, py))
        return out


def load_sprite(story, name, max_w=None, max_h=None):
    """يحمّل شخصية واحدة بالحجم المناسب لتخطيط المشهد."""
    from PIL import Image
    idx, c = next(((i, c) for i, c in enumerate(story["characters"]) if c["name"] == name),
                  (len(story["characters"]) - 1, story["characters"][-1]))
    image = None
    if c.get("art") == "image":
        ref = c.get("sprite_ref") or ({"tg": c["sprite_file_id"]} if c.get("sprite_file_id") else None)
        path = sprite_path(story, idx)
        try:
            if not os.path.exists(path) and ref:
                get_blob_to(ref, path)
            if os.path.exists(path):
                image = clean_cutout(Image.open(path).convert("RGBA"))
        except Exception as e:
            print("تعذر تحميل صورة", c["name"], e)
    return Sprite(image=image, color=c.get("color"), kind=fruit_kind(c),
                  hijab=hijab_color(c) if needs_hijab(c) else None, max_w=max_w, max_h=max_h)


# ---------- الإكسسوارات وتخطيط الكادر (كله بالكود: مفيش صور ولا توكن إضافي) ----------
MAX_ON_SCREEN = 3
PROP_NAMES = {"phone": "تلفون", "letter": "رسالة", "key": "مفتاح", "chest": "صندوق كنز", "map": "خريطة",
              "magnifier": "عدسة تحقيق", "trophy": "كأس", "book": "كتاب أو دفتر", "photo": "صورة",
              "cake": "تورتة (لعيد ميلاد أو احتفال بس)", "crown": "تاج", "moneybag": "كيس فلوس",
              "box": "علبة أو كرتونة أو طرد", "juice": "علبة عصير", "icecream": "آيس كريم"}
_prop_cache = {}


# ---------- إكسسوارات إضافية (كلها مرسومة بالكود) ----------
PROP_NAMES.update({
    "plane": "ورقة مطوية على شكل طيارة (طيارة ورق بتترمي باليد)", "kite": "طيارة ورق بخيط بتطير في الهوا",
    "fridge": "تلاجة", "washer": "غسالة", "oven": "بوتجاز أو فرن", "fan": "مروحة", "tv": "تلفزيون",
    "laptop": "لابتوب أو كمبيوتر", "radio": "راديو", "camera": "كاميرا", "headphones": "سماعات",
    "alarm": "منبه", "bulb": "لمبة", "flashlight": "كشاف", "umbrella": "شمسية أو مظلة",
    "backpack": "شنطة مدرسة أو شنطة ضهر", "suitcase": "شنطة سفر", "wallet": "محفظة", "cash": "فلوس ورق",
    "card": "كارت بنك", "calendar": "نتيجة أو تقويم", "pen": "قلم", "glasses": "نضارة", "hat": "كاب أو طاقية",
    "shoe": "جزمة أو كوتشي", "cup": "فنجان قهوة أو كوباية شاي", "teapot": "براد شاي", "bottle": "زجاجة مياه",
    "pot": "حلة", "pan": "طاسة", "pizza": "بيتزا", "burger": "ساندوتش أو برجر", "apple": "تفاحة",
    "donut": "دونات", "egg": "بيضة", "balloon": "بالونة", "gift": "هدية", "flower": "وردة",
    "teddy": "دبدوب", "guitar": "جيتار", "ball": "كورة", "bicycle": "عجلة أو دراجة", "car": "عربية",
    "rocket": "صاروخ", "ring": "خاتم", "gem": "جوهرة أو ألماس", "scissors": "مقص", "hammer": "شاكوش",
    "ladder": "سلم", "broom": "مقشة", "bucket": "جردل", "mirror": "مراية", "lock": "قفل",
    "chair": "كرسي", "shield": "درع",
})


def _poly(d, pts, fill, ink=(45, 30, 30), w=6):
    d.polygon(pts, fill=fill)
    d.line(list(pts) + [pts[0]], fill=ink, width=w, joint="curve")


def _rot(pts, ang, c):
    ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    return [(c[0] + (x - c[0]) * ca - (y - c[1]) * sa, c[1] + (x - c[0]) * sa + (y - c[1]) * ca) for x, y in pts]


def _xp_plane(d):
    _poly(d, [(35, 215), (365, 65), (215, 255)], (250, 250, 252))
    _poly(d, [(215, 255), (365, 65), (245, 345)], (212, 220, 235))
    d.line((35, 215, 215, 255), fill=(45, 30, 30), width=6)
    d.line((215, 255, 190, 300), fill=(150, 160, 185), width=5)


def _xp_kite(d):
    ink = (45, 30, 30)
    pts = [(200, 20), (325, 140), (200, 290), (75, 140)]
    _poly(d, [(200, 20), (325, 140), (200, 140)], (235, 70, 70))
    _poly(d, [(200, 140), (325, 140), (200, 290)], (250, 205, 70))
    _poly(d, [(75, 140), (200, 140), (200, 290)], (70, 150, 235))
    _poly(d, [(200, 20), (200, 140), (75, 140)], (110, 200, 110))
    d.line(pts + [pts[0]], fill=ink, width=7, joint="curve")
    d.line((200, 290, 160, 330, 215, 355, 170, 392), fill=ink, width=5, joint="curve")
    for x, y, c in ((160, 330, (235, 70, 70)), (215, 355, (70, 150, 235))):
        _poly(d, [(x - 18, y - 12), (x + 18, y - 12), (x, y + 14)], c, w=4)


def _xp_fridge(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((105, 20, 295, 385), 20, fill=(222, 234, 246), outline=ink, width=8)
    d.line((105, 140, 295, 140), fill=ink, width=7)
    d.rounded_rectangle((262, 55, 276, 115), 6, fill=(150, 160, 180), outline=ink, width=3)
    d.rounded_rectangle((262, 165, 276, 270), 6, fill=(150, 160, 180), outline=ink, width=3)
    for (x, y), c in zip(((135, 185), (160, 230), (130, 270)), ((235, 80, 80), (250, 200, 70), (80, 160, 235))):
        d.rectangle((x, y, x + 24, y + 24), fill=c, outline=ink, width=3)


def _xp_washer(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((55, 30, 345, 380), 22, fill=(238, 242, 248), outline=ink, width=8)
    d.line((55, 105, 345, 105), fill=ink, width=6)
    d.ellipse((80, 52, 118, 90), fill=(235, 80, 80), outline=ink, width=4)
    d.rectangle((150, 60, 250, 85), fill=(120, 200, 255), outline=ink, width=4)
    d.ellipse((275, 55, 315, 95), fill=(200, 205, 215), outline=ink, width=4)
    d.ellipse((90, 130, 310, 350), fill=(160, 170, 190), outline=ink, width=9)
    d.ellipse((115, 155, 285, 325), fill=(110, 190, 240), outline=ink, width=6)
    d.arc((140, 180, 250, 290), 200, 290, fill=(230, 245, 255), width=10)
    d.chord((125, 235, 275, 315), 0, 180, fill=(70, 150, 220))


def _xp_oven(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((45, 50, 355, 365), 16, fill=(230, 232, 238), outline=ink, width=8)
    d.rectangle((45, 50, 355, 105), fill=(70, 72, 85), outline=ink, width=6)
    for cx in (110, 170, 230, 290):
        d.ellipse((cx - 20, 62, cx + 20, 92), fill=(35, 35, 45), outline=(150, 150, 160), width=4)
    for cx in (100, 160, 240, 300):
        d.ellipse((cx - 12, 120, cx + 12, 144), fill=(160, 165, 180), outline=ink, width=3)
    d.rectangle((75, 165, 325, 345), fill=(60, 62, 80), outline=ink, width=6)
    d.rectangle((95, 195, 305, 325), fill=(255, 190, 80), outline=ink, width=5)
    d.rectangle((95, 172, 305, 184), fill=(200, 205, 215), outline=ink, width=3)


def _xp_fan(d):
    ink = (45, 30, 30)
    c = (200, 165)
    d.ellipse((70, 35, 330, 295), fill=(225, 240, 250), outline=(120, 130, 150), width=10)
    for ang in (0, 120, 240):
        _poly(d, _rot([(200, 165), (170, 70), (200, 45), (235, 70)], ang, c), (90, 170, 235), w=4)
    d.ellipse((180, 145, 220, 185), fill=(240, 200, 70), outline=ink, width=5)
    d.rectangle((185, 295, 215, 345), fill=(120, 130, 150), outline=ink, width=4)
    d.ellipse((105, 335, 295, 380), fill=(120, 130, 150), outline=ink, width=5)


def _xp_tv(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((35, 65, 365, 300), 18, fill=(60, 62, 75), outline=ink, width=8)
    d.rounded_rectangle((55, 85, 345, 280), 8, fill=(110, 195, 245))
    d.polygon([(75, 100), (170, 100), (75, 200)], fill=(190, 230, 255))
    d.polygon([(185, 150), (185, 215), (240, 182)], fill=(255, 255, 255))
    d.line((160, 300, 130, 365), fill=ink, width=10)
    d.line((240, 300, 270, 365), fill=ink, width=10)
    d.line((100, 365, 300, 365), fill=ink, width=10)


def _xp_laptop(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((75, 60, 325, 245), 12, fill=(60, 62, 75), outline=ink, width=8)
    d.rectangle((92, 78, 308, 228), fill=(120, 200, 250))
    d.polygon([(100, 90), (190, 90), (100, 170)], fill=(200, 235, 255))
    _poly(d, [(30, 255), (370, 255), (340, 320), (60, 320)], (200, 205, 215))
    d.rectangle((150, 285, 250, 302), fill=(160, 165, 180), outline=ink, width=3)


def _xp_radio(d):
    ink = (45, 30, 30)
    d.line((300, 110, 345, 20), fill=ink, width=7)
    d.rounded_rectangle((35, 105, 365, 335), 22, fill=(190, 120, 60), outline=ink, width=8)
    d.ellipse((60, 135, 205, 280), fill=(90, 55, 30), outline=ink, width=6)
    for x in range(88, 190, 24):
        d.line((x, 150, x, 265), fill=(150, 100, 60), width=4)
    d.rectangle((225, 140, 340, 185), fill=(250, 235, 180), outline=ink, width=5)
    d.line((250, 145, 250, 180), fill=(210, 50, 50), width=5)
    d.ellipse((225, 215, 275, 265), fill=(235, 220, 190), outline=ink, width=5)
    d.ellipse((290, 215, 340, 265), fill=(235, 220, 190), outline=ink, width=5)


def _xp_camera(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((130, 70, 240, 130), 10, fill=(70, 72, 85), outline=ink, width=6)
    d.rounded_rectangle((40, 110, 360, 330), 28, fill=(90, 95, 115), outline=ink, width=8)
    d.rectangle((60, 135, 120, 165), fill=(255, 245, 190), outline=ink, width=4)
    d.ellipse((115, 140, 285, 310), fill=(40, 42, 55), outline=ink, width=7)
    d.ellipse((140, 165, 260, 285), fill=(70, 130, 215), outline=(190, 195, 210), width=6)
    d.ellipse((175, 200, 225, 250), fill=(30, 50, 100))
    d.ellipse((150, 175, 180, 200), fill=(210, 235, 255))
    d.ellipse((295, 135, 330, 165), fill=(235, 80, 80), outline=ink, width=4)


def _xp_headphones(d):
    ink = (45, 30, 30)
    d.arc((75, 40, 325, 340), 180, 360, fill=ink, width=34)
    d.arc((85, 50, 315, 330), 180, 360, fill=(90, 95, 115), width=18)
    for x0 in (50, 275):
        d.rounded_rectangle((x0, 190, x0 + 75, 330), 26, fill=(230, 70, 80), outline=ink, width=7)
        d.rounded_rectangle((x0 + 12, 210, x0 + 63, 310), 18, fill=(255, 150, 155))


def _xp_alarm(d):
    ink = (45, 30, 30)
    for x in (85, 235):
        d.ellipse((x, 40, x + 85, 125), fill=(245, 200, 60), outline=ink, width=6)
    d.line((140, 330, 105, 385), fill=ink, width=12)
    d.line((260, 330, 295, 385), fill=ink, width=12)
    d.ellipse((60, 70, 340, 350), fill=(225, 70, 70), outline=ink, width=8)
    d.ellipse((92, 102, 308, 318), fill=(255, 252, 240), outline=ink, width=6)
    for x1, y1, x2, y2 in ((200, 118, 200, 140), (200, 282, 200, 302), (108, 210, 130, 210), (270, 210, 292, 210)):
        d.line((x1, y1, x2, y2), fill=ink, width=6)
    d.line((200, 210, 200, 148), fill=ink, width=9)
    d.line((200, 210, 252, 232), fill=(225, 70, 70), width=9)
    d.ellipse((190, 200, 210, 220), fill=ink)


def _xp_bulb(d):
    ink = (45, 30, 30)
    d.ellipse((95, 25, 305, 235), fill=(255, 235, 110), outline=ink, width=8)
    d.polygon([(150, 205), (250, 205), (235, 290), (165, 290)], fill=(255, 235, 110))
    d.line((150, 205, 165, 290), fill=ink, width=8)
    d.line((250, 205, 235, 290), fill=ink, width=8)
    d.arc((135, 70, 195, 140), 190, 280, fill=(255, 255, 235), width=12)
    d.line((175, 175, 190, 130, 205, 175, 225, 130), fill=(210, 140, 40), width=5, joint="curve")
    for y in (290, 318, 346):
        d.rounded_rectangle((160, y, 240, y + 24), 8, fill=(165, 170, 185), outline=ink, width=5)


def _xp_flashlight(d):
    ink = (45, 30, 30)
    d.polygon([(300, 165), (395, 70), (395, 330), (300, 235)], fill=(255, 245, 170))
    d.rectangle((60, 165, 245, 235), fill=(60, 62, 75), outline=ink, width=7)
    for x in (100, 135, 170):
        d.line((x, 165, x, 235), fill=(95, 98, 115), width=5)
    _poly(d, [(245, 150), (305, 135), (305, 265), (245, 250)], (215, 175, 50))
    d.ellipse((285, 160, 320, 240), fill=(255, 252, 215), outline=ink, width=5)
    d.rectangle((150, 145, 175, 165), fill=(235, 80, 80), outline=ink, width=4)


def _xp_umbrella(d):
    ink = (45, 30, 30)
    d.line((200, 170, 200, 335), fill=ink, width=14)
    d.arc((155, 310, 215, 370), 0, 180, fill=ink, width=14)
    d.chord((30, 40, 370, 300), 180, 360, fill=(230, 70, 80), outline=ink, width=8)
    for a, b in (((200, 40), (120, 170)), ((200, 40), (280, 170))):
        _poly(d, [a, b, (200, 170)], (255, 235, 235), w=3)
    d.line((200, 40, 200, 28), fill=ink, width=8)
    d.line((200, 40, 75, 170), fill=ink, width=4)
    d.line((200, 40, 325, 170), fill=ink, width=4)


def _xp_backpack(d):
    ink = (45, 30, 30)
    d.arc((145, 35, 255, 125), 180, 360, fill=ink, width=14)
    d.rounded_rectangle((85, 80, 315, 370), 55, fill=(70, 130, 225), outline=ink, width=8)
    d.rounded_rectangle((115, 225, 285, 350), 30, fill=(50, 95, 175), outline=ink, width=6)
    d.line((115, 285, 285, 285), fill=ink, width=5)
    d.ellipse((190, 270, 210, 300), fill=(245, 200, 60), outline=ink, width=3)
    d.line((125, 150, 275, 150), fill=ink, width=6)
    d.rounded_rectangle((60, 190, 90, 300), 12, fill=(50, 95, 175), outline=ink, width=5)
    d.rounded_rectangle((310, 190, 340, 300), 12, fill=(50, 95, 175), outline=ink, width=5)


def _xp_suitcase(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((150, 45, 250, 115), 16, outline=ink, width=12)
    d.rounded_rectangle((40, 100, 360, 330), 26, fill=(235, 130, 60), outline=ink, width=8)
    for x in (110, 290):
        d.rectangle((x - 12, 100, x + 12, 330), fill=(205, 100, 40), outline=ink, width=4)
    d.rectangle((175, 190, 225, 225), fill=(245, 200, 60), outline=ink, width=5)
    for x in (85, 315):
        d.ellipse((x - 18, 330, x + 18, 366), fill=(60, 62, 75), outline=ink, width=4)


def _xp_wallet(d):
    ink = (45, 30, 30)
    d.rectangle((85, 75, 305, 135), fill=(110, 185, 90), outline=ink, width=5)
    d.rounded_rectangle((40, 110, 360, 330), 26, fill=(150, 95, 55), outline=ink, width=8)
    d.rounded_rectangle((40, 110, 360, 205), 26, fill=(125, 75, 40), outline=ink, width=8)
    d.rounded_rectangle((285, 215, 360, 280), 18, fill=(160, 105, 60), outline=ink, width=6)
    d.ellipse((305, 232, 335, 262), fill=(245, 200, 60), outline=ink, width=4)
    d.line((60, 305, 340, 305), fill=(200, 150, 100), width=3)


def _xp_cash(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((25, 105, 375, 295), 14, fill=(130, 195, 100), outline=ink, width=8)
    d.rounded_rectangle((48, 126, 352, 274), 8, outline=(80, 140, 70), width=5)
    d.ellipse((145, 135, 255, 265), fill=(165, 220, 130), outline=(80, 140, 70), width=6)
    for x, y in ((75, 150), (325, 150), (75, 250), (325, 250)):
        d.ellipse((x - 14, y - 14, x + 14, y + 14), fill=(165, 220, 130), outline=(80, 140, 70), width=4)
    try:
        from PIL import ImageFont
        d.text((200, 200), "$", font=ImageFont.truetype(FONT_PATH, 90), fill=(60, 110, 55), anchor="mm")
    except Exception:
        d.rectangle((192, 165, 208, 235), fill=(60, 110, 55))


def _xp_card(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((25, 85, 375, 315), 24, fill=(65, 105, 220), outline=ink, width=8)
    d.rectangle((25, 125, 375, 170), fill=(35, 35, 50))
    d.rounded_rectangle((55, 205, 120, 255), 8, fill=(245, 200, 60), outline=ink, width=4)
    d.line((55, 230, 120, 230), fill=ink, width=3)
    d.line((150, 285, 290, 285), fill=(235, 240, 255), width=8)
    d.ellipse((290, 205, 335, 250), fill=(235, 80, 80))
    d.ellipse((315, 205, 360, 250), fill=(250, 190, 60))


def _xp_calendar(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((55, 55, 345, 355), 20, fill=(252, 252, 255), outline=ink, width=8)
    d.rounded_rectangle((55, 55, 345, 135), 20, fill=(225, 70, 70), outline=ink, width=8)
    for x in (120, 275):
        d.rounded_rectangle((x, 30, x + 20, 85), 8, fill=(170, 175, 190), outline=ink, width=4)
    for r in range(3):
        for c in range(4):
            x, y = 85 + c * 62, 165 + r * 62
            d.rectangle((x, y, x + 40, y + 40), fill=(225, 232, 245))
    d.ellipse((205, 227, 265, 287), outline=(225, 70, 70), width=8)


def _xp_pen(d):
    ink = (45, 30, 30)
    _poly(d, [(300, 40), (350, 90), (130, 310), (80, 260)], (70, 120, 225))
    _poly(d, [(80, 260), (130, 310), (45, 355)], (245, 215, 170), w=5)
    d.polygon([(58, 342), (45, 355), (70, 348)], fill=ink)
    _poly(d, [(300, 40), (350, 90), (378, 62), (328, 12)], (240, 130, 160), w=5)
    d.line((255, 85, 305, 135), fill=(245, 200, 60), width=8)


def _xp_glasses(d):
    ink = (45, 30, 30)
    for x in (35, 215):
        d.ellipse((x, 140, x + 150, 290), fill=(205, 235, 255), outline=ink, width=14)
        d.arc((x + 25, 165, x + 95, 235), 200, 280, fill=(255, 255, 255), width=8)
    d.arc((165, 150, 235, 220), 200, 340, fill=ink, width=12)
    d.line((35, 185, 15, 160), fill=ink, width=12)
    d.line((365, 185, 385, 160), fill=ink, width=12)


def _xp_hat(d):
    ink = (45, 30, 30)
    d.chord((85, 70, 315, 330), 180, 360, fill=(70, 130, 225), outline=ink, width=8)
    _poly(d, [(85, 200), (315, 200), (385, 230), (330, 252), (85, 232)], (50, 100, 190), w=7)
    d.ellipse((188, 62, 212, 86), fill=(235, 80, 80), outline=ink, width=4)
    d.arc((130, 100, 270, 260), 200, 340, fill=(130, 175, 245), width=6)


def _xp_shoe(d):
    ink = (45, 30, 30)
    _poly(d, [(35, 295), (35, 120), (120, 110), (165, 185), (285, 215), (365, 270), (365, 305)], (235, 70, 80), w=8)
    d.rounded_rectangle((28, 295, 372, 345), 20, fill=(250, 250, 252), outline=ink, width=8)
    for k in range(4):
        d.line((125 + k * 28, 160 + k * 17, 160 + k * 28, 140 + k * 17), fill=(250, 250, 252), width=7)
    d.line((35, 290, 365, 290), fill=ink, width=5)
    d.ellipse((50, 140, 95, 185), fill=(250, 250, 252), outline=ink, width=4)


def _xp_cup(d):
    ink = (45, 30, 30)
    d.arc((255, 165, 365, 285), 270, 90, fill=ink, width=22)
    d.ellipse((50, 305, 340, 370), fill=(230, 232, 240), outline=ink, width=7)
    d.polygon([(85, 140), (295, 140), (270, 330), (110, 330)], fill=(250, 250, 252))
    d.line((85, 140, 110, 330), fill=ink, width=8)
    d.line((295, 140, 270, 330), fill=ink, width=8)
    d.ellipse((85, 118, 295, 168), fill=(140, 85, 45), outline=ink, width=7)
    d.chord((110, 330 - 40, 270, 330 + 10), 0, 180, fill=(250, 250, 252))
    for x in (150, 200, 250):
        d.arc((x - 18, 40, x + 18, 100), 270, 90, fill=(190, 195, 210), width=7)
        d.arc((x - 18, 75, x + 18, 125), 90, 270, fill=(190, 195, 210), width=7)


def _xp_teapot(d):
    ink = (45, 30, 30)
    d.arc((30, 160, 120, 290), 90, 270, fill=ink, width=24)
    _poly(d, [(270, 210), (350, 125), (378, 150), (285, 275)], (60, 170, 160), w=7)
    d.ellipse((75, 130, 300, 345), fill=(60, 170, 160), outline=ink, width=8)
    d.chord((125, 95, 250, 165), 180, 360, fill=(45, 140, 135), outline=ink, width=7)
    d.ellipse((175, 70, 205, 100), fill=(245, 200, 60), outline=ink, width=5)
    d.ellipse((140, 190, 235, 285), outline=(245, 235, 190), width=6)
    d.ellipse((172, 222, 203, 253), fill=(245, 235, 190))


def _xp_bottle(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((165, 30, 235, 80), 8, fill=(70, 130, 225), outline=ink, width=6)
    d.polygon([(175, 80), (225, 80), (255, 140), (255, 360), (145, 360), (145, 140)], fill=(200, 235, 255))
    d.line((175, 80, 145, 140, 145, 360), fill=ink, width=8, joint="curve")
    d.line((225, 80, 255, 140, 255, 360), fill=ink, width=8, joint="curve")
    d.line((145, 360, 255, 360), fill=ink, width=8)
    d.rectangle((148, 215, 252, 330), fill=(110, 185, 245))
    d.rectangle((145, 170, 255, 215), fill=(250, 250, 252), outline=ink, width=4)
    d.arc((165, 235, 205, 300), 220, 300, fill=(240, 250, 255), width=8)


def _xp_pot(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((70, 165, 330, 335), 22, fill=(170, 178, 195), outline=ink, width=8)
    d.rounded_rectangle((35, 195, 75, 220), 8, fill=(110, 115, 135), outline=ink, width=5)
    d.rounded_rectangle((325, 195, 365, 220), 8, fill=(110, 115, 135), outline=ink, width=5)
    d.ellipse((60, 135, 340, 200), fill=(195, 202, 218), outline=ink, width=7)
    d.ellipse((178, 105, 222, 145), fill=(110, 115, 135), outline=ink, width=5)
    d.arc((105, 215, 190, 300), 200, 280, fill=(235, 240, 250), width=9)


def _xp_pan(d):
    ink = (45, 30, 30)
    _poly(d, [(225, 195), (385, 180), (385, 225), (225, 235)], (150, 95, 55), w=6)
    d.ellipse((20, 85, 260, 325), fill=(75, 78, 92), outline=ink, width=9)
    d.ellipse((50, 115, 230, 295), fill=(55, 57, 70), outline=(110, 115, 135), width=5)
    d.ellipse((85, 150, 195, 260), fill=(255, 250, 235), outline=ink, width=4)
    d.ellipse((115, 180, 165, 230), fill=(255, 195, 50), outline=ink, width=3)


def _xp_pizza(d):
    ink = (45, 30, 30)
    _poly(d, [(200, 375), (30, 95), (370, 95)], (252, 200, 90), w=8)
    d.line((30, 100, 370, 100), fill=(215, 150, 70), width=48)
    d.line((30, 78, 370, 78), fill=ink, width=6)
    for x, y in ((130, 165), (255, 160), (195, 245), (160, 120), (240, 120)):
        d.ellipse((x - 26, y - 26, x + 26, y + 26), fill=(215, 60, 55), outline=ink, width=4)
    for x, y in ((205, 190), (115, 215), (280, 215), (195, 315)):
        d.ellipse((x - 8, y - 6, x + 8, y + 6), fill=(80, 160, 80))


def _xp_burger(d):
    ink = (45, 30, 30)
    d.chord((50, 60, 350, 280), 180, 360, fill=(230, 160, 80), outline=ink, width=8)
    for x, y in ((130, 110), (200, 90), (270, 110), (165, 140), (235, 140)):
        d.ellipse((x - 10, y - 5, x + 10, y + 5), fill=(255, 240, 200))
    d.rounded_rectangle((40, 168, 360, 205), 18, fill=(100, 190, 80), outline=ink, width=6)
    _poly(d, [(55, 205), (345, 205), (310, 245), (270, 215), (230, 245), (190, 215), (150, 245), (110, 215), (85, 235)],
          (250, 205, 60), w=5)
    d.rounded_rectangle((45, 212, 355, 268), 24, fill=(125, 70, 40), outline=ink, width=7)
    d.rounded_rectangle((55, 268, 345, 330), 26, fill=(230, 160, 80), outline=ink, width=8)


def _xp_apple(d):
    ink = (45, 30, 30)
    d.line((200, 120, 215, 55), fill=(110, 70, 40), width=12)
    _poly(d, [(215, 85), (290, 50), (285, 110)], (100, 190, 80), w=5)
    d.ellipse((85, 100, 215, 355), fill=(225, 60, 60), outline=ink, width=8)
    d.ellipse((185, 100, 315, 355), fill=(225, 60, 60), outline=ink, width=8)
    d.ellipse((90, 105, 310, 350), fill=(225, 60, 60))
    d.arc((120, 140, 175, 230), 200, 280, fill=(255, 170, 170), width=10)


def _xp_donut(d):
    ink = (45, 30, 30)
    d.ellipse((45, 70, 355, 340), fill=(215, 150, 80), outline=ink, width=8)
    d.ellipse((60, 70, 340, 305), fill=(250, 150, 190), outline=ink, width=6)
    d.ellipse((145, 150, 255, 235), fill=(0, 0, 0, 0), outline=ink, width=6)
    for (x, y), c in zip(((100, 150), (160, 105), (250, 100), (300, 160), (100, 230), (290, 235), (200, 270), (165, 280)),
                         ((255, 240, 90), (90, 170, 240), (255, 255, 255), (120, 210, 120), (255, 255, 255),
                          (255, 240, 90), (90, 170, 240), (120, 210, 120))):
        d.line((x - 9, y - 5, x + 9, y + 5), fill=c, width=7)


def _xp_egg(d):
    ink = (45, 30, 30)
    d.ellipse((105, 50, 295, 350), fill=(252, 244, 225), outline=ink, width=8)
    d.arc((130, 90, 200, 190), 200, 280, fill=(255, 255, 255), width=10)
    d.line((120, 205, 150, 185, 175, 215, 205, 185, 235, 215, 265, 190, 285, 210), fill=(190, 160, 120), width=5,
           joint="curve")


def _xp_balloon(d):
    ink = (45, 30, 30)
    d.line((200, 305, 185, 335, 215, 360, 195, 392), fill=ink, width=5, joint="curve")
    d.ellipse((100, 20, 300, 290), fill=(235, 70, 90), outline=ink, width=8)
    d.polygon([(200, 285), (180, 315), (220, 315)], fill=(235, 70, 90), outline=ink)
    d.arc((135, 55, 195, 140), 200, 280, fill=(255, 190, 200), width=12)


def _xp_gift(d):
    ink = (45, 30, 30)
    d.ellipse((115, 40, 205, 135), outline=(235, 70, 90), width=18)
    d.ellipse((195, 40, 285, 135), outline=(235, 70, 90), width=18)
    d.rectangle((60, 150, 340, 200), fill=(90, 150, 235), outline=ink, width=7)
    d.rectangle((75, 200, 325, 360), fill=(90, 150, 235), outline=ink, width=8)
    d.rectangle((178, 150, 222, 360), fill=(245, 200, 60), outline=ink, width=5)
    d.ellipse((180, 118, 220, 158), fill=(245, 200, 60), outline=ink, width=5)


def _xp_flower(d):
    ink = (45, 30, 30)
    d.line((200, 190, 200, 385), fill=(70, 150, 70), width=16)
    _poly(d, [(200, 320), (290, 270), (270, 345)], (100, 190, 80), w=5)
    for k in range(6):
        c = (200 + 82 * math.cos(math.radians(k * 60 - 90)), 115 + 82 * math.sin(math.radians(k * 60 - 90)))
        d.ellipse((c[0] - 48, c[1] - 48, c[0] + 48, c[1] + 48), fill=(250, 130, 170), outline=ink, width=5)
    d.ellipse((160, 75, 240, 155), fill=(250, 210, 60), outline=ink, width=6)


def _xp_teddy(d):
    ink = (45, 30, 30)
    br, lt = (170, 110, 65), (230, 190, 140)
    for x in (95, 235):
        d.ellipse((x, 40, x + 70, 110), fill=br, outline=ink, width=7)
    d.ellipse((60, 215, 150, 295), fill=br, outline=ink, width=7)
    d.ellipse((250, 215, 340, 295), fill=br, outline=ink, width=7)
    d.ellipse((120, 210, 280, 380), fill=br, outline=ink, width=8)
    d.ellipse((160, 255, 240, 350), fill=lt)
    d.ellipse((100, 65, 300, 235), fill=br, outline=ink, width=8)
    d.ellipse((150, 150, 250, 220), fill=lt, outline=ink, width=5)
    d.ellipse((135, 115, 160, 140), fill=ink)
    d.ellipse((240, 115, 265, 140), fill=ink)
    d.ellipse((185, 160, 215, 180), fill=ink)


def _xp_guitar(d):
    ink = (45, 30, 30)
    d.rectangle((182, 15, 218, 215), fill=(110, 70, 40), outline=ink, width=5)
    d.rounded_rectangle((172, 5, 228, 55), 8, fill=(80, 50, 30), outline=ink, width=5)
    d.ellipse((125, 125, 275, 255), fill=(215, 150, 75), outline=ink, width=8)
    d.ellipse((90, 215, 310, 385), fill=(215, 150, 75), outline=ink, width=8)
    d.ellipse((130, 130, 270, 250), fill=(215, 150, 75))
    d.ellipse((168, 255, 232, 320), fill=(60, 40, 30), outline=ink, width=4)
    d.rectangle((170, 340, 230, 355), fill=(110, 70, 40), outline=ink, width=3)
    d.line((192, 40, 192, 345), fill=(240, 240, 240), width=2)
    d.line((208, 40, 208, 345), fill=(240, 240, 240), width=2)


def _xp_ball(d):
    ink = (45, 30, 30)
    d.ellipse((45, 45, 355, 355), fill=(252, 252, 255), outline=ink, width=9)
    c = (200, 200)
    pent = [(c[0] + 52 * math.cos(math.radians(a - 90)), c[1] + 52 * math.sin(math.radians(a - 90))) for a in range(0, 360, 72)]
    outer = [(c[0] + 125 * math.cos(math.radians(a - 90)), c[1] + 125 * math.sin(math.radians(a - 90))) for a in range(0, 360, 72)]
    for p, o in zip(pent, outer):
        d.line((p, o), fill=ink, width=6)
        d.ellipse((o[0] - 24, o[1] - 24, o[0] + 24, o[1] + 24), fill=ink)
    d.polygon(pent, fill=ink)
    d.ellipse((45, 45, 355, 355), outline=ink, width=9)


def _xp_bicycle(d):
    ink = (45, 30, 30)
    for cx in (95, 305):
        d.ellipse((cx - 70, 200, cx + 70, 340), outline=ink, width=12)
        d.ellipse((cx - 8, 262, cx + 8, 278), fill=ink)
    fr = (225, 70, 70)
    d.line((95, 270, 150, 175), fill=fr, width=12)
    d.line((150, 175, 190, 270), fill=fr, width=12)
    d.line((95, 270, 190, 270), fill=fr, width=12)
    d.line((150, 180, 262, 180), fill=fr, width=12)
    d.line((262, 180, 190, 270), fill=fr, width=12)
    d.line((262, 180, 305, 270), fill=fr, width=12)
    d.line((262, 180, 278, 140), fill=ink, width=10)
    d.line((252, 140, 305, 140), fill=ink, width=10)
    d.rounded_rectangle((115, 155, 180, 175), 8, fill=ink)


def _xp_car(d):
    ink = (45, 30, 30)
    _poly(d, [(95, 200), (140, 118), (265, 118), (320, 200)], (225, 70, 70), w=8)
    _poly(d, [(112, 195), (148, 135), (195, 135), (195, 195)], (170, 220, 250), w=5)
    _poly(d, [(210, 195), (210, 135), (258, 135), (298, 195)], (170, 220, 250), w=5)
    d.rounded_rectangle((25, 190, 375, 300), 28, fill=(225, 70, 70), outline=ink, width=8)
    d.ellipse((335, 215, 368, 245), fill=(255, 240, 150), outline=ink, width=4)
    d.rectangle((28, 225, 50, 245), fill=(255, 150, 60))
    for cx in (110, 290):
        d.ellipse((cx - 44, 256, cx + 44, 344), fill=(40, 42, 55), outline=ink, width=6)
        d.ellipse((cx - 18, 282, cx + 18, 318), fill=(190, 195, 210))


def _xp_rocket(d):
    ink = (45, 30, 30)
    _poly(d, [(165, 285), (200, 385), (235, 285)], (250, 150, 50), w=6)
    _poly(d, [(180, 285), (200, 345), (220, 285)], (255, 230, 90), w=3)
    _poly(d, [(142, 220), (80, 320), (142, 295)], (225, 70, 70), w=7)
    _poly(d, [(258, 220), (320, 320), (258, 295)], (225, 70, 70), w=7)
    _poly(d, [(200, 10), (262, 100), (262, 290), (138, 290), (138, 100)], (245, 247, 252), w=8)
    _poly(d, [(200, 10), (250, 85), (150, 85)], (225, 70, 70), w=6)
    d.ellipse((165, 125, 235, 195), fill=(110, 190, 245), outline=ink, width=7)
    d.arc((175, 135, 205, 165), 200, 280, fill=(255, 255, 255), width=5)


def _xp_ring(d):
    ink = (45, 30, 30)
    d.ellipse((90, 150, 310, 370), fill=ink)
    d.ellipse((96, 156, 304, 364), fill=(245, 200, 60))
    d.ellipse((135, 195, 265, 325), fill=(0, 0, 0, 0))
    d.ellipse((129, 189, 271, 331), outline=ink, width=6)
    _poly(d, [(150, 70), (250, 70), (280, 110), (200, 175), (120, 110)], (150, 225, 255), w=7)
    d.line((120, 110, 280, 110), fill=ink, width=5)
    d.line((150, 70, 175, 110, 200, 175), fill=ink, width=4, joint="curve")
    d.line((250, 70, 225, 110, 200, 175), fill=ink, width=4, joint="curve")


def _xp_gem(d):
    ink = (45, 30, 30)
    _poly(d, [(110, 85), (290, 85), (355, 160), (200, 350), (45, 160)], (130, 215, 250), w=8)
    d.line((45, 160, 355, 160), fill=ink, width=6)
    d.line((110, 85, 150, 160, 200, 350, 250, 160, 290, 85), fill=ink, width=5, joint="curve")
    d.line((150, 160, 200, 85, 250, 160), fill=ink, width=5, joint="curve")
    d.polygon([(125, 100), (165, 100), (135, 148)], fill=(225, 245, 255))


def _xp_scissors(d):
    ink = (45, 30, 30)
    for tip in ((330, 40), (70, 40)):
        _poly(d, [(200, 200), (tip[0] + 10 if tip[0] < 200 else tip[0] - 10, tip[1]), tip], (205, 210, 222), w=5)
    d.line((200, 200, 120, 270), fill=(225, 70, 70), width=22)
    d.line((200, 200, 280, 270), fill=(225, 70, 70), width=22)
    for x in (45, 235):
        d.ellipse((x, 250, x + 120, 370), outline=ink, width=22)
        d.ellipse((x + 10, 260, x + 110, 360), outline=(225, 70, 70), width=12)
    d.ellipse((184, 184, 216, 216), fill=(150, 155, 170), outline=ink, width=5)


def _xp_hammer(d):
    ink = (45, 30, 30)
    d.polygon([(178, 110), (222, 110), (238, 375), (162, 375)], fill=(195, 135, 75), outline=ink)
    d.line((178, 110, 162, 375), fill=ink, width=7)
    d.line((222, 110, 238, 375), fill=ink, width=7)
    d.rounded_rectangle((85, 40, 315, 125), 14, fill=(150, 156, 172), outline=ink, width=8)
    d.rectangle((95, 52, 305, 66), fill=(200, 205, 218))
    d.rectangle((282, 40, 315, 125), fill=(120, 126, 142), outline=ink, width=6)


def _xp_ladder(d):
    ink = (45, 30, 30)
    for y in range(65, 360, 55):
        d.rectangle((120, y, 280, y + 18), fill=(215, 160, 90), outline=ink, width=4)
    d.rounded_rectangle((100, 15, 130, 385), 8, fill=(190, 130, 70), outline=ink, width=6)
    d.rounded_rectangle((270, 15, 300, 385), 8, fill=(190, 130, 70), outline=ink, width=6)


def _xp_broom(d):
    ink = (45, 30, 30)
    d.line((280, 15, 195, 235), fill=(150, 100, 55), width=18)
    _poly(d, [(150, 235), (250, 205), (335, 385), (95, 385)], (240, 205, 90), w=7)
    d.line((140, 250, 258, 213), fill=(170, 100, 50), width=14)
    for k in range(5):
        d.line((130 + k * 48, 310, 108 + k * 56, 380), fill=(200, 160, 60), width=4)


def _xp_bucket(d):
    ink = (45, 30, 30)
    d.arc((95, 25, 305, 245), 190, 350, fill=ink, width=9)
    d.polygon([(85, 130), (315, 130), (280, 360), (120, 360)], fill=(70, 130, 225))
    d.line((85, 130, 120, 360), fill=ink, width=8)
    d.line((315, 130, 280, 360), fill=ink, width=8)
    d.line((120, 360, 280, 360), fill=ink, width=8)
    d.ellipse((80, 112, 320, 152), fill=(120, 175, 245), outline=ink, width=7)
    d.line((150, 200, 160, 310), fill=(150, 195, 250), width=10)


def _xp_mirror(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((178, 275, 222, 385), 14, fill=(200, 150, 60), outline=ink, width=6)
    d.ellipse((95, 20, 305, 295), fill=(245, 200, 60), outline=ink, width=8)
    d.ellipse((120, 45, 280, 270), fill=(200, 238, 250), outline=ink, width=5)
    d.line((160, 95, 215, 75), fill=(255, 255, 255), width=10)
    d.line((150, 125, 195, 110), fill=(255, 255, 255), width=7)


def _xp_lock(d):
    ink = (45, 30, 30)
    d.arc((115, 30, 285, 250), 180, 360, fill=ink, width=40)
    d.arc((125, 40, 275, 240), 180, 360, fill=(180, 185, 200), width=22)
    d.rectangle((115, 130, 125, 190), fill=(180, 185, 200))
    d.rectangle((275, 130, 285, 190), fill=(180, 185, 200))
    d.rounded_rectangle((75, 165, 325, 365), 28, fill=(245, 200, 60), outline=ink, width=8)
    d.ellipse((173, 228, 227, 282), fill=ink)
    d.polygon([(190, 270), (210, 270), (218, 325), (182, 325)], fill=ink)


def _xp_chair(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((85, 25, 130, 215), 10, fill=(190, 130, 70), outline=ink, width=6)
    for y in (55, 105, 155):
        d.rectangle((130, y, 150, y + 22), fill=(215, 160, 90), outline=ink, width=3)
    d.rounded_rectangle((80, 200, 330, 240), 10, fill=(215, 160, 90), outline=ink, width=7)
    d.rounded_rectangle((90, 240, 125, 385), 8, fill=(190, 130, 70), outline=ink, width=6)
    d.rounded_rectangle((285, 240, 320, 385), 8, fill=(190, 130, 70), outline=ink, width=6)


def _xp_shield(d):
    ink = (45, 30, 30)
    _poly(d, [(55, 45), (345, 45), (345, 205), (200, 380), (55, 205)], (245, 200, 60), w=9)
    _poly(d, [(80, 70), (320, 70), (320, 198), (200, 350), (80, 198)], (70, 125, 225), w=6)
    d.rectangle((185, 70, 215, 340), fill=(245, 200, 60))
    d.rectangle((80, 140, 320, 170), fill=(245, 200, 60))


PROP_NAMES.update({
    "bed": "سرير", "door": "باب", "tree": "شجرة", "sofa": "كنبة", "table": "ترابيزة", "lamp": "أباجورة",
    "wallclock": "ساعة حيطة", "window": "شباك", "candle": "شمعة", "watch": "ساعة إيد", "mic": "ميكروفون",
    "drum": "طبلة", "fish": "سمكة", "banana": "موزة", "watermelon": "بطيخة", "bread": "عيش",
    "cheese": "جبنة", "milk": "علبة لبن", "chocolate": "شيكولاتة", "cookie": "بسكوتة", "lollipop": "لولي",
    "soda": "علبة مشروب غازي", "toothbrush": "فرشة سنان", "medkit": "شنطة إسعافات", "wrench": "مفتاح ربط",
    "screwdriver": "مفك", "saw": "منشار", "battery": "بطارية", "magnet": "مغناطيس", "rope": "حبل",
    "flag": "علم أو راية", "trash": "سلة زبالة", "newspaper": "جورنال", "bell": "جرس", "medal": "ميدالية",
    "dice": "زهر نرد", "chess": "شطرنج", "brush": "فرشة رسم", "globe": "كرة أرضية", "telescope": "تلسكوب",
    "microscope": "ميكروسكوب", "tube": "أنبوبة اختبار", "bus": "أتوبيس", "airplane": "طيارة حقيقية",
    "ship": "مركب أو سفينة", "motorcycle": "موتوسيكل", "tent": "خيمة", "star": "نجمة", "heart": "قلب",
})


def _blob(d, boxes, fill, ink=(45, 30, 30), w=7):
    for x0, y0, x1, y1 in boxes:
        d.ellipse((x0 - w, y0 - w, x1 + w, y1 + w), fill=ink)
    for b in boxes:
        d.ellipse(b, fill=fill)


def _xp_bed(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((40, 70, 360, 215), 22, fill=(170, 110, 60), outline=ink, width=8)
    d.rounded_rectangle((40, 205, 360, 300), 14, fill=(250, 250, 255), outline=ink, width=8)
    d.rounded_rectangle((40, 245, 360, 305), 14, fill=(80, 140, 230), outline=ink, width=8)
    d.ellipse((65, 170, 190, 235), fill=(255, 245, 235), outline=ink, width=6)
    for x in (40, 322):
        d.rectangle((x, 300, x + 38, 370), fill=(170, 110, 60), outline=ink, width=6)


def _xp_door(d):
    ink = (45, 30, 30)
    d.rectangle((75, 15, 325, 390), fill=(120, 80, 45), outline=ink, width=8)
    d.rectangle((95, 35, 305, 385), fill=(185, 125, 70), outline=ink, width=7)
    for y0, y1 in ((60, 190), (215, 360)):
        d.rectangle((125, y0, 275, y1), fill=(160, 105, 58), outline=ink, width=5)
    d.ellipse((262, 205, 292, 235), fill=(245, 200, 60), outline=ink, width=5)


def _xp_tree(d):
    ink = (45, 30, 30)
    d.polygon([(175, 380), (190, 220), (210, 220), (225, 380)], fill=(140, 90, 50), outline=ink)
    d.line((175, 380, 190, 220), fill=ink, width=7)
    d.line((225, 380, 210, 220), fill=ink, width=7)
    _blob(d, [(50, 120, 210, 270), (190, 120, 350, 270), (110, 30, 290, 200), (100, 130, 300, 290)], (90, 175, 80))
    d.ellipse((150, 70, 195, 110), fill=(130, 205, 110))


def _xp_sofa(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((70, 70, 330, 230), 30, fill=(150, 80, 190), outline=ink, width=8)
    d.rounded_rectangle((25, 150, 95, 310), 24, fill=(125, 60, 165), outline=ink, width=8)
    d.rounded_rectangle((305, 150, 375, 310), 24, fill=(125, 60, 165), outline=ink, width=8)
    d.rounded_rectangle((85, 205, 315, 300), 18, fill=(170, 100, 210), outline=ink, width=8)
    d.line((200, 210, 200, 298), fill=ink, width=5)
    for x in (50, 330):
        d.rectangle((x, 310, x + 20, 355), fill=(100, 65, 40), outline=ink, width=4)


def _xp_table(d):
    ink = (45, 30, 30)
    d.rectangle((75, 195, 100, 375), fill=(170, 110, 60), outline=ink, width=6)
    d.rectangle((300, 195, 325, 375), fill=(170, 110, 60), outline=ink, width=6)
    d.rectangle((95, 195, 305, 225), fill=(150, 95, 52), outline=ink, width=6)
    d.rounded_rectangle((30, 150, 370, 200), 12, fill=(205, 145, 80), outline=ink, width=8)


def _xp_lamp(d):
    ink = (45, 30, 30)
    d.rectangle((190, 190, 210, 340), fill=(170, 110, 60), outline=ink, width=5)
    d.ellipse((125, 325, 275, 380), fill=(170, 110, 60), outline=ink, width=7)
    _poly(d, [(120, 45), (280, 45), (335, 195), (65, 195)], (255, 235, 150), w=8)
    d.arc((130, 80, 200, 170), 200, 280, fill=(255, 250, 215), width=10)


def _xp_wallclock(d):
    ink = (45, 30, 30)
    d.ellipse((40, 40, 360, 360), fill=(170, 110, 60), outline=ink, width=8)
    d.ellipse((72, 72, 328, 328), fill=(255, 252, 240), outline=ink, width=6)
    for k in range(12):
        a = math.radians(k * 30)
        r0 = 108 if k % 3 == 0 else 120
        d.line((200 + r0 * math.sin(a), 200 - r0 * math.cos(a), 200 + 128 * math.sin(a), 200 - 128 * math.cos(a)),
               fill=ink, width=6 if k % 3 == 0 else 4)
    d.line((200, 200, 200, 120), fill=ink, width=10)
    d.line((200, 200, 255, 225), fill=(225, 70, 70), width=8)
    d.ellipse((188, 188, 212, 212), fill=ink)


def _xp_window(d):
    ink = (45, 30, 30)
    d.rectangle((55, 30, 345, 350), fill=(190, 130, 70), outline=ink, width=8)
    for x0, y0 in ((75, 50), (205, 50), (75, 195), (205, 195)):
        d.rectangle((x0, y0, x0 + 120, y0 + 135), fill=(160, 215, 250), outline=ink, width=6)
        d.line((x0 + 20, y0 + 25, x0 + 55, y0 + 12), fill=(235, 248, 255), width=7)
    d.rounded_rectangle((35, 345, 365, 380), 8, fill=(215, 160, 90), outline=ink, width=7)


def _xp_candle(d):
    ink = (45, 30, 30)
    d.ellipse((95, 345, 305, 392), fill=(205, 175, 90), outline=ink, width=6)
    d.rectangle((150, 150, 250, 365), fill=(255, 245, 215), outline=ink, width=7)
    d.polygon([(150, 150), (250, 150), (250, 175), (225, 215), (205, 175), (180, 235), (160, 180), (150, 190)],
              fill=(240, 225, 190))
    d.line((200, 150, 200, 120), fill=ink, width=6)
    d.polygon([(200, 20), (240, 80), (228, 125), (172, 125), (160, 80)], fill=(250, 150, 40), outline=ink)
    d.ellipse((182, 70, 218, 122), fill=(255, 225, 90))


def _xp_watch(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((155, 15, 245, 140), 14, fill=(70, 72, 88), outline=ink, width=7)
    d.rounded_rectangle((155, 260, 245, 385), 14, fill=(70, 72, 88), outline=ink, width=7)
    d.ellipse((100, 100, 300, 300), fill=(245, 200, 60), outline=ink, width=8)
    d.ellipse((125, 125, 275, 275), fill=(255, 252, 240), outline=ink, width=5)
    d.line((200, 200, 200, 145), fill=ink, width=8)
    d.line((200, 200, 240, 215), fill=(225, 70, 70), width=7)
    d.ellipse((303, 185, 322, 215), fill=(245, 200, 60), outline=ink, width=4)


def _xp_mic(d):
    ink = (45, 30, 30)
    d.polygon([(160, 185), (240, 185), (222, 385), (178, 385)], fill=(60, 62, 78), outline=ink)
    d.line((160, 185, 178, 385), fill=ink, width=7)
    d.line((240, 185, 222, 385), fill=ink, width=7)
    d.ellipse((120, 20, 280, 200), fill=(185, 190, 205), outline=ink, width=8)
    for k in range(-2, 3):
        d.line((200 + k * 30, 40, 200 + k * 22, 180), fill=(120, 125, 145), width=4)
    for y in (70, 110, 150):
        d.line((135, y, 265, y), fill=(120, 125, 145), width=4)
    d.rounded_rectangle((145, 185, 255, 215), 10, fill=(225, 70, 70), outline=ink, width=6)


def _xp_drum(d):
    ink = (45, 30, 30)
    d.rectangle((60, 130, 340, 310), fill=(225, 70, 70), outline=ink, width=8)
    d.ellipse((60, 280, 340, 345), fill=(225, 70, 70), outline=ink, width=8)
    d.rectangle((62, 200, 338, 306), fill=(225, 70, 70))
    for x in range(60, 340, 56):
        d.line((x, 140, x + 28, 300, x + 56, 140), fill=(255, 235, 235), width=5, joint="curve")
    d.ellipse((60, 100, 340, 175), fill=(250, 245, 230), outline=ink, width=8)
    d.line((110, 20, 230, 130), fill=(170, 110, 60), width=14)
    d.line((290, 20, 170, 130), fill=(170, 110, 60), width=14)
    d.ellipse((100, 10, 130, 40), fill=(220, 180, 120), outline=ink, width=4)
    d.ellipse((270, 10, 300, 40), fill=(220, 180, 120), outline=ink, width=4)


def _xp_fish(d):
    ink = (45, 30, 30)
    _poly(d, [(280, 200), (375, 115), (375, 285)], (250, 130, 50), w=7)
    _poly(d, [(130, 130), (200, 55), (250, 150)], (250, 130, 50), w=6)
    d.ellipse((30, 110, 310, 290), fill=(250, 160, 60), outline=ink, width=8)
    for x in (150, 200, 250):
        d.arc((x - 40, 140, x + 40, 260), 290, 70, fill=(255, 215, 150), width=7)
    d.ellipse((75, 165, 115, 205), fill=(255, 255, 255), outline=ink, width=5)
    d.ellipse((90, 178, 108, 196), fill=ink)
    d.arc((38, 195, 95, 235), 20, 110, fill=ink, width=5)


def _xp_banana(d):
    ink = (45, 30, 30)
    d.arc((30, 0, 370, 330), 25, 160, fill=ink, width=96)
    d.arc((30, 0, 370, 330), 25, 160, fill=(250, 220, 70), width=76)
    d.arc((55, 25, 345, 305), 35, 150, fill=(255, 240, 150), width=14)
    for ang in (24, 161):
        a = math.radians(ang)
        d.ellipse((200 + 165 * math.cos(a) - 18, 165 + 165 * math.sin(a) - 18,
                   200 + 165 * math.cos(a) + 18, 165 + 165 * math.sin(a) + 18), fill=(110, 75, 40), outline=ink, width=4)


def _xp_watermelon(d):
    ink = (45, 30, 30)
    d.chord((30, 20, 370, 360), 0, 180, fill=(70, 170, 80), outline=ink, width=8)
    d.chord((50, 20, 350, 335), 0, 180, fill=(250, 250, 235))
    d.chord((62, 20, 338, 320), 0, 180, fill=(235, 65, 85))
    for x, y in ((130, 130), (200, 100), (270, 130), (165, 190), (235, 190), (200, 250)):
        d.ellipse((x - 9, y - 14, x + 9, y + 14), fill=ink)


def _xp_bread(d):
    ink = (45, 30, 30)
    _blob(d, [(60, 80, 170, 200), (150, 60, 260, 190), (230, 80, 340, 200)], (225, 160, 80))
    d.rounded_rectangle((55, 150, 345, 330), 40, fill=(225, 160, 80), outline=ink, width=8)
    for x in (135, 200, 265):
        d.line((x - 18, 115, x + 8, 180), fill=(255, 215, 150), width=8)
    d.arc((90, 230, 310, 330), 200, 340, fill=(190, 125, 55), width=6)


def _xp_cheese(d):
    ink = (45, 30, 30)
    _poly(d, [(35, 325), (365, 325), (365, 125)], (250, 200, 60), w=8)
    for x, y, r in ((250, 290, 20), (320, 230, 16), (160, 300, 14), (300, 300, 10)):
        d.ellipse((x - r, y - r, x + r, y + r), fill=(225, 165, 30), outline=ink, width=3)


def _xp_milk(d):
    ink = (45, 30, 30)
    _poly(d, [(105, 120), (295, 120), (255, 55), (145, 55)], (235, 240, 250), w=7)
    d.rectangle((145, 35, 255, 58), fill=(235, 240, 250), outline=ink, width=6)
    d.rectangle((105, 120, 295, 375), fill=(250, 250, 255), outline=ink, width=8)
    d.rectangle((105, 210, 295, 300), fill=(90, 150, 235))
    d.polygon([(200, 225), (230, 265), (200, 290), (170, 265)], fill=(250, 250, 255))
    d.ellipse((172, 255, 228, 292), fill=(250, 250, 255))


def _xp_chocolate(d):
    ink = (45, 30, 30)
    d.rectangle((80, 40, 320, 360), fill=(110, 65, 35), outline=ink, width=8)
    for x in (140, 200, 260):
        d.line((x, 40, x, 200), fill=(70, 40, 20), width=5)
    for y in (100, 150):
        d.line((80, y, 320, y), fill=(70, 40, 20), width=5)
    _poly(d, [(80, 195), (320, 195), (320, 360), (80, 360)], (225, 70, 70), w=8)
    d.rectangle((80, 255, 320, 295), fill=(250, 250, 255))
    d.polygon([(80, 195), (130, 215), (190, 195)], fill=(190, 195, 210), outline=ink)


def _xp_cookie(d):
    ink = (45, 30, 30)
    d.ellipse((50, 50, 350, 350), fill=(225, 175, 100), outline=ink, width=8)
    for x, y in ((130, 120), (240, 110), (290, 210), (130, 230), (210, 200), (200, 290), (110, 175), (265, 285)):
        d.ellipse((x - 17, y - 13, x + 17, y + 13), fill=(95, 55, 30))
    d.arc((90, 90, 190, 190), 200, 280, fill=(245, 215, 160), width=8)


def _xp_lollipop(d):
    ink = (45, 30, 30)
    d.rectangle((190, 215, 212, 390), fill=(250, 250, 255), outline=ink, width=5)
    d.ellipse((75, 15, 325, 265), fill=(250, 110, 150), outline=ink, width=8)
    for r, c in ((95, (255, 255, 255)), (60, (250, 110, 150)), (28, (255, 255, 255))):
        d.ellipse((200 - r, 140 - r, 200 + r, 140 + r), outline=c, width=14)
    d.ellipse((200 - 8, 140 - 8, 200 + 8, 140 + 8), fill=(250, 110, 150))


def _xp_soda(d):
    ink = (45, 30, 30)
    d.rectangle((115, 70, 285, 345), fill=(225, 60, 60), outline=ink, width=8)
    d.ellipse((115, 320, 285, 375), fill=(225, 60, 60), outline=ink, width=8)
    d.rectangle((117, 70, 283, 345), fill=(225, 60, 60))
    d.ellipse((115, 45, 285, 100), fill=(200, 205, 220), outline=ink, width=7)
    d.ellipse((165, 58, 235, 86), outline=(120, 125, 145), width=5)
    d.polygon([(117, 190), (283, 150), (283, 205), (117, 245)], fill=(255, 255, 255))
    d.arc((120, 175, 280, 255), 200, 340, fill=(225, 60, 60), width=8)


def _xp_toothbrush(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((30, 180, 280, 225), 20, fill=(80, 150, 235), outline=ink, width=7)
    d.rounded_rectangle((260, 165, 375, 240), 14, fill=(250, 250, 255), outline=ink, width=7)
    for k, x in enumerate(range(275, 365, 18)):
        d.rectangle((x, 140, x + 10, 168), fill=((90, 200, 240), (255, 255, 255), (250, 110, 150))[k % 3], outline=ink, width=2)
    d.ellipse((60, 190, 100, 215), fill=(200, 230, 255))


def _xp_medkit(d):
    ink = (45, 30, 30)
    d.arc((135, 40, 265, 150), 180, 360, fill=ink, width=18)
    d.rounded_rectangle((40, 105, 360, 340), 24, fill=(250, 250, 255), outline=ink, width=8)
    d.rectangle((165, 150, 235, 295), fill=(225, 55, 60))
    d.rectangle((127, 188, 273, 258), fill=(225, 55, 60))


def _xp_wrench(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((178, 130, 222, 370), 18, fill=(175, 182, 200), outline=ink, width=7)
    d.ellipse((125, 25, 275, 170), fill=(175, 182, 200), outline=ink, width=8)
    d.polygon([(175, 20), (225, 20), (215, 105), (185, 105)], fill=(0, 0, 0, 0))
    d.line((175, 22, 185, 105, 215, 105, 225, 22), fill=ink, width=7)
    d.ellipse((165, 340, 235, 395), fill=(175, 182, 200), outline=ink, width=7)
    d.ellipse((190, 358, 210, 378), fill=(0, 0, 0, 0))
    d.arc((135, 40, 200, 110), 190, 260, fill=(235, 240, 250), width=7)


def _xp_screwdriver(d):
    ink = (45, 30, 30)
    d.polygon([(190, 70), (210, 70), (214, 215), (186, 215)], fill=(185, 190, 205), outline=ink)
    d.polygon([(190, 70), (210, 70), (204, 30), (196, 30)], fill=(150, 155, 170), outline=ink)
    d.rounded_rectangle((150, 200, 250, 380), 34, fill=(245, 200, 60), outline=ink, width=8)
    d.rounded_rectangle((165, 250, 235, 345), 18, fill=(225, 70, 70))
    for y in (262, 290, 318):
        d.line((172, y, 228, y), fill=(245, 200, 60), width=5)


def _xp_saw(d):
    ink = (45, 30, 30)
    teeth = [(40, 230)]
    for k in range(12):
        x = 40 + k * 24
        teeth += [(x + 12, 262), (x + 24, 230 - (k + 1) * 2.8)]
    _poly(d, [(40, 150), (320, 112)] + [(320, 210)] + teeth[::-1], (205, 210, 225), w=5)
    d.rounded_rectangle((315, 80, 385, 270), 28, fill=(170, 110, 60), outline=ink, width=8)
    d.ellipse((330, 140, 372, 200), fill=(0, 0, 0, 0), outline=ink, width=6)


def _xp_battery(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((165, 35, 235, 100), 8, fill=(195, 200, 215), outline=ink, width=6)
    d.rounded_rectangle((115, 80, 285, 375), 22, fill=(90, 190, 90), outline=ink, width=8)
    d.rectangle((115, 80, 285, 155), fill=(55, 58, 72), outline=ink, width=6)
    d.line((200, 105, 200, 135), fill=(255, 255, 255), width=8)
    d.line((185, 120, 215, 120), fill=(255, 255, 255), width=8)
    d.polygon([(220, 190), (165, 275), (200, 275), (180, 350), (240, 255), (205, 255)], fill=(250, 220, 60), outline=ink)


def _xp_magnet(d):
    ink = (45, 30, 30)
    d.arc((85, 70, 315, 300), 0, 180, fill=ink, width=82)
    d.rectangle((80, 95, 160, 190), fill=ink)
    d.rectangle((240, 95, 320, 190), fill=ink)
    d.arc((95, 80, 305, 290), 0, 180, fill=(225, 60, 60), width=62)
    d.rectangle((92, 105, 148, 190), fill=(225, 60, 60))
    d.rectangle((252, 105, 308, 190), fill=(225, 60, 60))
    for x in (92, 252):
        d.rectangle((x, 105, x + 56, 145), fill=(235, 238, 248), outline=ink, width=5)


def _xp_rope(d):
    ink = (45, 30, 30)
    for box in ((45, 130, 355, 330), (85, 155, 315, 305), (125, 180, 275, 280)):
        d.ellipse(box, outline=ink, width=30)
    for box in ((45, 130, 355, 330), (85, 155, 315, 305), (125, 180, 275, 280)):
        d.ellipse(box, outline=(220, 175, 100), width=18)
    d.line((355, 230, 375, 330, 330, 385), fill=ink, width=26, joint="curve")
    d.line((355, 230, 375, 330, 330, 385), fill=(220, 175, 100), width=14, joint="curve")


def _xp_flag(d):
    ink = (45, 30, 30)
    d.rectangle((68, 25, 90, 392), fill=(150, 100, 55), outline=ink, width=5)
    d.ellipse((62, 12, 96, 44), fill=(245, 200, 60), outline=ink, width=4)
    d.rectangle((90, 55, 355, 105), fill=(215, 45, 55))
    d.rectangle((90, 105, 355, 155), fill=(250, 250, 255))
    d.rectangle((90, 155, 355, 205), fill=(40, 40, 45))
    d.rectangle((90, 55, 355, 205), outline=ink, width=6)
    d.ellipse((205, 120, 240, 140), fill=(215, 170, 50))


def _xp_trash(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((170, 55, 230, 90), 10, fill=(150, 155, 172), outline=ink, width=6)
    d.rounded_rectangle((70, 85, 330, 130), 12, fill=(120, 126, 145), outline=ink, width=7)
    _poly(d, [(95, 130), (305, 130), (280, 370), (120, 370)], (150, 158, 178), w=8)
    for x0, x1 in ((150, 160), (200, 200), (250, 240)):
        d.line((x0, 150, x1, 350), fill=(105, 112, 132), width=8)


def _xp_newspaper(d):
    ink = (45, 30, 30)
    d.rectangle((75, 50, 365, 320), fill=(215, 210, 195), outline=ink, width=6)
    d.rectangle((35, 80, 330, 360), fill=(252, 250, 240), outline=ink, width=7)
    d.rectangle((55, 100, 310, 145), fill=ink)
    d.rectangle((55, 165, 160, 245), fill=(170, 190, 210), outline=ink, width=4)
    for y in (170, 195, 220):
        d.line((180, y, 310, y), fill=(120, 120, 120), width=6)
    for y in (265, 290, 315, 340):
        d.line((55, y, 310, y), fill=(120, 120, 120), width=6)


def _xp_bell(d):
    ink = (45, 30, 30)
    d.ellipse((180, 20, 220, 60), fill=(245, 200, 60), outline=ink, width=6)
    d.chord((95, 40, 305, 290), 180, 360, fill=(245, 200, 60))
    d.polygon([(95, 165), (305, 165), (350, 315), (50, 315)], fill=(245, 200, 60))
    d.line((95, 165, 50, 315, 350, 315, 305, 165), fill=ink, width=8, joint="curve")
    d.arc((95, 40, 305, 290), 180, 360, fill=ink, width=8)
    d.rounded_rectangle((50, 300, 350, 330), 10, fill=(225, 170, 40), outline=ink, width=7)
    d.ellipse((165, 320, 235, 385), fill=(225, 170, 40), outline=ink, width=7)
    d.arc((130, 80, 190, 160), 200, 280, fill=(255, 240, 170), width=10)


def _xp_medal(d):
    ink = (45, 30, 30)
    _poly(d, [(110, 15), (190, 15), (245, 200), (165, 200)], (225, 60, 70), w=6)
    _poly(d, [(290, 15), (210, 15), (155, 200), (235, 200)], (70, 120, 225), w=6)
    d.ellipse((95, 165, 305, 375), fill=(245, 200, 60), outline=ink, width=8)
    d.ellipse((125, 195, 275, 345), fill=(250, 220, 100), outline=(205, 150, 30), width=6)
    c = (200, 270)
    pts = [(c[0] + (60 if k % 2 == 0 else 26) * math.cos(math.radians(k * 36 - 90)),
            c[1] + (60 if k % 2 == 0 else 26) * math.sin(math.radians(k * 36 - 90))) for k in range(10)]
    d.polygon(pts, fill=(225, 160, 30))


def _xp_dice(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((75, 75, 325, 325), 40, fill=(252, 252, 255), outline=ink, width=9)
    for x, y in ((140, 140), (260, 140), (200, 200), (140, 260), (260, 260)):
        d.ellipse((x - 20, y - 20, x + 20, y + 20), fill=ink)
    d.arc((95, 95, 160, 160), 200, 280, fill=(210, 215, 230), width=7)


def _xp_chess(d):
    ink = (45, 30, 30)
    for r in range(6):
        for c in range(6):
            d.rectangle((50 + c * 50, 100 + r * 45, 100 + c * 50, 145 + r * 45),
                        fill=(235, 215, 175) if (r + c) % 2 == 0 else (140, 95, 60))
    d.rectangle((50, 100, 350, 370), outline=ink, width=8)
    d.polygon([(170, 285), (230, 285), (245, 335), (155, 335)], fill=(35, 35, 45), outline=(235, 235, 240))
    d.polygon([(185, 220), (215, 220), (225, 290), (175, 290)], fill=(35, 35, 45), outline=(235, 235, 240))
    d.ellipse((172, 150, 228, 215), fill=(35, 35, 45), outline=(235, 235, 240), width=3)
    d.rectangle((190, 120, 210, 150), fill=(35, 35, 45), outline=(235, 235, 240), width=2)


def _xp_brush(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((180, 20, 220, 235), 18, fill=(245, 200, 60), outline=ink, width=7)
    d.rectangle((172, 225, 228, 285), fill=(190, 195, 210), outline=ink, width=6)
    for y in (240, 258, 275):
        d.line((173, y, 227, y), fill=(120, 125, 145), width=3)
    d.polygon([(175, 285), (225, 285), (240, 350), (200, 392), (160, 350)], fill=(225, 60, 80), outline=ink)
    d.arc((180, 300, 210, 360), 200, 280, fill=(255, 150, 160), width=6)


def _xp_globe(d):
    ink = (45, 30, 30)
    d.polygon([(185, 280), (215, 280), (225, 335), (175, 335)], fill=(170, 110, 60), outline=ink)
    d.ellipse((110, 330, 290, 385), fill=(170, 110, 60), outline=ink, width=7)
    d.ellipse((70, 30, 330, 290), fill=(80, 160, 235), outline=ink, width=8)
    d.polygon([(110, 110), (160, 85), (190, 125), (170, 180), (125, 165)], fill=(100, 190, 90))
    d.polygon([(215, 150), (265, 130), (300, 175), (270, 235), (225, 220)], fill=(100, 190, 90))
    d.arc((55, 15, 345, 305), 290, 70, fill=(245, 200, 60), width=10)
    d.arc((120, 45, 190, 120), 200, 280, fill=(210, 240, 255), width=8)


def _xp_telescope(d):
    ink = (45, 30, 30)
    c = (200, 190)
    for (x0, y0, x1, y1), col in (((30, 150, 150, 235), (225, 70, 70)), ((150, 163, 250, 222), (190, 195, 210)),
                                  ((250, 173, 350, 212), (245, 200, 60))):
        _poly(d, _rot([(x0, y0), (x1, y0 + 8), (x1, y1 - 8), (x0, y1)], -28, c), col, w=7)
    for x in (200, 150, 250):
        d.line((x, 215, x + (-60 if x == 150 else 60 if x == 250 else 0), 390), fill=ink, width=9)
    d.ellipse((315, 100, 345, 135), fill=(200, 235, 255), outline=ink, width=4)


def _xp_microscope(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((90, 340, 310, 385), 14, fill=(70, 72, 88), outline=ink, width=7)
    d.arc((120, 130, 340, 350), 280, 80, fill=ink, width=40)
    d.arc((130, 140, 330, 340), 280, 80, fill=(70, 72, 88), width=22)
    _poly(d, _rot([(155, 40), (205, 40), (205, 200), (155, 200)], 12, (180, 120)), (190, 195, 210), w=7)
    _poly(d, _rot([(165, 15), (195, 15), (195, 45), (165, 45)], 12, (180, 120)), (70, 72, 88), w=5)
    d.rectangle((110, 285, 230, 305), fill=(190, 195, 210), outline=ink, width=6)
    d.ellipse((195, 195, 225, 225), fill=(245, 200, 60), outline=ink, width=4)


def _xp_tube(d):
    ink = (45, 30, 30)
    d.ellipse((145, 270, 255, 380), fill=(235, 248, 255))
    d.rectangle((145, 40, 255, 325), fill=(235, 248, 255))
    d.rectangle((150, 190, 250, 325), fill=(110, 210, 120))
    d.ellipse((150, 270, 250, 375), fill=(110, 210, 120))
    d.line((145, 40, 145, 325), fill=ink, width=8)
    d.line((255, 40, 255, 325), fill=ink, width=8)
    d.arc((145, 270, 255, 380), 0, 180, fill=ink, width=8)
    d.rounded_rectangle((130, 25, 270, 55), 10, fill=(235, 248, 255), outline=ink, width=7)
    for x, y, r in ((180, 235, 10), (215, 280, 8), (195, 320, 6)):
        d.ellipse((x - r, y - r, x + r, y + r), outline=(220, 255, 225), width=4)
    d.line((160, 80, 160, 170), fill=(255, 255, 255), width=7)


def _xp_bus(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((25, 70, 375, 310), 30, fill=(250, 200, 50), outline=ink, width=8)
    for x in (45, 135, 225):
        d.rectangle((x, 100, x + 75, 170), fill=(160, 215, 250), outline=ink, width=5)
    d.rectangle((310, 100, 360, 215), fill=(160, 215, 250), outline=ink, width=5)
    d.line((300, 100, 300, 290), fill=ink, width=5)
    d.rectangle((25, 205, 300, 225), fill=(40, 40, 45))
    d.ellipse((335, 245, 365, 275), fill=(255, 250, 200), outline=ink, width=4)
    for cx in (100, 270):
        d.ellipse((cx - 42, 268, cx + 42, 352), fill=(40, 42, 55), outline=ink, width=6)
        d.ellipse((cx - 16, 294, cx + 16, 326), fill=(190, 195, 210))


def _xp_airplane(d):
    ink = (45, 30, 30)
    _poly(d, [(70, 185), (25, 90), (105, 90), (150, 185)], (225, 70, 70), w=7)
    _poly(d, [(185, 205), (265, 205), (205, 365), (160, 365)], (140, 150, 175), w=7)
    d.ellipse((25, 150, 375, 250), fill=(250, 250, 255), outline=ink, width=8)
    d.chord((300, 160, 375, 245), 280, 90, fill=(110, 190, 245))
    for x in range(95, 285, 36):
        d.ellipse((x, 185, x + 20, 205), fill=(110, 190, 245), outline=ink, width=3)
    d.line((60, 215, 330, 215), fill=(225, 70, 70), width=6)


def _xp_ship(d):
    ink = (45, 30, 30)
    d.rectangle((255, 70, 295, 140), fill=(225, 70, 70), outline=ink, width=6)
    d.rectangle((90, 125, 300, 200), fill=(250, 250, 255), outline=ink, width=7)
    d.rectangle((145, 85, 245, 130), fill=(250, 250, 255), outline=ink, width=7)
    for x in (110, 150, 190, 230):
        d.ellipse((x, 145, x + 28, 173), fill=(110, 190, 245), outline=ink, width=4)
    _poly(d, [(30, 195), (370, 195), (315, 310), (90, 310)], (60, 110, 200), w=8)
    d.line((60, 225, 345, 225), fill=(245, 245, 250), width=8)
    for k in range(6):
        d.arc((k * 70 - 30, 300, k * 70 + 40, 370), 200, 340, fill=(90, 170, 240), width=9)


def _xp_motorcycle(d):
    ink = (45, 30, 30)
    for cx in (80, 320):
        d.ellipse((cx - 62, 225, cx + 62, 349), outline=ink, width=16)
        d.ellipse((cx - 12, 275, cx + 12, 299), fill=(190, 195, 210), outline=ink, width=4)
    d.line((80, 287, 170, 250), fill=ink, width=14)
    d.line((320, 287, 290, 170), fill=ink, width=12)
    d.line((270, 150, 335, 150), fill=ink, width=12)
    d.rounded_rectangle((100, 185, 175, 215), 12, fill=(40, 40, 50), outline=ink, width=4)
    d.rounded_rectangle((165, 220, 265, 285), 12, fill=(150, 156, 175), outline=ink, width=6)
    d.ellipse((145, 150, 280, 235), fill=(225, 60, 60), outline=ink, width=7)
    d.ellipse((325, 160, 352, 190), fill=(255, 245, 170), outline=ink, width=4)


def _xp_tent(d):
    ink = (45, 30, 30)
    _poly(d, [(25, 345), (200, 50), (375, 345)], (240, 130, 50), w=9)
    _poly(d, [(135, 345), (200, 190), (265, 345)], (70, 50, 55), w=7)
    d.line((200, 190, 200, 345), fill=(240, 130, 50), width=5)
    d.line((200, 50, 200, 25), fill=ink, width=8)
    _poly(d, [(200, 25), (250, 38), (200, 52)], (225, 60, 70), w=4)
    d.line((15, 350, 385, 350), fill=(90, 170, 80), width=12)


def _xp_star(d):
    ink = (45, 30, 30)
    c = (200, 210)
    pts = [(c[0] + (175 if k % 2 == 0 else 72) * math.cos(math.radians(k * 36 - 90)),
            c[1] + (175 if k % 2 == 0 else 72) * math.sin(math.radians(k * 36 - 90))) for k in range(10)]
    _poly(d, pts, (250, 205, 50), w=9)
    d.line((140, 160, 175, 120), fill=(255, 240, 160), width=10)


def _xp_heart(d):
    ink = (45, 30, 30)
    pts = []
    for k in range(0, 360, 4):
        t = math.radians(k)
        pts.append((200 + 10.5 * 16 * math.sin(t) ** 3,
                    185 - 10.5 * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))))
    _poly(d, pts, (235, 60, 90), w=9)
    d.arc((95, 65, 175, 140), 200, 280, fill=(255, 175, 195), width=12)


PROP_NAMES.update({
    "iron": "مكواة", "hairdryer": "سشوار", "blender": "خلاط", "spoon": "معلقة", "fork": "شوكة", "plate": "طبق",
    "bowl": "سلطانية أو شوربة", "glass": "كوباية ميه", "corn": "درة", "carrot": "جزرة", "tomato": "طماطم",
    "potato": "بطاطس", "orange": "برتقالة", "strawberry": "فراولة", "grapes": "عنب", "lemon": "ليمونة",
    "mango": "مانجا", "popcorn": "فشار", "cactus": "صبار", "plant": "نبتة في أصيص", "mushroom": "عيش غراب",
    "duck": "بطة", "robot": "روبوت", "puzzle": "قطعة بازل", "pencil": "قلم رصاص", "ruler": "مسطرة",
    "paper": "ورقة", "folder": "ملف", "usb": "فلاشة", "mouse": "ماوس", "keyboard": "كيبورد",
    "gamepad": "دراع ألعاب", "tablet": "تابلت", "charger": "شاحن", "sunglasses": "نضارة شمس",
    "necklace": "سلسلة", "comb": "مشط", "perfume": "برفان", "soap": "صابونة", "towel": "فوطة",
    "ghost": "شبح أو عفريت", "pumpkin": "قرعة", "moon": "هلال أو قمر", "cloud": "سحابة", "lantern": "فانوس",
    "babybottle": "رضاعة", "ticket": "تذكرة", "compass": "بوصلة", "taxi": "تاكسي", "tuktuk": "توك توك",
    "train": "قطر", "helicopter": "هليكوبتر", "truck": "لوري أو عربية نقل", "basket": "سبت", "cart": "عربية تسوق",
})


def _xp_iron(d):
    ink = (45, 30, 30)
    d.arc((125, 50, 295, 200), 180, 360, fill=ink, width=26)
    _poly(d, [(60, 295), (340, 295), (300, 195), (230, 150), (110, 150), (75, 215)], (90, 150, 230), w=8)
    _poly(d, [(30, 340), (370, 340), (345, 290), (55, 290)], (190, 196, 212), w=8)
    d.ellipse((205, 205, 255, 255), fill=(250, 250, 255), outline=ink, width=5)
    d.line((120, 210, 170, 210), fill=(190, 215, 250), width=7)
    d.polygon([(90, 345), (110, 345), (100, 375)], fill=(150, 200, 250))
    d.polygon([(170, 345), (190, 345), (180, 380)], fill=(150, 200, 250))


def _xp_hairdryer(d):
    ink = (45, 30, 30)
    _poly(d, [(125, 160), (205, 160), (190, 370), (120, 370)], (80, 80, 100), w=8)
    d.rounded_rectangle((50, 60, 310, 175), 40, fill=(250, 120, 170), outline=ink, width=8)
    d.rounded_rectangle((300, 75, 372, 160), 12, fill=(190, 196, 212), outline=ink, width=7)
    for y in (95, 118, 141):
        d.line((310, y, 365, y), fill=ink, width=4)
    d.ellipse((150, 195, 178, 223), fill=(245, 200, 60), outline=ink, width=4)
    d.arc((75, 80, 150, 150), 200, 280, fill=(255, 190, 215), width=9)


def _xp_blender(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((95, 250, 305, 380), 22, fill=(60, 62, 78), outline=ink, width=8)
    for x in (150, 200, 250):
        d.ellipse((x - 14, 295, x + 14, 323), fill=(225, 70, 70) if x == 200 else (190, 195, 210), outline=ink, width=3)
    _poly(d, [(115, 55), (285, 55), (258, 255), (142, 255)], (215, 240, 252), w=8)
    _poly(d, [(128, 150), (272, 150), (258, 255), (142, 255)], (250, 120, 160), w=5)
    d.rounded_rectangle((105, 30, 295, 62), 10, fill=(60, 62, 78), outline=ink, width=7)
    d.line((160, 80, 170, 130), fill=(255, 255, 255), width=8)


def _xp_spoon(d):
    ink = (45, 30, 30)
    d.polygon([(188, 150), (212, 150), (222, 385), (178, 385)], fill=(200, 206, 220), outline=ink)
    d.line((188, 150, 178, 385), fill=ink, width=6)
    d.line((212, 150, 222, 385), fill=ink, width=6)
    d.line((178, 385, 222, 385), fill=ink, width=6)
    d.ellipse((135, 15, 265, 175), fill=(215, 220, 232), outline=ink, width=8)
    d.arc((155, 40, 215, 110), 200, 280, fill=(255, 255, 255), width=8)


def _xp_fork(d):
    ink = (45, 30, 30)
    d.polygon([(188, 150), (212, 150), (222, 385), (178, 385)], fill=(200, 206, 220), outline=ink)
    d.line((188, 150, 178, 385), fill=ink, width=6)
    d.line((212, 150, 222, 385), fill=ink, width=6)
    d.line((178, 385, 222, 385), fill=ink, width=6)
    d.rounded_rectangle((130, 85, 270, 170), 30, fill=(215, 220, 232), outline=ink, width=8)
    for x in (130, 168, 206, 244):
        d.rounded_rectangle((x, 20, x + 26, 110), 10, fill=(215, 220, 232), outline=ink, width=6)


def _xp_plate(d):
    ink = (45, 30, 30)
    d.ellipse((25, 90, 375, 330), fill=(252, 252, 255), outline=ink, width=8)
    d.ellipse((70, 120, 330, 300), fill=(238, 244, 252), outline=(150, 175, 215), width=6)
    d.ellipse((50, 100, 350, 320), outline=(120, 160, 225), width=5)
    d.ellipse((120, 150, 280, 270), fill=(255, 255, 255), outline=(210, 220, 235), width=3)


def _xp_bowl(d):
    ink = (45, 30, 30)
    for x in (150, 200, 250):
        d.arc((x - 18, 15, x + 18, 75), 270, 90, fill=(190, 195, 210), width=7)
        d.arc((x - 18, 55, x + 18, 115), 90, 270, fill=(190, 195, 210), width=7)
    d.chord((45, 120, 355, 380), 0, 180, fill=(80, 150, 235), outline=ink, width=8)
    d.ellipse((45, 140, 355, 215), fill=(80, 150, 235), outline=ink, width=8)
    d.ellipse((62, 150, 338, 205), fill=(245, 170, 60), outline=ink, width=4)
    d.ellipse((130, 160, 170, 182), fill=(100, 190, 90))
    d.ellipse((220, 165, 260, 187), fill=(100, 190, 90))
    d.rounded_rectangle((140, 372, 260, 392), 8, fill=(80, 150, 235), outline=ink, width=5)


def _xp_glass(d):
    ink = (45, 30, 30)
    d.polygon([(105, 60), (295, 60), (268, 360), (132, 360)], fill=(225, 244, 255))
    d.polygon([(112, 160), (288, 160), (268, 360), (132, 360)], fill=(130, 200, 245))
    d.line((105, 60, 132, 360), fill=ink, width=8)
    d.line((295, 60, 268, 360), fill=ink, width=8)
    d.line((132, 360, 268, 360), fill=ink, width=8)
    d.ellipse((105, 45, 295, 78), outline=ink, width=6)
    d.line((140, 95, 155, 235), fill=(255, 255, 255), width=9)
    d.line((250, 30, 215, 160), fill=(225, 70, 70), width=11)


def _xp_corn(d):
    ink = (45, 30, 30)
    _poly(d, [(200, 380), (60, 140), (110, 230), (170, 170)], (120, 190, 90), w=6)
    _poly(d, [(200, 380), (340, 140), (290, 230), (230, 170)], (120, 190, 90), w=6)
    d.ellipse((130, 20, 270, 330), fill=(250, 210, 60), outline=ink, width=8)
    for r in range(8):
        for c in range(4):
            x, y = 152 + c * 32 + (r % 2) * 14, 50 + r * 33
            d.ellipse((x, y, x + 24, y + 26), fill=(255, 235, 120), outline=(215, 165, 30), width=2)
    _poly(d, [(200, 380), (150, 215), (250, 215)], (120, 190, 90), w=6)


def _xp_carrot(d):
    ink = (45, 30, 30)
    for pts in ([(200, 95), (150, 15), (185, 15)], [(200, 95), (200, 5), (225, 5)], [(200, 95), (255, 20), (270, 50)]):
        _poly(d, pts, (100, 190, 80), w=5)
    _poly(d, [(130, 100), (270, 100), (205, 392)], (250, 140, 40), w=8)
    for y, x0, x1 in ((150, 150, 245), (210, 165, 235), (270, 180, 222)):
        d.line((x0, y, x1, y), fill=(210, 100, 20), width=6)


def _xp_tomato(d):
    ink = (45, 30, 30)
    d.ellipse((45, 90, 355, 360), fill=(230, 60, 55), outline=ink, width=8)
    c = (200, 108)
    pts = [(c[0] + (65 if k % 2 == 0 else 22) * math.cos(math.radians(k * 36 - 90)),
            c[1] + (65 if k % 2 == 0 else 22) * math.sin(math.radians(k * 36 - 90)) + 5) for k in range(10)]
    _poly(d, pts, (90, 175, 70), w=5)
    d.line((200, 100, 205, 45), fill=(90, 175, 70), width=10)
    d.arc((85, 140, 150, 230), 200, 280, fill=(255, 160, 150), width=12)


def _xp_potato(d):
    ink = (45, 30, 30)
    d.ellipse((40, 90, 360, 330), fill=(200, 150, 90), outline=ink, width=8)
    d.ellipse((60, 110, 220, 250), fill=(200, 150, 90))
    for x, y in ((120, 170), (230, 150), (270, 240), (160, 260), (210, 210), (110, 235)):
        d.ellipse((x - 8, y - 6, x + 8, y + 6), fill=(140, 95, 55))
    d.arc((75, 115, 150, 190), 200, 280, fill=(235, 200, 150), width=9)


def _xp_orange(d):
    ink = (45, 30, 30)
    d.ellipse((50, 70, 350, 360), fill=(250, 150, 40), outline=ink, width=8)
    for x, y in ((120, 160), (210, 130), (280, 200), (150, 250), (240, 280), (190, 210)):
        d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(215, 110, 20))
    _poly(d, [(205, 80), (285, 35), (275, 100)], (100, 190, 80), w=5)
    d.line((200, 80, 203, 55), fill=(110, 75, 40), width=9)
    d.arc((85, 105, 160, 200), 200, 280, fill=(255, 205, 140), width=11)


def _xp_strawberry(d):
    ink = (45, 30, 30)
    d.ellipse((60, 70, 340, 250), fill=(230, 55, 70), outline=ink, width=8)
    _poly(d, [(62, 170), (338, 170), (200, 385)], (230, 55, 70), w=8)
    d.ellipse((64, 72, 336, 250), fill=(230, 55, 70))
    d.polygon([(66, 165), (334, 165), (200, 380)], fill=(230, 55, 70))
    for x, y in ((130, 140), (200, 125), (270, 140), (160, 200), (240, 200), (200, 260), (200, 195)):
        d.ellipse((x - 6, y - 9, x + 6, y + 9), fill=(255, 225, 100))
    _poly(d, [(200, 90), (120, 50), (160, 110)], (90, 175, 70), w=5)
    _poly(d, [(200, 90), (280, 50), (240, 110)], (90, 175, 70), w=5)
    _poly(d, [(200, 95), (170, 20), (230, 20)], (90, 175, 70), w=5)


def _xp_grapes(d):
    ink = (45, 30, 30)
    d.line((205, 120, 215, 40), fill=(110, 75, 40), width=12)
    _poly(d, [(215, 55), (310, 30), (300, 105)], (100, 190, 80), w=5)
    pos = [(120, 140), (200, 140), (280, 140), (80, 215), (160, 215), (240, 215), (320, 215), (120, 290), (200, 290),
           (280, 290), (160, 360), (240, 360)]
    _blob(d, [(x - 38, y - 38, x + 38, y + 38) for x, y in pos], (140, 70, 200), w=5)
    for x, y in pos[::3]:
        d.arc((x - 25, y - 25, x, y), 200, 280, fill=(205, 165, 240), width=6)


def _xp_lemon(d):
    ink = (45, 30, 30)
    _poly(d, [(25, 200), (75, 160), (75, 240)], (250, 220, 60), w=7)
    _poly(d, [(375, 200), (325, 160), (325, 240)], (250, 220, 60), w=7)
    d.ellipse((60, 90, 340, 310), fill=(250, 220, 60), outline=ink, width=8)
    d.polygon([(66, 170), (66, 230), (40, 200)], fill=(250, 220, 60))
    d.polygon([(334, 170), (334, 230), (360, 200)], fill=(250, 220, 60))
    d.arc((100, 115, 180, 190), 200, 280, fill=(255, 245, 170), width=10)
    _poly(d, [(220, 100), (300, 60), (290, 125)], (100, 190, 80), w=5)


def _xp_mango(d):
    ink = (45, 30, 30)
    d.ellipse((60, 60, 340, 355), fill=(250, 170, 50), outline=ink, width=8)
    d.chord((70, 100, 330, 350), 20, 150, fill=(235, 90, 50))
    d.ellipse((62, 62, 338, 352), outline=ink, width=8)
    _poly(d, [(210, 70), (300, 30), (285, 100)], (100, 190, 80), w=5)
    d.line((205, 70, 210, 40), fill=(110, 75, 40), width=10)
    d.arc((95, 100, 170, 200), 200, 280, fill=(255, 225, 150), width=11)


def _xp_popcorn(d):
    ink = (45, 30, 30)
    _blob(d, [(70, 60, 160, 150), (140, 30, 230, 120), (215, 55, 305, 145), (100, 110, 190, 190), (200, 105, 290, 185),
              (260, 100, 340, 175), (60, 120, 130, 190)], (255, 248, 225), w=5)
    for x, y in ((115, 105), (185, 75), (260, 100), (145, 150), (245, 145)):
        d.ellipse((x - 6, y - 6, x + 6, y + 6), fill=(250, 205, 90))
    _poly(d, [(75, 175), (325, 175), (290, 385), (110, 385)], (250, 250, 255), w=8)
    for x0, x1 in ((115, 130), (175, 180), (225, 220), (275, 260)):
        d.polygon([(x0 - 10, 175), (x0 + 22, 175), (x1 + 15, 385), (x1 - 8, 385)], fill=(225, 60, 60))
    d.line((75, 175, 110, 385, 290, 385, 325, 175), fill=ink, width=8, joint="curve")
    d.line((75, 175, 325, 175), fill=ink, width=8)


def _xp_cactus(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((165, 30, 235, 300), 34, fill=(90, 175, 90), outline=ink, width=8)
    d.rounded_rectangle((70, 130, 115, 230), 20, fill=(90, 175, 90), outline=ink, width=7)
    d.rectangle((95, 205, 175, 235), fill=(90, 175, 90))
    d.rounded_rectangle((285, 100, 330, 200), 20, fill=(90, 175, 90), outline=ink, width=7)
    d.rectangle((225, 175, 305, 205), fill=(90, 175, 90))
    d.line((95, 205, 175, 205), fill=ink, width=7)
    d.line((225, 175, 305, 175), fill=ink, width=7)
    for x, y in ((190, 70), (215, 120), (190, 170), (215, 230), (85, 160), (310, 130)):
        d.line((x - 7, y - 5, x + 7, y + 5), fill=(255, 245, 200), width=4)
    _poly(d, [(110, 295), (290, 295), (265, 385), (135, 385)], (210, 110, 70), w=8)
    d.rectangle((100, 280, 300, 310), fill=(190, 90, 55), outline=ink, width=6)


def _xp_plant(d):
    ink = (45, 30, 30)
    for ang, ln in ((-50, 150), (-20, 175), (0, 190), (22, 175), (52, 150)):
        pts = _rot([(200, 250), (180, 250 - ln * 0.55), (200, 250 - ln), (220, 250 - ln * 0.55)], ang, (200, 250))
        _poly(d, pts, (90, 180, 85), w=5)
    _poly(d, [(105, 250), (295, 250), (265, 385), (135, 385)], (210, 110, 70), w=8)
    d.rectangle((95, 235, 305, 270), fill=(190, 90, 55), outline=ink, width=7)


def _xp_mushroom(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((145, 190, 255, 370), 28, fill=(250, 240, 215), outline=ink, width=8)
    d.chord((30, 40, 370, 340), 180, 360, fill=(225, 60, 60), outline=ink, width=8)
    for x, y, r in ((120, 150, 24), (200, 100, 28), (280, 150, 24), (160, 175, 14), (245, 185, 12)):
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 250, 240))


def _xp_duck(d):
    ink = (45, 30, 30)
    d.polygon([(300, 255), (385, 230), (370, 290), (300, 305)], fill=(250, 205, 55), outline=ink)
    d.ellipse((50, 190, 350, 360), fill=(250, 215, 60), outline=ink, width=8)
    d.ellipse((150, 40, 300, 195), fill=(250, 215, 60), outline=ink, width=8)
    d.ellipse((155, 190, 295, 220), fill=(250, 215, 60))
    _poly(d, [(285, 110), (385, 125), (285, 155)], (250, 130, 40), w=6)
    d.ellipse((240, 85, 268, 113), fill=ink)
    d.arc((90, 235, 220, 330), 200, 340, fill=(225, 175, 30), width=8)
    d.arc((165, 55, 215, 105), 200, 280, fill=(255, 245, 170), width=7)


def _xp_robot(d):
    ink = (45, 30, 30)
    d.line((200, 20, 200, 60), fill=ink, width=8)
    d.ellipse((182, 5, 218, 40), fill=(225, 60, 60), outline=ink, width=5)
    d.rounded_rectangle((85, 60, 315, 190), 26, fill=(190, 198, 215), outline=ink, width=8)
    for x in (130, 220):
        d.rounded_rectangle((x, 95, x + 52, 140), 8, fill=(100, 200, 250), outline=ink, width=5)
    d.rectangle((140, 158, 260, 175), fill=(70, 72, 88))
    for x in (160, 185, 210, 235):
        d.line((x, 158, x, 175), fill=(190, 198, 215), width=3)
    for x in (55, 315):
        d.rounded_rectangle((x, 90, x + 32, 150), 10, fill=(150, 158, 178), outline=ink, width=6)
    d.rounded_rectangle((120, 200, 280, 330), 20, fill=(190, 198, 215), outline=ink, width=8)
    d.ellipse((175, 225, 225, 275), fill=(245, 200, 60), outline=ink, width=5)
    for x in (60, 300):
        d.rounded_rectangle((x, 205, x + 40, 300), 14, fill=(150, 158, 178), outline=ink, width=6)
    for x in (135, 225):
        d.rounded_rectangle((x, 330, x + 42, 385), 10, fill=(150, 158, 178), outline=ink, width=6)


def _xp_puzzle(d):
    ink = (45, 30, 30)
    col = (80, 160, 235)
    for box in ((165, 50, 235, 120), (280, 165, 350, 235)):
        d.ellipse((box[0] - 6, box[1] - 6, box[2] + 6, box[3] + 6), fill=ink)
    d.rectangle((95, 95, 305, 305), fill=ink)
    d.rectangle((101, 101, 299, 299), fill=col)
    d.ellipse((165, 50, 235, 120), fill=col)
    d.ellipse((280, 165, 350, 235), fill=col)
    d.rectangle((165, 100, 235, 125), fill=col)
    d.rectangle((275, 165, 300, 235), fill=col)
    d.ellipse((70, 165, 130, 235), fill=(0, 0, 0, 0))
    d.arc((70, 165, 130, 235), 270, 90, fill=ink, width=7)
    d.arc((135, 120, 195, 180), 200, 280, fill=(160, 205, 250), width=8)


def _xp_pencil(d):
    ink = (45, 30, 30)
    _poly(d, [(300, 40), (350, 90), (130, 310), (80, 260)], (250, 205, 50), w=7)
    d.line((315, 55, 100, 270), fill=(225, 165, 30), width=6)
    _poly(d, [(80, 260), (130, 310), (45, 355)], (240, 205, 160), w=5)
    d.polygon([(58, 342), (45, 355), (70, 348)], fill=(60, 60, 70))
    _poly(d, [(300, 40), (350, 90), (330, 110), (280, 60)], (190, 196, 212), w=5)
    _poly(d, [(280, 60), (330, 110), (353, 87), (303, 37)], (240, 130, 160), w=0)
    d.polygon([(303, 37), (353, 87), (380, 60), (330, 10)], fill=(240, 130, 160), outline=ink)


def _xp_ruler(d):
    ink = (45, 30, 30)
    c = (200, 200)
    _poly(d, _rot([(25, 150), (375, 150), (375, 250), (25, 250)], -18, c), (250, 210, 70), w=8)
    for k in range(15):
        ln = 36 if k % 5 == 0 else 22
        a = _rot([(40 + k * 23.5, 150), (40 + k * 23.5, 150 + ln)], -18, c)
        d.line(a, fill=ink, width=4)


def _xp_paper(d):
    ink = (45, 30, 30)
    d.polygon([(80, 30), (270, 30), (330, 90), (330, 380), (80, 380)], fill=(252, 252, 255))
    d.line((80, 30, 270, 30, 330, 90, 330, 380, 80, 380, 80, 30), fill=ink, width=8, joint="curve")
    _poly(d, [(270, 30), (270, 90), (330, 90)], (215, 220, 235), w=6)
    for y in (140, 175, 210, 245, 280, 315):
        d.line((115, y, 295 if y != 315 else 220, y), fill=(130, 135, 155), width=7)


def _xp_folder(d):
    ink = (45, 30, 30)
    d.rectangle((100, 70, 300, 200), fill=(252, 252, 255), outline=ink, width=5)
    for y in (100, 130):
        d.line((120, y, 280, y), fill=(150, 155, 170), width=5)
    _poly(d, [(35, 110), (150, 110), (175, 140), (365, 140), (365, 355), (35, 355)], (240, 190, 70), w=8)
    d.rectangle((45, 175, 355, 345), fill=(250, 210, 100), outline=ink, width=7)


def _xp_usb(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((300, 160, 385, 240), 8, fill=(200, 205, 220), outline=ink, width=7)
    d.rectangle((325, 185, 345, 195), fill=ink)
    d.rectangle((325, 205, 345, 215), fill=ink)
    d.rounded_rectangle((20, 135, 310, 265), 32, fill=(60, 120, 225), outline=ink, width=8)
    d.ellipse((50, 175, 90, 225), fill=(30, 35, 50), outline=ink, width=5)
    d.rectangle((120, 150, 150, 250), fill=(50, 100, 195))
    d.arc((120, 150, 190, 215), 200, 280, fill=(150, 195, 250), width=7)


def _xp_mouse(d):
    ink = (45, 30, 30)
    d.line((200, 80, 200, 45, 235, 20, 235, 5), fill=ink, width=7, joint="curve")
    d.rounded_rectangle((110, 75, 290, 370), 85, fill=(200, 205, 220), outline=ink, width=8)
    d.line((110, 215, 290, 215), fill=ink, width=7)
    d.line((200, 80, 200, 215), fill=ink, width=7)
    d.rounded_rectangle((185, 120, 215, 175), 12, fill=(70, 72, 88), outline=ink, width=4)
    d.arc((130, 100, 190, 190), 200, 280, fill=(245, 248, 255), width=8)


def _xp_keyboard(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((20, 110, 380, 310), 24, fill=(70, 72, 88), outline=ink, width=8)
    for r in range(4):
        for c in range(9 if r < 3 else 1):
            if r < 3:
                x = 45 + c * 36 + r * 6
                d.rounded_rectangle((x, 135 + r * 42, x + 28, 168 + r * 42), 5, fill=(225, 230, 242))
    d.rounded_rectangle((100, 262, 300, 292), 6, fill=(225, 230, 242))


def _xp_gamepad(d):
    ink = (45, 30, 30)
    d.ellipse((25, 190, 140, 345), fill=(70, 72, 90), outline=ink, width=8)
    d.ellipse((260, 190, 375, 345), fill=(70, 72, 90), outline=ink, width=8)
    d.rounded_rectangle((45, 100, 355, 270), 60, fill=(70, 72, 90), outline=ink, width=8)
    d.rectangle((95, 160, 135, 210), fill=(200, 205, 220))
    d.rectangle((80, 175, 150, 195), fill=(200, 205, 220))
    d.rectangle((105, 150, 125, 220), fill=(200, 205, 220))
    for (x, y), c in (((285, 135), (80, 180, 90)), ((320, 170), (225, 60, 60)), ((250, 170), (80, 140, 230)),
                      ((285, 205), (250, 205, 50))):
        d.ellipse((x - 17, y - 17, x + 17, y + 17), fill=c, outline=ink, width=4)
    d.ellipse((135, 225, 185, 275), fill=(40, 42, 55), outline=(190, 195, 210), width=4)
    d.ellipse((215, 225, 265, 275), fill=(40, 42, 55), outline=(190, 195, 210), width=4)


def _xp_tablet(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((70, 25, 330, 375), 28, fill=(60, 62, 78), outline=ink, width=8)
    d.rounded_rectangle((92, 55, 308, 330), 10, fill=(120, 200, 250))
    for r in range(3):
        for c in range(3):
            d.rounded_rectangle((110 + c * 66, 80 + r * 66, 160 + c * 66, 130 + r * 66), 10,
                                fill=((250, 130, 60), (110, 200, 110), (250, 205, 50), (230, 80, 110), (150, 110, 220))[(r + c) % 5])
    d.ellipse((187, 340, 213, 366), outline=(190, 195, 210), width=4)


def _xp_charger(d):
    ink = (45, 30, 30)
    d.line((200, 270, 200, 340, 260, 360, 330, 345, 350, 395), fill=ink, width=14, joint="curve")
    d.line((200, 270, 200, 340, 260, 360, 330, 345, 350, 395), fill=(250, 250, 255), width=8, joint="curve")
    for x in (160, 225):
        d.rectangle((x, 55, x + 16, 120), fill=(190, 195, 210), outline=ink, width=4)
    d.rounded_rectangle((115, 115, 285, 275), 24, fill=(250, 250, 255), outline=ink, width=8)
    d.ellipse((185, 175, 215, 205), fill=(110, 190, 245), outline=ink, width=4)
    d.arc((135, 135, 190, 200), 200, 280, fill=(215, 225, 240), width=7)


def _xp_sunglasses(d):
    ink = (45, 30, 30)
    for x in (25, 205):
        d.rounded_rectangle((x, 130, x + 170, 260), 45, fill=(35, 36, 48), outline=ink, width=9)
        d.line((x + 35, 155, x + 70, 150), fill=(120, 130, 160), width=8)
    d.arc((160, 135, 240, 200), 200, 340, fill=ink, width=12)
    d.line((25, 160, 8, 135), fill=ink, width=12)
    d.line((375, 160, 392, 135), fill=ink, width=12)


def _xp_necklace(d):
    ink = (45, 30, 30)
    d.arc((55, 25, 345, 325), 15, 165, fill=ink, width=15)
    d.arc((55, 25, 345, 325), 15, 165, fill=(250, 205, 60), width=8)
    d.polygon([(200, 335), (170, 360), (200, 395), (230, 360)], fill=(225, 55, 85), outline=ink)
    d.ellipse((188, 318, 212, 342), fill=(250, 205, 60), outline=ink, width=4)
    d.line((185, 355, 200, 340), fill=(255, 190, 205), width=5)


def _xp_comb(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((25, 105, 375, 185), 20, fill=(80, 150, 235), outline=ink, width=8)
    for x in range(40, 365, 17):
        d.rectangle((x, 180, x + 11, 330), fill=(80, 150, 235), outline=ink, width=3)
    d.rectangle((30, 175, 370, 190), fill=(80, 150, 235))
    d.line((60, 130, 200, 130), fill=(160, 205, 250), width=8)


def _xp_perfume(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((165, 40, 235, 115), 10, fill=(245, 200, 60), outline=ink, width=7)
    d.rectangle((180, 110, 220, 150), fill=(190, 195, 210), outline=ink, width=5)
    d.rounded_rectangle((100, 145, 300, 365), 36, fill=(250, 150, 190), outline=ink, width=8)
    d.rounded_rectangle((135, 215, 265, 310), 12, fill=(255, 245, 250), outline=ink, width=4)
    d.polygon([(200, 285), (165, 252), (200, 230), (235, 252)], fill=(235, 60, 100))
    d.arc((120, 160, 175, 225), 200, 280, fill=(255, 225, 240), width=9)
    d.line((315, 70, 345, 45), fill=(190, 195, 210), width=5)
    d.line((320, 105, 360, 105), fill=(190, 195, 210), width=5)


def _xp_soap(d):
    ink = (45, 30, 30)
    for x, y, r in ((95, 100, 38), (170, 55, 28), (250, 95, 34), (330, 60, 22)):
        d.ellipse((x - r, y - r, x + r, y + r), fill=(235, 248, 255), outline=(120, 180, 235), width=5)
        d.arc((x - r * 0.6, y - r * 0.6, x, y), 200, 280, fill=(255, 255, 255), width=4)
    d.rounded_rectangle((50, 165, 350, 340), 55, fill=(130, 205, 245), outline=ink, width=8)
    d.rounded_rectangle((100, 205, 300, 300), 30, outline=(80, 160, 215), width=6)
    d.arc((85, 185, 150, 245), 200, 280, fill=(215, 240, 255), width=9)


def _xp_towel(d):
    ink = (45, 30, 30)
    d.rectangle((60, 90, 340, 330), fill=(60, 170, 175), outline=ink, width=8)
    for y in (140, 255):
        d.rectangle((60, y, 340, y + 38), fill=(250, 250, 255))
    for x in range(70, 335, 18):
        d.line((x, 330, x - 2, 370), fill=(60, 170, 175), width=7)
    d.line((60, 90, 60, 330), fill=ink, width=8)
    d.rectangle((60, 90, 340, 110), fill=(45, 140, 145), outline=ink, width=5)


def _xp_ghost(d):
    ink = (45, 30, 30)
    head = [(200 + 120 * math.cos(math.radians(a)), 150 + 120 * math.sin(math.radians(a))) for a in range(180, 361, 6)]
    feet = [(320, 375), (280, 340), (240, 378), (200, 340), (160, 378), (120, 340), (80, 375)]
    _poly(d, head + feet, (250, 250, 255), w=8)
    d.ellipse((140, 120, 180, 180), fill=ink)
    d.ellipse((220, 120, 260, 180), fill=ink)
    d.ellipse((180, 200, 220, 250), fill=ink)
    d.arc((100, 60, 160, 120), 200, 280, fill=(215, 222, 240), width=8)


def _xp_pumpkin(d):
    ink = (45, 30, 30)
    for box in ((30, 100, 200, 350), (200, 100, 370, 350)):
        d.ellipse(box, fill=(245, 135, 40), outline=ink, width=8)
    d.ellipse((95, 90, 305, 360), fill=(250, 150, 50), outline=ink, width=8)
    d.arc((140, 100, 260, 355), 90, 270, fill=(205, 100, 25), width=6)
    d.arc((140, 100, 260, 355), 270, 90, fill=(205, 100, 25), width=6)
    d.rounded_rectangle((185, 40, 220, 110), 10, fill=(90, 150, 70), outline=ink, width=6)
    d.arc((205, 50, 290, 130), 180, 280, fill=(90, 150, 70), width=7)


def _xp_moon(d):
    ink = (45, 30, 30)
    d.ellipse((55, 25, 345, 375), fill=ink)
    d.ellipse((62, 32, 338, 368), fill=(250, 215, 80))
    d.ellipse((135, 5, 395, 335), fill=(0, 0, 0, 0))
    d.arc((135, 5, 395, 335), 105, 255, fill=ink, width=8)
    for x, y, r in ((120, 150, 14), (110, 250, 10)):
        d.ellipse((x - r, y - r, x + r, y + r), fill=(225, 185, 55))


def _xp_cloud(d):
    ink = (45, 30, 30)
    _blob(d, [(50, 170, 170, 290), (130, 90, 280, 250), (220, 140, 350, 280), (90, 200, 320, 300)], (238, 245, 252), w=8)
    d.rounded_rectangle((90, 215, 320, 295), 40, fill=(238, 245, 252))
    d.arc((150, 105, 220, 175), 200, 280, fill=(255, 255, 255), width=9)
    for x in (130, 200, 270):
        d.line((x, 315, x - 18, 365), fill=(90, 160, 235), width=9)


def _xp_lantern(d):
    ink = (45, 30, 30)
    d.arc((170, 5, 230, 70), 180, 360, fill=ink, width=8)
    d.chord((135, 50, 265, 150), 180, 360, fill=(245, 200, 60), outline=ink, width=7)
    d.rectangle((120, 100, 280, 118), fill=(245, 200, 60), outline=ink, width=6)
    d.rectangle((125, 118, 275, 290), fill=(255, 232, 150), outline=ink, width=7)
    for k, c in enumerate(((225, 60, 70), (80, 190, 100), (250, 160, 40), (70, 130, 225))):
        x0 = 135 + k * 33
        d.rectangle((x0, 128, x0 + 27, 280), fill=c, outline=ink, width=3)
    d.rectangle((120, 285, 280, 305), fill=(245, 200, 60), outline=ink, width=6)
    _poly(d, [(135, 305), (265, 305), (230, 350), (170, 350)], (245, 200, 60), w=6)
    d.line((200, 350, 200, 372), fill=ink, width=6)
    d.ellipse((186, 368, 214, 396), fill=(245, 200, 60), outline=ink, width=5)


def _xp_babybottle(d):
    ink = (45, 30, 30)
    d.chord((155, 25, 245, 135), 180, 360, fill=(250, 200, 190), outline=ink, width=7)
    d.polygon([(165, 80), (235, 80), (245, 135), (155, 135)], fill=(250, 200, 190))
    d.rounded_rectangle((125, 120, 275, 165), 14, fill=(110, 190, 245), outline=ink, width=7)
    d.rounded_rectangle((135, 160, 265, 380), 30, fill=(245, 250, 255), outline=ink, width=8)
    d.rounded_rectangle((141, 230, 259, 374), 26, fill=(255, 255, 255))
    for y in (200, 240, 280, 320):
        d.line((135, y, 170, y), fill=ink, width=4)
    d.arc((150, 185, 190, 245), 200, 280, fill=(220, 235, 250), width=7)


def _xp_ticket(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((25, 100, 375, 300), 16, fill=(250, 205, 60), outline=ink, width=8)
    d.ellipse((5, 170, 55, 230), fill=(0, 0, 0, 0))
    d.ellipse((345, 170, 395, 230), fill=(0, 0, 0, 0))
    d.arc((5, 170, 55, 230), 270, 90, fill=ink, width=7)
    d.arc((345, 170, 395, 230), 90, 270, fill=ink, width=7)
    for y in range(115, 290, 22):
        d.line((290, y, 290, y + 11), fill=ink, width=5)
    for y, x1 in ((145, 240), (185, 200), (225, 235), (265, 170)):
        d.line((70, y, x1, y), fill=(190, 135, 30), width=9)


def _xp_compass(d):
    ink = (45, 30, 30)
    d.ellipse((40, 40, 360, 360), fill=(245, 200, 60), outline=ink, width=9)
    d.ellipse((75, 75, 325, 325), fill=(252, 250, 240), outline=ink, width=6)
    for k in range(8):
        a = math.radians(k * 45)
        d.line((200 + 100 * math.sin(a), 200 - 100 * math.cos(a), 200 + 118 * math.sin(a), 200 - 118 * math.cos(a)),
               fill=ink, width=6 if k % 2 == 0 else 3)
    _poly(d, _rot([(200, 200), (180, 200), (200, 100), (220, 200)], 35, (200, 200)), (225, 60, 65), w=4)
    _poly(d, _rot([(200, 200), (180, 200), (200, 300), (220, 200)], 35, (200, 200)), (250, 250, 255), w=4)
    d.ellipse((190, 190, 210, 210), fill=ink)
    d.rectangle((188, 20, 212, 42), fill=(245, 200, 60), outline=ink, width=5)


def _xp_taxi(d):
    ink = (45, 30, 30)
    d.rectangle((165, 85, 235, 125), fill=(250, 250, 255), outline=ink, width=6)
    _poly(d, [(95, 200), (140, 125), (265, 125), (320, 200)], (250, 205, 50), w=8)
    _poly(d, [(112, 195), (148, 140), (195, 140), (195, 195)], (170, 220, 250), w=5)
    _poly(d, [(210, 195), (210, 140), (255, 140), (298, 195)], (170, 220, 250), w=5)
    d.rounded_rectangle((25, 190, 375, 300), 28, fill=(250, 205, 50), outline=ink, width=8)
    for k in range(14):
        d.rectangle((40 + k * 23, 232, 60 + k * 23, 247), fill=ink if k % 2 == 0 else (255, 255, 255))
    d.ellipse((335, 205, 368, 232), fill=(255, 250, 215), outline=ink, width=4)
    for cx in (110, 290):
        d.ellipse((cx - 44, 256, cx + 44, 344), fill=(40, 42, 55), outline=ink, width=6)
        d.ellipse((cx - 18, 282, cx + 18, 318), fill=(190, 195, 210))


def _xp_tuktuk(d):
    ink = (45, 30, 30)
    _poly(d, [(110, 65), (330, 65), (355, 105), (100, 105)], (50, 55, 70), w=7)
    for x in (120, 325):
        d.line((x, 105, x, 215), fill=ink, width=8)
    _poly(d, [(35, 215), (110, 150), (140, 215), (340, 215), (360, 300), (35, 300)], (60, 180, 100), w=8)
    d.rectangle((150, 150, 330, 215), fill=(250, 220, 150), outline=ink, width=5)
    d.line((60, 215, 25, 185), fill=ink, width=9)
    d.ellipse((20, 235, 50, 262), fill=(255, 250, 200), outline=ink, width=4)
    for cx, cy, r in ((70, 320, 42), (270, 320, 48)):
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(40, 42, 55), outline=ink, width=6)
        d.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=(190, 195, 210))


def _xp_train(d):
    ink = (45, 30, 30)
    for x, y, r in ((75, 55, 22), (50, 25, 16)):
        d.ellipse((x - r, y - r, x + r, y + r), fill=(215, 220, 232), outline=ink, width=4)
    d.rectangle((70, 80, 115, 150), fill=(60, 62, 78), outline=ink, width=6)
    d.rounded_rectangle((35, 140, 255, 285), 28, fill=(225, 70, 70), outline=ink, width=8)
    d.rectangle((235, 85, 365, 290), fill=(70, 130, 225), outline=ink, width=8)
    d.rectangle((225, 70, 375, 95), fill=(60, 62, 78), outline=ink, width=6)
    d.rectangle((265, 115, 335, 175), fill=(170, 220, 250), outline=ink, width=5)
    _poly(d, [(35, 285), (35, 335), (12, 335)], (60, 62, 78), w=5)
    d.rectangle((20, 280, 375, 300), fill=(60, 62, 78), outline=ink, width=5)
    for cx, r in ((95, 38), (180, 38), (305, 48)):
        d.ellipse((cx - r, 335 - r, cx + r, 335 + r), fill=(60, 62, 78), outline=ink, width=6)
        d.ellipse((cx - 14, 321, cx + 14, 349), fill=(245, 200, 60))


def _xp_helicopter(d):
    ink = (45, 30, 30)
    d.line((30, 85, 370, 85), fill=ink, width=10)
    d.line((200, 85, 200, 140), fill=ink, width=12)
    _poly(d, [(270, 185), (380, 150), (390, 190), (275, 225)], (225, 60, 65), w=7)
    d.ellipse((372, 130, 396, 210), outline=ink, width=6)
    d.ellipse((60, 130, 300, 265), fill=(225, 60, 65), outline=ink, width=8)
    d.chord((75, 145, 200, 235), 180, 360, fill=(170, 220, 250), outline=ink, width=6)
    d.line((90, 300, 290, 300), fill=ink, width=10)
    d.line((130, 262, 120, 300), fill=ink, width=8)
    d.line((235, 262, 245, 300), fill=ink, width=8)
    d.arc((60, 285, 130, 320), 90, 270, fill=ink, width=8)


def _xp_truck(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((20, 70, 250, 290), 14, fill=(250, 250, 255), outline=ink, width=8)
    d.rectangle((40, 130, 230, 160), fill=(225, 60, 65))
    _poly(d, [(250, 130), (320, 130), (375, 205), (375, 290), (250, 290)], (70, 130, 225), w=8)
    _poly(d, [(268, 150), (310, 150), (345, 205), (268, 205)], (170, 220, 250), w=5)
    d.rectangle((16, 280, 385, 300), fill=(60, 62, 78), outline=ink, width=5)
    for cx in (85, 175, 315):
        d.ellipse((cx - 42, 258, cx + 42, 342), fill=(40, 42, 55), outline=ink, width=6)
        d.ellipse((cx - 16, 284, cx + 16, 316), fill=(190, 195, 210))


def _xp_basket(d):
    ink = (45, 30, 30)
    d.arc((90, 20, 310, 250), 190, 350, fill=ink, width=26)
    d.arc((90, 20, 310, 250), 190, 350, fill=(190, 135, 70), width=14)
    _poly(d, [(40, 170), (360, 170), (320, 370), (80, 370)], (210, 155, 85), w=8)
    for y in range(200, 370, 38):
        d.line((46 + (y - 170) * 0.2, y, 354 - (y - 170) * 0.2, y), fill=(165, 110, 55), width=8)
    for x in range(95, 330, 50):
        d.line((x, 175, x - (x - 200) * 0.25, 368), fill=(165, 110, 55), width=6)
    d.rounded_rectangle((30, 150, 370, 185), 14, fill=(190, 135, 70), outline=ink, width=7)


def _xp_cart(d):
    ink = (45, 30, 30)
    d.line((20, 60, 75, 60, 105, 140), fill=ink, width=14, joint="curve")
    _poly(d, [(70, 115), (365, 115), (320, 270), (115, 270)], (195, 200, 215), w=8)
    for k in range(1, 5):
        x = 70 + k * 59
        d.line((x, 118, x - 15 + k * 3, 268), fill=ink, width=5)
    for y in (160, 215):
        d.line((82 + (y - 115) * 0.3, y, 355 - (y - 115) * 0.3, y), fill=ink, width=5)
    d.line((115, 270, 340, 270), fill=ink, width=8)
    for cx in (140, 300):
        d.ellipse((cx - 28, 300, cx + 28, 356), fill=(60, 62, 78), outline=ink, width=6)
        d.ellipse((cx - 9, 319, cx + 9, 337), fill=(190, 195, 210))
    d.rectangle((150, 75, 260, 118), fill=(250, 130, 60), outline=ink, width=5)


# ---------- إكسسوارات إضافية (دفعة 2) ----------
def _hexpts(cx, cy, r):
    return [(cx + r * math.cos(math.radians(60 * k + 30)), cy + r * math.sin(math.radians(60 * k + 30))) for k in range(6)]


def _xp_pillow(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((50, 110, 350, 290), 60, fill=(150, 190, 240), outline=ink, width=8)
    d.arc((90, 140, 310, 260), 200, 340, fill=(110, 150, 210), width=6)
    for x, y in ((64, 124), (336, 124), (64, 276), (336, 276)):
        d.ellipse((x - 12, y - 12, x + 12, y + 12), fill=(240, 200, 90), outline=ink, width=4)


def _xp_kettle(d):
    ink = (45, 30, 30)
    d.line([(250, 175), (325, 175), (325, 265), (262, 268)], fill=ink, width=14, joint="curve")
    _poly(d, [(100, 190), (45, 135), (30, 150), (92, 245)], (200, 205, 220), w=7)
    _poly(d, [(100, 165), (85, 300), (265, 300), (250, 165)], (200, 205, 220), w=8)
    d.rounded_rectangle((105, 140, 245, 172), 12, fill=(160, 165, 185), outline=ink, width=7)
    d.ellipse((165, 108, 185, 140), fill=(225, 60, 65), outline=ink, width=5)
    d.rounded_rectangle((70, 296, 280, 316), 8, fill=(60, 62, 78), outline=ink, width=5)
    d.line((120, 190, 120, 280), fill=(235, 238, 248), width=7)


def _xp_toaster(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((95, 95, 165, 160), 14, fill=(235, 190, 120), outline=ink, width=6)
    d.rounded_rectangle((235, 95, 305, 160), 14, fill=(235, 190, 120), outline=ink, width=6)
    d.rounded_rectangle((50, 150, 350, 290), 28, fill=(205, 210, 225), outline=ink, width=8)
    d.rectangle((85, 147, 175, 163), fill=ink)
    d.rectangle((225, 147, 315, 163), fill=ink)
    d.ellipse((290, 205, 325, 240), fill=(225, 60, 65), outline=ink, width=5)
    d.rectangle((70, 262, 250, 276), fill=(150, 155, 175))
    d.rectangle((75, 288, 110, 310), fill=ink)
    d.rectangle((290, 288, 325, 310), fill=ink)


def _xp_microwave(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((35, 110, 365, 300), 20, fill=(225, 228, 238), outline=ink, width=8)
    d.rounded_rectangle((55, 130, 255, 280), 12, fill=(70, 80, 100), outline=ink, width=6)
    d.ellipse((90, 190, 220, 250), fill=(250, 215, 120), outline=ink, width=4)
    d.line((275, 130, 275, 280), fill=ink, width=5)
    for y in (155, 200, 245):
        d.ellipse((290, y - 15, 330, y + 15), fill=(170, 175, 195), outline=ink, width=4)
    d.rectangle((60, 300, 100, 318), fill=ink)
    d.rectangle((300, 300, 340, 318), fill=ink)


def _xp_jar(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((95, 120, 305, 320), 40, fill=(250, 190, 60), outline=ink, width=8)
    d.rounded_rectangle((105, 90, 295, 128), 10, fill=(225, 60, 65), outline=ink, width=7)
    d.rounded_rectangle((125, 185, 275, 275), 10, fill=(255, 250, 235), outline=ink, width=5)
    for cx, cy in ((175, 215), (225, 215), (200, 252)):
        _poly(d, _hexpts(cx, cy, 20), (250, 190, 60), w=4)
    d.line((120, 150, 120, 290), fill=(255, 225, 130), width=8)


def _xp_calculator(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((95, 40, 305, 360), 24, fill=(75, 85, 110), outline=ink, width=8)
    d.rounded_rectangle((120, 65, 280, 125), 8, fill=(190, 235, 200), outline=ink, width=5)
    for r in range(4):
        for c in range(3):
            x, y = 135 + c * 65, 165 + r * 48
            d.rounded_rectangle((x - 22, y - 17, x + 22, y + 17), 6,
                                fill=(250, 150, 50) if c == 2 else (235, 235, 245), outline=ink, width=3)


def _xp_stamp(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((165, 35, 235, 165), 26, fill=(160, 95, 60), outline=ink, width=7)
    d.rounded_rectangle((105, 160, 295, 210), 10, fill=(190, 120, 70), outline=ink, width=7)
    d.rectangle((125, 210, 275, 255), fill=(120, 70, 45), outline=ink, width=6)
    d.rounded_rectangle((55, 290, 345, 345), 12, fill=(225, 60, 65), outline=ink, width=7)
    d.rectangle((75, 266, 325, 292), fill=(235, 90, 95))


def _xp_printer(d):
    ink = (45, 30, 30)
    d.rectangle((115, 55, 285, 150), fill=(250, 250, 255), outline=ink, width=6)
    d.rounded_rectangle((40, 140, 360, 280), 20, fill=(205, 210, 225), outline=ink, width=8)
    d.rectangle((70, 175, 250, 195), fill=(60, 62, 78))
    d.ellipse((300, 172, 330, 202), fill=(60, 190, 90), outline=ink, width=4)
    d.rectangle((100, 245, 300, 355), fill=(250, 250, 255), outline=ink, width=6)
    for y in (270, 295, 320):
        d.line((120, y, 280, y), fill=(150, 155, 175), width=5)


def _xp_drone(d):
    ink = (45, 30, 30)
    for x1, y1, x2, y2 in ((150, 190, 85, 150), (250, 190, 315, 150), (150, 215, 85, 255), (250, 215, 315, 255)):
        d.line((x1, y1, x2, y2), fill=ink, width=12)
    d.rounded_rectangle((145, 165, 255, 235), 22, fill=(70, 80, 105), outline=ink, width=7)
    d.ellipse((180, 185, 220, 225), fill=(120, 200, 255), outline=ink, width=5)
    for x, y in ((85, 150), (315, 150), (85, 255), (315, 255)):
        d.ellipse((x - 50, y - 10, x + 50, y + 10), fill=(190, 195, 210), outline=ink, width=4)
        d.ellipse((x - 8, y - 8, x + 8, y + 8), fill=ink)


def _xp_skateboard(d):
    ink = (45, 30, 30)
    for cx in (105, 295):
        d.rectangle((cx - 20, 225, cx + 20, 245), fill=(150, 155, 175), outline=ink, width=4)
        d.ellipse((cx - 34, 238, cx + 34, 306), fill=(70, 130, 225), outline=ink, width=7)
        d.ellipse((cx - 11, 261, cx + 11, 283), fill=(230, 235, 250), outline=ink, width=3)
    d.rounded_rectangle((35, 185, 365, 232), 24, fill=(250, 170, 60), outline=ink, width=8)
    d.line((80, 208, 320, 208), fill=(225, 60, 65), width=7)


def _xp_yoyo(d):
    ink = (45, 30, 30)
    d.line((200, 15, 200, 135), fill=ink, width=5)
    d.ellipse((88, 128, 312, 352), fill=(225, 60, 65), outline=ink, width=8)
    d.ellipse((140, 180, 260, 300), fill=(250, 210, 70), outline=ink, width=6)
    d.ellipse((182, 222, 218, 258), fill=ink)
    d.arc((105, 145, 295, 335), 200, 250, fill=(255, 160, 165), width=9)


def _xp_trumpet(d):
    ink = (45, 30, 30)
    gold = (245, 200, 70)
    d.rounded_rectangle((120, 212, 270, 275), 30, outline=ink, width=8)
    d.rounded_rectangle((90, 185, 305, 215), 14, fill=gold, outline=ink, width=7)
    _poly(d, [(300, 192), (372, 125), (372, 275), (300, 208)], gold, w=7)
    d.ellipse((352, 125, 392, 275), fill=(220, 160, 40), outline=ink, width=6)
    for x in (160, 200, 240):
        d.rectangle((x - 8, 145, x + 8, 188), fill=(210, 215, 230), outline=ink, width=4)
        d.ellipse((x - 13, 130, x + 13, 152), fill=(250, 230, 150), outline=ink, width=4)
    d.rounded_rectangle((52, 192, 94, 208), 6, fill=(210, 215, 230), outline=ink, width=5)


def _xp_violin(d):
    ink = (45, 30, 30)
    wood = (190, 100, 50)
    d.rectangle((188, 40, 212, 150), fill=(60, 40, 35), outline=ink, width=4)
    d.ellipse((182, 15, 218, 52), fill=wood, outline=ink, width=5)
    d.ellipse((115, 205, 285, 345), fill=wood, outline=ink, width=8)
    d.ellipse((135, 130, 265, 240), fill=wood, outline=ink, width=8)
    d.ellipse((140, 185, 260, 255), fill=wood)
    d.line((167, 225, 167, 275), fill=ink, width=6)
    d.line((233, 225, 233, 275), fill=ink, width=6)
    d.line((172, 270, 228, 270), fill=(250, 230, 180), width=7)
    for x in (193, 207):
        d.line((x, 50, x, 285), fill=(235, 235, 235), width=2)
    d.line((70, 345, 335, 95), fill=(150, 100, 50), width=9)
    d.line((78, 335, 326, 100), fill=(250, 250, 250), width=3)


def _xp_piano(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((30, 80, 370, 200), 14, fill=(70, 60, 80), outline=ink, width=8)
    d.rectangle((30, 195, 370, 300), fill=(250, 250, 255), outline=ink, width=6)
    w = 340 / 7
    for i in range(1, 7):
        d.line((30 + i * w, 197, 30 + i * w, 298), fill=ink, width=4)
    for i in (1, 2, 4, 5, 6):
        x = 30 + i * w
        d.rectangle((x - 12, 197, x + 12, 262), fill=ink)
    d.rectangle((50, 300, 85, 355), fill=(70, 60, 80), outline=ink, width=5)
    d.rectangle((315, 300, 350, 355), fill=(70, 60, 80), outline=ink, width=5)
    d.rounded_rectangle((85, 105, 315, 165), 8, fill=(100, 90, 115))


def _xp_cupcake(d):
    ink = (45, 30, 30)
    _poly(d, [(105, 230), (295, 230), (265, 345), (135, 345)], (225, 60, 65), w=7)
    for x0, x1 in ((150, 160), (200, 200), (250, 240)):
        d.line((x0, 235, x1, 340), fill=(255, 150, 150), width=5)
    d.ellipse((90, 160, 310, 265), fill=(255, 170, 200), outline=ink, width=7)
    d.ellipse((125, 100, 275, 200), fill=(255, 190, 215), outline=ink, width=7)
    d.ellipse((165, 55, 235, 125), fill=(255, 210, 225), outline=ink, width=6)
    d.ellipse((182, 28, 218, 64), fill=(220, 40, 60), outline=ink, width=4)
    for x, y, c in ((135, 200, (250, 215, 70)), (250, 190, (70, 130, 225)), (200, 175, (60, 190, 90)), (170, 135, (225, 60, 65))):
        d.line((x, y, x + 12, y - 8), fill=c, width=6)


def _xp_pineapple(d):
    ink = (45, 30, 30)
    green = (70, 170, 80)
    for pts in ([(195, 140), (105, 75), (132, 38), (208, 118)], [(178, 135), (200, 8), (222, 135)],
                [(205, 140), (295, 75), (268, 38), (192, 118)]):
        _poly(d, pts, green, w=5)
    d.ellipse((110, 120, 290, 355), fill=(245, 190, 50), outline=ink, width=8)
    for r in range(4):
        for c in range(3):
            x, y = 160 + c * 40 + (r % 2) * 20 - 10, 170 + r * 45
            d.line((x - 8, y - 8, x + 8, y + 8), fill=(190, 120, 30), width=4)
            d.line((x - 8, y + 8, x + 8, y - 8), fill=(190, 120, 30), width=4)


def _xp_cherry(d):
    ink = (45, 30, 30)
    d.line((200, 50, 135, 245), fill=(90, 140, 60), width=9)
    d.line((200, 50, 275, 255), fill=(90, 140, 60), width=9)
    _poly(d, [(200, 50), (255, 22), (275, 62), (215, 72)], (70, 170, 80), w=5)
    for x, y in ((135, 285), (275, 295)):
        d.ellipse((x - 52, y - 52, x + 52, y + 52), fill=(200, 30, 55), outline=ink, width=7)
        d.ellipse((x - 30, y - 32, x - 10, y - 8), fill=(255, 150, 160))


def _xp_eggplant(d):
    ink = (45, 30, 30)
    purple = (110, 60, 150)
    d.ellipse((115, 160, 300, 355), fill=purple, outline=ink, width=8)
    d.ellipse((150, 80, 255, 240), fill=purple, outline=ink, width=8)
    d.ellipse((130, 175, 285, 335), fill=purple)
    d.ellipse((165, 100, 240, 220), fill=purple)
    _poly(d, [(145, 100), (200, 70), (255, 100), (235, 140), (200, 120), (165, 140)], (70, 170, 80), w=6)
    d.rectangle((192, 35, 208, 80), fill=(70, 170, 80), outline=ink, width=4)
    d.arc((140, 200, 215, 330), 110, 190, fill=(170, 120, 210), width=9)


def _xp_onion(d):
    ink = (45, 30, 30)
    skin = (235, 200, 120)
    _poly(d, [(170, 150), (200, 40), (230, 150)], skin, w=7)
    d.ellipse((90, 120, 310, 345), fill=skin, outline=ink, width=8)
    for x0 in (125, 160, 200):
        d.arc((x0, 130, x0 + 75 + (200 - x0) * 0.0, 335), 100, 260, fill=(200, 160, 80), width=5)
    d.line((185, 345, 175, 378), fill=ink, width=5)
    d.line((200, 345, 200, 380), fill=ink, width=5)
    d.line((215, 345, 225, 378), fill=ink, width=5)


def _xp_pepper(d):
    ink = (45, 30, 30)
    red = (225, 50, 55)
    d.ellipse((105, 125, 205, 335), fill=red, outline=ink, width=7)
    d.ellipse((195, 125, 295, 335), fill=red, outline=ink, width=7)
    d.ellipse((150, 115, 250, 345), fill=red, outline=ink, width=7)
    d.ellipse((165, 135, 235, 325), fill=red)
    d.rectangle((190, 80, 210, 130), fill=(70, 170, 80), outline=ink, width=5)
    d.ellipse((160, 112, 240, 150), fill=(70, 170, 80), outline=ink, width=5)
    d.arc((120, 160, 185, 300), 120, 200, fill=(255, 140, 140), width=8)


def _xp_rainbow(d):
    ink = (45, 30, 30)
    cols = [(225, 60, 65), (250, 150, 50), (250, 215, 70), (80, 190, 100), (70, 130, 225), (130, 80, 180)]
    for k, c in enumerate(cols):
        r = 175 - k * 22
        d.pieslice((200 - r, 310 - r, 200 + r, 310 + r), 180, 360, fill=c)
    r = 175 - len(cols) * 22
    d.pieslice((200 - r, 310 - r, 200 + r, 310 + r), 180, 360, fill=(0, 0, 0, 0))
    d.arc((25, 135, 375, 485), 180, 360, fill=ink, width=6)
    for x in (20, 290):
        d.ellipse((x, 285, x + 95, 345), fill=(250, 250, 255), outline=ink, width=5)
        d.ellipse((x + 20, 262, x + 80, 322), fill=(250, 250, 255), outline=ink, width=5)
        d.ellipse((x + 6, 295, x + 89, 340), fill=(250, 250, 255))


def _xp_sun(d):
    ink = (45, 30, 30)
    for k in range(12):
        a = math.radians(k * 30)
        p1 = (200 + 115 * math.cos(a), 200 + 115 * math.sin(a))
        p2 = (200 + 175 * math.cos(a), 200 + 175 * math.sin(a))
        d.line((p1, p2), fill=ink, width=24)
        d.line((p1, p2), fill=(250, 190, 50), width=13)
    d.ellipse((90, 90, 310, 310), fill=(255, 215, 70), outline=ink, width=8)
    for x in (155, 225):
        d.ellipse((x, 165, x + 20, 195), fill=ink)
    d.arc((150, 190, 250, 260), 20, 160, fill=ink, width=7)


def _xp_campfire(d):
    ink = (45, 30, 30)
    for x in (70, 330):
        d.ellipse((x - 38, 320, x + 38, 375), fill=(150, 155, 170), outline=ink, width=6)
    _poly(d, [(200, 30), (275, 150), (305, 245), (255, 310), (145, 310), (95, 245), (125, 150)], (250, 120, 40), w=7)
    _poly(d, [(200, 115), (250, 190), (258, 262), (200, 300), (145, 262), (155, 190)], (255, 210, 70), w=5)
    d.line((85, 345, 315, 285), fill=ink, width=44)
    d.line((85, 345, 315, 285), fill=(130, 85, 45), width=32)
    d.line((315, 345, 85, 285), fill=ink, width=44)
    d.line((315, 345, 85, 285), fill=(150, 100, 55), width=32)


def _xp_anchor(d):
    ink = (45, 30, 30)
    steel = (110, 125, 150)
    d.ellipse((168, 22, 232, 86), outline=ink, width=14)
    d.line((200, 86, 200, 330), fill=ink, width=30)
    d.line((125, 130, 275, 130), fill=ink, width=30)
    d.arc((65, 170, 335, 400), 0, 180, fill=ink, width=30)
    d.line((200, 86, 200, 330), fill=steel, width=16)
    d.line((125, 130, 275, 130), fill=steel, width=16)
    d.arc((65, 170, 335, 400), 0, 180, fill=steel, width=16)
    _poly(d, [(50, 272), (92, 225), (115, 290)], steel, w=7)
    _poly(d, [(350, 272), (308, 225), (285, 290)], steel, w=7)


def _xp_hourglass(d):
    ink = (45, 30, 30)
    _poly(d, [(110, 65), (290, 65), (215, 200), (185, 200)], (215, 240, 255), w=7)
    _poly(d, [(185, 200), (215, 200), (290, 335), (110, 335)], (215, 240, 255), w=7)
    d.polygon([(145, 95), (255, 95), (210, 185), (190, 185)], fill=(250, 200, 80))
    d.polygon([(200, 262), (252, 322), (148, 322)], fill=(250, 200, 80))
    d.line((200, 190, 200, 265), fill=(250, 200, 80), width=5)
    d.rounded_rectangle((85, 38, 315, 68), 8, fill=(160, 100, 60), outline=ink, width=7)
    d.rounded_rectangle((85, 332, 315, 362), 8, fill=(160, 100, 60), outline=ink, width=7)


def _xp_megaphone(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((140, 215, 192, 325), 12, fill=(70, 80, 105), outline=ink, width=7)
    _poly(d, [(100, 172), (310, 68), (310, 302), (100, 228)], (250, 170, 50), w=8)
    d.ellipse((282, 68, 338, 302), fill=(255, 215, 120), outline=ink, width=8)
    d.rounded_rectangle((45, 160, 125, 240), 16, fill=(225, 60, 65), outline=ink, width=7)
    d.line((205, 135, 205, 245), fill=(255, 225, 150), width=8)


def _xp_scale(d):
    ink = (45, 30, 30)
    steel = (150, 155, 175)
    gold = (250, 200, 70)
    for cx in (70, 330):
        d.line((cx, 95, cx - 45, 240), fill=ink, width=4)
        d.line((cx, 95, cx + 45, 240), fill=ink, width=4)
        d.chord((cx - 62, 205, cx + 62, 275), 0, 180, fill=gold, outline=ink, width=6)
    d.rounded_rectangle((188, 70, 212, 325), 6, fill=steel, outline=ink, width=5)
    d.rounded_rectangle((110, 318, 290, 352), 12, fill=steel, outline=ink, width=6)
    d.line((55, 95, 345, 95), fill=ink, width=18)
    d.line((55, 95, 345, 95), fill=gold, width=9)
    d.ellipse((178, 68, 222, 112), fill=gold, outline=ink, width=6)


def _xp_stethoscope(d):
    ink = (45, 30, 30)
    path_l = [(105, 55), (112, 170), (200, 250)]
    path_r = [(295, 55), (288, 170), (200, 250)]
    for path in (path_l, path_r):
        d.line(path, fill=ink, width=16, joint="curve")
        d.line(path, fill=(70, 130, 225), width=9, joint="curve")
    d.line((200, 250, 200, 305), fill=ink, width=16)
    d.line((200, 250, 200, 305), fill=(70, 130, 225), width=9)
    for x in (105, 295):
        d.ellipse((x - 17, 22, x + 17, 62), fill=(190, 195, 210), outline=ink, width=5)
    d.ellipse((148, 295, 252, 375), fill=(190, 195, 210), outline=ink, width=8)
    d.ellipse((175, 318, 225, 352), fill=(120, 130, 150), outline=ink, width=5)


def _xp_thermometer(d):
    ink = (45, 30, 30)
    d.rounded_rectangle((168, 35, 232, 275), 32, fill=(235, 245, 255), outline=ink, width=8)
    d.ellipse((135, 235, 265, 365), fill=(235, 245, 255), outline=ink, width=8)
    d.rectangle((176, 215, 224, 262), fill=(235, 245, 255))
    d.rounded_rectangle((188, 105, 212, 300), 10, fill=(225, 50, 55))
    d.ellipse((160, 262, 240, 342), fill=(225, 50, 55), outline=ink, width=4)
    for i, y in enumerate(range(65, 200, 22)):
        d.line((242, y, 272 if i % 2 == 0 else 262, y), fill=ink, width=5)


def _xp_toolbox(d):
    ink = (45, 30, 30)
    d.arc((135, 45, 265, 175), 180, 360, fill=ink, width=14)
    d.line((135, 110, 135, 130), fill=ink, width=14)
    d.line((265, 110, 265, 130), fill=ink, width=14)
    d.rounded_rectangle((40, 110, 360, 330), 20, fill=(225, 60, 65), outline=ink, width=8)
    d.line((40, 195, 360, 195), fill=ink, width=6)
    d.rounded_rectangle((172, 172, 228, 222), 8, fill=(250, 200, 70), outline=ink, width=5)
    for x, y in ((70, 140), (330, 140), (70, 300), (330, 300)):
        d.ellipse((x - 7, y - 7, x + 7, y + 7), fill=(235, 235, 245), outline=ink, width=3)


def _xp_palette(d):
    ink = (45, 30, 30)
    d.ellipse((40, 70, 360, 330), fill=(235, 200, 150), outline=ink, width=8)
    d.ellipse((235, 215, 305, 275), fill=(0, 0, 0, 0), outline=ink, width=7)
    for x, y, c in ((100, 150, (225, 60, 65)), (170, 110, (250, 215, 70)), (250, 115, (60, 190, 90)),
                    (310, 170, (70, 130, 225)), (95, 235, (130, 80, 180))):
        d.ellipse((x - 25, y - 25, x + 25, y + 25), fill=c, outline=ink, width=5)


def _xp_shoppingbag(d):
    ink = (45, 30, 30)
    d.arc((145, 35, 255, 175), 180, 360, fill=ink, width=10)
    d.line((145, 105, 145, 125), fill=ink, width=10)
    d.line((255, 105, 255, 125), fill=ink, width=10)
    _poly(d, [(80, 110), (320, 110), (342, 352), (58, 352)], (70, 190, 110), w=8)
    d.ellipse((160, 190, 240, 270), fill=(255, 250, 235), outline=ink, width=5)
    d.polygon([(200, 262), (172, 232), (180, 212), (200, 224), (220, 212), (228, 232)], fill=(225, 60, 65))


EXTRA_PROPS = {k[4:]: v for k, v in dict(globals()).items() if k.startswith("_xp_")}

PROP_NAMES.update({
    "pillow": "مخدة", "kettle": "غلاية مياه", "toaster": "محمصة توست", "microwave": "ميكروويف", "jar": "برطمان عسل",
    "calculator": "آلة حاسبة", "stamp": "ختم رسمي", "printer": "طابعة", "drone": "درون", "skateboard": "سكيت بورد",
    "yoyo": "يويو", "trumpet": "ترومبيت أو بوق", "violin": "كمنجة", "piano": "بيانو", "cupcake": "كب كيك",
    "pineapple": "أناناس", "cherry": "كريز", "eggplant": "باذنجان", "onion": "بصلة", "pepper": "فلفل رومي",
    "rainbow": "قوس قزح", "sun": "شمس", "campfire": "نار مخيم", "anchor": "مرساة", "hourglass": "ساعة رملية",
    "megaphone": "ميجافون", "scale": "ميزان", "stethoscope": "سماعة دكتور", "thermometer": "ترمومتر",
    "toolbox": "صندوق عدة", "palette": "لوحة ألوان رسم", "shoppingbag": "كيس تسوق",
})


# ---------- كشف الإكسسوار من الكلام نفسه (لو الـ AI نسي يحطه، أو الحلقة اتكتبت قبل الإضافة) ----------
PROP_WORDS = {
    "plane": ["طياره ورقيه", "طياره من ورق", "طياره من ورقه", "ورقه طياره", "ورقه علي شكل طياره"],
    "kite": ["طياره بخيط"],
    "fridge": ["تلاجه", "ثلاجه", "تلاجت", "ثلاجت", "فريزر", "تلاجات", "ثلاجات"],
    "washer": ["غساله", "غسالت", "غسالات"],
    "oven": ["بوتجاز", "فرن", "بوتجازات"],
    "fan": ["مروحه", "مروحت", "مراوح"],
    "tv": ["تلفزيون", "تليفزيون", "تلفاز", "تيفي"],
    "laptop": ["لابتوب", "لاب توب", "كمبيوتر", "حاسوب"],
    "radio": ["راديو", "مذياع"],
    "camera": ["كاميرا", "كاميرات"],
    "headphones": ["سماعه", "سماعات", "هيدفون"],
    "alarm": ["منبه"],
    "bulb": ["لمبه", "لمبات", "مصباح"],
    "flashlight": ["كشاف", "كشافات"],
    "umbrella": ["شمسيه", "مظله", "شمسيات"],
    "backpack": ["شنطه", "شنط", "شنطه مدرسه", "شنطه ضهر", "حقيبه", "حقيبه ظهر"],
    "suitcase": ["شنطه سفر", "حقيبه سفر", "شنطه هدوم"],
    "wallet": ["محفظه", "جزدان"],
    "cash": ["فلوس", "نقود", "جنيه", "دولار", "ورقه فلوس"],
    "moneybag": ["كيس فلوس", "شنطه فلوس"],
    "card": ["كارت", "فيزا"],
    "calendar": ["نتيجه الحايط", "تقويم"],
    "pen": ["قلم", "اقلام"],
    "glasses": ["نضاره", "نظاره", "نضارات"],
    "hat": ["طاقيه", "قبعه", "كاب"],
    "shoe": ["جزمه", "كوتشي", "حذاء", "جزم"],
    "cup": ["فنجان", "كوبايه", "كوب", "قهوه", "شاي", "كوبايات"],
    "teapot": ["ابريق", "براد", "غلايه"],
    "bottle": ["زجاجه", "ازازه", "قزازه"],
    "pot": ["حله", "حلل"],
    "pan": ["طاسه", "طاسات"],
    "pizza": ["بيتزا"],
    "burger": ["برجر", "همبرجر", "ساندوتش", "ساندويتش", "سندوتش", "سندويتش", "ساندوتشات"],
    "apple": ["تفاحه", "تفاح"],
    "donut": ["دونات", "دوناتس"],
    "egg": ["بيضه", "بيض"],
    "balloon": ["بالونه", "بالون", "بالونات", "بلونه"],
    "gift": ["هديه", "هدايا"],
    "flower": ["ورده", "ورود", "زهره", "زهور"],
    "teddy": ["دبدوب"],
    "guitar": ["جيتار", "جيتاره"],
    "ball": ["كوره"],
    "bicycle": ["دراجه", "بسكليت", "دراجات"],
    "car": ["عربيه", "عربيت", "سياره", "سيارت", "سيارات", "عربيات"],
    "rocket": ["صاروخ", "صواريخ"],
    "ring": ["خاتم", "دبله"],
    "gem": ["جوهره", "الماسه", "الماس", "جواهر"],
    "scissors": ["مقص"],
    "hammer": ["شاكوش", "مطرقه"],
    "ladder": ["سلالم", "سلم خشب"],
    "broom": ["مقشه", "مكنسه"],
    "bucket": ["جردل", "دلو"],
    "mirror": ["مرايه", "مراية", "مرايا"],
    "lock": ["قفل حديد", "اقفال"],
    "chair": ["كرسي", "كراسي"],
    "shield": ["درع"],
    "phone": ["تلفون", "تليفون", "موبايل", "هاتف", "محمول"],
    "key": ["مفتاح", "مفاتيح"],
    "book": ["كتاب", "كراسه", "دفتر"],
    "cake": ["تورته", "كيكه", "كعكه"],
    "box": ["كرتونه", "علبه", "كراتين"],
    "juice": ["عصير"],
    "icecream": ["ايس كريم", "ايسكريم", "جيلاتي"],
    "map": ["خريطه", "خرايط"],
    "magnifier": ["عدسه"],
    "crown": ["تاج"],
    "chest": ["صندوق كنز"],
}
PROP_WORDS.update({
    "bed": ["سرير", "سراير"], "door": ["باب", "ابواب", "بيبان"], "tree": ["شجره", "شجر", "اشجار"],
    "sofa": ["كنبه", "كنب", "انتريه"], "table": ["ترابيزه", "طاوله", "سفره"], "lamp": ["اباجوره", "نجفه"],
    "wallclock": ["ساعه حايط", "ساعه الحايط", "ساعه حائط"], "window": ["شباك", "نافذه", "شبابيك"],
    "candle": ["شمعه", "شموع"], "watch": ["ساعه ايد", "ساعه يد"], "mic": ["ميكروفون", "ميكرفون", "مايك"],
    "drum": ["طبله", "طبل"], "fish": ["سمكه", "سمك"], "banana": ["موزه", "موز"], "watermelon": ["بطيخه", "بطيخ"],
    "bread": ["عيش", "خبز", "رغيف"], "cheese": ["جبنه"], "milk": ["لبن", "حليب"],
    "chocolate": ["شيكولاته", "شوكولاته", "شيكولاتات"], "cookie": ["بسكوت", "بسكويت", "كوكيز"],
    "lollipop": ["لوليبوب", "لولي"], "soda": ["كانز", "مشروب غازي", "بيبسي", "كوكاكولا"],
    "toothbrush": ["فرشه سنان", "فرشه اسنان"], "medkit": ["علبه اسعاف", "شنطه اسعاف", "اسعافات"],
    "wrench": ["مفتاح ربط", "مفتاح انجليزي"], "screwdriver": ["مفك", "مفكات"], "saw": ["منشار"],
    "battery": ["بطاريه", "بطاريات"], "magnet": ["مغناطيس"], "rope": ["حبل", "حبال"],
    "flag": ["رايه", "اعلام", "علم مصر"], "trash": ["صندوق زباله", "سله زباله", "سله مهملات"],
    "newspaper": ["جورنال", "جرنال", "صحيفه", "جريده"], "bell": ["جرس", "اجراس"],
    "medal": ["ميداليه", "ميداليات"], "dice": ["نرد"], "chess": ["شطرنج"],
    "brush": ["فرشه رسم", "فرشاه رسم", "فرشه الرسم"], "globe": ["كره ارضيه", "جلوب"],
    "telescope": ["تلسكوب", "منظار"], "microscope": ["ميكروسكوب", "مجهر"],
    "tube": ["انبوبه اختبار", "انابيب اختبار"], "bus": ["اتوبيس", "اوتوبيس", "ميكروباص", "باص"],
    "airplane": ["طياره", "طائره", "طيارات", "طائرات"], "ship": ["مركب", "سفينه", "باخره", "مراكب"],
    "motorcycle": ["موتوسيكل", "موتسيكل", "دراجه ناريه"], "tent": ["خيمه", "خيام"],
    "star": ["نجمه", "نجوم"],
})
PROP_WORDS.update({
    "iron": ["مكواه", "مكوه"], "hairdryer": ["سشوار"], "blender": ["خلاط"], "spoon": ["معلقه", "ملعقه"],
    "fork": ["شوكه"], "plate": ["طبق", "اطباق"], "bowl": ["سلطانيه", "زبديه"],
    "glass": ["كوبايه ميه", "كوبايه مياه", "كباية ميه", "كبايه ميه", "كوب ميه", "كوب مياه"],
    "corn": ["ذره", "دره", "كوز ذره"], "carrot": ["جزره", "جزر"], "tomato": ["طماطم", "قوطه"],
    "potato": ["بطاطس", "بطاطا", "بطاطه"], "orange": ["برتقاله", "برتقال"], "strawberry": ["فراوله"],
    "grapes": ["عنب"], "lemon": ["ليمونه", "ليمون"], "mango": ["مانجا", "مانجو", "مانجه"],
    "popcorn": ["فشار", "بوبكورن"], "cactus": ["صبار"], "plant": ["نبته", "شتله", "اصيص"],
    "mushroom": ["مشروم", "عيش غراب"], "duck": ["بطه", "بطات"], "robot": ["روبوت"],
    "puzzle": ["بازل", "قطعه بازل"], "pencil": ["قلم رصاص", "قلم الرصاص"], "ruler": ["مسطره"],
    "paper": ["ورقه", "اوراق"], "folder": ["ملف", "فولدر"], "usb": ["فلاشه", "فلاش ميموري"],
    "mouse": ["ماوس"], "keyboard": ["كيبورد", "لوحه مفاتيح"],
    "gamepad": ["جويستيك", "دراع بلايستيشن", "بلايستيشن", "جيمباد"], "tablet": ["تابلت"],
    "charger": ["شاحن"], "sunglasses": ["نضاره شمس", "نضارات شمس", "نضاره سوداء"],
    "necklace": ["سلسال", "سلسله دهب", "قلاده"], "comb": ["مشط"], "perfume": ["برفان", "عطر", "برفيوم"],
    "soap": ["صابونه", "صابون"], "towel": ["فوطه", "منشفه", "بشكير"], "ghost": ["شبح", "عفريت", "اشباح"],
    "pumpkin": ["قرعه", "يقطين"], "moon": ["هلال", "قمر"], "cloud": ["سحابه", "غيمه", "سحب"],
    "lantern": ["فانوس", "فوانيس"], "babybottle": ["رضاعه", "بيبرونه"], "ticket": ["تذكره", "تذاكر"],
    "compass": ["بوصله"], "taxi": ["تاكسي"], "tuktuk": ["توك توك", "توكتوك"], "train": ["قطار", "قطر"],
    "helicopter": ["هليكوبتر", "هيلكوبتر"], "truck": ["لوري", "عربيه نقل", "شاحنه"],
    "basket": ["سله", "قفه"], "cart": ["عربيه تسوق", "عربه تسوق"],
})
PROP_WORDS.update({
    "pillow": ["مخده", "مخدات", "وسايد", "وساده"], "kettle": ["غلايه", "غلايات"], "toaster": ["محمصه", "توستر"],
    "microwave": ["ميكروويف", "ميكرويف"], "jar": ["برطمان", "برطمانات", "عسل"],
    "calculator": ["اله حاسبه", "حاسبه"], "stamp": ["ختم رسمي", "ختم الشركه"], "printer": ["طابعه"],
    "drone": ["درون"], "skateboard": ["سكيت بورد", "سكيتبورد", "لوح تزلج"], "yoyo": ["يويو"],
    "trumpet": ["ترومبيت", "بوق"], "violin": ["كمنجه", "كمنجات", "فيولين"], "piano": ["بيانو"],
    "cupcake": ["كب كيك", "كابكيك"], "pineapple": ["اناناس"], "cherry": ["كريز", "كرز"],
    "eggplant": ["باذنجان", "بتنجان"], "onion": ["بصل", "بصله"], "pepper": ["فلفل"],
    "rainbow": ["قوس قزح", "قوس المطر"], "sun": ["قرص الشمس"], "campfire": ["نار المخيم", "نار المعسكر", "موقد نار"],
    "anchor": ["مرساه", "هلب"], "hourglass": ["ساعه رمليه"], "megaphone": ["ميجافون", "مكبر صوت"],
    "scale": ["ميزان"], "stethoscope": ["سماعه دكتور", "سماعه طبيه", "سماعه الطبيه", "سماعه الدكتور", "سماعه الطبيب", "سماعه طبيب"],
    "thermometer": ["ترمومتر", "ميزان حراره"], "toolbox": ["صندوق عده", "شنطه عده", "صندوق الادوات"],
    "palette": ["لوحه الوان", "باليته"], "shoppingbag": ["كيس تسوق", "شنطه تسوق", "كيس هدوم"],
})
_AR_MARKS = re.compile("[\u064b-\u0652\u0640]")
_AR_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})
_PROP_RE = None


def norm_ar(t):
    return _AR_MARKS.sub("", t or "").translate(_AR_FOLD)


def guess_prop(text):
    """أول إكسسوار الجملة بتذكره بالاسم (الأطول أولاً لو الاتنين في نفس المكان). None لو مفيش."""
    global _PROP_RE
    if _PROP_RE is None:
        pre = r"(?<![ء-ي])(?:[وف]?(?:[بكل]?ال|لل|[بكل])?)"
        suf = r"(?:ها|هم|هن|نا|كم|ه|ك|ي)?(?![ء-ي])"
        _PROP_RE = []
        for key, words in PROP_WORDS.items():
            ws = sorted({norm_ar(w) for w in words}, key=len, reverse=True)
            _PROP_RE.append((key, re.compile(pre + "(?:" + "|".join(re.escape(w) for w in ws) + ")" + suf)))
    t = norm_ar(text)
    best = None
    for key, rx in _PROP_RE:
        m = rx.search(t)
        if m and (best is None or (m.start(), -(m.end() - m.start())) < best[0]):
            best = ((m.start(), -(m.end() - m.start())), key)
    return best[1] if best else None



def draw_prop(key, size):
    """إكسسوار كرتوني مرسوم بالكود، بيتركن في الميموري مرة واحدة."""
    if (key, size) in _prop_cache:
        return _prop_cache[(key, size)]
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ink, gold, brown = (45, 30, 30), (245, 200, 60), (140, 90, 50)
    if key == "phone":
        d.rounded_rectangle((120, 30, 280, 370), 28, fill=(40, 45, 60), outline=ink, width=8)
        d.rounded_rectangle((136, 62, 264, 330), 12, fill=(120, 200, 255))
        d.polygon([(150, 90), (215, 90), (150, 200)], fill=(195, 232, 255))
        d.ellipse((190, 338, 210, 358), fill=(200, 200, 210))
    elif key == "letter":
        d.rectangle((40, 110, 360, 310), fill=(250, 240, 215), outline=ink, width=8)
        d.line((40, 110, 200, 235, 360, 110), fill=ink, width=8)
        d.ellipse((175, 205, 225, 255), fill=(200, 40, 50), outline=ink, width=5)
    elif key == "key":
        d.rectangle((190, 175, 360, 215), fill=gold, outline=ink, width=8)
        d.rectangle((295, 215, 325, 265), fill=gold, outline=ink, width=6)
        d.rectangle((335, 215, 360, 250), fill=gold, outline=ink, width=6)
        d.ellipse((50, 120, 200, 270), fill=gold, outline=ink, width=8)
        d.ellipse((95, 165, 155, 225), fill=(0, 0, 0, 0))
    elif key == "chest":
        d.rectangle((50, 200, 350, 340), fill=brown, outline=ink, width=8)
        d.chord((50, 90, 350, 310), 180, 360, fill=(165, 110, 60), outline=ink, width=8)
        d.rectangle((50, 195, 350, 215), fill=gold, outline=ink, width=5)
        d.rectangle((180, 205, 220, 265), fill=gold, outline=ink, width=6)
    elif key == "map":
        d.rectangle((50, 80, 350, 320), fill=(240, 220, 170), outline=ink, width=8)
        d.line((90, 270, 150, 180, 220, 240, 290, 130), fill=(160, 60, 50), width=7)
        d.line((265, 105, 315, 155), fill=(200, 30, 30), width=12)
        d.line((315, 105, 265, 155), fill=(200, 30, 30), width=12)
    elif key == "magnifier":
        d.line((240, 230, 345, 345), fill=brown, width=40)
        d.ellipse((50, 40, 270, 260), fill=(200, 235, 255), outline=(90, 90, 110), width=18)
        d.arc((90, 80, 200, 190), 200, 280, fill=(255, 255, 255), width=10)
    elif key == "trophy":
        d.arc((45, 75, 140, 175), 90, 270, fill=gold, width=16)
        d.arc((260, 75, 355, 175), 270, 90, fill=gold, width=16)
        d.polygon([(110, 55), (290, 55), (270, 190), (200, 240), (130, 190)], fill=gold, outline=ink)
        d.rectangle((185, 235, 215, 305), fill=gold, outline=ink, width=5)
        d.rectangle((125, 300, 275, 350), fill=(150, 100, 40), outline=ink, width=6)
    elif key == "book":
        d.rectangle((70, 60, 330, 340), fill=(60, 100, 200), outline=ink, width=8)
        d.rectangle((70, 60, 100, 340), fill=(40, 70, 150), outline=ink, width=6)
        d.rectangle((125, 110, 295, 150), fill=(250, 220, 120))
        d.rectangle((125, 170, 255, 190), fill=(250, 220, 120))
    elif key == "photo":
        d.rectangle((50, 60, 350, 340), fill=(250, 250, 250), outline=ink, width=8)
        d.rectangle((78, 88, 322, 280), fill=(140, 200, 240))
        d.polygon([(78, 280), (170, 170), (230, 230), (270, 190), (322, 280)], fill=(90, 160, 90))
        d.ellipse((250, 105, 295, 150), fill=(255, 220, 80))
    elif key == "cake":
        d.rectangle((50, 305, 350, 335), fill=(230, 230, 240), outline=ink, width=6)
        d.rectangle((85, 190, 315, 305), fill=(255, 170, 190), outline=ink, width=8)
        d.chord((85, 160, 315, 230), 180, 360, fill=(255, 245, 245), outline=ink, width=6)
        d.rectangle((192, 115, 208, 175), fill=(90, 160, 230), outline=ink, width=4)
        d.ellipse((182, 70, 218, 120), fill=(255, 150, 40))
    elif key == "box":
        d.polygon([(60, 140), (340, 140), (362, 205), (38, 205)], fill=(215, 165, 100), outline=ink)
        d.rectangle((60, 205, 340, 345), fill=(190, 140, 82), outline=ink, width=8)
        d.rectangle((178, 140, 222, 205), fill=(240, 220, 165))
        d.rectangle((178, 205, 222, 265), fill=(240, 220, 165))
        d.rectangle((88, 268, 165, 322), fill=(250, 240, 215), outline=ink, width=4)
        d.line((100, 285, 152, 285), fill=ink, width=4)
        d.line((100, 302, 140, 302), fill=ink, width=4)
    elif key == "juice":
        d.polygon([(90, 125), (200, 45), (310, 125)], fill=(225, 140, 40), outline=ink)
        d.rectangle((90, 125, 310, 350), fill=(255, 185, 60), outline=ink, width=8)
        d.ellipse((140, 185, 260, 305), fill=(255, 245, 205), outline=ink, width=5)
        d.line((235, 70, 285, 8), fill=(220, 50, 60), width=14)
    elif key == "icecream":
        d.polygon([(130, 205), (270, 205), (200, 370)], fill=(225, 170, 90), outline=ink)
        d.line((165, 222, 205, 330), fill=(190, 135, 65), width=5)
        d.line((235, 222, 195, 330), fill=(190, 135, 65), width=5)
        d.ellipse((110, 100, 290, 235), fill=(255, 170, 200), outline=ink, width=7)
        d.ellipse((140, 45, 260, 150), fill=(255, 236, 205), outline=ink, width=7)
        d.ellipse((190, 22, 215, 47), fill=(220, 40, 60), outline=ink, width=4)
    elif key == "crown":
        d.polygon([(55, 310), (55, 110), (140, 215), (200, 80), (260, 215), (345, 110), (345, 310)],
                  fill=gold, outline=ink)
        d.rectangle((55, 280, 345, 320), fill=(230, 170, 40), outline=ink, width=6)
        for x, c in ((120, (220, 40, 60)), (200, (60, 120, 230)), (280, (60, 190, 90))):
            d.ellipse((x - 18, 285, x + 18, 315), fill=c, outline=ink, width=3)
    elif key in EXTRA_PROPS:
        EXTRA_PROPS[key](d)
    else:  # moneybag
        d.polygon([(150, 130), (250, 130), (225, 170), (175, 170)], fill=(110, 160, 65), outline=ink)
        d.ellipse((70, 150, 330, 350), fill=(120, 170, 70), outline=ink, width=8)
        d.rectangle((150, 120, 250, 145), fill=gold, outline=ink, width=5)
        d.text((200, 255), "$", font=ImageFont.truetype(FONT_PATH, 140), fill=(250, 245, 200), anchor="mm")
    img = img.crop(img.getbbox())
    img.thumbnail((size, size), Image.LANCZOS)
    _prop_cache[(key, size)] = img
    return img


def prop_bubble(prop, diameter):
    """الإكسسوار جوه دايرة مضيئة (زي تسليط ضوء على الحاجة اللي بيتكلموا عنها)، بتتحط جنب الراس مش على الأرض."""
    from PIL import Image, ImageDraw
    S, D = 3, max(16, diameter)
    big = Image.new("RGBA", (D * S, D * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    c = (D - 8) * S
    d.ellipse((6 * S, 12 * S, D * S - 2 * S, D * S - 0), fill=(0, 0, 0, 70))                 # ضل
    d.ellipse((0, 0, c, c), fill=(255, 248, 232, 232), outline=(255, 196, 80, 255), width=max(3, D // 24 * S // 2))
    ring = big.resize((D, D), Image.LANCZOS)
    p = draw_prop(prop, int((D - 8) * 0.6))
    ring.alpha_composite(p, (int((D - 8) / 2 - p.width / 2), int((D - 8) / 2 - p.height / 2)))
    return ring


# ---------- لوحة الشرح (سلسلة الشرح): عنوان + من 1 لـ 4 رموز بأسهم، كلها مرسومة بالكود ----------
BOARD_X, BOARD_Y, BOARD_W, BOARD_H = 60, 255, W - 120, 505   # فوق الشخصيات وتحت شريط العنوان
_board_icon_cache = {}


def draw_board_icon(key, size):
    """رمز كرتوني مرسوم بالكود (بيتركن في الميموري مرة واحدة)."""
    if key in ("phone", "book", "box", "magnifier"):
        return draw_prop(key, size)
    if (key, size) in _board_icon_cache:
        return _board_icon_cache[(key, size)]
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ink, gold, white = (45, 30, 30), (245, 200, 60), (255, 255, 255)
    if key == "flame":
        d.polygon([(200, 25), (275, 120), (335, 230), (310, 320), (250, 372), (150, 372), (90, 320), (65, 230),
                   (110, 140), (150, 90)], fill=(240, 90, 40), outline=ink)
        d.polygon([(200, 160), (255, 245), (270, 315), (230, 360), (170, 360), (130, 315), (145, 245)], fill=gold)
        d.ellipse((165, 285, 235, 360), fill=(255, 240, 170))
    elif key == "snow":
        col = (80, 170, 235)
        for ang in range(0, 180, 60):
            a = math.radians(ang)
            dx, dy = math.cos(a) * 165, math.sin(a) * 165
            d.line((200 - dx, 200 - dy, 200 + dx, 200 + dy), fill=col, width=22)
        for ang in range(0, 360, 60):
            ex, ey = 200 + math.cos(math.radians(ang)) * 165, 200 + math.sin(math.radians(ang)) * 165
            for off in (-40, 40):
                b = math.radians(ang + 180 + off)
                d.line((ex, ey, ex + math.cos(b) * 55, ey + math.sin(b) * 55), fill=col, width=16)
        d.ellipse((165, 165, 235, 235), fill=(220, 242, 255), outline=col, width=8)
    elif key == "drop":
        d.polygon([(200, 28), (299, 206), (101, 206)], fill=(70, 150, 235), outline=ink)
        d.ellipse((98, 120, 302, 345), fill=(70, 150, 235))
        d.arc((98, 120, 302, 345), -17, 197, fill=ink, width=8)
        d.arc((135, 200, 205, 300), 110, 200, fill=white, width=12)
    elif key == "bolt":
        d.polygon([(235, 25), (105, 215), (190, 215), (160, 375), (300, 160), (212, 160)], fill=gold, outline=ink)
    elif key == "gear":
        pts = []
        for k in range(8):
            for da, r in ((-12, 135), (-9, 175), (9, 175), (12, 135)):
                a = math.radians(k * 45 + da)
                pts.append((200 + math.cos(a) * r, 200 + math.sin(a) * r))
        d.polygon(pts, fill=(150, 160, 175), outline=ink)
        d.ellipse((115, 115, 285, 285), fill=(120, 130, 148), outline=ink, width=6)
        d.ellipse((165, 165, 235, 235), fill=(0, 0, 0, 0), outline=ink, width=6)
    elif key == "fan":
        for k in range(4):
            d.pieslice((40, 40, 360, 360), k * 90 + 20, k * 90 + 70, fill=(110, 180, 235), outline=ink)
        d.ellipse((165, 165, 235, 235), fill=(230, 230, 240), outline=ink, width=6)
    elif key == "thermo":
        d.rounded_rectangle((165, 30, 235, 270), 35, fill=white, outline=ink, width=8)
        d.rectangle((184, 110, 216, 270), fill=(225, 50, 60))
        d.ellipse((135, 230, 265, 360), fill=(225, 50, 60), outline=ink, width=8)
        for y in (70, 110, 150, 190):
            d.line((245, y, 285, y), fill=ink, width=7)
    elif key == "cloud":
        shapes = [(60, 170, 190, 300), (130, 90, 300, 260), (230, 150, 360, 300)]
        for grow, col in ((10, ink), (0, (245, 248, 255))):
            for x0, y0, x1, y1 in shapes:
                d.ellipse((x0 - grow, y0 - grow, x1 + grow, y1 + grow), fill=col)
            d.rectangle((125 - grow, 230, 295 + grow, 300 + grow), fill=col)
    elif key == "coil":
        pts = [(70, 95), (330, 95), (330, 200), (70, 200), (70, 305), (330, 305)]
        d.line(pts, fill=ink, width=40, joint="curve")
        d.line(pts, fill=(120, 140, 165), width=26, joint="curve")
        d.line(pts, fill=(190, 205, 225), width=8, joint="curve")
    elif key == "sun":
        for k in range(12):
            a = math.radians(k * 30)
            d.line((200 + math.cos(a) * 115, 200 + math.sin(a) * 115,
                    200 + math.cos(a) * 175, 200 + math.sin(a) * 175), fill=(250, 170, 40), width=20)
        d.ellipse((100, 100, 300, 300), fill=gold, outline=ink, width=8)
    elif key == "bulb":
        d.ellipse((95, 25, 305, 235), fill=(255, 236, 120), outline=ink, width=8)
        d.polygon([(150, 205), (250, 205), (235, 295), (165, 295)], fill=(255, 236, 120), outline=ink)
        d.rectangle((160, 295, 240, 320), fill=(170, 175, 185), outline=ink, width=5)
        d.rectangle((170, 322, 230, 350), fill=(140, 145, 155), outline=ink, width=5)
        d.arc((140, 70, 230, 160), 190, 260, fill=white, width=10)
    elif key == "magnet":
        d.arc((70, 50, 330, 310), 180, 360, fill=(220, 50, 60), width=70)
        for x0 in (70, 260):
            d.rectangle((x0, 180, x0 + 70, 300), fill=(220, 50, 60), outline=ink, width=6)
            d.rectangle((x0, 255, x0 + 70, 300), fill=(215, 220, 230), outline=ink, width=6)
    elif key == "battery":
        d.rounded_rectangle((50, 125, 320, 285), 24, fill=(235, 235, 240), outline=ink, width=8)
        d.rectangle((320, 170, 355, 240), fill=(160, 165, 175), outline=ink, width=6)
        for k in range(3):
            d.rectangle((75 + k * 80, 150, 135 + k * 80, 260), fill=(80, 200, 110))
    elif key == "clock":
        d.ellipse((50, 50, 350, 350), fill=(250, 250, 252), outline=ink, width=10)
        for k in range(12):
            a = math.radians(k * 30)
            d.line((200 + math.cos(a) * 125, 200 + math.sin(a) * 125,
                    200 + math.cos(a) * 145, 200 + math.sin(a) * 145), fill=ink, width=8)
        d.line((200, 200, 200, 105), fill=ink, width=14)
        d.line((200, 200, 268, 238), fill=(220, 50, 60), width=10)
        d.ellipse((185, 185, 215, 215), fill=ink)
    elif key == "wave":
        pts = [(40 + i * 10, 200 + math.sin(i / 3.0) * 90) for i in range(32)]
        d.line(pts, fill=(60, 120, 220), width=26, joint="curve")
    elif key == "apple":
        d.line((200, 110, 215, 40), fill=(120, 80, 45), width=16)
        d.ellipse((55, 95, 345, 350), fill=(225, 50, 60), outline=ink, width=8)
        d.polygon([(218, 75), (295, 38), (305, 95), (252, 108)], fill=(80, 170, 80), outline=ink)
        d.arc((90, 130, 170, 250), 160, 250, fill=white, width=12)
    elif key == "home":
        d.rectangle((90, 180, 310, 340), fill=(250, 225, 170), outline=ink, width=8)
        d.polygon([(50, 190), (200, 60), (350, 190)], fill=(210, 80, 70), outline=ink)
        d.rectangle((170, 250, 230, 340), fill=(140, 90, 50), outline=ink, width=6)
        d.rectangle((112, 210, 155, 255), fill=(150, 210, 245), outline=ink, width=5)
    elif key == "pump":
        d.rounded_rectangle((60, 110, 340, 290), 40, fill=(150, 160, 175), outline=ink, width=8)
        d.ellipse((140, 140, 260, 260), fill=(110, 120, 138), outline=ink, width=6)
        d.polygon([(25, 165), (25, 235), (90, 200)], fill=(240, 150, 40), outline=ink)
        d.polygon([(335, 165), (335, 235), (398, 200)], fill=(70, 150, 235), outline=ink)
    elif key == "check":
        d.ellipse((40, 40, 360, 360), fill=(60, 185, 90), outline=ink, width=8)
        d.line([(115, 205), (175, 265), (290, 140)], fill=white, width=36, joint="curve")
    elif key == "cross":
        d.ellipse((40, 40, 360, 360), fill=(225, 55, 65), outline=ink, width=8)
        d.line((125, 125, 275, 275), fill=white, width=34)
        d.line((275, 125, 125, 275), fill=white, width=34)
    else:  # question
        d.ellipse((40, 40, 360, 360), fill=(140, 90, 210), outline=ink, width=8)
        d.text((200, 205), "?", font=ImageFont.truetype(FONT_PATH, 260), fill=white, anchor="mm")
    img = img.crop(img.getbbox())
    img.thumbnail((size, size), Image.LANCZOS)
    _board_icon_cache[(key, size)] = img
    return img


def draw_board(board, scale=1.0):
    """لوحة الشرح كصورة شفافة: عنوان + الرموز مرتبة من اليمين للشمال بأسهم. بتتلصق فوق الشخصيات."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", (BOARD_W, BOARD_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ink, kw = (45, 30, 30), text_kw()
    body_h = BOARD_H - 16
    d.rounded_rectangle((0, 14, BOARD_W - 1, BOARD_H - 1), radius=44, fill=(0, 0, 0, 70))           # ضل
    d.rounded_rectangle((0, 0, BOARD_W - 1, body_h), radius=44, fill=(252, 249, 240, 242),
                        outline=(255, 196, 80, 255), width=8)
    title_h = 0
    if board.get("title"):
        size = 52
        while size > 30:
            tf = ImageFont.truetype(FONT_PATH, size)
            tw = d.textlength(ar(board["title"]), font=tf, **kw)
            if tw <= BOARD_W - 200:
                break
            size -= 4
        d.rounded_rectangle(((BOARD_W - tw) / 2 - 40, 20, (BOARD_W + tw) / 2 + 40, 96), radius=38, fill=(255, 214, 120))
        d.text(((BOARD_W - tw) / 2, 24), ar(board["title"]), font=tf, fill=ink, **kw)
        title_h = 100
    items = board["items"][:4]
    n = len(items)
    pad = 36
    gap = 76 if (n > 1 and board.get("flow", True)) else 28
    cell_w = (BOARD_W - 2 * pad - gap * (n - 1)) / n
    icon_size = int(min(cell_w - 24, 190))
    area_top, area_h = 20 + title_h, body_h - 20 - title_h - 14
    lf_size = 40
    while True:
        lf = ImageFont.truetype(FONT_PATH, lf_size)
        lines = [wrap_text(it["label"], lf, cell_w - 8, d) for it in items]
        if max(len(l) for l in lines) <= 2 or lf_size <= 30:
            break
        lf_size -= 4
    line_h = int(lf_size * 1.3)
    block_h = icon_size + 16 + line_h * max(len(l) for l in lines)
    top = area_top + max(0, (area_h - block_h) / 2)
    icon_cy = top + icon_size / 2
    for i, it in enumerate(items):
        cx = BOARD_W - pad - cell_w * (i + 0.5) - gap * i            # الأول على اليمين
        icon = draw_board_icon(it["icon"], icon_size)
        img.alpha_composite(icon, (int(cx - icon.width / 2), int(icon_cy - icon.height / 2)))
        y = top + icon_size + 16
        for line in lines[i]:
            shaped = ar(line)
            x = cx - d.textlength(shaped, font=lf, **kw) / 2
            d.text((x, y), shaped, font=lf, fill=ink, **kw)
            y += line_h
        if i < n - 1 and gap == 76:                                   # سهم ناحية الشمال بين الخطوات
            xm, cy = cx - cell_w / 2 - gap / 2, icon_cy
            d.rectangle((xm - 8, cy - 9, xm + 24, cy + 9), fill=(255, 150, 40))
            d.polygon([(xm - 8, cy - 26), (xm - 8, cy + 26), (xm - 36, cy)], fill=(255, 150, 40))
    if scale != 1.0:
        img = img.resize((max(1, int(BOARD_W * scale)), max(1, int(BOARD_H * scale))), Image.LANCZOS)
    return img


def scene_layout(n, has_prop, has_board=False):
    """مراكز الشخصيات (نسبة من العرض)، أقصى عرض وارتفاع للواحدة، ومكان وحجم الإكسسوار. مفيش تداخل بين الشخصيات."""
    if has_board:      # لوحة الشرح فوق، فالشخصيات أصغر وتحتها
        if n <= 1:
            return [0.5], 520, 560, 0.5, 0
        if n == 2:
            return [0.25, 0.75], 380, 560, 0.5, 0
        return [0.17, 0.5, 0.83], 290, 520, 0.5, 0
    if n <= 1:
        return ([0.40], 640, 800, 0.84, 190) if has_prop else ([0.5], SPRITE_MAX_W, SPRITE_MAX_H, 0.5, 0)
    if n == 2:
        return [0.25, 0.75], 400, 720, 0.5, 140
    return [0.17, 0.5, 0.83], 300, 600, 0.5, 120


def scene_cast(sc):
    """أسماء الشخصيات اللي في الكادر (المتكلم لازم يبقى فيهم)."""
    cast = list(sc.get("present") or [])
    if sc["speaker"] not in cast:
        cast.insert(0, sc["speaker"])
    return cast[:MAX_ON_SCREEN]


def prepare_scene(story, sc, base):
    """يرسم الشخصيات الساكتة والإكسسوار على الخلفية مرة واحدة، ويرجّع (شخصية المتكلم، مركزها بالبكسل).
    المتكلم بس هو اللي بيتحرك في الفريمات، فمفيش شغل إضافي لكل فريم."""
    cast = scene_cast(sc)
    board = sc.get("board")
    prop = None if board else (sc.get("props") or [None])[0]
    centers, mw, mh, prop_cx, prop_size = scene_layout(len(cast), bool(prop), bool(board))
    speaker, speaker_cx, listeners = None, RW / 2, []
    for name, cx in zip(cast, centers):
        sp = load_sprite(story, name, mw, mh)
        if name == sc["speaker"]:
            speaker, speaker_cx = sp, cx * RW
            continue
        if FACE_ANIM:      # بتتحرك في كل فريم (تنفس، رمش، نظر للمتكلم)
            listeners.append((sp, cx * RW))
            continue
        img = sp.get(0, False, "normal")   # واقفة ساكتة
        base.paste(img, (int(cx * RW - img.width / 2), int(SPRITE_BOTTOM * RENDER_SCALE - img.height)), img)
        del sp, img
        gc.collect()
    if board:
        panel = draw_board(board, RENDER_SCALE)
        base.paste(panel, (int(BOARD_X * RENDER_SCALE), int(BOARD_Y * RENDER_SCALE)), panel)
    if prop and prop in PROP_NAMES:
        single = len(cast) <= 1
        bub = prop_bubble(prop, int((250 if single else 205) * RENDER_SCALE))
        cx_b = (0.84 if single else 0.5) * RW
        cy_b = (520 if single else 430) * RENDER_SCALE
        base.paste(bub, (int(cx_b - bub.width / 2), int(cy_b - bub.height / 2)), bub)
    return speaker, speaker_cx, listeners


def prepare_scene3d(story, sc, base, shot):
    """زي prepare_scene بس للكاميرا 3D: كل الشخصيات (حتى الساكتة) بتتحرك لوحدها في الفراغ، والخلفية واللوحة والإكسسوار بس
    هما اللي بيتلزقوا على الخلفية. بيرجّع (المتكلم، مركزه، المستمعين، مكان المتكلم 3D، أماكن المستمعين 3D)."""
    cast = scene_cast(sc)
    board = sc.get("board")
    prop = None if board else (sc.get("props") or [None])[0]
    centers, mw, mh, _, _ = scene_layout(len(cast), bool(prop), bool(board))
    zs = list(STAGES.get(shot["stage"], STAGES["flat"])[min(len(cast), 3)])
    sp_i = cast.index(sc["speaker"])
    if len(cast) > 1 and shot["stage"] != "flat":
        zs[sp_i] = min(zs[sp_i], 0) - 40                 # المتكلم دايماً قدام
    speaker, sp_slot, listeners, li_slots = None, (0.0, 0.0), [], []
    for k, (name, c) in enumerate(zip(cast, centers)):
        sp = load_sprite(story, name, int(mw * CAM_SPR_OVER), int(mh * CAM_SPR_OVER))
        slot = ((c - 0.5) * RW, float(zs[k]))
        if k == sp_i:
            speaker, sp_slot = sp, slot
        else:
            listeners.append((sp, c * RW))
            li_slots.append(slot)
    if board:
        panel = draw_board(board, RENDER_SCALE)
        base.paste(panel, (int(BOARD_X * RENDER_SCALE), int(BOARD_Y * RENDER_SCALE)), panel)
    if prop and prop in PROP_NAMES:
        single = len(cast) <= 1
        bub = prop_bubble(prop, int((250 if single else 205) * RENDER_SCALE))
        cx_b = (0.84 if single else 0.5) * RW
        cy_b = (520 if single else 430) * RENDER_SCALE
        base.paste(bub, (int(cx_b - bub.width / 2), int(cy_b - bub.height / 2)), bub)
    return speaker, centers[sp_i] * RW, listeners, sp_slot, li_slots


def scene_shadows(sc):
    """مكان ضل الرجلين لكل شخصية (بالبكسل الكامل)."""
    cast = scene_cast(sc)
    centers, mw, _, _, _ = scene_layout(len(cast), bool((sc.get("props") or [None])[0]), bool(sc.get("board")))
    return [(int(c * W), int(mw * 0.33)) for c in centers]


# ===================== 4) الصوت =====================
# (تعديل السرعة %، تعديل طبقة الصوت Hz، الصوت العالي/الواطي %)
EMOTIONS = {
    "normal": (0, 0, 0), "angry": (10, 4, 10), "sad": (-12, -8, -10), "scared": (8, 10, -5),
    "excited": (10, 12, 10), "whisper": (-8, -5, -35), "shocked": (5, 15, 5),
}


def voice_settings(story, speaker):
    lang = story_lang(story)
    V = VOICES[lang]
    if speaker == NARRATOR:
        return V["narrator"], "-5Hz", 5
    chars = [c for c in story["characters"] if c["name"] != NARRATOR]
    idx = next((i for i, c in enumerate(chars) if c["name"] == speaker), 0)
    c = chars[idx] if chars else {}
    female = c.get("gender") == "female"
    pool = V["female" if female else "male"]
    same = [x for x in chars if (x.get("gender") == "female") == female]
    gi = next((i for i, x in enumerate(same) if x["name"] == speaker), 0)
    voice = pool[gi % len(pool)]          # العربي فيه صوت لكل جنس، والإنجليزي فيه كذا صوت فكل شخصية بصوت مختلف
    age = c.get("age", "adult")
    if lang == "en":
        base_pitch, base_rate = {"child": (22, 8), "teen": (8, 5), "elder": (-12, -5)}.get(age, (0, 3))
        d_pitch = (-3, 0, 3, -2, 2)[idx % 5]
        d_rate = (0, -3, 3, 2, -2)[idx % 5]
    else:
        base_pitch, base_rate = {"child": (35, 8), "teen": (12, 5), "elder": (-15, -5)}.get(age, (0, 3))
        # فيه صوتين مصريين بس، فكل شخصية بتاخد درجة صوت وسرعة مختلفة عشان الأصوات ماتتشابهش (ثابتة طول المسلسل)
        d_pitch = (-6, 0, 6, -3, 3)[idx % 5]
        d_rate = (0, -4, 4, 2, -2)[idx % 5]
    return voice, f"{base_pitch + d_pitch:+d}Hz", base_rate + d_rate


_last_tts = 0.0


def clean_tts_text(text):
    """يشيل الإيموجي والرموز الغريبة اللي ممكن تخلي خدمة الصوت ترفض الطلب."""
    raw = (text or "").replace("’", "'").replace("‘", "'").replace("—", ", ").replace("–", ", ")
    t = re.sub(r"[^\w\s\u0600-\u06FF.,!?؟،:;'\-…]", " ", raw)
    t = re.sub(r"\s+", " ", t).strip()
    return t or (text or "").strip()


TTS_GAP = float(os.getenv("TTS_GAP", "1.2"))   # ثواني بين طلبات الصوت (الفيديو الطويل بيعمل 20-30 طلب ورا بعض)


def make_audio(text, path, voice, pitch, rate, retries=6, emotion="normal"):
    """بيعمل صوت الجملة. اللغة بتتظبط من حروف النص نفسه: كلام إنجليزي = صوت إنجليزي، وكلام عربي = صوت عربي
    (بنفس جنس الصوت المطلوب). لو edge-tts قفلت الاتصال بيعيد المحاولة بتأخير متزايد:
    محاولتين بالإعدادات العادية، وبعدين بإعدادات محايدة، وآخر محاولة بصوت بديل بنفس اللغة."""
    import asyncio
    import edge_tts
    global _last_tts
    d_rate, d_pitch, d_vol = EMOTIONS.get(emotion, EMOTIONS["normal"])
    base = (rate + d_rate, f"{int(re.sub(r'[^0-9+-]', '', pitch) or 0) + d_pitch:+d}Hz", d_vol)
    text = clean_tts_text(text)
    tl = text_lang(text)
    if tl and voice_lang(voice) != tl:
        fixed = voice_for_lang(voice, tl)
        print(f"  الكلام {tl} والصوت {voice} - هستخدم {fixed}")
        voice = fixed
    other = fallback_voice(voice)

    for attempt in range(1, retries + 1):
        v, (r, pt, vol) = voice, base
        if attempt >= 3:
            r, pt, vol = 0, "+0Hz", 0
        if attempt >= retries:
            v = other

        async def run():
            await asyncio.wait_for(
                edge_tts.Communicate(text, v, rate=f"{r:+d}%", pitch=pt, volume=f"{vol:+d}%").save(path),
                timeout=TTS_TIMEOUT_S)

        gap = TTS_GAP - (time.time() - _last_tts)   # مسافة بين الطلبات عشان الخدمة ماتحظرناش
        if gap > 0:
            time.sleep(gap)
        try:
            asyncio.run(run())
            _last_tts = time.time()
            if os.path.exists(path) and os.path.getsize(path) > 0:
                return
            raise RuntimeError("ملف الصوت فاضي")
        except Exception as e:
            _last_tts = time.time()
            if attempt == retries:
                raise
            print(f"  edge-tts فشل ({attempt}/{retries}) [{v}]: {str(e)[:120]}")
            time.sleep(min(60, 5 * 2 ** (attempt - 1)))   # 5، 10، 20، 40، 60 ثانية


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


def speech_track(mp3, tmp, n_frames):
    """زي mouth_amplitudes، وكمان: شكل البق لكل فريم (aa/ee/oo من سرعة تغير الإشارة)، ونقط التأكيد في الكلام."""
    wav_path = os.path.join(tmp, "amp.wav")
    subprocess.run([FFMPEG, "-y", "-i", mp3, "-ac", "1", "-ar", "16000", wav_path],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with wave.open(wav_path, "rb") as wf:
        samples = array.array("h")
        samples.frombytes(wf.readframes(wf.getnframes()))
    win = 16000 // FPS
    rms, zcr = [], []
    for f in range(n_frames):
        chunk = samples[f * win:(f + 1) * win]
        if len(chunk):
            rms.append(math.sqrt(sum(x * x for x in chunk) / len(chunk)))
            zcr.append(sum(1 for a, b in zip(chunk, chunk[1:]) if (a < 0) != (b < 0)) / len(chunk))
        else:
            rms.append(0.0)
            zcr.append(0.0)
    del samples
    ref = max(sorted(rms)[int(len(rms) * 0.9)] if rms else 1.0, 1.0)
    amp, smooth, raw = [], 0.0, []
    for v in rms:
        a = min(1.0, v / ref)
        a = 0.0 if a < 0.08 else a
        raw.append(a)
        smooth = 0.5 * smooth + 0.5 * a
        amp.append(smooth)
    shapes = []
    for a, z in zip(amp, zcr):
        shapes.append("ee" if z > 0.14 else ("aa" if a > 0.6 else ("oo" if z < 0.05 else "aa")))
    shapes = [sorted(shapes[max(0, i - 1):i + 2])[len(shapes[max(0, i - 1):i + 2]) // 2] for i in range(len(shapes))]
    emph, prev = [], 0.0
    for i, a in enumerate(raw):
        hit = a > 0.7 and a - (raw[i - 1] if i else 0.0) > 0.3
        prev = 1.0 if hit else prev * 0.86
        emph.append(prev)
    return {"amp": amp, "shape": shapes, "emph": emph}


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
    if _RENDER_LANG == "en":
        return {"direction": "ltr", "language": "en"} if has_raqm() else {}
    return {"direction": "rtl", "language": "ar"} if has_raqm() else {}


def ar(text):
    if _RENDER_LANG == "en":
        return text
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


SCENERY_GROUPS = {
    "indoor": ("home", "bedroom", "kitchen", "school", "shop", "clinic", "library", "police", "hospital", "cafe",
               "attic", "juice_factory", "fridge"),
    "hall": ("palace", "wedding"),
    "nature": ("garden", "forest", "farm", "stadium"),
    "city": ("street", "market", "train"),
    "night": ("rooftop", "storm_night"),
    "water": ("beach", "river"),
    "desert": ("desert",),
    "cave": ("cave", "basement"),
}
WALL_COLORS = {"kitchen": (236, 200, 140), "bedroom": (190, 170, 225), "school": (180, 215, 190),
               "clinic": (200, 230, 235), "hospital": (205, 230, 232), "fridge": (175, 215, 240),
               "attic": (170, 135, 100), "juice_factory": (170, 180, 190), "police": (160, 180, 205),
               "library": (185, 140, 105), "shop": (245, 190, 120), "cafe": (215, 160, 110)}


def drawn_scenery(index, place=None):
    """خلفية مرسومة بالكود حسب المكان (من غير أي استهلاك لـ Pollinations)."""
    from PIL import Image, ImageDraw
    rnd = random.Random(index)
    kind = next((g for g, keys in SCENERY_GROUPS.items() if place in keys), "nature")
    ground = SPRITE_BOTTOM - 130

    def sky(top, bottom):
        g = Image.linear_gradient("L").resize((W, H), Image.BILINEAR)
        return Image.composite(Image.new("RGB", (W, H), bottom), Image.new("RGB", (W, H), top), g)

    skies = {"night": ((8, 12, 45), (70, 60, 120)), "cave": ((20, 15, 35), (60, 45, 75)),
             "desert": ((250, 150, 90), (255, 225, 160)), "water": ((90, 170, 240), (200, 235, 255))}
    if kind in ("indoor", "hall"):
        wall = WALL_COLORS.get(place, (240, 190, 150) if kind == "indoor" else (150, 60, 90))
        img = sky(_shade(wall, 0.75), _tint(wall, 0.15))
    else:
        img = sky(*skies.get(kind, ((80, 160, 235), (215, 240, 255))))
    d = ImageDraw.Draw(img, "RGBA")

    def oval(x, y, rx, ry, fill):
        d.ellipse((x - rx, y - ry, x + rx, y + ry), fill=fill)

    def cloud(x, y, k):
        for dx, dy, r in ((-90, 15, 60), (0, -20, 90), (95, 10, 65), (10, 30, 80)):
            oval(x + dx * k, y + dy * k, r * k, r * k * 0.75, (255, 255, 255, 215))

    def tree(x, y, k):
        d.rectangle((x - 22 * k, y - 190 * k, x + 22 * k, y), fill=(115, 75, 45))
        for dx, dy, r, c in ((-80, -220, 95, (55, 135, 65)), (80, -225, 95, (65, 150, 70)),
                             (0, -310, 125, (80, 170, 80)), (-35, -345, 55, (115, 195, 95))):
            oval(x + dx * k, y + dy * k, r * k, r * k, c)
        for _ in range(7):
            oval(x + rnd.randint(-110, 110) * k, y - rnd.randint(190, 390) * k, 13 * k, 13 * k, (240, 80, 70))

    def window(x, y, w, h, night=False):
        d.rounded_rectangle((x - 18, y - 18, x + w + 18, y + h + 18), 24, fill=(120, 80, 55))
        d.rectangle((x, y, x + w, y + h), fill=(30, 40, 90) if night else (160, 215, 250))
        if night:
            oval(x + w * 0.7, y + h * 0.28, 42, 42, (250, 240, 200))
        else:
            cloud(x + w * 0.5, y + h * 0.35, 0.6)
        d.line((x + w / 2, y, x + w / 2, y + h), fill=(120, 80, 55), width=14)
        d.line((x, y + h / 2, x + w, y + h / 2), fill=(120, 80, 55), width=14)

    if kind in ("indoor", "hall"):
        for x in range(0, W, 120):                                   # ورق حائط
            d.rectangle((x, 0, x + 45, ground), fill=(255, 255, 255, 18))
        floor = (150, 100, 65) if kind == "indoor" else (140, 30, 45)
        d.rectangle((0, ground, W, H), fill=floor)
        for k in range(-8, 9):                                       # ألواح الأرض بمنظور
            d.line((W / 2 + k * 90, ground, W / 2 + k * 250, H), fill=_shade(floor, 0.75), width=6)
        d.rectangle((0, ground - 30, W, ground), fill=(250, 235, 215))
        if kind == "hall":
            for x in (110, W - 110):
                d.rectangle((x - 45, 300, x + 45, ground), fill=(225, 205, 165))
                d.rectangle((x - 75, 270, x + 75, 320), fill=(245, 215, 120))
            oval(W / 2, 360, 280, 90, (255, 230, 150, 60))
            for k in range(-4, 5):
                oval(W / 2 + k * 55, 390 - abs(k) * 14, 16, 26, (255, 240, 170))
            for k in range(14):
                oval(40 + k * 77, 240 + 35 * math.sin(k), 14, 18, rnd.choice(((255, 210, 90), (255, 140, 170))))
        elif place in ("library", "shop", "juice_factory", "fridge"):
            for y in (430, 660, 890):
                d.rectangle((60, y, W - 60, y + 26), fill=(100, 65, 45))
                x = 80
                while x < W - 120:
                    w, h = rnd.randint(35, 85), rnd.randint(90, 170)
                    c = rnd.choice(((200, 70, 70), (70, 120, 190), (80, 160, 90), (230, 180, 60), (150, 90, 170)))
                    d.rounded_rectangle((x, y - h, x + w, y), 12, fill=c)
                    x += w + rnd.randint(8, 30)
        else:
            window(110, 370, 340, 390, night=rnd.random() < 0.3)
            d.rounded_rectangle((640, 420, 950, 660), 16, fill=(110, 75, 50))
            d.rectangle((665, 445, 925, 635), fill=(35, 90, 70) if place == "school" else (170, 215, 230))
            d.rounded_rectangle((700, 930, 1010, ground + 20), 22, fill=(125, 80, 55))
            d.rectangle((815, 830, 895, 930), fill=(210, 100, 70))
            for dx, dy in ((-45, -30), (0, -75), (45, -30)):
                oval(855 + dx, 830 + dy, 38, 60, (70, 160, 85))
    elif kind == "nature":
        oval(190, 340, 150, 150, (255, 230, 120, 60))
        oval(190, 340, 90, 90, (255, 220, 90))
        cloud(720, 330, 1.0)
        cloud(390, 540, 0.65)
        oval(220, ground + 260, 650, 500, (135, 195, 120))
        oval(960, ground + 250, 620, 420, (105, 180, 100))
        d.rectangle((0, ground, W, H), fill=(95, 165, 70))
        tree(130, ground + 20, 1.25)
        tree(950, ground + 10, 1.0)
        if place == "forest":
            tree(360, ground - 20, 0.75)
            tree(690, ground - 30, 0.85)
        for _ in range(70):
            x, y = rnd.randint(0, W), rnd.randint(ground + 30, H)
            oval(x, y, 11, 11, rnd.choice(((255, 255, 255), (255, 210, 70), (255, 120, 160))))
    elif kind in ("city", "night"):
        night = kind == "night"
        if night:
            for _ in range(110):
                r = rnd.randint(2, 5)
                oval(rnd.randint(0, W), rnd.randint(230, 800), r, r, (255, 255, 230))
            oval(840, 330, 130, 130, (250, 240, 200, 45))
            oval(840, 330, 80, 80, (250, 240, 200))
        else:
            cloud(280, 320, 0.9)
            cloud(820, 440, 0.7)
        x = -30
        while x < W:
            w, h = rnd.randint(170, 260), rnd.randint(330, 640)
            c = (35, 35, 70) if night else rnd.choice(((240, 170, 120), (150, 190, 215), (230, 205, 140), (200, 150, 180)))
            d.rectangle((x, ground - h, x + w, ground), fill=c)
            d.rectangle((x - 8, ground - h - 25, x + w + 8, ground - h), fill=_shade(c, 0.7))
            for wy in range(ground - h + 45, ground - 130, 115):
                for wx in range(x + 28, x + w - 55, 80):
                    lit = night and rnd.random() < 0.45
                    d.rounded_rectangle((wx, wy, wx + 45, wy + 68), 8,
                                        fill=(255, 215, 110) if lit else ((60, 65, 105) if night else (95, 135, 170)))
            if place == "market":
                awn = rnd.choice(((220, 70, 60), (70, 150, 90), (60, 110, 200)))
                for k in range(0, w - 20, 36):
                    d.polygon(((x + 10 + k, ground - 160), (x + 46 + k, ground - 160), (x + 28 + k, ground - 90)),
                              fill=awn if (k // 36) % 2 else (255, 245, 230))
            x += w + 14
        d.rectangle((0, ground, W, H), fill=(55, 50, 70) if night else (185, 165, 145))
        for y in (ground + 70, ground + 190, ground + 350):
            d.line((0, y, W, y), fill=(0, 0, 0, 35), width=6)
    elif kind == "water":
        oval(820, 380, 100, 100, (255, 215, 100))
        cloud(300, 350, 0.9)
        d.rectangle((0, 820, W, ground), fill=(45, 140, 205))
        for _ in range(45):
            x, y = rnd.randint(0, W), rnd.randint(845, ground - 25)
            d.arc((x, y, x + 80, y + 30), 200, 340, fill=(210, 240, 255), width=6)
        d.polygon(((650, 900), (900, 900), (850, 955), (700, 955)), fill=(130, 80, 50))
        d.polygon(((770, 620), (770, 890), (900, 870)), fill=(250, 245, 235))
        d.rectangle((0, ground, W, H), fill=(240, 205, 135))
        d.line((0, ground, W, ground), fill=(255, 255, 255), width=18)
    elif kind == "desert":
        oval(230, 420, 110, 110, (255, 245, 190))
        d.polygon(((520, ground), (790, 700), (1060, ground)), fill=(200, 140, 85))
        d.polygon(((790, 700), (1060, ground), (850, ground)), fill=(165, 110, 70))
        oval(150, ground + 190, 600, 340, (235, 180, 105))
        d.rectangle((0, ground, W, H), fill=(225, 170, 95))
        d.rounded_rectangle((120, 900, 180, ground + 30), 30, fill=(70, 145, 85))
        d.rounded_rectangle((60, 960, 140, 1005), 22, fill=(70, 145, 85))
        d.rounded_rectangle((55, 900, 100, 1005), 22, fill=(70, 145, 85))
    else:   # مغارة / بدروم
        d.rectangle((0, ground, W, H), fill=(65, 50, 70))
        for x in range(0, W + 120, 130):
            d.polygon(((x - 80, 220), (x + 80, 220), (x + rnd.randint(-30, 30), rnd.randint(380, 640))),
                      fill=(45, 32, 55))
        for x in (90, 230, 870, 990):
            c = rnd.choice(((90, 230, 220), (210, 120, 255), (120, 200, 255)))
            oval(x, ground - 60, 110, 130, c + (45,))
            d.polygon(((x - 40, ground + 10), (x, ground - rnd.randint(130, 220)), (x + 40, ground + 10)), fill=c)
    return img


def polish_background(img):
    """تحسين خلفية الصورة: ألوان أقوى وعمق ميدان خفيف عشان الشخصيات تبرز."""
    from PIL import ImageEnhance, ImageFilter
    img = ImageEnhance.Color(img).enhance(1.12)
    return img.filter(ImageFilter.GaussianBlur(1.6))


def add_vignette(img):
    """تغميق ناعم للأطراف."""
    from PIL import Image
    mask = Image.radial_gradient("L").resize((W, H), Image.BILINEAR)
    mask = mask.point(lambda v: max(0, v - 105) * 2 // 3)
    img.paste((10, 5, 20), (0, 0, W, H), mask)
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


def caption_layout(text):
    """يختار حجم خط يخلي الكلام في 3 سطور بالكتير، وبعدين الصندوق بياخد حجم الكلام بس."""
    from PIL import Image, ImageDraw, ImageFont
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    for size, line_h in ((58, 88), (50, 76), (42, 64)):
        font = ImageFont.truetype(FONT_PATH, size)
        lines = wrap_text(text, font, W - 200, probe)
        if len(lines) <= CAPTION_MAX_LINES:
            break
    return font, lines, line_h


def make_base(scene, ep_label, color_idx, background=None, shadows=None, place=None):
    """الخلفية + العنوان + صندوق كلام صغير تحت، وبعدين بتتصغّر لحجم الرسم."""
    from PIL import Image, ImageDraw
    font, lines, line_h = caption_layout(scene["text"])
    box_h = CAPTION_PAD_TOP + CAPTION_NAME_H + line_h * len(lines) + CAPTION_PAD_BOTTOM
    box_top = CAPTION_BOTTOM - box_h
    bg = polish_background(background) if background is not None else drawn_scenery(color_idx, place)
    world = add_vignette(bg).convert("RGBA")
    del bg
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for sx, half in (shadows if shadows is not None else [(W // 2, 280)]):
        sd.ellipse((sx - half, SPRITE_BOTTOM - 22, sx + half, SPRITE_BOTTOM + 30),
                   fill=(0, 0, 0, 80))                                     # ضل تحت الرجلين
    world = Image.alpha_composite(world, shadow).convert("RGB").resize((RW, RH), Image.LANCZOS)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))      # طبقة العنوان والكلام (ثابتة قدام الكاميرا)
    sd = ImageDraw.Draw(img)
    sd.rectangle((0, 0, W, 230), fill=(0, 0, 0, 110))                     # شريط العنوان
    sd.rounded_rectangle((50, box_top, W - 50, CAPTION_BOTTOM), radius=36, fill=(0, 0, 0, 125))  # صندوق الكلام
    draw = ImageDraw.Draw(img)

    draw_centered(draw, ep_label, fit_font(draw, ep_label, 52), 120, (255, 215, 120))
    draw_centered(draw, scene["speaker"], fit_font(draw, scene["speaker"], 56), box_top + CAPTION_PAD_TOP,
                  (255, 215, 120))
    y = box_top + CAPTION_PAD_TOP + CAPTION_NAME_H
    for line in lines:
        draw_centered(draw, line, font, y, (255, 255, 255))
        y += line_h
    ui = []
    for y0, y1 in ((0, 232), (box_top - 2, CAPTION_BOTTOM + 4)):
        part = img.crop((0, y0, W, y1)).resize((RW, max(1, round((y1 - y0) * RENDER_SCALE))), Image.LANCZOS)
        ui.append((part, (0, round(y0 * RENDER_SCALE))))
    del img, draw
    gc.collect()
    return world, ui


# ===================== 6) تجميع الفيديو =====================
def blink_track(n, rnd, base_lid=0):
    """رمش طبيعي: كل 2-4 ثواني، وأحياناً رمشتين ورا بعض."""
    lids, f = [base_lid] * n, rnd.randint(5, int(FPS * 2))
    while f < n:
        for k, v in enumerate((1, 2, 2, 1)):
            if f + k < n:
                lids[f + k] = max(lids[f + k], v)
        f += 5 if rnd.random() < 0.2 else int(FPS * rnd.uniform(1.8, 4.2))
    return lids


def gaze_track(n, rnd, toward):
    """العين بتبص ناحية اللي بتكلمه، وتشرد شوية وترجع."""
    g, f = [0] * n, 0
    while f < n:
        hold, r = int(FPS * rnd.uniform(0.7, 1.7)), rnd.random()
        v = toward if (toward and r < 0.55) else (0 if r < 0.8 else rnd.choice((-1, 1)))
        for k in range(f, min(n, f + hold)):
            g[k] = v
        f += hold
    return g


LISTENER_REACT = {"angry": "scared", "shocked": "shocked", "scared": "scared", "sad": "sad", "excited": "excited"}


FX_WORDS = (   # لو Gemini ماحددش مؤثر، بنستنتجه من كلام المشهد
    ("lights_off", ("النور قطع", "النور اتقطع", "النور طف", "ضلمة", "الضلمة")),
    ("knock", ("بيخبط", "خبط على", "الباب بيخبط")),
    ("ring", ("التلفون بيرن", "الموبايل بيرن", "بيتصل")),
    ("flashback", ("فاكر لما", "فاكرة لما", "زمان", "من سنين")),
    ("thunder", ("رعد", "برق", "العاصفة")),
    ("spotlight", ("الحقيقة", "أنا اللي", "اعترف", "السر")),
    ("door_creak", ("الباب اتفتح", "فتح الباب", "الباب بيتفتح", "الباب بيزيق", "دخل علينا")),
    ("footsteps", ("خطوات", "حد جاي", "حد بيمشي", "صوت رجل")),
    ("glass_break", ("اتكسر", "إزاز", "ازاز", "وقع واتكسر", "كسرت")),
    ("alarm", ("إنذار", "انذار", "سرينة", "الإنذار")),
    ("candle", ("شمعة", "الشمعة", "لمبة")),
    ("rain", ("المطر", "بتمطر", "مطرة", "الشتا")),
    ("fog", ("الضباب", "ضباب", "شبورة")),
    ("faint", ("غمى عليا", "اغمى", "أغمى", "دايخ", "دوخة", "دوخني", "هقع")),
    ("photo", ("كاميرا", "فلاش", "اتصور", "بصورك")),
    ("confetti", ("مبروك", "عيد ميلاد", "نجحنا", "كسبنا", "فزنا", "احتفال")),
)


def pick_fx(scenes, i):
    sc = scenes[i]
    fx = sc.get("fx", "none")
    if fx in FX_NAMES and fx != "whoosh":
        return fx
    if EXPLAINER:
        return "none"
    for name, words in FX_WORDS:
        if any(w in sc["text"] for w in words):
            return name
    if sc.get("emotion") == "shocked":
        return "heartbeat"
    if sc.get("emotion") == "scared":
        return "suspense"
    return "none"


def _tone(buf, sr, start, dur, freq, vol, decay=0.0, noise=0.0, rnd=None):
    low = 0.0
    for k in range(int(dur * sr)):
        j = int(start * sr) + k
        if j >= len(buf):
            break
        t = k / sr
        env = min(1.0, t * 200) * min(1.0, (dur - t) * 30) * math.exp(-decay * t)
        v = math.sin(2 * math.pi * freq * t) if freq else 0.0
        if noise:
            low += noise * (rnd.uniform(-1, 1) - low)      # ضوضاء واطية (رعد/خبط)
            v += low * 2.5
        buf[j] += v * vol * env


def _sfx_events(fx):
    """(بداية، مدة، تردد، علو، خفوت، ضوضاء)"""
    return {
        "lights_off": [(0.28, 0.08, 1800, .35, 60, 0), (0.3, 0.8, 55, .4, 3, 0)],
        "flicker": [(x, 0.09, 120, .22, 0, .4) for x in (0.05, 0.22, 0.5, 0.62)],
        "thunder": [(0.1, 1.6, 0, .8, 2.2, .05), (0.1, 0.15, 0, .5, 15, .6)],
        "heartbeat": [(x, 0.16, 70, .7, 18, 0) for x in (0.05, 0.28, 0.85, 1.08, 1.65, 1.88)],
        "spotlight": [(0.0, 1.4, 65, .55, 2.5, 0), (0.0, 0.3, 0, .35, 12, .1)],
        "suspense": [(0.0, 3.0, 98, .13, 0, 0), (0.0, 3.0, 104, .13, 0, 0)],
        "flashback": [(0.04 * k, 0.5, f, .12, 6, 0) for k, f in enumerate((1568, 1319, 1047, 880, 784))],
        "knock": [(x, 0.12, 140, .7, 30, .3) for x in (0.05, 0.3, 0.55)],
        "ring": [(x + 0.06 * k, 0.05, 1400 + 300 * (k % 2), .22, 0, 0) for x in (0.0, 0.7) for k in range(6)],
        "magic": [(0.08 * k, 0.45, f, .18, 7, 0) for k, f in enumerate((784, 988, 1175, 1568))],
        # ---- مؤثرات جديدة ----
        "door_creak": [(1.25, 0.15, 80, .5, 25, .2)],
        "footsteps": [(0.05 + 0.45 * k, 0.09, 85, .25 + .1 * k, 40, .25) for k in range(6)],
        "glass_break": [(0.1, .5, 3100, .12, 10, 0), (0.16, .4, 2400, .1, 9, 0), (0.25, .4, 3700, .1, 8, 0),
                        (0.4, .3, 2900, .08, 10, 0), (0.55, .3, 3300, .06, 9, 0)],
        "sting": [(0.0, 1.6, 62, .8, 2.0, .05), (0, 1.2, 311, .2, 2.5, 0), (0, 1.2, 330, .2, 2.5, 0),
                  (0, 1.2, 466, .15, 2.5, 0)],
        "faint": [(0.0, 2.4, 3800, .07, .5, 0), (0.0, 2.4, 3830, .06, .5, 0)]
                 + [(x, 0.16, 60, .5, 18, 0) for x in (0.1, 0.45, 0.95, 1.5, 2.1)],
        "confetti": [(0.12 + 0.07 * k, 0.35, f, .15, 7, 0) for k, f in enumerate((523, 659, 784, 1047, 1319))],
        "whoosh": [],
        "record_scratch": [], "photo": [], "alarm": [], "candle": [], "boing": [],
    }.get(fx, [])


def _sfx_extra(fx):
    """أصوات مركبة: ("sweep", بداية، مدة، من، إلى، علو، سرعة_اهتزاز، عمق_اهتزاز، خفوت)
    و ("hiss", بداية، مدة، علو، خفوت) = ضوضاء حادة (إزاز، تصفيق، خشخشة)."""
    rnd = random.Random(5)
    return {
        "door_creak": [("sweep", .05, 1.1, 170, 430, .2, 26, .10, 0), ("sweep", .05, 1.1, 342, 860, .08, 31, .10, 0)],
        "footsteps": [("hiss", .03 + .45 * k, .05, .10, 30) for k in range(6)],
        "glass_break": [("hiss", .1, .5, .5, 5), ("hiss", .12, .25, .4, 12)],
        "record_scratch": [("sweep", .05, .35, 1500, 120, .4, 0, 0, 0), ("sweep", .05, .35, 1480, 130, .2, 0, 0, 0),
                           ("hiss", .05, .35, .3, 3)],
        "sting": [("hiss", 0, .25, .4, 10)],
        "photo": [("hiss", .15, .03, .6, 0), ("hiss", .19, .04, .5, 0), ("sweep", 0, .15, 2500, 6500, .05, 0, 0, 0)],
        "alarm": [("sweep", k * .8 + h * .4, .4, 600 + 350 * h, 950 - 350 * h, .22, 0, 0, 0)
                  for k in range(4) for h in (0, 1)],
        "candle": [("hiss", t0, .02, .15, 30) for t0 in (.1, .35, .5, .9, 1.05, 1.4, 1.7, 2.1, 2.3)]
                  + [("hiss", 0, 2.5, .02, 0)],
        "confetti": [("hiss", 0, .15, .6, 12)]
                    + [("hiss", rnd.uniform(.3, 2.0), .03, .15, 0) for _ in range(40)],
        "boing": [("sweep", 0, .55, 150, 720, .35, 17, .18, 0), ("sweep", .5, .4, 520, 240, .25, 15, .18, 0)],
        "whoosh": [("hiss", 0, .45, .025, -5)],
    }.get(fx, [])


FX_SOUNDS = ("lights_off", "flicker", "thunder", "heartbeat", "spotlight", "suspense", "flashback", "knock",
             "ring", "magic", "door_creak", "footsteps", "glass_break", "record_scratch", "sting", "photo",
             "alarm", "candle", "faint", "confetti", "boing", "whoosh")
FX_AMBIENT_ONLY = ("rain", "fog")          # مؤثرات صوتها بيجي من أصوات الجو بس
FX_NAMES = FX_SOUNDS + FX_AMBIENT_ONLY


def _sweep(buf, sr, start, dur, f0, f1, vol, vib=0.0, depth=0.1, decay=0.0):
    ph, n0 = 0.0, int(start * sr)
    for k in range(int(dur * sr)):
        j = n0 + k
        if j >= len(buf):
            break
        t = k / sr
        f = f0 + (f1 - f0) * (t / dur)
        if vib:
            f *= 1 + depth * math.sin(2 * math.pi * vib * t)
        ph += 2 * math.pi * f / sr
        env = min(1.0, t * 100) * min(1.0, (dur - t) * 40) * math.exp(-decay * t)
        buf[j] += (math.sin(ph) + 0.35 * math.sin(2 * ph)) * vol * env


def _hiss(buf, sr, start, dur, vol, decay, rnd):
    low, n0 = 0.0, int(start * sr)
    for k in range(int(dur * sr)):
        j = n0 + k
        if j >= len(buf):
            break
        t = k / sr
        x = rnd.uniform(-1, 1)
        low += 0.25 * (x - low)
        env = min(1.0, t * 400) * min(1.0, (dur - t) * 40) * math.exp(-decay * t)
        buf[j] += (x - low) * vol * env


def make_sfx(fx, path):
    """صوت المؤثر متولد بالكود (من غير ملفات ولا إنترنت)."""
    import array
    import wave
    sr, events, extra = 22050, _sfx_events(fx), _sfx_extra(fx)
    length = max([a + b for a, b, *_ in events] + [e[1] + e[2] for e in extra] + [0.3])
    buf = array.array("f", bytes(4 * int(sr * length)))
    rnd = random.Random(1)
    for start, dur, freq, vol, decay, noise in events:
        _tone(buf, sr, start, dur, freq, vol, decay, noise, rnd)
    for e in extra:
        if e[0] == "sweep":
            _sweep(buf, sr, *e[1:])
        else:
            _hiss(buf, sr, *e[1:], rnd)
    pcm = array.array("h", (int(max(-1.0, min(1.0, v)) * 22000) for v in buf))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


# ---------- أصوات الجو: بتتحط تحت الكلام في كل مشهد حسب المكان ----------
PLACE_AMBIENCE = {
    "storm_night": "rain", "garden": "birds", "farm": "birds", "forest": "night", "rooftop": "night",
    "beach": "waves", "river": "waves", "market": "crowd", "cafe": "crowd", "stadium": "crowd",
    "wedding": "crowd", "street": "crowd", "train": "crowd", "school": "crowd",
    "fridge": "hum", "juice_factory": "hum", "hospital": "hum",
    "attic": "eerie", "basement": "eerie", "cave": "eerie", "desert": "wind",
}
AMBIENCE_LEVEL = {"rain": .30, "wind": .22, "waves": .30, "crowd": .22, "night": .16,
                  "birds": .18, "hum": .10, "eerie": .22}
AMBIENCE_ON = os.getenv("AMBIENCE", "1") == "1"
AMBIENCE_VOL = float(os.getenv("AMBIENCE_VOL", "1.0"))     # 0 = من غير أصوات جو، 2 = ضعف الصوت


def make_ambience(kind, dur, path, seed=0):
    """يولّد صوت جو (مطر، ريح، موج، زحمة، صراصير، عصافير، أزيز، رهبة) بالكود. يرجّع True لو اتعمل."""
    import array
    import wave
    if kind not in AMBIENCE_LEVEL:
        return False
    sr = 22050
    n = max(1, int(dur * sr))
    rnd = random.Random(seed)
    tp, ph = 2 * math.pi, random.Random(seed + 1).uniform(0, 6.28)
    buf = [0.0] * n

    def wind(gain=1.0, rate=.23):
        l1 = l2 = 0.0
        for j in range(n):
            l1 += .02 * (rnd.uniform(-1, 1) - l1)
            l2 += .02 * (l1 - l2)
            buf[j] += l2 * 12 * gain * (.55 + .45 * math.sin(tp * rate * j / sr + ph))

    def crickets(gain=1.0):
        for f, per, off in ((4300, .42, rnd.random()), (4700, .36, rnd.random())):
            for j in range(n):
                t = j / sr
                tt = (t + off) % per
                if tt < .12 and ((tt * 32) % 1) < .55:
                    buf[j] += math.sin(tp * f * t) * .5 * gain

    def chirp(t0, f0):
        d, a = .09, int(t0 * sr)
        for k in range(int(d * sr)):
            if a + k >= n:
                break
            t = k / sr
            f = f0 * (1 + .4 * t / d) * (1 + .03 * math.sin(tp * 40 * t))
            buf[a + k] += math.sin(tp * f * t) * math.sin(math.pi * t / d) * .6

    if kind == "rain":
        lo = 0.0
        for j in range(n):
            x = rnd.uniform(-1, 1)
            lo += .3 * (x - lo)
            buf[j] = (x - lo) * (.8 + .2 * math.sin(tp * .4 * j / sr + ph))
    elif kind == "wind":
        wind()
    elif kind == "waves":
        l1 = l2 = 0.0
        for j in range(n):
            x = rnd.uniform(-1, 1)
            l1 += .04 * (x - l1)
            l2 += .04 * (l1 - l2)
            sw = (.5 + .5 * math.sin(tp * j / sr / 7 + ph)) ** 2
            buf[j] = l2 * 9 * (.25 + sw) + (x - l1) * .15 * sw
    elif kind == "crowd":
        a = b = 0.0
        for j in range(n):
            x = rnd.uniform(-1, 1)
            a += .12 * (x - a)
            b += .02 * (x - b)
            t = j / sr
            buf[j] = (a - b) * 6 * (.7 + .3 * math.sin(tp * 3.3 * t + ph)) * (.75 + .25 * math.sin(tp * .6 * t))
    elif kind == "night":
        crickets()
        wind(.3)
    elif kind == "birds":
        t0 = rnd.uniform(0, .6)
        while t0 < dur:
            for g in range(rnd.randint(2, 4)):
                chirp(t0 + g * .13, rnd.choice((2500, 2900, 3300)))
            t0 += rnd.uniform(.8, 2.2)
    elif kind == "hum":
        for j in range(n):
            t = j / sr
            buf[j] = (math.sin(tp * 100 * t) * .5 + math.sin(tp * 200 * t) * .25 + math.sin(tp * 50 * t) * .4) \
                     * (.85 + .15 * math.sin(tp * .7 * t + ph)) + rnd.uniform(-1, 1) * .02
    elif kind == "eerie":
        wind(.6, .17)
        for j in range(n):
            t = j / sr
            buf[j] += math.sin(tp * 55 * t) * .35 * (.6 + .4 * math.sin(tp * .17 * t + ph)) + math.sin(tp * 58.5 * t) * .25
    peak = max(max(buf), -min(buf), 1e-6)
    fade = int(.04 * sr)
    pcm = array.array("h", bytes(2 * n))
    for j in range(n):
        g = min(1.0, j / fade, (n - j) / fade) if fade else 1.0
        pcm[j] = int(buf[j] / peak * .9 * g * 30000)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return True


def spot_mask(x, y):
    """قناع الإضاءة المركزة: أسود بره ومنور حوالين المتكلم."""
    from PIL import Image, ImageDraw, ImageFilter
    w, h = RW // 8, RH // 8
    m = Image.new("L", (w, h), 215)
    ImageDraw.Draw(m).ellipse((x / 8 - w * .30, y / 8 - h * .19, x / 8 + w * .30, y / 8 + h * .19), fill=0)
    return m.filter(ImageFilter.GaussianBlur(w * .08)).resize((RW, RH), Image.BILINEAR)


def apply_fx(frame, fx, emotion, t, mask):
    """إضاءة وألوان المشهد (قبل العنوان والكلام عشان يفضلوا واضحين)."""
    from PIL import Image, ImageDraw
    size = (RW, RH)

    def tint(img, color, alpha):
        return Image.blend(img, Image.new("RGB", size, color), min(0.95, max(0.0, alpha))) if alpha > 0.01 else img

    mood = {"angry": ((190, 30, 20), .09), "sad": ((30, 60, 140), .13), "scared": ((10, 20, 60), .18),
            "whisper": ((10, 10, 35), .15)}.get(emotion)
    if mood:
        frame = tint(frame, *mood)
    if fx == "lights_off":
        if 0.3 <= t < 1.1:
            frame = tint(frame, (2, 3, 14), 0.93)
        elif t >= 1.1:                                        # النور رجع بس على المتكلم
            frame.paste((3, 4, 18), (0, 0) + size, mask)
    elif fx == "flicker":
        if any(a <= t < a + 0.09 for a in (0.05, 0.22, 0.5, 0.62)):
            frame = tint(frame, (0, 0, 10), 0.75)
    elif fx == "thunder":
        if 0.1 <= t < 0.18 or 0.28 <= t < 0.34:
            frame = tint(frame, (235, 240, 255), 0.7)
        else:
            frame = tint(frame, (15, 20, 50), 0.28)
    elif fx == "heartbeat":
        beat = max(0.0, 1 - (t % 0.8) * 4)
        red = mask.point(lambda v: int(v * (0.25 + 0.5 * beat)))
        frame.paste((150, 0, 10), (0, 0) + size, red)
    elif fx in ("spotlight", "suspense"):
        k = min(1.0, t / 0.6) * (1.0 if fx == "spotlight" else 0.65)
        if fx == "suspense":
            frame = Image.blend(frame, frame.convert("L").convert("RGB"), 0.55 * k / 0.65)
        frame.paste((5, 3, 15), (0, 0) + size, mask.point(lambda v: int(v * k)))
    elif fx == "flashback":
        g = frame.convert("L")
        sepia = Image.merge("RGB", (g.point(lambda v: min(255, int(v * 1.1 + 20))),
                                    g.point(lambda v: min(255, int(v * .95 + 10))),
                                    g.point(lambda v: int(v * .75))))
        frame = sepia
        frame.paste((255, 250, 235), (0, 0) + size, mask.point(lambda v: v * 2 // 3))
        if t < 0.35:
            frame = tint(frame, (255, 255, 255), 1 - t / 0.35)
    elif fx == "door_creak":                                  # الباب بيتفتح وضوء داخل من ورا
        k = min(1.0, t / 1.2)
        k = k * k * (3 - 2 * k)
        frame = tint(frame, (5, 5, 20), 0.35 * (1 - 0.4 * k))
        ov = Image.new("RGBA", size, (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        for shrink, al in ((0, 38), (0.12, 34), (0.24, 30)):
            od.polygon(((RW, RH * (.30 + shrink * .2)), (RW, RH * (.78 - shrink * .2)),
                        (RW - RW * .9 * k * (1 - shrink), RH * (.86 - shrink * .1)),
                        (RW - RW * .9 * k * (1 - shrink), RH * (.55 + shrink * .1))), fill=(255, 235, 170, al))
        frame = Image.alpha_composite(frame.convert("RGBA"), ov).convert("RGB")
    elif fx == "footsteps":
        frame.paste((4, 3, 12), (0, 0) + size, mask.point(lambda v: int(v * 0.4)))
    elif fx == "glass_break":
        if 0.1 <= t < 0.3:
            frame = tint(frame, (255, 255, 255), 0.6 * (1 - (t - 0.1) / 0.2))
        if t >= 0.1:
            fade = max(0.0, 1 - (t - 0.1) / 3.5)
            d = ImageDraw.Draw(frame, "RGBA")
            cx, cy, rr = RW * .5, RH * .42, random.Random(3)
            for s in range(14):
                ang, x, y = s * 6.283 / 14 + rr.uniform(-.2, .2), cx, cy
                for seg in range(rr.randint(3, 5)):
                    ang += rr.uniform(-.35, .35)
                    ln = RW * rr.uniform(.08, .2) * min(1.0, (t - 0.1) / 0.1)
                    nx, ny = x + math.cos(ang) * ln, y + math.sin(ang) * ln
                    d.line((x, y, nx, ny), fill=(255, 255, 255, int(210 * fade)), width=2)
                    x, y = nx, ny
    elif fx == "record_scratch":
        if t >= 0.3:
            g = frame.convert("L").convert("RGB")
            frame = Image.blend(frame, g, 0.8)
            frame.paste((0, 0, 0), (0, 0) + size, mask.point(lambda v: int(v * 0.5)))
    elif fx == "sting":
        if 0.05 <= t < 0.15:
            frame = tint(frame, (210, 0, 0), 0.45)
        red = mask.point(lambda v: int(v * 0.3 * max(0.0, 1 - max(0.0, t - 0.1) * 0.9)))
        frame.paste((140, 0, 10), (0, 0) + size, red)
    elif fx == "photo":
        if t >= 0.15:
            frame = tint(frame, (255, 255, 255), 0.9 * max(0.0, 1 - (t - 0.15) / 0.35))
    elif fx == "alarm":
        pulse = 0.5 + 0.5 * math.sin(2 * math.pi * 1.25 * t)
        frame = tint(frame, (255, 0, 0), 0.05 + 0.22 * pulse)
    elif fx == "candle":
        k = 0.62 + 0.12 * math.sin(t * 13) + 0.07 * math.sin(t * 29 + 1) + 0.05 * math.sin(t * 47)
        frame = tint(frame, (255, 150, 60), 0.10 + 0.04 * k)
        frame.paste((8, 4, 2), (0, 0) + size, mask.point(lambda v: int(v * k)))
    elif fx == "rain":
        frame = tint(frame, (20, 30, 60), 0.22)
    elif fx == "fog":
        frame = tint(frame, (200, 210, 220), 0.12)
    elif fx == "faint":
        k = min(1.0, t / 1.6)
        ang = 3.0 * math.sin(2 * math.pi * 0.8 * t) * k
        if abs(ang) > 0.05:
            frame = frame.rotate(ang, resample=Image.BILINEAR, fillcolor=(0, 0, 0))
            frame = frame.resize(size, Image.BILINEAR, box=(RW * .045, RH * .045, RW * .955, RH * .955))
        blur = frame.resize((max(1, RW // 5), max(1, RH // 5)), Image.BILINEAR).resize(size, Image.BILINEAR)
        frame = Image.blend(frame, blur, 0.7 * k)
        frame.paste((0, 0, 0), (0, 0) + size, mask.point(lambda v: min(255, int(v * (0.5 + 0.7 * k)))))
        frame = tint(frame, (0, 0, 0), 0.6 * k ** 3)
    return frame


def draw_ambient(d, place, t, seed, flash=True):
    """جزيئات متحركة حسب المكان: مطر، ورق شجر، نجوم، لمعان، غبار."""
    px = RENDER_SCALE
    rnd = random.Random(seed)
    if place == "storm_night":
        for _ in range(70):
            x, y = rnd.uniform(0, W), (rnd.uniform(0, H) + t * 1700) % H
            d.line((x * px, y * px, (x - 14) * px, (y + 55) * px), fill=(200, 220, 255, 120), width=2)
        if flash and 0.5 < t < 0.62:
            d.rectangle((0, 0, RW, RH), fill=(230, 235, 255, 90))
        return
    leaves = place in ("garden", "forest", "farm")
    stars = place in ("rooftop", "cave", "palace", "wedding")
    for _ in range(14 if leaves else 22):
        x, y, ph = rnd.uniform(0, W), rnd.uniform(240, 1300), rnd.uniform(0, 6.28)
        if leaves:
            y = 240 + (y - 240 + t * rnd.uniform(70, 140)) % 1100
            x += 45 * math.sin(t * 2 + ph)
            rx, ry = 13, 4 + 6 * abs(math.sin(t * 3 + ph))
            fill = rnd.choice(((150, 200, 70, 220), (240, 170, 60, 220), (255, 190, 200, 220)))
        elif stars:
            rx = ry = 2 + 7 * max(0.0, math.sin(t * 3 + ph))
            fill = (255, 245, 180, 210)
            d.line(((x - rx * 2.4) * px, y * px, (x + rx * 2.4) * px, y * px), fill=fill, width=1)
            d.line((x * px, (y - rx * 2.4) * px, x * px, (y + rx * 2.4) * px), fill=fill, width=1)
        else:
            x, y = x + 18 * math.sin(t * 0.8 + ph), y - t * 14
            rx = ry = rnd.uniform(3, 6)
            fill = (255, 240, 200, 75)
        d.ellipse(((x - rx) * px, (y - ry) * px, (x + rx) * px, (y + ry) * px), fill=fill)


def draw_fog(d, t, seed):
    """ضباب بيتحرك ببطء: بقع كبيرة ناعمة (طبقات شفافة فوق بعض)."""
    px, rnd = RENDER_SCALE, random.Random(seed)
    for _ in range(7):
        x = (rnd.uniform(-200, W + 200) + t * rnd.uniform(25, 60)) % (W + 600) - 300
        y, rx, ry = rnd.uniform(500, 1450), rnd.uniform(380, 620), rnd.uniform(90, 170)
        for layer in range(4):
            s = 1 - layer * 0.2
            d.ellipse(((x - rx * s) * px, (y - ry * s) * px, (x + rx * s) * px, (y + ry * s) * px),
                      fill=(225, 232, 240, 26))


def draw_confetti(d, t, seed):
    """كونفيتي ملون بينزل ويلف."""
    px, rnd = RENDER_SCALE, random.Random(seed)
    colors = ((255, 80, 90), (255, 215, 70), (80, 200, 120), (90, 170, 255), (200, 110, 240), (255, 150, 60))
    for _ in range(60):
        x0, sp = rnd.uniform(0, W), rnd.uniform(650, 1100)
        y = (-rnd.uniform(0, 500) + t * sp) % (H * 1.3) - 100
        x = x0 + 60 * math.sin(t * 2.2 + rnd.uniform(0, 6.28))
        ang, s = t * rnd.uniform(2, 6) + rnd.uniform(0, 6.28), rnd.uniform(9, 17)
        ca, sa = math.cos(ang), math.sin(ang)
        pts = [((x + (ca * dx - sa * dy)) * px, (y + (sa * dx + ca * dy)) * px)
               for dx, dy in ((-s, -s * .5), (s, -s * .5), (s, s * .5), (-s, s * .5))]
        d.polygon(pts, fill=rnd.choice(colors) + (235,))


def draw_emotion_fx(d, emotion, x, top, half, t):
    """علامات كرتونية حوالين راس المتكلم حسب إحساسه."""
    px = RENDER_SCALE
    pop = min(1.0, t / 0.2) * (1 + 0.08 * math.sin(t * 9))
    ax, ay = x + half * 0.72, max(top + 40 * px, 290 * px)
    s = 48 * px * pop
    if s < 1:
        return
    if emotion == "angry":
        for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            d.line((ax + sx * s, ay + sy * s * .3, ax + sx * s * .3, ay + sy * s * .3, ax + sx * s * .3, ay + sy * s),
                   fill=(235, 40, 40, 255), width=max(2, int(13 * px)), joint="curve")
    elif emotion in ("scared", "sad"):
        fall = (t * 0.9) % 1.0
        sx = ax if emotion == "scared" else x - half * 0.5
        sy = ay + fall * (90 if emotion == "scared" else 190) * px
        blue = (90, 185, 255, int(255 * (1 - fall * 0.6)))
        d.polygon(((sx, sy - s), (sx - s * .55, sy + s * .15), (sx + s * .55, sy + s * .15)), fill=blue)
        d.ellipse((sx - s * .58, sy - s * .3, sx + s * .58, sy + s * .75), fill=blue)
    elif emotion == "shocked":
        for k in range(-2, 3):
            ang = math.radians(-90 + k * 30)
            d.line((x + math.cos(ang) * half * .9, ay + 40 * px + math.sin(ang) * s * 1.6,
                    x + math.cos(ang) * (half * .9 + s), ay + 40 * px + math.sin(ang) * s * 2.8),
                   fill=(255, 225, 60, 255), width=max(2, int(12 * px)))
    elif emotion == "excited":
        for k, (dx, dy) in enumerate(((half * .8, 0), (-half * .8, 50 * px), (half * .55, 150 * px))):
            r = s * (0.45 + 0.55 * abs(math.sin(t * 4 + k * 2)))
            cx, cy = x + dx, ay + dy
            d.polygon(((cx, cy - r), (cx + r * .25, cy - r * .25), (cx + r, cy), (cx + r * .25, cy + r * .25),
                       (cx, cy + r), (cx - r * .25, cy + r * .25), (cx - r, cy), (cx - r * .25, cy - r * .25)),
                      fill=(255, 225, 60, 255))


def camera(frame, t, dur, focus_x, zoom_in, shake, punch=0.0, bob=0.0):
    """زووم سينمائي بطيء ناحية المتكلم + هزة في الصدمة."""
    from PIL import Image
    k = min(1.0, t / max(dur, 0.01))
    k = k * k * (3 - 2 * k)
    z = 1.015 + 0.075 * (k if zoom_in else 1 - k) + punch
    cw, ch = RW / z, RH / z
    fx = RW / 2 + (focus_x - RW / 2) * 0.6
    left = (RW - cw) * fx / RW + shake
    top = min(max((RH - ch) * 0.6 + bob, 0), RH - ch)
    left = min(max(left, 0), RW - cw)
    return frame.resize((RW, RH), Image.BILINEAR, box=(left, top, left + cw, top + ch))


# ===================== كاميرا ثلاثية الأبعاد (CAM3D) =====================
# الفكرة: كل شخصية بتتحط في فراغ 3D (يمين/شمال X، عمق Z)، والخلفية لوح كبير ورا الكل.
# الكاميرا بتدور حوالين الشخصيات (orbit) أو بتقرّب/بتبعّد/بتعلى/بتنزل، والإسقاط (perspective) بيحسب
# مكان وحجم كل شخصية والخلفية صح، فالعمق (parallax) بيبان فعلاً. CAM3D=0 يرجّع الكاميرا القديمة.
CAM3D = os.getenv("CAM3D", "1") == "1"
CAM_ORBIT_SHARE = float(os.getenv("CAM_ORBIT_SHARE", "0.45"))   # نسبة المشاهد اللي بتدور فيها الكاميرا (تقريباً)
CAM_D = 1000.0                  # بُعد الكاميرا عن مركز الشخصيات (بكسل الرسم)
CAM_BG_Z = 700.0                # لوح الخلفية ورا الشخصيات بقد إيه
CAM_BG_MARGIN = 1.5             # زيادة في الخلفية عشان الدوران ما يكشفش الحواف
CAM_SPR_OVER = 1.2              # الشخصيات بتتحمّل أكبر 20% عشان الاقتراب ما يبوّظش الجودة
CAM_MAX_SCALE = 1.22            # أقصى تكبير لأقرب شخصية (عشان رجليها ما توصلش لصندوق الكلام)
# 1.0 = خلفية بدقة كاملة | 0.7 = أسرع بحوالي 30% على السيرفرات الضعيفة (خلفية أنعم شوية)
CAM_BG_SCALE = min(1.0, max(0.4, float(os.getenv("CAM_BG_SCALE", "1.0"))))
CAM_HORIZON = 0.42              # مكان الأفق في الكادر (نسبة من الارتفاع)

STAGES = {
    # تشكيلة وقفة الشخصيات: (عمق كل شخصية حسب العدد). المتكلم بيتقدّم شوية لوحده.
    "flat":    {1: [0], 2: [0, 0], 3: [0, 0, 0]},
    "arc":     {1: [0], 2: [60, 60], 3: [-70, 150, -70]},
    "iarc":    {1: [0], 2: [-60, -60], 3: [110, -120, 110]},
    "diag":    {1: [0], 2: [-110, 140], 3: [-120, 20, 160]},
    "depth":   {1: [0], 2: [-130, 170], 3: [-150, 120, 220]},
}
# (اسم الحركة: وصفها بالكلمات)
CAM_MOVES = ("orbit", "orbit_dolly", "dolly_in", "dolly_out", "crane_down", "crane_up", "truck",
             "vertigo", "reveal", "low_push", "high_drift", "hold")


def _ease(k):
    k = min(1.0, max(0.0, k))
    return k * k * (3 - 2 * k)


def _ease_out(k):
    k = min(1.0, max(0.0, k))
    return 1 - (1 - k) ** 3


def _solve_homography(dst, src):
    """معاملات PERSPECTIVE بتاعة PIL: بتحوّل نقطة في الصورة الناتجة (dst) لنقطة في الصورة الأصلية (src)."""
    a = []
    for (x, y), (u, v) in zip(dst, src):
        a.append([x, y, 1, 0, 0, 0, -x * u, -y * u, u])
        a.append([0, 0, 0, x, y, 1, -x * v, -y * v, v])
    n = 8
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(a[r][i]))
        if abs(a[p][i]) < 1e-9:
            return None
        a[i], a[p] = a[p], a[i]
        piv = a[i][i]
        a[i] = [v / piv for v in a[i]]
        for r in range(n):
            if r != i and a[r][i]:
                f = a[r][i]
                a[r] = [vr - f * vi for vr, vi in zip(a[r], a[i])]
    return tuple(a[i][8] for i in range(n))


def _reflect_pad(img, px, py):
    """بيكبّر الصورة بإطار معكوس (مرايا) ومغبّش، عشان الكاميرا لما تلف ما تكشفش حواف سودا ولا تكرار واضح."""
    from PIL import Image, ImageDraw, ImageFilter
    w, h = img.size
    out = Image.new(img.mode, (w + 2 * px, h + 2 * py))
    out.paste(img, (px, py))
    fl, ft = img.transpose(Image.FLIP_LEFT_RIGHT), img.transpose(Image.FLIP_TOP_BOTTOM)
    ff = fl.transpose(Image.FLIP_TOP_BOTTOM)
    for (ox, oy), src in (((px - w, py), fl), ((px + w, py), fl), ((px, py - h), ft), ((px, py + h), ft),
                          ((px - w, py - h), ff), ((px + w, py - h), ff), ((px - w, py + h), ff), ((px + w, py + h), ff)):
        out.paste(src, (ox, oy))
    soft = out.filter(ImageFilter.GaussianBlur(max(4, int(RW * 0.012))))
    mask = Image.new("L", out.size, 0)
    f = max(6, int(RW * 0.03))
    ImageDraw.Draw(mask).rectangle((px + f, py + f, px + w - f, py + h - f), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(f / 2))
    soft.paste(out, (0, 0), mask)
    return soft


def plan_shots(scenes, story):
    """مخرج الفيلم: بيختار لقطة وحركة كاميرا وتشكيلة وقفة لكل مشهد. نفس النتيجة كل مرة (عشان كل مشهد بيتعمل في
    عملية لوحدها) ومفيش مشهدين ورا بعض بنفس الحركة. اللي بيكتبه Gemini في حقل cam بيتحترم لو موجود."""
    seed = sum(map(ord, story.get("title", "x"))) * 7919
    shots, prev, orbit_streak = [], None, 0
    for i, sc in enumerate(scenes):
        rnd = random.Random(seed + i * 104729)
        emo = sc.get("emotion", "normal")
        board = bool(sc.get("board"))
        n_cast = len(scene_cast(sc))
        loc_change = i > 0 and sc.get("location") != scenes[i - 1].get("location")
        last = i == len(scenes) - 1
        fx = sc.get("fx", "none")
        want = str(sc.get("cam") or "").strip().lower()
        if want in CAM_MOVES:
            move = want
        elif board:
            move = rnd.choice(["dolly_in", "truck", "crane_down", "hold", "dolly_out"])      # اللوحة لازم تفضل مقروءة
        elif i == 0:
            move = rnd.choice(["crane_down", "orbit", "reveal"])                           # لقطة افتتاحية
        elif last:
            move = rnd.choice(["dolly_in", "orbit_dolly", "vertigo"])
        elif emo == "shocked" or fx in ("sting", "glass_break", "thunder"):
            move = rnd.choice(["vertigo", "dolly_in", "reveal"])
        elif emo == "scared" or fx in ("suspense", "heartbeat", "lights_off"):
            move = rnd.choice(["dolly_in", "orbit_dolly", "low_push"])
        elif emo == "angry":
            move = rnd.choice(["low_push", "orbit_dolly", "dolly_in"])
        elif emo == "sad":
            move = rnd.choice(["high_drift", "dolly_out", "crane_up"])
        elif emo == "excited":
            move = rnd.choice(["orbit", "orbit", "truck", "reveal"])
        elif emo == "whisper":
            move = rnd.choice(["dolly_in", "high_drift", "truck"])
        elif loc_change:
            move = rnd.choice(["reveal", "orbit", "crane_down"])
        else:
            move = rnd.choice(CAM_MOVES)
        if not want:
            # بنوزّع الدوران 3D على نسبة من المشاهد، وما نكررش نفس الحركة ورا بعض
            if not board and rnd.random() < CAM_ORBIT_SHARE and orbit_streak < 2 and move not in ("orbit", "orbit_dolly", "reveal"):
                move = rnd.choice(["orbit", "orbit_dolly"])
            if move == prev:
                move = rnd.choice([m for m in CAM_MOVES if m != prev and (not board or m in ("dolly_in", "truck", "crane_down", "hold", "dolly_out"))])
        orbit_streak = orbit_streak + 1 if move in ("orbit", "orbit_dolly", "reveal") else 0
        prev = move
        stage = rnd.choice(list(STAGES)) if n_cast > 1 and not board else "flat"
        if move in ("orbit", "orbit_dolly") and n_cast > 1 and not board and stage == "flat":
            stage = rnd.choice(["arc", "diag", "depth"])       # الدوران بيبان أحسن لما فيه عمق
        shots.append({"move": move, "stage": stage, "dir": rnd.choice((-1, 1)), "k": rnd.uniform(0.85, 1.15),
                      "dof": (not board) and move in ("dolly_in", "low_push", "vertigo") and rnd.random() < 0.7,
                      "board": board})
    return shots


class Rig3D:
    """كاميرا + فراغ ثلاثي الأبعاد لمشهد واحد."""

    def __init__(self, shot, bg_rgb, sp_slot, li_slots, dur, seed=0):
        from PIL import Image, ImageFilter
        self.shot, self.dur, self.rnd = shot, max(dur, 0.3), random.Random(seed)
        self.cy = RH * CAM_HORIZON
        self.G = SPRITE_BOTTOM * RENDER_SCALE
        self.h = self.G - self.cy                       # ارتفاع الكاميرا فوق الأرض
        self.F = CAM_D
        self.base_k = 1.0 / CAM_SPR_OVER
        k = (CAM_D + CAM_BG_Z) / CAM_D                  # حجم لوح الخلفية بالنسبة للكادر
        self.margin = CAM_BG_MARGIN
        px, py = int(RW * (self.margin - 1) / 2), int(RH * (self.margin - 1) / 2)
        bg = bg_rgb
        if shot.get("dof"):
            bg = bg.filter(ImageFilter.GaussianBlur(max(2.0, 4 * RENDER_SCALE)))
        self.bgL = _reflect_pad(bg, px, py)
        self.bg_w, self.bg_h = self.bgL.size
        half_w, half_h = self.bg_w / 2 * k, self.bg_h / 2 * k
        zb = CAM_D + CAM_BG_Z
        # لوح الخلفية: X من -half_w لـ +half_w، وY بحيث مركز الصورة على الكادر وقت الراحة
        yc = self.h + (self.cy - RH / 2) * zb / self.F
        self.plane = [(-half_w, yc + half_h, CAM_BG_Z), (half_w, yc + half_h, CAM_BG_Z),
                      (half_w, yc - half_h, CAM_BG_Z), (-half_w, yc - half_h, CAM_BG_Z)]
        self.sp_slot, self.li_slots = sp_slot, li_slots      # (X, Z) لكل شخصية، X بالبكسل من نص الكادر
        self.shadow = self._make_shadow()
        # حركة الكاميرا: قيم البداية والنهاية لكل بارامتر
        self._build_move()

    # ---- حركة الكاميرا ----
    def _build_move(self):
        s, d, kk = self.shot, self.shot["dir"], self.shot["k"]
        mv = s["move"]
        sweep = min(36.0, max(14.0, 8.0 * self.dur)) * kk
        P = dict(yaw=(0, 0), dolly=(0, 0), dh=(0, 0), tx=(0, 0), roll=(0, 0), fov=(0, 0), pitch=(0, 0))
        self.entry = None
        if mv == "orbit":
            P["yaw"] = (-sweep / 2 * d, sweep / 2 * d)
            P["dolly"] = (10, 40)
        elif mv == "orbit_dolly":
            P["yaw"] = (-sweep * 0.4 * d, sweep * 0.6 * d)
            P["dolly"] = (-30, 190)
            P["dh"] = (-20, -80)
            P["roll"] = (0, 2.2 * d)
        elif mv == "dolly_in":
            P["dolly"] = (0, 210)
            P["yaw"] = (-2 * d, 3 * d)
        elif mv == "dolly_out":
            P["dolly"] = (170, -20)
            P["yaw"] = (3 * d, -2 * d)
        elif mv == "crane_down":
            P["dh"] = (260, -30)
            P["dolly"] = (20, 70)
        elif mv == "crane_up":
            P["dh"] = (-120, 150)
            P["dolly"] = (100, 10)
        elif mv == "truck":
            P["tx"] = (-70 * d, 70 * d)
            P["yaw"] = (3 * d, -3 * d)
            P["dolly"] = (30, 60)
        elif mv == "vertigo":
            P["fov"] = (0, 1)       # دولي زووم: الكاميرا بتبعد والعدسة بتقرّب
            P["roll"] = (0, 1.5 * d)
        elif mv == "reveal":
            P["yaw"] = (0, 0)
            self.entry = (34.0 * d * kk, 0.75)     # لفّة سريعة في الأول وبعدين تهدى
            P["dolly"] = (20, 80)
        elif mv == "low_push":
            P["dh"] = (-175, -190)
            P["dolly"] = (20, 160)
            P["roll"] = (-1.8 * d, 1.8 * d)
        elif mv == "high_drift":
            P["dh"] = (230, 190)
            P["dolly"] = (0, 40)
            P["yaw"] = (5 * d, -5 * d)
        else:   # hold
            P["dolly"] = (0, 25)
        if self.shot.get("board"):                  # اللوحة: حركة هادية بس
            for key in ("yaw", "roll", "tx", "dh"):
                P[key] = tuple(v * 0.45 for v in P[key])
            self.entry = None
        P0, entry0 = P, self.entry
        n_cast = 1 + len(self.li_slots)
        slots = [self.sp_slot] + list(self.li_slots)
        # بنصغّر الحركة تدريجياً لحد ما: (1) أقرب شخصية ما تكبرش عن الحد، (2) الخلفية تغطي الكادر طول الحركة
        for step in range(14):
            f = 0.85 ** step
            keys = ("yaw", "roll", "tx", "dh") + (("dolly",) if self.shot.get("board") else ())
            Q = {key: tuple(v * (f if key in keys else 1.0) for v in vals) for key, vals in P0.items()}
            self.entry = (entry0[0] * f, entry0[1]) if entry0 else None
            if n_cast >= 3:                          # كذا شخصية في الكادر: حركة أهدى عشان محدش يتقطّع من الجنب
                Q["dolly"] = tuple(v * 0.5 for v in Q["dolly"])
                Q["yaw"] = tuple(v * 0.8 for v in Q["yaw"])
            elif n_cast == 2:
                Q["dolly"] = tuple(v * 0.75 for v in Q["dolly"])
            ymax = math.sin(math.radians(max(abs(v) for v in Q["yaw"]) + (abs(self.entry[0]) if self.entry else 0)))
            zmin = min(z - abs(x) * ymax for x, z in slots)
            cap = CAM_D + zmin - CAM_D / CAM_MAX_SCALE       # أقرب شخصية ما تكبرش عن CAM_MAX_SCALE
            Q["dolly"] = tuple(min(v, cap) for v in Q["dolly"])
            self.P = Q
            if self._covered() and (not self.shot.get("board") or self._board_safe()):
                break

    def _board_safe(self):
        """لوحة الشرح لازم تفضل كلها في الكادر وتحت شريط العنوان وفوق صندوق الكلام طول الحركة."""
        zb = CAM_D + CAM_BG_Z
        x0, x1 = BOARD_X * RENDER_SCALE, (BOARD_X + BOARD_W) * RENDER_SCALE
        y0, y1 = BOARD_Y * RENDER_SCALE, (BOARD_Y + BOARD_H) * RENDER_SCALE
        top_limit, side = 236 * RENDER_SCALE, 6.0
        pts = []
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):          # مكانها على لوح الخلفية وقت الراحة
            pts.append(((x - RW / 2) * zb / self.F, self.h + (self.cy - y) * zb / self.F))
        for q in range(15):
            st = self.state(self.dur * q / 14)
            for X, Y in pts:
                sx, sy, _ = self.project(X, Y, CAM_BG_Z, st)
                sx, sy = self.to_screen(sx, sy, st)
                if sy < top_limit - 4 or sx < side or sx > RW - side:
                    return False
        return True

    def _covered(self):
        """بيتأكد إن لوح الخلفية بيغطي الكادر كله (مع هامش للهزة) في 14 لحظة من حركة الكاميرا."""
        pad = 26.0
        rect = [(-pad, -pad), (RW + pad, -pad), (RW + pad, RH + pad), (-pad, RH + pad)]
        for q in range(15):
            st = self.state(self.dur * q / 14)
            quad = []
            for X, Y, Z in self.plane:
                sx, sy, _ = self.project(X, Y, Z, st)
                quad.append(self.to_screen(sx, sy, st))
            for px_, py_ in rect:
                sign = None
                for k in range(4):
                    (x1, y1), (x2, y2) = quad[k], quad[(k + 1) % 4]
                    cr = (x2 - x1) * (py_ - y1) - (y2 - y1) * (px_ - x1)
                    if abs(cr) < 1e-6:
                        continue
                    if sign is None:
                        sign = cr > 0
                    elif (cr > 0) != sign:
                        return False
        return True

    def state(self, t):
        k = _ease(t / self.dur)
        g = lambda key: self.P[key][0] + (self.P[key][1] - self.P[key][0]) * k
        yaw = g("yaw")
        if self.entry:
            yaw += self.entry[0] * (1 - _ease_out(t / self.entry[1])) ** 1.5
        dolly = g("dolly")
        D, F = CAM_D - dolly, CAM_D
        if self.P["fov"][1]:      # دولي زووم: الكاميرا بتبعد والعدسة بتقرّب بنفس النسبة، فالشخصية ثابتة والخلفية بتكبر
            D = CAM_D + 520 * k
            F = D
        # بنختار زاوية ميل تخلّي أرض مركز الشخصيات ثابتة على الشاشة (بيتش) يخلّي أرض مركز الشخصيات ثابتة على الشاشة
        dh = g("dh")
        hh = self.h + dh
        tan = (hh - self.h * D / F) / (D + self.h * hh / F)
        pitch = math.atan(tan)
        return {"yaw": math.radians(yaw), "D": D, "F": F, "dh": dh, "tx": g("tx"), "pitch": pitch,
                "roll": g("roll"), "yaw_deg": yaw}

    # ---- الإسقاط ----
    def project(self, X, Y, Z, st):
        c, s = math.cos(st["yaw"]), math.sin(st["yaw"])
        X1, Z1 = X * c + Z * s, -X * s + Z * c
        px, py, pz = X1 - st["tx"], Y - (self.h + st["dh"]), Z1 + st["D"]
        cp, sp = math.cos(st["pitch"]), math.sin(st["pitch"])
        Y2, Z2 = py * cp + pz * sp, -py * sp + pz * cp
        Z2 = max(Z2, 40.0)
        sx, sy = RW / 2 + st["F"] * px / Z2, self.cy - st["F"] * Y2 / Z2
        return sx, sy, Z2

    def to_screen(self, sx, sy, st, shake=(0.0, 0.0)):
        a = math.radians(st["roll"])
        if a:
            dx, dy = sx - RW / 2, sy - RH / 2
            c, s = math.cos(a), math.sin(a)
            sx, sy = RW / 2 + dx * c + dy * s, RH / 2 - dx * s + dy * c
        return sx + shake[0], sy + shake[1]

    def background(self, st, shake=(0.0, 0.0)):
        from PIL import Image
        dst = []
        for X, Y, Z in self.plane:
            sx, sy, _ = self.project(X, Y, Z, st)
            dst.append(self.to_screen(sx, sy, st, shake))
        src = [(0, 0), (self.bg_w, 0), (self.bg_w, self.bg_h), (0, self.bg_h)]
        k = CAM_BG_SCALE
        co = _solve_homography([(x * k, y * k) for x, y in dst], src)
        if co is None:
            return Image.new("RGB", (RW, RH))
        if k >= 0.999:
            return self.bgL.transform((RW, RH), Image.PERSPECTIVE, co, Image.BILINEAR)
        out = self.bgL.transform((int(RW * k), int(RH * k)), Image.PERSPECTIVE, co, Image.BILINEAR)
        return out.resize((RW, RH), Image.BILINEAR)

    def actor_pos(self, X, Z, st, shake=(0.0, 0.0)):
        sx, sy, z2 = self.project(X, 0.0, Z, st)
        sx, sy = self.to_screen(sx, sy, st, shake)
        return sx, sy, st["F"] / z2 * self.base_k, z2

    def card(self, spr, cx, fy, z2, st):
        """بنلف الشخصية نص لفة مع الكاميرا (زي كارت واقف)، فيبان ليها عمق: جنب أقرب وجنب أبعد.
        بيرجّع (الصورة، مكان أقصى الشمال، مكان فوق)."""
        from PIL import Image
        w, h = spr.size
        plain = (spr, int(cx - w / 2), int(fy - h))
        turn = 0.45 if self.shot["move"] in ("orbit", "orbit_dolly", "reveal") else 0.0
        a = st["yaw"] * turn
        if abs(a) < math.radians(1.2):
            return plain
        corners = []
        for sx_, up in ((-1, 1), (1, 1), (1, 0), (-1, 0)):      # أعلى شمال، أعلى يمين، أسفل يمين، أسفل شمال
            lat = sx_ * w / 2 * math.cos(a)
            dz = sx_ * w / 2 * math.sin(a)
            ratio = z2 / max(z2 + dz, 40.0)
            corners.append((RW / 2 + (cx - RW / 2 + lat) * ratio, self.cy + (fy - h * up - self.cy) * ratio))
        xs, ys = [c[0] for c in corners], [c[1] for c in corners]
        x0, y0 = int(min(xs)) - 1, int(min(ys)) - 1
        ow, oh = int(max(xs)) - x0 + 2, int(max(ys)) - y0 + 2
        if ow > RW * 2 or oh > RH * 2:
            return plain
        co = _solve_homography([(x - x0, y - y0) for x, y in corners], [(0, 0), (w, 0), (w, h), (0, h)])
        if co is None:
            return plain
        out = spr.convert("RGBa").transform((ow, oh), Image.PERSPECTIVE, co, Image.BILINEAR).convert("RGBA")
        return out, x0, y0

    def _make_shadow(self):
        from PIL import Image, ImageDraw, ImageFilter
        im = Image.new("RGBA", (256, 64), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((20, 14, 236, 50), fill=(0, 0, 0, 120))
        return im.filter(ImageFilter.GaussianBlur(7))

    def draw_shadow(self, frame, cx, fy, width, tilt=0.0):
        from PIL import Image
        w = max(8, int(width * 1.0))
        h = max(4, int(w * 0.22))
        sh = self.shadow.resize((w, h), Image.BILINEAR)
        frame.paste(sh, (int(cx - w / 2), int(fy - h * 0.55)), sh)


class FFmpegFail(RuntimeError):
    """فشل ffmpeg نفسه (رامات/بايب/ملف تالف) - ده اللي بنعيد عليه المحاولة بإعدادات أخف."""


RENDER_RETRIES = int(os.getenv("RENDER_RETRIES", "3"))   # كام مرة نعيد المشهد لو ffmpeg وقع


def _ffmpeg_tail(err_file, limit=1500):
    try:
        err_file.seek(0)
        return err_file.read().decode("utf-8", "ignore")[-limit:]
    except Exception:
        return ""


def render_scene(base, sprite, amps, mp3, seg_path, blink_offset, **kw):
    """بيرسم المشهد، ولو ffmpeg وقع (رامات خلصت/بايب اتقطع/ملف ناقص) بيعيد بإعدادات أخف بدل ما الحلقة كلها تفشل.
    المحاولة 1: كل حاجة (لانكزوس + مؤثرات صوت). 2: من غير مؤثرات ومقياس أخف. 3: نفس التخفيف + تنضيف رامات."""
    last = None
    for level in range(max(1, RENDER_RETRIES)):
        try:
            _render_scene_once(base, sprite, amps, mp3, seg_path, blink_offset, level=level, **kw)
            want = len(amps) / FPS
            ok = os.path.exists(seg_path) and os.path.getsize(seg_path) > 2048
            if ok:
                try:
                    got = media_duration(seg_path)
                    ok = abs(got - want) <= 0.6
                except Exception:
                    ok = False
            if not ok:
                raise FFmpegFail(f"ملف المشهد ناقص أو مدته غلط (المفروض {want:.1f} ثانية)")
            return
        except FFmpegFail as e:
            last = e
            print(f"  ⚠️ تجميع المشهد فشل (محاولة {level + 1}/{RENDER_RETRIES}): {str(e)[-400:]}")
            try:
                os.remove(seg_path)
            except OSError:
                pass
            gc.collect()
            time.sleep(2)
    raise last


def _render_scene_once(base, sprite, amps, mp3, seg_path, blink_offset, emotion="normal", cx=None,
                       track=None, listeners=None, text="", ui=None, place=None,
                       fx="none", fade_in=False, maxrate_k=0, rig=None, level=0):
    """يرسم كل فريم: المتكلم بوشه وجسمه بيتحرك مع الصوت والإحساس، والمستمعين بيتنفسوا ويرمشوا ويبصوا للمتكلم."""
    from PIL import Image, ImageDraw
    seg_dur = len(amps) / FPS
    cmd = [
        FFMPEG, "-y", "-loglevel", "error", "-filter_threads", "1", "-filter_complex_threads", "1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{RW}x{RH}",
        "-r", str(FPS), "-i", "-", "-i", mp3,
        "-vf", f"scale={W}:{H}:flags={'lanczos' if level == 0 else 'bilinear'}",
        "-c:v", "libx264", "-preset", SEG_PRESET, "-crf", str(SEG_CRF),
        "-threads", "1", "-x264-params", "rc-lookahead=0:ref=1:bframes=0",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", f"{SEG_AUDIO_K}k", "-ar", "44100", "-ac", "2",
        # apad بيطلّع صوت لانهائي، فبنحدد مدة الخرج صراحة (-t) بدل الاعتماد على -shortest لوحده،
        # وطابور الدمج الكبير بيمنع "Too many packets buffered" لما الفيديو بيوصل بالتقسيط من البايب
        "-t", f"{seg_dur:.3f}", "-max_muxing_queue_size", "4096",
        "-shortest", seg_path,   # apad: سكتة بعد الجملة لحد آخر الفيديو
    ]
    if SEG_TUNE:
        cmd[cmd.index("-crf"):cmd.index("-crf")] = ["-tune", SEG_TUNE]
    maxrate_k = maxrate_k or SEG_MAXRATE_K            # سقف للحجم دايماً (الطويل ليه سقفه الخاص)
    if maxrate_k:
        at = cmd.index("-crf") + 2
        cmd[at:at] = ["-maxrate", f"{maxrate_k}k", "-bufsize", f"{maxrate_k * 2}k"]
    extras = []                                       # (ملف صوت، علو) بيتمكسوا تحت صوت الكلام
    if level >= 1:
        fx_audio = False                               # محاولة تانية/تالتة: من غير مؤثرات صوت (أخف وأضمن)
    else:
        fx_audio = True
    if fx_audio and fx in FX_SOUNDS:
        p = seg_path + ".wav"
        make_sfx(fx, p)
        extras.append((p, 0.55))
    if fx_audio and fade_in:                          # تغيير المكان: whoosh خفيف
        p = seg_path + ".w.wav"
        make_sfx("whoosh", p)
        extras.append((p, 0.5))
    amb = {"rain": "rain", "fog": "wind"}.get(fx) or PLACE_AMBIENCE.get(place)
    if fx_audio and AMBIENCE_ON and AMBIENCE_VOL > 0 and amb:
        p = seg_path + ".amb.wav"
        boost = 1.4 if fx in ("rain", "fog") else 1.0
        if make_ambience(amb, len(amps) / FPS + 0.1, p, seed=blink_offset * 13 + len(amps)):
            extras.append((p, AMBIENCE_LEVEL[amb] * AMBIENCE_VOL * boost))
    if extras:
        at = cmd.index("-vf")
        ins, parts, labels = [], ["[1:a]aresample=44100[v]"], ["[v]"]
        for k, (p, vol) in enumerate(extras):
            ins += ["-i", p]
            parts.append(f"[{k + 2}:a]aresample=44100,volume={vol:.3f}[x{k}]")
            labels.append(f"[x{k}]")
        fc = ";".join(parts) + ";" + "".join(labels) + \
            f"amix=inputs={len(labels)}:duration=longest:normalize=0,alimiter=limit=0.95,apad[a]"
        cmd[at:at] = ins + ["-filter_complex", fc, "-map", "0:v", "-map", "[a]"]
    else:
        cmd[-2:-2] = ["-af", "apad"]
    err_file = tempfile.TemporaryFile()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=err_file)
    broken = False
    n = len(amps)
    rnd = random.Random(blink_offset * 7919 + n)
    speaker_x = RW / 2 if cx is None else cx
    listeners = listeners or []
    others = [lx for _, lx in listeners]
    toward = 0 if not others else (1 if sum(others) / len(others) > speaker_x else -1)
    rich = FACE_ANIM and track is not None
    lids = blink_track(n, rnd, 1 if emotion == "sad" else 0)
    gazes = gaze_track(n, rnd, toward)
    shapes = track["shape"] if rich else None
    emph = track["emph"] if rich else [0.0] * n
    is_q = text.strip().endswith(("؟", "?"))
    lis = []
    for k, (sp, lx) in enumerate(listeners):
        lr = random.Random(blink_offset * 31 + k * 977 + n)
        lis.append((sp, lx, blink_track(n, lr), gaze_track(n, lr, 1 if speaker_x > lx else -1), lr.random() * 6.28))
    lemo = LISTENER_REACT.get(emotion, "normal")
    px = RENDER_SCALE                      # وحدة بكسل بالحجم الكامل
    image_sprite = sprite.image is not None
    mask = spot_mask(speaker_x, SPRITE_BOTTOM * RENDER_SCALE - sprite.h * 0.55)
    if rig is not None:                    # الإضاءة المركزة على مكان المتكلم في نص المشهد
        _mx, _my, _mk, _ = rig.actor_pos(rig.sp_slot[0], rig.sp_slot[1], rig.state(n / FPS / 2))
        mask = spot_mask(_mx, _my - sprite.h * _mk * CAM_SPR_OVER * 0.55)
    try:
        for f, a in enumerate(amps):
            t = f / FPS
            mouth_level = min(4, int(a * 5))
            e = emph[f]
            brow = 1 if (e > 0.5 or (is_q and f > n * 0.7)) else 0
            if rich:
                src = sprite.act(mouth_level, shapes[f], lids[f], gazes[f], brow, emotion)
            else:
                src = sprite.get(mouth_level, (f + blink_offset) % (FPS * 3) < 4, emotion)
            pop = 1.0 + 0.05 * max(0.0, 1 - t / 0.25) ** 2        # دخول المشهد: نبضة صغيرة وتستقر
            jx = jy = 0.0
            tilt = 1.6 * math.sin(2 * math.pi * 0.7 * t) + 1.0 * a * math.sin(2 * math.pi * 6 * t)
            if rich:
                tilt += 2.2 * e                                    # هزة راس على كلمة التأكيد
                jy -= 7 * px * e
                if emotion == "angry":
                    jx, tilt = 5 * px * a * math.sin(2 * math.pi * 17 * t), tilt + 1.2 * a * math.sin(2 * math.pi * 9 * t)
                elif emotion == "scared":
                    jx, jy = 4 * px * math.sin(2 * math.pi * 13 * t), jy + 2 * px * math.sin(2 * math.pi * 11 * t + 1)
                elif emotion == "excited":
                    jy -= abs(math.sin(2 * math.pi * 1.4 * t)) * 22 * px * (0.4 + a)
                elif emotion == "sad":
                    tilt, pop, jy = tilt - 2.5, pop * 0.975, jy + 6 * px
                elif emotion == "shocked":
                    pop *= 1 + 0.12 * max(0.0, 1 - t / 0.35) ** 2
                    jx = 2 * px * math.sin(2 * math.pi * 10 * t) if t < 1.2 else 0.0
                elif emotion == "whisper":
                    tilt, pop = tilt + 2 * math.sin(2 * math.pi * 0.5 * t), pop * 0.97
                if image_sprite:                                   # صورة جاهزة من غير وش متحرك: الجسم كله بيمثّل الكلام
                    jy -= 9 * px * a
            sq = math.exp(-t * 5) * math.sin(2 * math.pi * 3 * t) if fx == "boing" else 0.0   # مط وضغط كارتوني
            if sq:
                jy -= abs(sq) * 45 * px
            shake = 14 * px * math.sin(t * 75) * max(0.0, 1 - t / 0.35) if emotion in ("shocked", "angry") else 0.0
            punch, bob = 0.0, 0.0
            if fx == "heartbeat":
                punch = 0.035 * max(0.0, 1 - (t % 0.8) * 4)
            elif fx == "footsteps":
                bob = 7 * px * abs(math.sin(math.pi * t / 0.45))
            elif fx == "sting":
                punch = 0.07 * max(0.0, 1 - t / 0.5) ** 2
                shake += 12 * px * math.sin(t * 80) * max(0.0, 1 - t / 0.4)
            elif fx == "glass_break" and 0.1 <= t < 0.4:
                shake += 10 * px * math.sin(t * 85)
                punch = 0.03
            elif fx == "photo" and 0.15 <= t < 0.3:
                punch = 0.025
            elif fx == "alarm":
                shake += 3 * px * math.sin(t * 40)
            elif fx == "record_scratch" and t >= 0.05:
                punch = 0.06 * min(1.0, (t - 0.05) / 0.1)
            elif fx == "knock" and any(a0 <= t < a0 + 0.12 for a0 in (0.05, 0.3, 0.55)):
                shake += 9 * px
                punch = 0.02
            elif fx == "thunder" and 0.1 <= t < 0.6:
                shake += 10 * px * math.sin(t * 90)
                punch = 0.02
            if rig is not None:                                # كاميرا 3D: مكان وحجم المتكلم من الإسقاط
                st = rig.state(t)
                if punch:
                    st = dict(st, D=st["D"] / (1 + punch))
                shk = (-shake, -bob)
                sx_sp, fy_sp, kk, z2_sp = rig.actor_pos(rig.sp_slot[0], rig.sp_slot[1], st, shk)
                jk = kk * CAM_SPR_OVER
                roll = st["roll"]
            else:
                kk = jk = 1.0
                roll = 0.0
            w2 = max(1, int(sprite.w * kk * (1 - 0.035 * a) * pop * (1 - 0.15 * sq)))
            h2 = max(1, int(sprite.h * kk * (1 + (0.09 if (rich and image_sprite) else 0.07) * a) * pop * (1 + 0.22 * sq)))
            spr = src.resize((w2, h2), Image.BICUBIC)
            # بنلف الشخصية حوالين رجليها (مش حوالين نصها) عشان الرجلين تفضل ثابتة على الأرض
            pad = int(h2 * 0.1) + 4
            canvas = Image.new("RGBA", (w2 + 2 * pad, h2 + pad), (0, 0, 0, 0))
            canvas.paste(spr, (pad, pad))
            spr = canvas.rotate(tilt + roll, resample=Image.BICUBIC, center=(canvas.width / 2, canvas.height))
            if rig is None:
                x = int(speaker_x - spr.width / 2 + jx)
                y = int(SPRITE_BOTTOM * RENDER_SCALE - spr.height + jy)
                frame = base.copy()
                for sp, lx, llids, lgaze, ph in lis:
                    breathe = 1 + 0.012 * math.sin(2 * math.pi * 0.6 * t + ph)
                    li = sp.act(0, "aa", llids[f], lgaze[f], 1 if lemo in ("shocked", "scared") and t < 0.6 else 0, lemo)
                    li = li.resize((sp.w, max(1, int(sp.h * breathe))), Image.BICUBIC)
                    shiver = 2.5 * px * math.sin(2 * math.pi * 12 * t + ph) if (rich and lemo == "scared") else 0.0
                    frame.paste(li, (int(lx - li.width / 2 + shiver), int(SPRITE_BOTTOM * RENDER_SCALE - li.height)), li)
                frame.paste(spr, (x, y), spr)
                fx_x, fx_top = speaker_x + jx, SPRITE_BOTTOM * RENDER_SCALE - h2
            else:
                frame = rig.background(st, shk)
                # الشخصيات من الأبعد للأقرب (عشان اللي قدام يغطي اللي ورا)، والضل الأول
                acts = [(z2_sp, -1, sx_sp, fy_sp, kk)]
                for idx in range(len(lis)):
                    lsx, lfy, lkk, lz2 = rig.actor_pos(rig.li_slots[idx][0], rig.li_slots[idx][1], st, shk)
                    acts.append((lz2, idx, lsx, lfy, lkk))
                acts.sort(key=lambda it: -it[0])
                for _, idx, asx, afy, akk in acts:
                    wd = (sprite.w if idx < 0 else lis[idx][0].w) * akk * 0.92
                    rig.draw_shadow(frame, asx, afy, wd)
                for z2_, idx, asx, afy, akk in acts:
                    if idx < 0:
                        img, ix, iy = rig.card(spr, sx_sp + jx * jk, fy_sp + jy * jk, z2_sp, st)
                        frame.paste(img, (ix, iy), img)
                        continue
                    sp, lx, llids, lgaze, ph = lis[idx]
                    breathe = 1 + 0.012 * math.sin(2 * math.pi * 0.6 * t + ph)
                    if FACE_ANIM:
                        li = sp.act(0, "aa", llids[f], lgaze[f], 1 if lemo in ("shocked", "scared") and t < 0.6 else 0, lemo)
                    else:
                        li = sp.get(0, False, "normal")
                    li = li.resize((max(1, int(sp.w * akk)), max(1, int(sp.h * akk * breathe))), Image.BICUBIC)
                    if abs(roll) > 0.3:
                        lp = int(li.height * 0.1) + 4
                        lc = Image.new("RGBA", (li.width + 2 * lp, li.height + lp), (0, 0, 0, 0))
                        lc.paste(li, (lp, lp))
                        li = lc.rotate(roll, resample=Image.BICUBIC, center=(lc.width / 2, lc.height))
                    shiver = 2.5 * px * math.sin(2 * math.pi * 12 * t + ph) if (rich and lemo == "scared") else 0.0
                    img, ix, iy = rig.card(li, asx + shiver * akk * CAM_SPR_OVER, afy, z2_, st)
                    frame.paste(img, (ix, iy), img)
                fx_x, fx_top = sx_sp + jx * jk, fy_sp + jy * jk - spr.height
            d = ImageDraw.Draw(frame, "RGBA")
            draw_emotion_fx(d, emotion, fx_x, fx_top if rig is not None else SPRITE_BOTTOM * RENDER_SCALE - h2, w2 / 2, t)
            draw_ambient(d, "storm_night" if fx == "rain" else place, t, blink_offset + 5, flash=fx != "rain")
            if fx == "fog":
                draw_fog(d, t, blink_offset + 9)
            elif fx == "confetti":
                draw_confetti(d, t, blink_offset + 11)
            if rig is None:
                frame = camera(frame, t, n / FPS, speaker_x, blink_offset % 2 == 0, shake, punch, bob)
            frame = apply_fx(frame, fx, emotion, t, mask)
            if fx == "magic":
                draw_emotion_fx(ImageDraw.Draw(frame, "RGBA"), "excited", fx_x if rig is not None else speaker_x,
                                fx_top if rig is not None else SPRITE_BOTTOM * RENDER_SCALE - h2, w2 / 2, t)
            if fade_in and t < 0.3:
                frame = Image.blend(Image.new("RGB", frame.size), frame, t / 0.3)
            for part, pos in (ui or []):
                frame.paste(part, pos, part)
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
        details = _ffmpeg_tail(err_file)
        err_file.close()
        hint = " (غالباً السيرفر قتله عشان الرامات)" if proc.returncode in (-9, 137) else ""
        raise FFmpegFail(f"ffmpeg فشل في تجميع المشهد (code {proc.returncode}){hint}:\n{details}")
    err_file.close()


# ===================== الصورة المصغرة (YouTube Thumbnail) =====================
THUMB_EMOTION_RANK = ("shocked", "scared", "angry", "excited", "sad", "whisper")
THUMB_MARK = {"shocked": "?!", "scared": "?!", "angry": "!!", "excited": "!", "sad": "...", "whisper": "?"}
THUMB_TEXT_COLORS = [(255, 226, 50), (255, 255, 255), (255, 226, 50)]


def thumb_text_for(job):
    """الجملة اللي بتتكتب على الصورة: thumb_text من الحلقة، وإلا عنوان الحلقة (بحد أقصى 5 كلمات)."""
    raw = (job.get("thumb_text") or job.get("title") or "").strip().strip("\"'«»“”")
    words = raw.split()[:5]
    return " ".join(words)


def thumb_pick(story, job):
    """يختار: البطل (أكتر شخصية ظاهرة)، تاني شخصية، أقوى إحساس في الحلقة، والمكان."""
    from collections import Counter
    count, emos = Counter(), []
    for sc in job["scenes"]:
        for nm in scene_cast(sc):
            if nm != NARRATOR:
                count[nm] += 1
        if sc["speaker"] != NARRATOR:
            emos.append((sc.get("emotion", "normal"), sc.get("location", 0)))
    names = [n for n, _ in count.most_common(2)]
    if not names:
        names = [c["name"] for c in story["characters"] if c["name"] != NARRATOR][:1]
    emotion, loc = "shocked", job["scenes"][0].get("location", 0)
    for e in THUMB_EMOTION_RANK:
        hit = next((l for em, l in emos if em == e), None)
        if hit is not None:
            emotion, loc = e, hit
            break
    return names, emotion, loc


def _radial_glow(size, color, alpha):
    from PIL import Image, ImageOps
    g = ImageOps.invert(Image.radial_gradient("L")).resize((size, size), Image.BILINEAR)
    layer = Image.new("RGBA", (size, size), color + (0,))
    layer.putalpha(g.point(lambda v: int(v * alpha / 255)))
    return layer


def _sticker(sprite_img):
    """حد أبيض سميك حوالين الشخصية (شكل الاستيكر) عشان تفصل عن الخلفية."""
    from PIL import Image, ImageFilter
    a = sprite_img.getchannel("A")
    r = max(6, sprite_img.width // 45)
    pad = r * 3
    big = Image.new("L", (a.width + pad * 2, a.height + pad * 2), 0)
    big.paste(a, (pad, pad))
    edge = big.filter(ImageFilter.GaussianBlur(r)).point(lambda v: 255 if v > 6 else 0)
    edge = edge.filter(ImageFilter.GaussianBlur(1.5))
    white = Image.new("RGBA", big.size, (255, 255, 255, 255))
    white.putalpha(edge)
    return white, pad


def make_thumbnail(story, job, out_path):
    set_render_lang(story)
    return _make_thumbnail(story, job, out_path)


def _make_thumbnail(story, job, out_path):
    """بيرسم صورة مصغرة جاذبة للحلقة (1080x1920): بطل كبير بتعبير قوي + جملة صادمة + رقم الحلقة."""
    from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps
    names, emotion, loc = thumb_pick(story, job)
    n, total = job["n"], story_len(story)

    # 1) الخلفية: ألوان أقوى + تعتيم من فوق وتحت + هالة نور ورا البطل
    bg = load_background(story, loc) or drawn_scenery(sum(map(ord, story["title"])) + loc,
                                                story_locations(story)[loc % len(story_locations(story))].get("key"))
    img = ImageEnhance.Contrast(ImageEnhance.Color(bg).enhance(1.45)).enhance(1.12).convert("RGBA")
    del bg
    g = Image.linear_gradient("L").resize((W, H), Image.BILINEAR)
    shade = Image.new("RGBA", (W, H), (10, 5, 25, 0))
    shade.putalpha(Image.eval(g, lambda v: int(max(0, 89 - v) / 89 * 190 + max(0, v - 170) / 85 * 150)))
    img = Image.alpha_composite(img, shade)
    glow_c = (W // 2, 1330)
    rays = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rays)
    for a in range(0, 360, 24):
        p = [glow_c]
        for da in (a, a + 12):
            p.append((glow_c[0] + 2600 * math.cos(math.radians(da)), glow_c[1] + 2600 * math.sin(math.radians(da))))
        rd.polygon(p, fill=(255, 245, 190, 34))
    img = Image.alpha_composite(img, rays)
    gl = _radial_glow(1500, (255, 232, 140), 190)
    img.alpha_composite(gl, (glow_c[0] - 750, glow_c[1] - 750))
    del shade, rays, gl, g

    # 2) الشخصيات: البطل كبير، والتانية أصغر وخايفة/متفاجئة
    two = len(names) > 1
    layout = [(names[0], 0.60 if two else 0.5, 800, 780, 1790, emotion)]
    if two:
        sec = "scared" if emotion in ("shocked", "angry") else emotion
        layout.append((names[1], 0.25, 440, 560, 1760, sec))
    hero_box = None
    for k, (name, cx, mw, mh, bottom, emo) in enumerate(reversed(layout)):
        sp = load_sprite(story, name, mw / RENDER_SCALE, mh / RENDER_SCALE)
        im = sp.get(3, False, emo)
        edge, pad = _sticker(im)
        x, y = int(cx * W - im.width / 2), int(bottom - im.height)
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(sh).ellipse((x, bottom - 40, x + im.width, bottom + 50), fill=(0, 0, 0, 110))
        img = Image.alpha_composite(img, sh)
        img.alpha_composite(edge, (x - pad, y - pad)) if x - pad >= 0 and y - pad >= 0 else img.paste(edge, (x - pad, y - pad), edge)
        img.alpha_composite(im, (max(0, x), max(0, y))) if x >= 0 and y >= 0 else img.paste(im, (x, y), im)
        if k == len(layout) - 1:
            hero_box = (x, y, x + im.width, bottom)
        del sp, im, edge, sh
        gc.collect()

    draw = ImageDraw.Draw(img)
    kw = text_kw()

    def put(xy, text, font, fill, stroke=0, anchor="ma", d=None):
        (d or draw).text(xy, ar(text), font=font, fill=fill, anchor=anchor, stroke_width=stroke,
                         stroke_fill=(15, 8, 30), **kw)

    # 3) الجملة الصادمة: كبيرة جداً بحد أسود سميك
    text = thumb_text_for(job)
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    for size in (185, 165, 145, 125, 105, 90):
        font = ImageFont.truetype(FONT_PATH, size)
        lines = wrap_text(text, font, W - 130, probe)
        if len(lines) <= 3:
            break
    lh = int(size * 1.18)
    y = 500
    for i, line in enumerate(lines):
        put((W // 2, y + 10), line, font, (0, 0, 0), stroke=int(size * 0.14))                     # ضل
        put((W // 2, y), line, font, THUMB_TEXT_COLORS[i % 3], stroke=int(size * 0.11))
        y += lh

    # 4) علامة تعجب/سؤال مايلة جنب راس البطل
    mark = THUMB_MARK.get(emotion, "?!")
    mf = ImageFont.truetype(FONT_PATH, 300)
    ml = Image.new("RGBA", (520, 420), (0, 0, 0, 0))
    ImageDraw.Draw(ml).text((260, 210), mark, font=mf, fill=(235, 40, 50), anchor="mm",
                            stroke_width=18, stroke_fill=(255, 255, 255))
    ml = ml.rotate(-14 if two else 14, expand=True, resample=Image.BICUBIC)
    mx = min(W - ml.width - 10, hero_box[2] - 150) if hero_box else W - ml.width - 10
    img.alpha_composite(ml, (max(10, mx), max(0, hero_box[1] - 70 if hero_box else 1000)))

    # 5) شريط اسم المسلسل فوق
    bar = Image.new("RGBA", (W, 190), (0, 0, 0, 0))
    ImageDraw.Draw(bar).rectangle((0, 0, W, 190), fill=(0, 0, 0, 150))
    ImageDraw.Draw(bar).rectangle((0, 184, W, 190), fill=(255, 205, 60, 255))
    img.alpha_composite(bar, (0, 0))
    draw = ImageDraw.Draw(img)
    for size in (84, 72, 62, 52, 44):
        tf = ImageFont.truetype(FONT_PATH, size)
        if draw.textlength(ar(story["title"]), font=tf, **kw) <= W - 120:
            break
    put((W // 2, 48), story["title"], tf, (255, 215, 90), stroke=5)

    # 6) دايرة رقم الحلقة
    cx, cy, r = 160, 335, 108
    ImageDraw.Draw(img).ellipse((cx - r + 6, cy - r + 10, cx + r + 6, cy + r + 10), fill=(0, 0, 0, 120))
    draw = ImageDraw.Draw(img)
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(228, 32, 44), outline=(255, 255, 255), width=10)
    put((cx, cy - 58), "الأخيرة" if n == total else "الحلقة", ImageFont.truetype(FONT_PATH, 46), (255, 255, 255), anchor="ma")
    put((cx, cy + 36), str(n), ImageFont.truetype(FONT_PATH, 120), (255, 240, 120), stroke=6, anchor="mm")

    rgb = img.convert("RGB")
    del img, draw
    for q in (90, 82, 74, 66):          # يوتيوب بيقبل لحد 2 ميجا
        rgb.save(out_path, "JPEG", quality=q, optimize=True)
        if os.path.getsize(out_path) < 1_900_000:
            break
    gc.collect()
    return out_path


def make_thumbnail_safe(story, job, out_path):
    """لو رسم الصورة فشل لأي سبب، الحلقة بتتنشر عادي من غيرها."""
    if not THUMB_ENABLED:
        return None
    try:
        return make_thumbnail(story, job, out_path)
    except Exception as e:
        print("  ⚠️ تعذر عمل الصورة المصغرة:", e)
        traceback.print_exc()
        return None


THUMB_AS_FILE = os.getenv("THUMB_AS_FILE", "0") == "1"   # 1 = يبعتها كملف كمان (جودة كاملة من غير ضغط تليجرام)


def send_thumb_to_group(path, label, text=None):
    """يبعت الصورة المصغرة في الجروب كصورة منفصلة بعد الفيديو، عشان ترفعها بنفسك. فشلها مايوقفش النشر."""
    if not THUMB_ENABLED:
        return
    try:
        if not path or not os.path.exists(path):
            tg_post("sendMessage", data={"chat_id": TELEGRAM_CHAT_ID,
                                         "text": f"⚠️ الصورة المصغرة ماتعملتش للحلقة دي: {label}"})
            return
        caption = f"🖼 الصورة المصغرة - {label}" + (f"\n{text}" if text else "")
        with open(path, "rb") as f:
            tg_post("sendPhoto", data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption[:900]},
                    files={"photo": ("thumb.jpg", f)})
        if THUMB_AS_FILE:
            with open(path, "rb") as f:
                tg_post("sendDocument", data={"chat_id": TELEGRAM_CHAT_ID},
                        files={"document": ("thumbnail.jpg", f)})
    except Exception as e:
        print("  ⚠️ تعذر إرسال الصورة المصغرة للجروب:", e)


def send_to_telegram(video_path, caption):
    with open(video_path, "rb") as f:
        tg_post("sendVideo",
                data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption[:1000],
                      "supports_streaming": True, "width": W, "height": H},
                files={"video": ("episode.mp4", f)}, timeout=300)


# ===================== 7) الخطوات =====================
def new_write_job(mode="short"):
    vp = vprofile(mode)
    return {"stage": "write", "min_words": int(vp["tmin"] * DEFAULT_WPS) - 14,
            "max_words": int(vp["tmax"] * DEFAULT_WPS) - 6, "attempt": 1, "extra_rate": 0,
            "video_mode": mode if mode in VIDEO_MODES else "short"}


def write_job_for(state):
    mode = state.get("video_mode", "short")
    job = new_write_job(mode)
    lim = (state.get("durations") or {}).get(mode)
    if lim:
        job["vlimits"] = lim
        p = vprofile(job)
        job["min_words"] = int(p["tmin"] * DEFAULT_WPS) - 14
        job["max_words"] = int(p["tmax"] * DEFAULT_WPS) - 6
    return job


def ep_label(story, n):
    if story_lang(story) == "en":
        return f"{story['title']} - Episode {n} of {story_len(story)}"
    return f"{story['title']} - الحلقة {n} من {story_len(story)}"


def step_audio(story, job):
    """يعمل أصوات كل المشاهد، ويظبط السكتات عشان الحلقة تبقى بين 30 و 40 ثانية.
    يرجّع ("ok" أو "short" أو "long"، مدة الحلقة، الكلمات في الثانية)."""
    vp = vprofile(job)
    set_render_lang(story)
    tmp = tempfile.mkdtemp()
    try:
        buf, durations = io.BytesIO(), []
        # كاش للجمل اللي اتعملت: لو الخطوة فشلت في نص الحلقة (edge-tts قفل الاتصال) المحاولة الجاية بتكمّل من حيث وقفت
        tts_cache = os.path.join(CACHE_DIR, "tts")
        os.makedirs(tts_cache, exist_ok=True)
        for old in os.listdir(tts_cache):
            op = os.path.join(tts_cache, old)
            try:
                if time.time() - os.path.getmtime(op) > 24 * 3600:
                    os.remove(op)
            except OSError:
                pass
        with zipfile.ZipFile(buf, "w") as z:
            for i, sc in enumerate(job["scenes"]):
                mp3 = os.path.join(tmp, f"s{i}.mp3")
                voice, pitch, rate = voice_settings(story, sc["speaker"])
                emo = sc.get("emotion", "normal")
                key = hashlib.md5(f"{sc['text']}|{voice}|{pitch}|{rate + job['extra_rate']}|{emo}".encode("utf-8")).hexdigest()
                cached = os.path.join(tts_cache, key + ".mp3")
                if os.path.exists(cached) and os.path.getsize(cached) > 0:
                    shutil.copy(cached, mp3)
                else:
                    make_audio(sc["text"], mp3, voice, pitch, rate + job["extra_rate"], emotion=emo)
                    shutil.copy(mp3, cached)
                print(f"  صوت {i + 1}/{len(job['scenes'])} ✓")
                durations.append(media_duration(mp3))
                z.write(mp3, f"s{i}.mp3")
        speech = sum(durations)
        words = sum(len(sc["text"].split()) for sc in job["scenes"])
        wps = words / speech if speech else DEFAULT_WPS
        k = len(durations)
        max_pause = job.get("max_pause", MAX_PAUSE)

        # السكتات: الافتراضي 0.3 ثانية، بتقل لو الحلقة طويلة وبتزيد لو قصيرة
        pause = SCENE_PAUSE
        if speech + k * pause > vp["tmax"]:
            pause = max(0.0, (vp["tmax"] - speech) / k)
        elif speech + k * pause < vp["tmin"]:
            pause = min(max_pause, (vp["tmin"] + 1 - speech) / k)
        total = speech + k * pause
        print(f"  الكلام: {speech:.1f} ثانية ({words} كلمة) + سكتات {pause:.2f} = {total:.1f} ثانية")
        if total > vp["tmax"]:
            return "long", total, wps
        if total < vp["tmin"]:
            return "short", total, wps
        job["durations"] = durations
        job["pauses"] = [pause] * k
        job["audio_ref"] = put_blob(f"ep{job['n']}_audio.zip", buf.getvalue(),
                                    f"أصوات الحلقة {job['n']}")
        job.update(stage="render", render_i=0, seg_refs=[])
        return "ok", total, wps
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def step_render(story, job):
    """يعمل مشهد واحد بس ويركنه."""
    set_render_lang(story)
    i = job["render_i"]
    sc = job["scenes"][i]
    if not EXPLAINER and not sc.get("props") and not sc.get("board") and sc.get("speaker") != NARRATOR:
        g = guess_prop(sc.get("text", ""))      # الكلام بيذكر حاجة من القايمة بس الـ AI ماحطهاش (أو حلقة اتكتبت قبل الإضافة)
        if g:
            sc["props"] = [g]
    print(f"  بعمل مشهد {i + 1}/{len(job['scenes'])}...")
    tmp = tempfile.mkdtemp()
    try:
        mp3 = os.path.join(tmp, "a.mp3")
        with zipfile.ZipFile(io.BytesIO(get_blob(job["audio_ref"]))) as z:
            with open(mp3, "wb") as f:
                f.write(z.read(f"s{i}.mp3"))
        pause = (job.get("pauses") or [0.0] * len(job["scenes"]))[i]
        n_frames = max(1, math.ceil((job["durations"][i] + pause) * FPS))
        track = speech_track(mp3, tmp, n_frames)
        amps = track["amp"]
        background = load_background(story, sc.get("location", 0))
        place = story_locations(story)[sc.get("location", 0) % len(story_locations(story))].get("key")
        seg = os.path.join(tmp, "seg.mp4")
        fx_now = pick_fx(job["scenes"], i)
        changed_place = i > 0 and sc.get("location") != job["scenes"][i - 1].get("location")
        color_idx = sum(map(ord, story["title"])) + sc.get("location", 0)
        shot = None
        if CAM3D:
            try:
                shot = plan_shots(job["scenes"], story)[i]
                print(f"  كاميرا 3D: {shot['move']} / {shot['stage']}")
            except Exception:
                traceback.print_exc()
        done = False
        if shot is not None:
            try:
                base, ui = make_base(sc, ep_label(story, job["n"]), color_idx, background, shadows=[], place=place)
                sprite, cx, listeners, sp_slot, li_slots = prepare_scene3d(story, sc, base, shot)
                rig = Rig3D(shot, base, sp_slot, li_slots, n_frames / FPS, seed=i * 131 + job["n"])
                gc.collect()
                render_scene(base, sprite, amps, mp3, seg, blink_offset=i * 17, emotion=sc.get("emotion", "normal"), cx=cx,
                             track=track, listeners=listeners, text=sc["text"], ui=ui, place=place, fx=fx_now,
                             fade_in=changed_place, maxrate_k=vprofile(job)["maxrate"], rig=rig)
                done = True
                del base, ui, sprite, listeners, rig
            except Exception:
                print("  كاميرا 3D فشلت في المشهد ده، هكمّل بالكاميرا العادية:")
                traceback.print_exc()
            gc.collect()
        if not done:
            base, ui = make_base(sc, ep_label(story, job["n"]), color_idx, background,
                                 shadows=scene_shadows(sc), place=place)
            sprite, cx, listeners = prepare_scene(story, sc, base)   # الساكتين والإكسسوار في الخلفية، والمتكلم بس بيتحرك
            gc.collect()
            render_scene(base, sprite, amps, mp3, seg, blink_offset=i * 17, emotion=sc.get("emotion", "normal"), cx=cx,
                         track=track, listeners=listeners, text=sc["text"], ui=ui, place=place, fx=fx_now,
                         fade_in=changed_place, maxrate_k=vprofile(job)["maxrate"])
            del base, ui, sprite, listeners
        del background, amps, track
        gc.collect()
        if not os.path.exists(seg) or os.path.getsize(seg) < 2048:
            raise RuntimeError(f"ملف المشهد {i + 1} طلع فاضي/ناقص")
        job["seg_refs"].append(put_blob_file(f"ep{job['n']}_s{i}.mp4", seg,
                                             f"الحلقة {job['n']} - مشهد {i + 1}"))
        job["render_i"] = i + 1
        if job["render_i"] >= len(job["scenes"]):
            job["stage"] = "publish"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_ffmpeg_checked(cmd, what):
    """بيشغّل ffmpeg ويرمي خطأ فيه سبب الفشل الحقيقي (بدل CalledProcessError من غير تفاصيل)."""
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if r.returncode != 0:
        tail = r.stderr.decode("utf-8", "ignore")[-1200:]
        hint = " (السيرفر قتله عشان الرامات)" if r.returncode in (-9, 137) else ""
        raise FFmpegFail(f"ffmpeg فشل في {what} (code {r.returncode}){hint}:\n{tail}")


def concat_segments(list_file, out_path, expected):
    """يدمج المشاهد: الأول بنسخ من غير إعادة ترميز (سريع وخفيف)، ولو فشل أو المدة طلعت غلط يعيد الترميز."""
    copy_cmd = [FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", list_file,
                "-c", "copy", "-movflags", "+faststart", out_path]
    try:
        run_ffmpeg_checked(copy_cmd, "دمج المشاهد (نسخ)")
        got = media_duration(out_path)
        if abs(got - expected) <= max(1.0, expected * 0.03):
            return
        print(f"  ⚠️ الدمج بالنسخ طلع {got:.1f} ثانية والمتوقع {expected:.1f} - هعيد بإعادة ترميز")
    except FFmpegFail as e:
        print(f"  ⚠️ الدمج بالنسخ فشل، هعيد بإعادة ترميز: {str(e)[-300:]}")
    try:
        os.remove(out_path)
    except OSError:
        pass
    gc.collect()
    enc_cmd = [FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", list_file,
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", str(SEG_CRF),
               "-maxrate", f"{SEG_MAXRATE_K}k", "-bufsize", f"{SEG_MAXRATE_K * 2}k",
               "-threads", "1", "-x264-params", "rc-lookahead=0:ref=1:bframes=0", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", f"{SEG_AUDIO_K}k", "-ar", "44100", "-ac", "2",
               "-movflags", "+faststart", out_path]
    run_ffmpeg_checked(enc_cmd, "دمج المشاهد (إعادة ترميز)")


def fit_telegram_limit(path, duration, limit_mb=None):
    """يضغط الفيديو النهائي قبل الإرسال لو أكبر من SEND_TARGET_MB (وأي حال مش هيعدي حد تليجرام 50 ميجا)."""
    limit_mb = min(limit_mb or SEND_TARGET_MB, 47)
    size = os.path.getsize(path)
    if size <= limit_mb * 1024 * 1024:
        return
    kbps = max(300, int(limit_mb * 8192 / duration) - SEG_AUDIO_K - 40)
    print(f"  الفيديو كبير ({size / 1048576:.1f} ميجا) - بضغطه لـ {kbps}k...")
    out = path + ".small.mp4"
    run_ffmpeg_checked([FFMPEG, "-y", "-loglevel", "error", "-i", path, "-c:v", "libx264", "-preset", "ultrafast",
                        "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k",
                        "-threads", "1", "-x264-params", "rc-lookahead=0:ref=1:bframes=0", "-pix_fmt", "yuv420p",
                        "-c:a", "copy", "-movflags", "+faststart", out], "ضغط الفيديو النهائي")
    os.replace(out, path)
    print(f"  بعد الضغط: {os.path.getsize(path) / 1048576:.1f} ميجا")


def ensure_final_file(job):
    """يتأكد إن الفيديو النهائي موجود على القرص، ولو مش موجود ينزّله من جروب التخزين."""
    size = job.get("final_size")
    if os.path.exists(EPISODE_FILE) and (not size or os.path.getsize(EPISODE_FILE) == size):
        return
    get_blob_to(job["final_ref"], EPISODE_FILE)


def step_publish(state, story, job):
    """المرحلة 1 من 3: يجمع المشاهد ويظبط حجم الفيديو ويركنه في جروب التخزين (من غير ما ينشر حاجة).
    يرجّع None لو نجح أو رسالة خطأ."""
    tmp = tempfile.mkdtemp()
    try:
        list_file = os.path.join(tmp, "list.txt")
        with open(list_file, "w", encoding="utf-8") as lf:
            for k, ref in enumerate(job["seg_refs"]):
                p = os.path.join(tmp, f"s{k}.mp4")
                get_blob_to(ref, p)
                if os.path.getsize(p) < 2048:
                    raise RuntimeError(f"مشهد {k + 1} اتنزّل ناقص ({os.path.getsize(p)} بايت)")
                lf.write(f"file '{p}'\n")
        concat_segments(list_file, EPISODE_FILE, sum(job["durations"]) + sum(job.get("pauses") or []))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    vp = vprofile(job)
    final = media_duration(EPISODE_FILE)
    if not (vp["min"] <= final <= vp["max"]):
        os.remove(EPISODE_FILE)
        delete_blob(job.get("audio_ref"))
        for ref in job.get("seg_refs", []):
            delete_blob(ref)
        return f"الحلقة طلعت {final:.1f} ثانية (لازم بين {vp['min']:g} و {vp['max']:g}) - هبدأها من الأول"
    # مع جروب التخزين لازم الملف يفضل أقل من حد التنزيل (20 ميجا) عشان نقدر نرجّعه في المرحلة الجاية
    fit_telegram_limit(EPISODE_FILE, final, limit_mb=min(SEND_TARGET_MB, STORAGE_MAX_MB) if STORAGE_CHAT_ID else None)
    job["final_size"] = os.path.getsize(EPISODE_FILE)
    job["final_dur"] = final
    job["final_ref"] = put_blob_file(f"ep{job['n']}_final.mp4", EPISODE_FILE, f"الفيديو النهائي للحلقة {job['n']}")
    job["stage"] = "send"
    print(f"اتجمعت الحلقة ({final:.1f} ثانية، {job['final_size'] / 1048576:.1f} ميجا) واتركنت ✓")
    return None


def step_send(story, job):
    """المرحلة 2 من 3: يبعت الفيديو بس. لو الخطوة وقعت قبل ما تخلص ماتتعملش مرتين لأن باقي الشغل في مرحلة تانية."""
    ensure_final_file(job)
    n = job["n"]
    caption = (f"🎬 {ep_label(story, n)}\n{job.get('title', '')}\n\n"
               f"{story.get('hashtags', '')}{shorts_tag(job)}")
    print(f"برفع الحلقة {n} على تليجرام...")
    send_to_telegram(EPISODE_FILE, caption)
    job["stage"] = "finish"


def step_finish(state, story, job):
    """المرحلة 3 من 3: الصورة المصغرة، طابور يوتيوب، مسح الملفات المؤقتة، وتسجيل الحلقة."""
    n = job["n"]
    thumb = make_thumbnail_safe(story, job, os.path.join(BASE_DIR, "thumb.jpg"))
    send_thumb_to_group(thumb, ep_label(story, n), job.get("thumb_text"))
    if yt_enabled():
        ensure_final_file(job)
        queue_for_youtube(state, story, job, EPISODE_FILE, thumb)
    else:
        try:
            os.remove(EPISODE_FILE)
        except OSError:
            pass

    # نمسح الملفات المؤقتة من جروب التخزين (ملف الحلقة النهائي بنسيبه لو التجميع شغال)
    delete_blob(job.get("audio_ref"))
    keep_final = COMPILE_EVERY > 0 and job.get("final_ref")
    if keep_final:
        parts = story.setdefault("parts", [])
        if not any(p["n"] == n for p in parts):
            parts.append({"n": n, "ref": job["final_ref"], "dur": job.get("final_dur") or 0,
                          "title": job.get("title", "")})
    else:
        delete_blob(job.get("final_ref"))
    for ref in job.get("seg_refs", []):
        delete_blob(ref)

    story["summaries"].append(job.get("summary", ""))
    if len(story["summaries"]) >= story_len(story):
        state.setdefault("finished", []).append(story["title"])
        state["finished"] = state["finished"][-50:]
    state["last_post"] = time.time()
    print(f"تم نشر الحلقة {n} ✅")
    parts = story.get("parts") or []
    if COMPILE_EVERY > 0 and parts and (len(parts) >= COMPILE_EVERY or len(story["summaries"]) >= story_len(story)):
        return {"stage": "compile", "tries": 0}
    return None


# ---------- تجميع كل N حلقات في فيديو واحد ----------
def compile_label(story, parts):
    a, b = parts[0]["n"], parts[-1]["n"]
    if story_lang(story) == "en":
        return f"{story['title']} - Episodes {a}-{b}" if a != b else f"{story['title']} - Episode {a}"
    return f"{story['title']} - الحلقات من {a} إلى {b}" if a != b else f"{story['title']} - الحلقة {a}"


def step_compile_build(story, job):
    """بينزّل الحلقات المحفوظة، ويدمجها في فيديو واحد (نسخ لو الحجم مناسب، وإلا إعادة ترميز بحجم مستهدف)."""
    parts = list(story.get("parts") or [])
    if not parts:
        job["stage"] = "compile_send"
        job["empty"] = True
        return
    tmp = tempfile.mkdtemp()
    try:
        list_file = os.path.join(tmp, "list.txt")
        total_size, total_dur = 0, 0.0
        with open(list_file, "w", encoding="utf-8") as lf:
            for k, p in enumerate(parts):
                path = os.path.join(tmp, f"p{k}.mp4")
                get_blob_to(p["ref"], path)
                sz = os.path.getsize(path)
                if sz < 2048:
                    raise RuntimeError(f"الحلقة {p['n']} اتنزّلت ناقصة ({sz} بايت)")
                total_size += sz
                total_dur += p.get("dur") or media_duration(path)
                lf.write(f"file '{path}'\n")
        limit = min(COMPILE_MAX_MB, 47)
        if total_size <= limit * 1048576:
            concat_segments(list_file, COMPILE_FILE, total_dur)
        else:
            kbps = max(300, int(limit * 8192 / total_dur) - SEG_AUDIO_K - 40)
            print(f"  التجميع كبير ({total_size / 1048576:.0f} ميجا) - بدمجه وبضغطه على {kbps}k...")
            run_ffmpeg_checked([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", list_file,
                                "-c:v", "libx264", "-preset", "ultrafast",
                                "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k",
                                "-threads", "1", "-x264-params", "rc-lookahead=0:ref=1:bframes=0",
                                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", f"{SEG_AUDIO_K}k",
                                "-ar", "44100", "-ac", "2", "-movflags", "+faststart", COMPILE_FILE],
                               "دمج وضغط التجميع")
        got = media_duration(COMPILE_FILE)
        if abs(got - total_dur) > max(3.0, total_dur * 0.05):
            raise FFmpegFail(f"مدة التجميع طلعت {got:.1f} ثانية والمتوقع {total_dur:.1f}")
        fit_telegram_limit(COMPILE_FILE, got, limit_mb=limit)
        job["dur"] = got
        job["stage"] = "compile_send"
        print(f"اتجمّعت {len(parts)} حلقات ({got:.0f} ثانية، {os.path.getsize(COMPILE_FILE) / 1048576:.1f} ميجا) ✓")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def queue_compilation_for_youtube(state, story, parts, video_path):
    os.makedirs(YT_QUEUE_DIR, exist_ok=True)
    dest = os.path.join(YT_QUEUE_DIR, f"{story_slug(story)}_compile{parts[0]['n']}-{parts[-1]['n']}_{int(time.time())}.mp4")
    shutil.move(video_path, dest)
    tags = [t.lstrip("#") for t in (story.get("hashtags") or "").split() if t.startswith("#")]
    title = compile_label(story, parts)[:95]
    lines = [f"{p['n']}. {p['title']}" for p in parts if p.get("title")]
    description = (f"🎬 {title}\n\n" + "\n".join(lines) + f"\n\n{story.get('hashtags', '')}")[:4900]
    state.setdefault("yt_queue", []).append({
        "path": dest, "title": title, "description": description, "tags": tags[:15],
        "story_title": story["title"], "playlist_desc": story.get("logline", ""), "attempts": 0, "thumb": None,
    })
    print(f"  التجميع اتحط في طابور يوتيوب ({len(state['yt_queue'])} مستنيين)")


def step_compile_send(state, story, job):
    """يبعت التجميع، ويمسح ملفات الحلقات المحفوظة."""
    parts = list(story.get("parts") or [])
    if parts and not os.path.exists(COMPILE_FILE):
        print("  ملف التجميع مش موجود - هعمله تاني")
        job["stage"] = "compile"
        return False
    if parts:
        caption = f"🎬 {compile_label(story, parts)}\n\n{story.get('hashtags', '')}"
        print("برفع التجميع على تليجرام...")
        send_to_telegram(COMPILE_FILE, caption)
        if yt_enabled():
            queue_compilation_for_youtube(state, story, parts, COMPILE_FILE)
    for p in parts:
        try:
            delete_blob(p["ref"])
        except Exception:
            pass
    story["parts"] = []
    try:
        os.remove(COMPILE_FILE)
    except OSError:
        pass
    return True


# ---------- لغة واجهة البوت (عربي / English) ----------
# اللغة بتتخزن في الحالة (state["lang"]) وبتتغير بزرار 🌐 في لوحة التحكم أو بأمر /lang
# ده بيغيّر واجهة البوت (الأزرار والرسايل اللي بتوصلك). محتوى الفيديوهات نفسه بيفضل زي ما هو.
UI = {
    "sec": ("ث", "s"),
    "btn_duration": ("⚙️ تعديل مدة الفيديو", "⚙️ Edit video duration"),
    "btn_more": ("▶️ اشتغل على مسلسل كمان", "▶️ Start another series"),
    "btn_count": ("{n} مسلسلات", "{n} series"),
    "btn_less": ("➖ مسلسل أقل", "➖ One less series"),
    "btn_stop": ("❌ إلغاء كل الجاي", "❌ Cancel all upcoming"),
    "btn_cancel_series": ("🛑 إلغاء المسلسل الحالي (حتى لو بدأ)", "🛑 Cancel current series (even if started)"),
    "btn_refresh": ("🔄 تحديث الحالة", "🔄 Refresh status"),
    "btn_lang": ("🌐 English", "🌐 عربي"),
    "btn_slang": ("🗣 لغة المسلسلات الجاية: {cur} (اضغط للتبديل)", "🗣 Next series language: {cur} (tap to switch)"),
    "slang_done": ("تمام، المسلسلات الجاية هتبقى: {cur}", "Done, upcoming series will be: {cur}"),
    "lang_done": ("تمام، اللغة بقت العربي", "Done, language switched to English"),
    # الحالة
    "st_cur": ("🎬 المسلسل الحالي: {title}", "🎬 Current series: {title}"),
    "st_progress": ("📺 نزل {done} من {total} حلقات", "📺 {done} of {total} episodes published"),
    "st_none": ("🎬 مفيش مسلسل شغال دلوقتي", "🎬 No series running right now"),
    "st_quota": ("📦 مسلسلات جديدة مسموح أبدأها: {q}", "📦 New series allowed to start: {q}"),
    "st_vtype": ("📐 نوع الفيديو للحلقات الجاية: {label} ({lo:g}-{hi:g} ثانية)",
                 "📐 Video type for upcoming episodes: {label} ({lo:g}-{hi:g} seconds)"),
    "st_vnote": ("\n   (الحلقة الشغالة دلوقتي {label}، والتغيير هيبدأ من اللي بعدها)",
                 "\n   (The episode in progress is {label}; the change applies from the next one)"),
    "st_wait_ap": ("📝 مستني موافقتك على السيناريو (شوف رسالة السيناريو فوق)",
                   "📝 Waiting for your approval of the script (see the script message above)"),
    "st_paused": ("⏸ واقف ومستني تدوس زرار", "⏸ Paused, waiting for you to press a button"),
    "st_working": ("⚙️ شغال على حلقة دلوقتي", "⚙️ Working on an episode now"),
    "st_next": ("⏰ الحلقة الجاية بعد {m:.0f} دقيقة تقريباً", "⏰ Next episode in about {m:.0f} minutes"),
    "yt_off": ("📤 يوتيوب: مش متوصّل", "📤 YouTube: not connected"),
    "yt_line": ("📤 يوتيوب: اترفع النهارده {done} | مستني في الطابور {q}",
                "📤 YouTube: uploaded today {done} | in queue {q}"),
    "yt_next": (" | الفيديو الجاي بعد {h:.1f} ساعة", " | next video in {h:.1f} h"),
    # نوع الفيديو
    "vm_done": ("تمام، الحلقات الجاية {label}", "Done, upcoming episodes: {label}"),
    # المدة
    "vd_choose": ("اختار النوع", "Choose a type"),
    "vd_which": ("⚙️ عايز تعدّل مدة أنهي نوع؟", "⚙️ Which type do you want to change the duration for?"),
    "vd_short": ("🎬 القصير", "🎬 Short"),
    "vd_long": ("🎞️ الطويل", "🎞️ Long"),
    "vd_reset_btn": ("↩️ رجّع المدد للافتراضي", "↩️ Reset durations to default"),
    "vd_send": ("ابعت الأرقام", "Send the numbers"),
    "vd_prompt": ("ابعت أقل مدة وأقصى مدة بالثواني لـ{label} في رسالة واحدة، مثال: {ex}\n"
                  "(الحالي: {lo:g}-{hi:g})\nالمسموح من {bmin} لـ {bmax} ثانية، "
                  "والفرق بينهم 10 ثواني على الأقل. أو ابعت «إلغاء».",
                  "Send the minimum and maximum duration in seconds for {label} in one message, e.g. {ex}\n"
                  "(Current: {lo:g}-{hi:g})\nAllowed: {bmin} to {bmax} seconds, with at least 10 seconds "
                  "between them. Or send \"cancel\"."),
    "vd_reset_ans": ("رجعت الافتراضي", "Reset to default"),
    "vd_reset_msg": ("↩️ رجعت المدد للافتراضي (بتتطبق من الحلقة الجاية)",
                     "↩️ Durations reset to default (applies from the next episode)"),
    "vd_left": ("تمام، سبت المدة زي ما هي.", "OK, I left the duration as it is."),
    "vd_two": ("ابعت رقمين بس، مثال: {ex} (أو «إلغاء»).", "Send exactly two numbers, e.g. {ex} (or \"cancel\")."),
    "vd_bad": ("الأرقام دي مش مقبولة: المسموح من {bmin} لـ {bmax} ثانية، والفرق 10 ثواني على الأقل. جرب تاني.",
               "Those numbers aren't accepted: allowed range is {bmin} to {bmax} seconds, with at least "
               "10 seconds between them. Try again."),
    "vd_ok": ("✅ مدة {label} بقت {lo:g}-{hi:g} ثانية (بتتطبق من الحلقة الجاية).{note}",
              "✅ {label} duration is now {lo:g}-{hi:g} seconds (applies from the next episode).{note}"),
    "vd_yt_note": ("\n⚠️ فوق 3 دقايق يوتيوب مش هيعتبره Short.",
                   "\n⚠️ Over 3 minutes YouTube won't treat it as a Short."),
    # إلغاء المسلسل
    "cs_none": ("مفيش مسلسل شغال دلوقتي عشان ألغيه.", "There's no running series to cancel."),
    "cs_confirm": ("🛑 متأكد إنك عايز تلغي مسلسل «{title}»؟\nنزل منه {done} من {total} حلقات. "
                   "اللي اتنشر هيفضل زي ما هو، والباقي مش هيتعمل.",
                   "🛑 Are you sure you want to cancel the series “{title}”?\n{done} of {total} episodes "
                   "were published. What's published stays as it is; the rest won't be made."),
    "cs_yes": ("✅ أيوه، ألغي المسلسل", "✅ Yes, cancel the series"),
    "cs_no": ("↩️ لا، كمّل", "↩️ No, continue"),
    "cs_sure": ("متأكد؟", "Sure?"),
    "cs_norun": ("مفيش مسلسل شغال", "No series running"),
    "cs_continue": ("تمام، المسلسل كمّل", "OK, the series continues"),
    "stale": ("الرسالة دي قديمة", "This message is outdated"),
    "busy": ("⏳ اتسجّل، هتنفذ أول ما الخطوة الشغالة تخلص", "⏳ Noted, it will apply as soon as the current step finishes"),
    "busy_cancel": ("🛑 بوقف الخطوة الشغالة وبلغي المسلسل...", "🛑 Stopping the running step and cancelling the series..."),
    "cs_cancelled": ("🛑 اتلغى", "🛑 Cancelled"),
    "cs_next_yes": ("هبدأ مسلسل جديد بعد شوية (مسموح {q}).", "I'll start a new series shortly ({q} allowed)."),
    "cs_next_no": ("ومفيش مسلسل جديد مسموح، دوس ▶️ لو عايزني أبدأ واحد.",
                   "No new series is allowed; press ▶️ if you want me to start one."),
    "cs_done_msg": ("🛑 اتلغى مسلسل «{title}» (نزل منه {done} حلقات، واللي اتنشر فضل زي ما هو). {nxt}",
                    "🛑 The series “{title}” was cancelled ({done} episodes were published and stay as they are). {nxt}"),
    # الموافقة
    "ap_yes": ("✅ موافق، ابدأ", "✅ Approve, start"),
    "ap_edit": ("✏️ عدّل (اكتب ملاحظاتك)", "✏️ Edit (write your notes)"),
    "ap_no": ("❌ ارفض واكتب مسلسل جديد", "❌ Reject and write a new series"),
    "ap_ans_ok": ("✅ اتعتمد", "✅ Approved"),
    "ap_ans_notes": ("اكتب ملاحظاتك", "Write your notes"),
    "ap_ans_reason": ("اكتب السبب", "Write the reason"),
    "ap_approved": ("✅ اتعتمد سيناريو «{title}». هبدأ أرسم الشخصيات وأجهز الحلقة الأولى.",
                    "✅ The script “{title}” was approved. I'll start drawing the characters and preparing the first episode."),
    "ap_edit_msg": ("✏️ اكتبلي التعديلات اللي عايزها في رسالة واحدة (مثلاً: غيّر السر الكبير، البطل يبقى بنت، "
                    "الحلقة 3 تبقى أهدى...) وأنا هعدّل السيناريو وأبعتهولك تاني.\n"
                    "ولو غيرت رأيك دوس ✅ موافق في رسالة السيناريو.",
                    "✏️ Write the changes you want in one message (e.g. change the big secret, make the hero a girl, "
                    "make episode 3 calmer...) and I'll revise the script and send it to you again.\n"
                    "If you change your mind, press ✅ Approve on the script message."),
    "ap_reject_msg": ("❌ ماشي. اكتبلي سبب الرفض أو ملاحظاتك على المسلسل الجديد (مثلاً: عايزه كوميدي، بلاش خيانة...)، "
                      "أو ابعت /skip عشان أكتب مسلسل جديد خالص من غير ملاحظات.",
                      "❌ OK. Write the reason for rejecting or your notes for the new series (e.g. I want it funny, "
                      "no betrayal...), or send /skip and I'll write a brand new series with no notes."),
    "fb_skip_only": ("/skip بتنفع بس لما ترفض السيناريو. اكتب ملاحظاتك، أو دوس ✅ موافق.",
                     "/skip only works when you reject the script. Write your notes, or press ✅ Approve."),
    "fb_reject_note": ("🔄 تمام، هكتب مسلسل جديد بملاحظاتك. هبعتلك السيناريو أول ما يخلص.",
                       "🔄 OK, I'll write a new series using your notes. I'll send you the script as soon as it's ready."),
    "fb_reject_plain": ("🔄 تمام، هكتب مسلسل جديد من غير ملاحظات. هبعتلك السيناريو أول ما يخلص.",
                        "🔄 OK, I'll write a new series with no notes. I'll send you the script as soon as it's ready."),
    "fb_edit": ("✏️ تمام، بعدّل السيناريو حسب ملاحظاتك وهبعتهولك تاني تراجعه.",
                "✏️ OK, I'm revising the script based on your notes and I'll send it to you again to review."),
    "revise_fail": ("⚠️ معرفتش أنفذ التعديل ({err}). جرب تكتب ملاحظاتك بشكل تاني، أو وافق على النسخة الحالية.",
                    "⚠️ I couldn't apply the edit ({err}). Try rewording your notes, or approve the current version."),
    "remind": ("🔔 سيناريو «{title}» لسه مستني موافقتك. الحلقات واقفة لحد ما تختار.",
               "🔔 The script “{title}” is still waiting for your approval. Episodes are on hold until you choose."),
    "series_done": ("✅ المسلسل خلص، ومستني أمرك عشان أبدأ اللي بعده.",
                    "✅ The series is finished; waiting for your command to start the next one."),
    # رسالة السيناريو
    "sp_drama_title": ("📝 سيناريو مسلسل جديد (نسخة {rev})", "📝 New series script (version {rev})"),
    "sp_secret": ("🔒 السر الكبير (للكاتب بس): ", "🔒 The big secret (writer only): "),
    "sp_expl_title": ("📝 خطة سلسلة شرح جديدة (نسخة {rev})", "📝 New explainer series plan (version {rev})"),
    "sp_final_idea": ("🎯 الفكرة النهائية: ", "🎯 Final idea: "),
    "sp_facts": ("📌 الحقائق الأساسية (راجعها كويس، كل الحلقات هتتكتب منها وبتتراجع عليها):",
                 "📌 Key facts (review them carefully; every episode is written from them and checked against them):"),
    "sp_chars": ("👥 الشخصيات:", "👥 Characters:"),
    "sp_personality": ("طباعه:", "Personality:"),
    "sp_speech": ("كلامه:", "Speech:"),
    "sp_look": ("شكله:", "Look:"),
    "sp_comic": ("😂 كوميدي", "😂 Comic"),
    "sp_hijab": ("محجبة ✓", "Hijab ✓"),
    "sp_csecret": ("سره:", "Secret:"),
    "sp_places": ("📍 الأماكن: ", "📍 Places: "),
    "sp_eps": ("📺 الحلقات ({n}):", "📺 Episodes ({n}):"),
    "sp_choose": ("اختار: موافق، أو عدّل واكتب اللي عايزه يتغير، أو ارفض.",
                  "Choose: approve, or edit and write what you want changed, or reject."),
    "sep": ("، ", ", "),
    # أوامر وعامة
    "owner": ("⛔ البوت ده ليه صاحب.", "⛔ This bot has an owner."),
    "now_owner": ("👑 انت بقيت صاحب البوت، والزراير هتشتغل معاك انت بس.",
                  "👑 You are now the bot owner; the buttons will work for you only."),
    "denied": ("مش مسموح", "Not allowed"),
    "cancel_all_hdr": ("❌ اتلغت كل المسلسلات الجاية. المسلسل الحالي هيكمّل وأقف بعده.",
                       "❌ All upcoming series were cancelled. The current series will finish, then I'll stop."),
    "n_updated": ("اتحدّثت", "Updated"),
    "n_more": ("تمام، مسلسلات جديدة مسموح أبدأها: {q}", "OK, new series allowed to start: {q}"),
    "n_count": ("تمام، هعمل {q} مسلسلات وبعدين أقف", "OK, I'll make {q} series and then stop"),
    "n_less": ("اتلغى مسلسل. مسلسلات جديدة مسموح أبدأها: {q}", "One series removed. New series allowed to start: {q}"),
    "n_stop": ("اتلغت كل المسلسلات الجاية. المسلسل الحالي هيكمّل وأقف بعده",
               "All upcoming series were cancelled. The current series will finish, then I'll stop"),
    # يوتيوب
    "yt_quota": ("الحد اليومي ليوتيوب خلص، هكمّل الرفع بعدين.", "YouTube's daily limit is reached; I'll continue uploading later."),
    "yt_auth": ("مفتاح يوتيوب (YT_REFRESH_TOKEN) مش شغال أو انتهى. اعمل مفتاح جديد.",
                "The YouTube key (YT_REFRESH_TOKEN) isn't working or has expired. Create a new one."),
    "yt_fail": ("فشل رفع حلقة على يوتيوب (محاولة {n}).", "Uploading an episode to YouTube failed (attempt {n})."),
    "yt_giveup": (" وقفت أحاول فيها بعد 5 مرات، والحلقة لسه موجودة على تليجرام.",
                  " I stopped retrying after 5 attempts; the episode is still on Telegram."),
    "yt_prefix": ("⚠️ يوتيوب: ", "⚠️ YouTube: "),
    "yt_thumb_fail": ("⚠️ الفيديو اترفع بس الصورة المصغرة ماترفعتش. غالباً القناة محتاجة توثيق بالتليفون "
                      "(youtube.com/verify) أو التوكن مفيهوش صلاحية youtube.\n",
                      "⚠️ The video was uploaded but the thumbnail wasn't. The channel most likely needs phone "
                      "verification (youtube.com/verify) or the token lacks the youtube scope.\n"),
    "yt_uploaded": ("📤 اترفعت على يوتيوب:", "📤 Uploaded to YouTube:"),
}


def lang_of(state):
    return "en" if (state or {}).get("lang") == "en" else "ar"


def tr(state, key, **kw):
    """نص الواجهة بلغة صاحب البوت."""
    pair = UI[key]
    s = pair[1] if lang_of(state) == "en" else pair[0]
    return s.format(**kw) if kw else s


def mode_label(state, mode):
    if lang_of(state) == "en":
        return {"short": "🎬 Short", "long": "🎞️ Long"}.get(mode, mode)
    return VIDEO_MODES[mode]["label"]


def slang_label(state):
    return "English" if (state or {}).get("story_lang") == "en" else "عربي"


def toggle_story_lang(state):
    """لغة الكلام والصوت للمسلسلات الجديدة بس. المسلسل الشغال بيكمّل بلغته."""
    state["story_lang"] = "ar" if state.get("story_lang") == "en" else "en"
    save_state(state)


def toggle_lang(state):
    state["lang"] = "en" if lang_of(state) == "ar" else "ar"
    save_state(state)


# ---------- موافقة صاحب القناة على السيناريو ----------
def update_history(state, story):
    """بعد تعديل السيناريو: نحدّث نسخته في سجل المسلسلات (عشان منع التكرار يشوف النسخة الأخيرة)."""
    hist = state.get("history") or []
    if hist and hist[-1].get("genre") == story.get("genre") and hist[-1].get("hook") == story.get("hook"):
        hist[-1].update(title=story["title"], logline=story.get("logline", ""),
                        secret=story.get("central_secret", "")[:200],
                        hero=(story.get("hero_fruit") or "").strip().lower())


def approval_chat(state):
    return state.get("admin_chat") or admin_of(state) or None


def approval_keyboard(rev, lang="ar"):
    st = {"lang": lang}
    return {"inline_keyboard": [
        [{"text": tr(st, "ap_yes"), "callback_data": f"ap:yes:{rev}"}],
        [{"text": tr(st, "ap_edit"), "callback_data": f"ap:edit:{rev}"}],
        [{"text": tr(st, "ap_no"), "callback_data": f"ap:no:{rev}"}],
    ]}


def screenplay_chunks(story, rev, lang="ar"):
    """السيناريو كنص تليجرام، متقسم على رسايل (الحد 4096 حرف للرسالة)."""
    st = {"lang": lang}
    lines = _screenplay_head(story, rev, lang)
    lines.append(tr(st, "sp_chars"))
    for c in story["characters"]:
        if c["name"] == NARRATOR:
            continue
        extra = " | ".join(x for x in (
            f"{tr(st, 'sp_personality')} {c['personality']}" if c.get("personality") else "",
            f"{tr(st, 'sp_speech')} {c['speech_style']}" if c.get("speech_style") else "",
            f"{tr(st, 'sp_look')} {c['look']}" if c.get("look") else "",
            tr(st, "sp_comic") if c.get("comic") else "",
            tr(st, "sp_hijab") if needs_hijab(c) else "",
            f"{tr(st, 'sp_csecret')} {c['secret']}" if c.get("secret") else "") if x)
        lines.append(f"• {c['name']} ({fruit_kind(c)}) - {c.get('role', '')}" + (f"\n   {extra}" if extra else ""))
    lines += ["", tr(st, "sp_places") + tr(st, "sep").join(l.get("name", "") for l in story_locations(story)), "",
              tr(st, "sp_eps", n=story_len(story))]
    for i, o in enumerate(story["outline"][:story_len(story)], 1):
        lines.append(f"{i}) {o}")
    lines += ["", tr(st, "sp_choose")]
    chunks, cur = [], ""
    for line in lines:
        while len(line) > 3500:   # سطر طويل جداً: نقسمه
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(line[:3500])
            line = line[3500:]
        if len(cur) + len(line) + 1 > 3500:
            chunks.append(cur)
            cur = ""
        cur += line + "\n"
    if cur.strip():
        chunks.append(cur)
    return chunks


def notify_admin(state, text, keyboard=None):
    chat = approval_chat(state)
    if not chat:
        return
    try:
        tg_send(chat, text, keyboard)
    except Exception as e:
        print("تعذر إرسال رسالة لصاحب البوت:", e)


def request_approval(state, story, rev=1):
    """يبعت السيناريو لصاحب البوت ويرجّع job الانتظار. لو الموافقة مقفولة أو الإرسال فشل يرجّع None (يكمّل عادي)."""
    if not APPROVAL_ENABLED:
        return None
    chat = approval_chat(state)
    if not chat:
        print("⚠️ مفيش حد أبعتله السيناريو (ابعت /start للبوت في الخاص أو حط ADMIN_ID) - هكمل من غير موافقة")
        return None
    try:
        chunks = screenplay_chunks(story, rev, lang_of(state))
        for i, part in enumerate(chunks):
            tg_send(chat, part, approval_keyboard(rev, lang_of(state)) if i == len(chunks) - 1 else None)
    except Exception as e:
        print("⚠️ تعذر إرسال السيناريو للموافقة - هكمل من غير موافقة:", e)
        return None
    print("📨 السيناريو اتبعت للموافقة، البوت مستني ردك")
    return {"stage": "await_approval", "rev": rev, "sent_at": time.time()}


def cleanup_disk(state):
    """القرص صغير: بيمسح الملفات القديمة. كل اللي بيتمسح ممكن ينزل تاني من جروب التخزين."""
    try:
        story = state.get("story")
        keep = story_slug(story) if story else None
        if os.path.isdir(SPRITE_DIR):
            for d in os.listdir(SPRITE_DIR):
                if d != keep:
                    shutil.rmtree(os.path.join(SPRITE_DIR, d), ignore_errors=True)
        for name in (EPISODE_FILE, EPISODE_FILE + ".small.mp4", os.path.join(BASE_DIR, "thumb.jpg"), COMPILE_FILE):
            if os.path.exists(name):
                os.remove(name)
        queued = set()
        for it in state.get("yt_queue", []):
            queued.update(x for x in (it.get("path"), it.get("thumb")) if x)
        if os.path.isdir(YT_QUEUE_DIR):
            for f in os.listdir(YT_QUEUE_DIR):
                fp = os.path.join(YT_QUEUE_DIR, f)
                if fp not in queued and time.time() - os.path.getmtime(fp) > 86400:
                    os.remove(fp)
    except Exception:
        traceback.print_exc()


def run_one_step():
    """بتشتغل في عملية منفصلة: تعمل خطوة واحدة، تحفظ الحالة، وتقفل."""
    state = load_state()
    story = state.get("story")
    finished = state.setdefault("finished", [])
    job = state.get("job")
    if not job and story and is_old_story(story):
        print(f"بقفل المسلسل القديم ({story['title']}) وببدأ مسلسل جديد...")
        finished.append(story["title"])
        story = None
    if not job:
        if not story or len(story.get("summaries", [])) >= story_len(story):
            job = {"stage": "new_story"}
        else:
            job = write_job_for(state)

    # مسلسل اتعمل قبل ما الخلفيات تتضاف: نرسمها الأول قبل الحلقة الجاية
    if story and job["stage"] == "write" and not story.get("bg_ready"):
        job = {"stage": "backgrounds", "bg_i": 0, "next": job}

    library = state.setdefault("library", {})   # مكتبة الصور اللي اترسمت قبل كده

    stage = job["stage"]
    print(f"▶ الخطوة: {stage}" + (f" {job.get('render_i', 0) + 1}" if stage == "render" else ""))
    if stage in ("new_story", "write"):
        cleanup_disk(state)
    error = None

    if stage == "new_story":
        print("بكتب مسلسل جديد...")
        story = new_story(state, owner_note=job.get("owner_note", ""))
        state["story"] = story
        state["series_quota"] = max(0, int(state.get("series_quota", 0)) - 1)
        state["pause_notified"] = False
        print("المسلسل:", story["title"])
        # السيناريو يتبعت لصاحب البوت الأول. الرسم والحلقات مابتبدأش غير بعد موافقته
        job = request_approval(state, story, rev=1) or {"stage": "sprites", "sprite_i": 0}

    elif stage == "revise_story":
        print("بعدّل السيناريو حسب الملاحظات...")
        rev = job.get("rev", 1)
        try:
            story = revise_story(story, job["feedback"])
        except Exception as e:
            print("  فشل تعديل السيناريو:", e)
            notify_admin(state, tr(state, "revise_fail", err=str(e)[:150]),
                         approval_keyboard(rev, lang_of(state)))
            job = {"stage": "await_approval", "rev": rev, "sent_at": time.time()}
        else:
            state["story"] = story
            update_history(state, story)
            job = request_approval(state, story, rev=rev + 1) or {"stage": "sprites", "sprite_i": 0}

    elif stage in WAITING_STAGES:
        pass   # مستني ردك على السيناريو، البوت الرئيسي هو اللي بيكمّل لما تدوس زرار

    elif stage == "sprites":
        make_sprite(story, job["sprite_i"], library, job)
        job["sprite_i"] += 1
        if job["sprite_i"] >= len(story["characters"]):
            job = {"stage": "backgrounds", "bg_i": 0, "limited": job.get("limited", False)}

    elif stage == "backgrounds":
        make_background(story, job["bg_i"], library, job)
        job["bg_i"] += 1
        if job["bg_i"] >= len(story_locations(story)):
            story["bg_ready"] = True
            job = job.get("next") or write_job_for(state)

    elif stage == "write":
        n = len(story["summaries"]) + 1
        for k, v in write_job_for(state).items():   # شغل قديم متسجل قبل التحديث
            job.setdefault(k, v)
        print(f"بكتب الحلقة {n} من {story_len(story)} ({job['min_words']}-{job['max_words']} كلمة، "
              f"{vprofile(job)['label']})...")
        ep = generate_episode(story, n, job["min_words"], job["max_words"], job)
        tt = (ep.get("thumb_text") or "").strip()
        if has_bad_words(tt):
            tt = ""
        job.update(stage="audio", n=n, title=ep.get("episode_title", ""), thumb_text=tt,
                   summary=ep.get("summary", ""), scenes=ep["scenes"])

    elif stage == "audio":
        result, total, wps = step_audio(story, job)
        vp = vprofile(job)
        if result != "ok":
            # نحسب عدد الكلمات المناسب من سرعة الكلام الحقيقية
            new_min, new_max = int(vp["tmin"] * wps) + 3, int(vp["tmax"] * wps) - 3
            if job["attempt"] < MAX_ATTEMPTS:
                print(f"[{job['attempt']}/{MAX_ATTEMPTS}] الحلقة طلعت {total:.0f} ثانية - "
                      f"هكتبها تاني ({new_min}-{new_max} كلمة)")
                job.update(stage="write", attempt=job["attempt"] + 1,
                           min_words=new_min, max_words=max(new_min + 8, new_max))
            elif result == "long" and job["extra_rate"] < 20:
                job["extra_rate"] += 10
                print(f"بسرّع الصوت {job['extra_rate']}% عشان ماتعديش الحد الأقصى...")
            elif result == "short" and job["extra_rate"] > -10:
                job["extra_rate"] -= 10
                print(f"ببطّأ الصوت {-job['extra_rate']}% عشان توصل الحد الأدنى...")
            elif result == "short" and job.get("max_pause", MAX_PAUSE) < 0.9:
                job["max_pause"] = 0.9
                print("بطوّل السكتات شوية بين الجمل عشان توصل الحد الأدنى...")
            else:
                error = f"مقدرتش أظبط الحلقة بين {vp['min']:g} و {vp['max']:g} ثانية ({total:.0f} ثانية) - هبدأها من الأول"
                job = None

    elif stage == "render":
        step_render(story, job)

    elif stage == "publish":
        error = step_publish(state, story, job)
        if error:
            job = None
    elif stage == "send":
        step_send(story, job)
    elif stage == "finish":
        job = step_finish(state, story, job)
    elif stage in ("compile", "compile_send"):
        try:
            if stage == "compile":
                step_compile_build(story, job)
            else:
                if step_compile_send(state, story, job):
                    job = None
        except Exception:
            # التجميع مكمّل بس: الحلقات نزلت لوحدها فعلاً، فمانوقفش المسلسل عشانه
            traceback.print_exc()
            job["tries"] = job.get("tries", 0) + 1
            if job["tries"] >= 3:
                print("⚠️ التجميع فشل 3 مرات - هتخطاه وأكمل المسلسل")
                for p in story.get("parts") or []:
                    try:
                        delete_blob(p["ref"])
                    except Exception:
                        pass
                story["parts"] = []
                try:
                    os.remove(COMPILE_FILE)
                except OSError:
                    pass
                job = None
            state["job"] = job
            save_state(state)
            time.sleep(20)
            return

    else:
        job = None

    state["job"] = job
    save_state(state)
    if error:
        raise RuntimeError(error)


# ===================== التشغيل =====================
def is_old_story(story):
    return (SKIP_OLD_STORY and not story.get("central_secret")
            and len(story.get("summaries", [])) < story_len(story))


def needs_new_story(state):
    """هل الخطوة الجاية هي بداية مسلسل جديد؟"""
    story = state.get("story")
    if state.get("job"):
        return False
    return (not story or len(story.get("summaries", [])) >= story_len(story) or is_old_story(story))


# ===================== يوتيوب شورتس =====================
class YTError(Exception):
    def __init__(self, msg, reason=""):
        super().__init__(msg)
        self.reason = reason


def yt_enabled():
    return bool(YT_CLIENT_ID and YT_CLIENT_SECRET and YT_REFRESH_TOKEN)


def pt_today():
    """اليوم بتوقيت المحيط الهادي (يوتيوب بيصفّر الحد اليومي على نص الليل بتوقيته)."""
    try:
        from zoneinfo import ZoneInfo
        from datetime import datetime
        return datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")
    except Exception:
        return time.strftime("%Y-%m-%d", time.gmtime(time.time() - 8 * 3600))


def yt_queue_limit(state):
    return YT_QUEUE_MAX_LONG if state.get("video_mode") == "long" else YT_QUEUE_MAX


def queue_for_youtube(state, story, job, video_path, thumb_path=None):
    """يحط الحلقة في طابور الرفع على يوتيوب (الملف بيتحفظ على السيرفر لحد ما يترفع)."""
    os.makedirs(YT_QUEUE_DIR, exist_ok=True)
    n = job["n"]
    dest = os.path.join(YT_QUEUE_DIR, f"{story_slug(story)}_ep{n}_{int(time.time())}.mp4")
    shutil.move(video_path, dest)
    thumb_dest = None
    if thumb_path and os.path.exists(thumb_path):
        thumb_dest = dest[:-4] + ".jpg"
        shutil.move(thumb_path, thumb_dest)
    tags = [t.lstrip("#") for t in (story.get("hashtags") or "").split() if t.startswith("#")]
    ep_title = job.get("title", "")
    # عنوان قصير وواضح: "اسم المسلسل | الحلقة N" (من غير هاشتاجات، وهي كلها في الوصف)
    suffix = f" | الحلقة {n}"
    name = story["title"].strip()
    if len(name) + len(suffix) > 60:
        name = name[: 60 - len(suffix) - 1].rstrip() + "…"
    title = name + suffix
    description = ((f"{ep_title}\n" if ep_title else "") +
                   f"🎬 {story['title']} - الحلقة {n} من {story_len(story)}\n\n"
                   f"مسلسل كرتون مصري قصير، شخصياته فواكه. اكتب توقعك في التعليقات وتابع القناة عشان الحلقة الجاية!\n\n"
                   f"{story.get('hashtags', '')}{shorts_tag(job)}")
    state.setdefault("yt_queue", []).append({
        "path": dest, "title": title, "description": description[:4900],
        "tags": (tags + ["Shorts", "كرتون", "فواكه"])[:15], "story_title": story["title"],
        "playlist_desc": story.get("logline", ""), "attempts": 0, "thumb": thumb_dest,
    })
    print(f"  اتحطت في طابور يوتيوب ({len(state['yt_queue'])} مستنيين)")


def yt_access_token():
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": YT_CLIENT_ID, "client_secret": YT_CLIENT_SECRET,
        "refresh_token": YT_REFRESH_TOKEN, "grant_type": "refresh_token"}, timeout=30)
    if r.status_code != 200:
        raise YTError(f"مفتاح يوتيوب مش شغال: {r.text[:200]}", "auth")
    return r.json()["access_token"]


def _yt_raise(r, what):
    try:
        err = r.json()["error"]
        reason = (err.get("errors") or [{}])[0].get("reason", "") or err.get("status", "")
        msg = err.get("message", "")
    except Exception:
        reason, msg = "", r.text[:200]
    raise YTError(f"{what} فشل ({r.status_code} {reason}): {msg[:200]}", reason)


def yt_upload(item, token):
    """رفع resumable للفيديو. يرجّع الـ video id."""
    size = os.path.getsize(item["path"])
    meta = {
        "snippet": {"title": item["title"][:100], "description": item["description"],
                    "tags": item["tags"], "categoryId": "1",
                    "defaultLanguage": "ar", "defaultAudioLanguage": "ar"},
        "status": {"privacyStatus": YT_PRIVACY, "selfDeclaredMadeForKids": YT_MADE_FOR_KIDS,
                   "containsSyntheticMedia": YT_SYNTHETIC},
    }
    init = requests.post(
        "https://www.googleapis.com/upload/youtube/v3/videos",
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
        data=json.dumps(meta, ensure_ascii=False).encode("utf-8"), timeout=60)
    if init.status_code != 200 or "Location" not in init.headers:
        _yt_raise(init, "تجهيز الرفع")
    with open(item["path"], "rb") as f:
        r = requests.put(init.headers["Location"], data=f, timeout=900,
                         headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4",
                                  "Content-Length": str(size)})
    if r.status_code not in (200, 201):
        _yt_raise(r, "رفع الفيديو")
    return r.json()["id"]


def yt_set_thumbnail(video_id, path, token):
    """يحط الصورة المصغرة المخصصة للفيديو (القناة لازم تكون موثّقة بالتليفون)."""
    last = None
    for attempt in range(2):
        with open(path, "rb") as f:
            r = requests.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
                              params={"videoId": video_id, "uploadType": "media"},
                              headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"},
                              data=f, timeout=120)
        if r.status_code == 200:
            return
        last = r
        time.sleep(6)   # أحياناً الفيديو لسه بيتجهز عند يوتيوب
    _yt_raise(last, "رفع الصورة المصغرة")


def send_thumb_preview(state, path, caption):
    """يبعتلك الصورة المصغرة في الخاص عشان تشوفها."""
    chat = state.get("admin_chat")
    if not chat:
        return
    try:
        with open(path, "rb") as f:
            tg_post("sendPhoto", data={"chat_id": chat, "caption": caption[:900]}, files={"photo": ("thumb.jpg", f)})
    except Exception as e:
        print("  تعذر إرسال معاينة الصورة المصغرة:", e)


def yt_add_to_playlist(state, item, video_id, token):
    """بيحط الحلقة في بلاي ليست المسلسل (وبيعمل البلاي ليست أول مرة)."""
    playlists = state.setdefault("yt_playlists", {})
    auth = {"Authorization": f"Bearer {token}"}
    pid = playlists.get(item["story_title"])
    if not pid:
        r = requests.post("https://www.googleapis.com/youtube/v3/playlists",
                          params={"part": "snippet,status"}, headers=auth, timeout=30,
                          json={"snippet": {"title": item["story_title"][:150],
                                            "description": item.get("playlist_desc", "")[:4900],
                                            "defaultLanguage": "ar"},
                                "status": {"privacyStatus": YT_PRIVACY}})
        if r.status_code != 200:
            _yt_raise(r, "عمل البلاي ليست")
        pid = playlists[item["story_title"]] = r.json()["id"]
        state["yt_playlists"] = dict(list(playlists.items())[-30:])
    r = requests.post("https://www.googleapis.com/youtube/v3/playlistItems", params={"part": "snippet"},
                      headers=auth, timeout=30,
                      json={"snippet": {"playlistId": pid,
                                        "resourceId": {"kind": "youtube#video", "videoId": video_id}}})
    if r.status_code != 200:
        _yt_raise(r, "إضافة للبلاي ليست")


def yt_status_line(state):
    if not yt_enabled():
        return tr(state, "yt_off")
    day = state.get("yt_day", {})
    done = day.get("count", 0) if day.get("date") == pt_today() else 0
    line = tr(state, "yt_line", done=done, q=len(state.get("yt_queue", [])))
    nxt = yt_next_upload_at(state) - time.time()
    if state.get("yt_queue") and nxt > 0:
        line += tr(state, "yt_next", h=nxt / 3600)
    return line


def admin_notify(state, text):
    chat = state.get("admin_chat")
    if chat:
        try:
            tg_send(chat, text)
        except Exception:
            pass


def yt_next_upload_at(state):
    """إمتى ينفع نرفع الفيديو الجاي (حسب المدة بين الفيديوهات ولو فيه خطأ مستنيين بعده)."""
    return max(state.get("yt_retry_at", 0),
               state.get("yt_last_upload", 0) + YT_UPLOAD_EVERY_HOURS * 3600)


def process_yt_queue(state):
    """يرفع أقدم حلقة في الطابور لو ينفع. يرجّع True لو عمل حاجة."""
    queue = state.get("yt_queue") or []
    if not queue or not yt_enabled() or yt_next_upload_at(state) > time.time():
        return False
    day = state.get("yt_day", {})
    if day.get("date") != pt_today():
        day = {"date": pt_today(), "count": 0}
    if day["count"] >= YT_DAILY_LIMIT:
        state["yt_retry_at"] = time.time() + 3600   # نشوف تاني كل ساعة لحد ما اليوم يتغير
        save_state(state)
        return False

    item = queue[0]
    if not os.path.exists(item["path"]):
        print("  ملف الحلقة مش موجود على السيرفر - هشيلها من طابور يوتيوب")
        queue.pop(0)
        save_state(state)
        return True
    print(f"برفع على يوتيوب: {item['title']}")
    try:
        token = yt_access_token()
        vid = yt_upload(item, token)
    except Exception as e:
        reason = getattr(e, "reason", "")
        print("  ⚠️", e)
        if reason in ("quotaExceeded", "uploadLimitExceeded", "rateLimitExceeded", "dailyLimitExceeded"):
            state["yt_retry_at"] = time.time() + 3 * 3600
            note = tr(state, "yt_quota")
        elif reason == "auth":
            state["yt_retry_at"] = time.time() + 6 * 3600
            note = tr(state, "yt_auth")
        else:
            item["attempts"] = item.get("attempts", 0) + 1
            state["yt_retry_at"] = time.time() + 15 * 60
            note = tr(state, "yt_fail", n=item["attempts"])
            if item["attempts"] >= 5:
                queue.pop(0)
                note += tr(state, "yt_giveup")
                for p in (item["path"], item.get("thumb")):
                    try:
                        os.remove(p)
                    except (OSError, TypeError):
                        pass
        if not state.get("yt_error_notified") or reason == "auth":
            admin_notify(state, f"{tr(state, 'yt_prefix')}{note}\n{str(e)[:300]}")
            state["yt_error_notified"] = True
        save_state(state)
        return True

    queue.pop(0)
    thumb = item.get("thumb")
    if thumb and os.path.exists(thumb):
        try:
            yt_set_thumbnail(vid, thumb, token)
            print("  🖼 اتحطت الصورة المصغرة")
        except Exception as e:
            print("  ⚠️ تعذر رفع الصورة المصغرة:", e)
            if not state.get("yt_thumb_notified"):
                admin_notify(state, tr(state, "yt_thumb_fail") + str(e)[:250])
                state["yt_thumb_notified"] = True
        try:
            os.remove(thumb)
        except OSError:
            pass
    day["count"] += 1
    state["yt_day"], state["yt_error_notified"] = day, False
    state["yt_last_upload"] = time.time()
    state.pop("yt_retry_at", None)
    try:
        os.remove(item["path"])
    except OSError:
        pass
    if YT_PLAYLISTS:
        try:
            yt_add_to_playlist(state, item, vid, token)
        except Exception as e:
            print("  تعذر إضافة الحلقة للبلاي ليست:", e)
    save_state(state)
    print(f"  ✅ اترفعت: https://youtube.com/shorts/{vid}")
    admin_notify(state, f"{tr(state, 'yt_uploaded')}\n{item['title']}\nhttps://youtube.com/shorts/{vid}")
    return True


# ===================== لوحة التحكم في تليجرام =====================
_update_offset = None
_wake = False


def admin_of(state):
    return str(ADMIN_ID or state.get("admin_id") or "")


def panel_keyboard(state=None):
    st = state or {}
    cur = st.get("video_mode", "short")
    sec = tr(st, "sec")
    return {"inline_keyboard": [
        [{"text": ("✅ " if cur == k else "") + f"{mode_label(st, k)} {p['min']:g}-{p['max']:g}{sec}",
          "callback_data": f"vm:{k}"}
         for k, p in ((k, state_profile(st, k)) for k in VIDEO_MODES)],
        [{"text": tr(st, "btn_duration"), "callback_data": "vd:ask"}],
        [{"text": tr(st, "btn_more"), "callback_data": "more"}],
        [{"text": tr(st, "btn_count", n=n), "callback_data": f"count:{n}"} for n in (2, 3, 5, 10)],
        [{"text": tr(st, "btn_less"), "callback_data": "less"},
         {"text": tr(st, "btn_stop"), "callback_data": "stop"}],
        [{"text": tr(st, "btn_cancel_series"), "callback_data": "cs:ask"}],
        [{"text": tr(st, "btn_refresh"), "callback_data": "status"}],
        [{"text": tr(st, "btn_slang", cur=slang_label(st)), "callback_data": "slang:toggle"}],
        [{"text": tr(st, "btn_lang"), "callback_data": "lang:toggle"}],
    ]}


def status_text(state, header=""):
    lines = [header, ""] if header else []
    story, job = state.get("story"), state.get("job")
    quota = int(state.get("series_quota", 0))
    if story and len(story.get("summaries", [])) < story_len(story):
        lines.append(tr(state, "st_cur", title=story["title"]))
        lines.append(tr(state, "st_progress", done=len(story["summaries"]), total=story_len(story)))
    else:
        lines.append(tr(state, "st_none"))
    lines.append(tr(state, "st_quota", q=quota))
    cur = state_profile(state)
    cur_mode = state.get("video_mode", "short")
    line = tr(state, "st_vtype", label=mode_label(state, cur_mode), lo=cur["min"], hi=cur["max"])
    if job and job.get("video_mode") and job["video_mode"] != cur_mode:
        line += tr(state, "st_vnote", label=mode_label(state, job["video_mode"]))
    lines.append(line)
    lines.append(yt_status_line(state))
    if job and job.get("stage") in WAITING_STAGES:
        lines.append(tr(state, "st_wait_ap"))
    elif needs_new_story(state) and quota <= 0:
        lines.append(tr(state, "st_paused"))
    elif job:
        lines.append(tr(state, "st_working"))
    else:
        wait = state.get("last_post", 0) + POST_EVERY_HOURS * 3600 - time.time()
        lines.append(tr(state, "st_next", m=max(0, wait) / 60))
    return "\n".join(lines)


def handle_video_mode_callback(cq, state):
    """زرار اختيار نوع الفيديو (قصير/طويل)."""
    mode = cq.get("data", "").partition(":")[2]
    if mode not in VIDEO_MODES:
        tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"], "text": "؟"}, retries=1)
        return
    state["video_mode"] = mode
    save_state(state)
    tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"],
                                         "text": tr(state, "vm_done", label=mode_label(state, mode))}, retries=1)
    try:
        tg_post("editMessageText", data={
            "chat_id": cq["message"]["chat"]["id"], "message_id": cq["message"]["message_id"],
            "text": status_text(state), "reply_markup": json.dumps(panel_keyboard(state))}, retries=1)
    except Exception:
        pass


def handle_duration_callback(cq, state):
    """أزرار تعديل مدة الفيديو."""
    parts = cq.get("data", "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    chat = cq["message"]["chat"]["id"]

    def answer(text):
        tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"], "text": text}, retries=1)

    if action == "ask":
        answer(tr(state, "vd_choose"))
        tg_send(chat, tr(state, "vd_which"),
                {"inline_keyboard": [[{"text": tr(state, "vd_short"), "callback_data": "vd:set:short"},
                                      {"text": tr(state, "vd_long"), "callback_data": "vd:set:long"}],
                                     [{"text": tr(state, "vd_reset_btn"), "callback_data": "vd:reset"}]]})
    elif action == "set" and len(parts) > 2 and parts[2] in VIDEO_MODES:
        mode = parts[2]
        state["await_duration"] = mode
        save_state(state)
        answer(tr(state, "vd_send"))
        p, (lo, hi) = state_profile(state, mode), DURATION_BOUNDS[mode]
        ex = "35 45" if mode == "short" else "120 150"
        tg_send(chat, tr(state, "vd_prompt", label=mode_label(state, mode), ex=ex,
                         lo=p["min"], hi=p["max"], bmin=lo, bmax=hi))
    elif action == "reset":
        state.pop("durations", None)
        state.pop("await_duration", None)
        save_state(state)
        answer(tr(state, "vd_reset_ans"))
        tg_send(chat, status_text(state, tr(state, "vd_reset_msg")), panel_keyboard(state))
    else:
        answer("؟")


def handle_duration_text(chat, text, state):
    """الرسالة اللي فيها الرقمين بعد ما صاحب البوت دوس تعديل المدة."""
    mode = state["await_duration"]
    t = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    if t.strip().lower() in ("إلغاء", "الغاء", "/skip", "cancel"):
        state.pop("await_duration", None)
        save_state(state)
        tg_send(chat, tr(state, "vd_left"), panel_keyboard(state))
        return
    nums = re.findall(r"\d+(?:\.\d+)?", t)
    bmin, bmax = DURATION_BOUNDS[mode]
    if len(nums) != 2:
        tg_send(chat, tr(state, "vd_two", ex="35 45" if mode == "short" else "120 150"))
        return
    lo, hi = sorted(float(x) for x in nums)
    if lo < bmin or hi > bmax or hi - lo < 10:
        tg_send(chat, tr(state, "vd_bad", bmin=bmin, bmax=bmax))
        return
    state.setdefault("durations", {})[mode] = [lo, hi]
    state.pop("await_duration", None)
    save_state(state)
    note = tr(state, "vd_yt_note") if hi > 180 else ""
    tg_send(chat, status_text(state, tr(state, "vd_ok", label=mode_label(state, mode), lo=lo, hi=hi, note=note)),
            panel_keyboard(state))


def tg_send(chat_id, text, keyboard=None):
    data = {"chat_id": chat_id, "text": text}
    if keyboard:
        data["reply_markup"] = json.dumps(keyboard)
    return tg_post("sendMessage", data=data, timeout=30)


def _strip_buttons(chat_id, message_id):
    try:
        tg_post("editMessageReplyMarkup", data={"chat_id": chat_id, "message_id": message_id,
                                                "reply_markup": json.dumps({"inline_keyboard": []})}, retries=1)
    except Exception:
        pass


def series_in_progress(state):
    story = state.get("story")
    return bool(story) and (bool(state.get("job")) or len(story.get("summaries", [])) < story_len(story))


def ask_cancel_series(chat, state):
    """يسأل صاحب القناة تأكيد قبل إلغاء المسلسل الحالي."""
    story = state.get("story")
    if not series_in_progress(state):
        tg_send(chat, tr(state, "cs_none"))
        return False
    done, total = len(story.get("summaries", [])), story_len(story)
    tg_send(chat, tr(state, "cs_confirm", title=story["title"], done=done, total=total),
            {"inline_keyboard": [[{"text": tr(state, "cs_yes"), "callback_data": f"cs:yes:{story_slug(story)}"},
                                  {"text": tr(state, "cs_no"), "callback_data": "cs:no"}]]})
    return True


def cancel_current_series(state):
    """يقفل المسلسل الحالي فوراً (حتى لو في نص حلقة) ويمسح ملفاته المؤقتة. يرجّع (العنوان، عدد الحلقات اللي نزلت)."""
    story, job = state.get("story"), state.get("job") or {}
    done = len(story.get("summaries", []))
    for ref in [job.get("audio_ref"), job.get("final_ref")] + list(job.get("seg_refs") or []):
        try:
            delete_blob(ref)
        except Exception:
            pass
    for p in story.get("parts") or []:
        try:
            delete_blob(p["ref"])
        except Exception:
            pass
    state.setdefault("finished", []).append(story["title"])
    state["finished"] = state["finished"][-50:]
    state["story"], state["job"] = None, None
    if done == 0:   # ماتنشرش منه ولا حلقة: مايتحسبش من المسلسلات المسموحة
        state["series_quota"] = int(state.get("series_quota", 0)) + 1
    state["pause_notified"] = True   # هنبعت رسالة الإلغاء بنفسنا
    return story["title"], done


def handle_cancel_series_callback(cq, state):
    global _wake
    parts = cq.get("data", "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    chat, mid = cq["message"]["chat"]["id"], cq["message"]["message_id"]

    def answer(text):
        tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"], "text": text}, retries=1)

    if action == "ask":
        answer(tr(state, "cs_sure") if series_in_progress(state) else tr(state, "cs_norun"))
        ask_cancel_series(chat, state)
    elif action == "no":
        answer(tr(state, "cs_continue"))
        _strip_buttons(chat, mid)
    elif action == "yes":
        story = state.get("story")
        if not series_in_progress(state) or story_slug(story) != (parts[2] if len(parts) > 2 else ""):
            answer(tr(state, "stale"))
            _strip_buttons(chat, mid)
            return
        title, done = cancel_current_series(state)
        save_state(state)
        _wake = True
        answer(tr(state, "cs_cancelled"))
        _strip_buttons(chat, mid)
        quota = int(state.get("series_quota", 0))
        nxt = tr(state, "cs_next_yes", q=quota) if quota > 0 else tr(state, "cs_next_no")
        tg_send(chat, tr(state, "cs_done_msg", title=title, done=done, nxt=nxt), panel_keyboard(state))
    else:
        answer("؟")


def handle_approval_callback(cq, state):
    """زراير موافق / عدّل / ارفض بتاعة السيناريو."""
    global _wake
    job = state.get("job") or {}
    parts = cq.get("data", "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    rev = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else -1
    chat, mid = cq["message"]["chat"]["id"], cq["message"]["message_id"]

    def answer(text):
        tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"], "text": text}, retries=1)

    if job.get("stage") not in WAITING_STAGES or job.get("rev") != rev:
        answer(tr(state, "stale"))
        _strip_buttons(chat, mid)
        return
    title = (state.get("story") or {}).get("title", "")
    if action == "yes":
        state["job"] = {"stage": "sprites", "sprite_i": 0}
        save_state(state)
        _wake = True
        answer(tr(state, "ap_ans_ok"))
        _strip_buttons(chat, mid)
        tg_send(chat, tr(state, "ap_approved", title=title))
    elif action == "edit":
        state["job"] = {"stage": "await_feedback", "mode": "edit", "rev": rev, "sent_at": job.get("sent_at", time.time())}
        save_state(state)
        answer(tr(state, "ap_ans_notes"))
        tg_send(chat, tr(state, "ap_edit_msg"))
    elif action == "no":
        state["job"] = {"stage": "await_feedback", "mode": "reject", "rev": rev, "sent_at": job.get("sent_at", time.time())}
        save_state(state)
        answer(tr(state, "ap_ans_reason"))
        _strip_buttons(chat, mid)
        tg_send(chat, tr(state, "ap_reject_msg"))
    else:
        answer("؟")


def handle_feedback_text(chat, text, state):
    """رسالة عادية من صاحب القناة: ملاحظات على السيناريو."""
    global _wake
    job = state.get("job") or {}
    if job.get("stage") not in WAITING_STAGES:
        return
    mode = job.get("mode") if job["stage"] == "await_feedback" else "edit"
    skip = text.split("@")[0].strip() == "/skip"
    if skip and mode != "reject":
        tg_send(chat, tr(state, "fb_skip_only"))
        return
    if mode == "reject":
        state["series_quota"] = int(state.get("series_quota", 0)) + 1   # المسلسل المرفوض مايتحسبش
        state["job"] = {"stage": "new_story", "owner_note": "" if skip else text}
        reply = tr(state, "fb_reject_plain" if skip else "fb_reject_note")
    else:
        state["job"] = {"stage": "revise_story", "feedback": text, "rev": job.get("rev", 1)}
        reply = tr(state, "fb_edit")
    save_state(state)
    _wake = True
    tg_send(chat, reply)


_busy = False          # true وقت ما خطوة طويلة شغالة في عملية تانية
_deferred = []         # تحديثات بتتنفذ أول ما الخطوة تخلص (عشان مانكتبش على الحالة وهي بتتغير)
_abort_step = False    # المستخدم أكد إلغاء المسلسل: نوقف الخطوة الشغالة


def peek_state():
    """الحالة من الملف المحلي (سريع ومن غير اتصال بتليجرام)."""
    try:
        with open(LOCAL_STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return load_state()


def _quick_answer(cq, text):
    tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"], "text": text}, retries=1)


def _defer_update(u):
    """وقت ما خطوة شغالة: بيرد فوراً. العرض بس (/start و/panel وتحديث الحالة) بيتنفذ على طول،
    والباقي بيتسجل وبيتنفذ أول ما الخطوة تخلص. يرجّع False لو التحديث يتعالج عادي."""
    global _abort_step
    msg, cq = u.get("message"), u.get("callback_query")
    state = peek_state()
    admin = admin_of(state)
    if msg:
        uid, chat = str(msg["from"]["id"]), msg["chat"]["id"]
        cmd = (msg.get("text") or "").split("@")[0].strip()
        if uid != admin or not (msg.get("text") or "").strip():
            return False                                   # غير صاحب البوت: الرد العادي
        if cmd in ("/start", "/panel", "/status") and state.get("admin_chat") == chat:
            tg_send(chat, status_text(state), panel_keyboard(state))
            return True
        if cmd == "/cancelseries":
            return False                                   # بيسأل تأكيد بس
        _deferred.append(u)
        tg_send(chat, tr(state, "busy"))
        return True
    if cq:
        data = cq.get("data", "")
        if str(cq["from"]["id"]) != admin:
            return False
        if data in ("status", "cs:ask", "cs:no", "vd:ask"):
            return False                                   # عرض بس
        try:
            if data.startswith("cs:yes"):
                _abort_step = True
                _deferred.insert(0, u)
                _quick_answer(cq, tr(state, "busy_cancel"))
            else:
                _deferred.append(u)
                _quick_answer(cq, tr(state, "busy"))
        except Exception as e:
            print("  تعذر الرد على الزرار:", e)
        return True
    return False


def handle_update(u):
    global _wake
    if _busy and _defer_update(u):
        return
    msg, cq = u.get("message"), u.get("callback_query")
    cmd = (msg.get("text") or "").split("@")[0].strip() if msg else ""
    text = (msg.get("text") or "").strip() if msg else ""
    if msg and cmd == "/cancel":
        uid, chat = str(msg["from"]["id"]), msg["chat"]["id"]
        state = load_state()
        if uid != admin_of(state):
            tg_send(chat, tr(state, "owner"))
            return
        state["series_quota"], state["pause_notified"] = 0, False
        save_state(state)
        _wake = True
        tg_send(chat, status_text(state, tr(state, "cancel_all_hdr")), panel_keyboard(state))
    elif msg and cmd == "/cancelseries":
        state = load_state()
        if str(msg["from"]["id"]) != admin_of(state):
            tg_send(msg["chat"]["id"], tr(state, "owner"))
            return
        ask_cancel_series(msg["chat"]["id"], state)
    elif msg and cmd == "/storylang":
        state = load_state()
        if str(msg["from"]["id"]) != admin_of(state):
            tg_send(msg["chat"]["id"], tr(state, "owner"))
            return
        toggle_story_lang(state)
        tg_send(msg["chat"]["id"], status_text(state, tr(state, "slang_done", cur=slang_label(state))),
                panel_keyboard(state))
    elif msg and cmd == "/lang":
        state = load_state()
        if str(msg["from"]["id"]) != admin_of(state):
            tg_send(msg["chat"]["id"], tr(state, "owner"))
            return
        toggle_lang(state)
        tg_send(msg["chat"]["id"], status_text(state, tr(state, "lang_done")), panel_keyboard(state))
    elif msg and cmd in ("/start", "/panel", "/status"):
        uid, chat = str(msg["from"]["id"]), msg["chat"]["id"]
        state = load_state()
        if not admin_of(state):
            state["admin_id"] = uid
            tg_send(chat, tr(state, "now_owner"))
        if uid != admin_of(state):
            tg_send(chat, tr(state, "owner"))
            return
        if state.get("admin_chat") != chat or state.get("admin_id") != uid:
            state["admin_chat"], state["admin_id"] = chat, uid
            save_state(state)
        tg_send(chat, status_text(state), panel_keyboard(state))
    elif msg and text and (not text.startswith("/") or cmd == "/skip"):
        # رسالة عادية: لو البوت مستني ملاحظاتك على السيناريو بتتاخد كملاحظات، غير كده بتتجاهل
        state = load_state()
        if str(msg["from"]["id"]) != admin_of(state):
            return
        if state.get("await_duration"):
            handle_duration_text(msg["chat"]["id"], text, state)
            return
        handle_feedback_text(msg["chat"]["id"], text, state)
    elif cq:
        uid, data = str(cq["from"]["id"]), cq.get("data", "")
        state = load_state()
        if uid != admin_of(state):
            tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"], "text": tr(state, "denied")}, retries=1)
            return
        if data.startswith("ap:"):
            handle_approval_callback(cq, state)
            return
        if data.startswith("cs:"):
            handle_cancel_series_callback(cq, state)
            return
        if data.startswith("vm:"):
            handle_video_mode_callback(cq, state)
            return
        if data.startswith("vd:"):
            handle_duration_callback(cq, state)
            return
        if data == "slang:toggle":
            toggle_story_lang(state)
            tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"],
                                                 "text": tr(state, "slang_done", cur=slang_label(state))}, retries=1)
            try:
                tg_post("editMessageText", data={
                    "chat_id": cq["message"]["chat"]["id"], "message_id": cq["message"]["message_id"],
                    "text": status_text(state), "reply_markup": json.dumps(panel_keyboard(state))}, retries=1)
            except Exception:
                pass
            return
        if data == "lang:toggle":
            toggle_lang(state)
            tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"], "text": tr(state, "lang_done")}, retries=1)
            try:
                tg_post("editMessageText", data={
                    "chat_id": cq["message"]["chat"]["id"], "message_id": cq["message"]["message_id"],
                    "text": status_text(state), "reply_markup": json.dumps(panel_keyboard(state))}, retries=1)
            except Exception:
                pass
            return
        quota, note = int(state.get("series_quota", 0)), tr(state, "n_updated")
        if data == "more":
            quota += 1
            note = tr(state, "n_more", q=quota)
        elif data.startswith("count:"):
            quota = int(data.split(":")[1])
            note = tr(state, "n_count", q=quota)
        elif data == "less":
            quota = max(0, quota - 1)
            note = tr(state, "n_less", q=quota)
        elif data == "stop":
            quota = 0
            note = tr(state, "n_stop")
        if data != "status":
            state["series_quota"], state["pause_notified"] = quota, False
            save_state(state)
            _wake = True
        tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"], "text": note}, retries=1)
        try:
            tg_post("editMessageText", data={
                "chat_id": cq["message"]["chat"]["id"], "message_id": cq["message"]["message_id"],
                "text": status_text(state), "reply_markup": json.dumps(panel_keyboard(state))}, retries=1)
        except Exception:
            pass   # الرسالة زي ما هي من غير تغيير


def poll_updates(timeout):
    """بيشوف لو حد داس زرار أو بعت أمر."""
    global _update_offset
    params = {"timeout": int(timeout), "allowed_updates": json.dumps(["message", "callback_query"])}
    if _update_offset:
        params["offset"] = _update_offset
    try:
        r = requests.get(f"{API}/getUpdates", params=params, timeout=timeout + 20)
        if r.status_code == 409:
            print("⚠️ في نسخة تانية من البوت شغالة بنفس التوكن، أو فيه webhook. الزراير مش هتشتغل.")
            time.sleep(max(5, timeout))
            return
        r.raise_for_status()
        updates = r.json().get("result", [])
    except Exception as e:
        print("  تعذر قراية رسايل تليجرام:", e)
        time.sleep(min(10, max(1, timeout)))
        return
    for u in updates:
        _update_offset = u["update_id"] + 1
        try:
            handle_update(u)
        except Exception:
            traceback.print_exc()


def wait_and_poll(seconds):
    """بيستنى، وفي نفس الوقت بيرد على الزراير. بيصحى بدري لو الأوامر اتغيرت."""
    global _wake
    _wake = False
    end = time.time() + seconds
    while not _wake:
        left = end - time.time()
        if left <= 0:
            return
        if left < 1:
            time.sleep(left)
            return
        poll_updates(min(50, left))


def notify_pause(state):
    if state.get("pause_notified"):
        return
    chat = state.get("admin_chat")
    if chat:
        try:
            tg_send(chat, status_text(state, tr(state, "series_done")),
                    panel_keyboard(state))
        except Exception as e:
            print("تعذر إرسال لوحة التحكم:", e)
    print("⏸ البوت واقف ومستني زرار. ابعت /start للبوت في الخاص لو لوحة التحكم مش عندك.")
    state["pause_notified"] = True
    save_state(state)


def remind_approval(state, job):
    """لو السيناريو مستني ردك بقاله 6 ساعات، تذكير واحد بس."""
    if job.get("stage") != "await_approval" or job.get("reminded"):
        return
    if time.time() - job.get("sent_at", time.time()) < 6 * 3600:
        return
    notify_admin(state, tr(state, "remind", title=(state.get("story") or {}).get("title", "")),
                 approval_keyboard(job.get("rev", 1), lang_of(state)))
    job["reminded"] = True
    state["job"] = job
    save_state(state)


_low_mem = False      # بعد ما السيرفر يقتل خطوة عشان الرامات، الخطوات الجاية بتشتغل بإعدادات أخف
_ok_streak = 0


def run_step_process():
    """يشغّل خطوة واحدة في عملية بايثون جديدة، ويرجّع كود الخروج. الخطوة اللي تعدي STEP_TIMEOUT_MIN بتتقتل."""
    global _busy, _abort_step, _low_mem, _ok_streak
    _busy, _abort_step, aborted, timed_out = True, False, False, False
    env = dict(os.environ)
    env.setdefault("MALLOC_ARENA_MAX", "2")        # glibc بيحجز رامات أقل مع العمليات اللي فيها threads كتير
    if _low_mem:
        env["RENDER_SCALE"] = "0.5"
        env["CAM_BG_SCALE"] = "0.6"
        print("⚙️ وضع الرامات المنخفضة (RENDER_SCALE=0.5) لحد ما الخطوات تنجح كام مرة ورا بعض")
    started = time.time()
    proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--step"], env=env)
    try:
        while proc.poll() is None:
            poll_updates(2)                      # بيرد على رسايلك وهو شغال
            if _abort_step:
                print("🛑 إلغاء المسلسل: بوقف الخطوة الشغالة")
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                aborted = True
                break
            if STEP_TIMEOUT_MIN > 0 and time.time() - started > STEP_TIMEOUT_MIN * 60:
                print(f"⏱ الخطوة عدّت {STEP_TIMEOUT_MIN:g} دقيقة ومخلصتش - بوقفها وهتتعاد")
                proc.kill()
                proc.wait()
                timed_out = True
                break
    finally:
        _busy = False
        if proc.poll() is None:
            proc.kill()
    pending = list(_deferred)
    _deferred.clear()
    for u in pending:                            # الطلبات اللي اتسجلت وقت الخطوة
        try:
            handle_update(u)
        except Exception:
            traceback.print_exc()
    if aborted:
        return 0
    rc = 124 if timed_out else proc.returncode
    if rc in (-9, 137):
        print("⚠️ السيرفر قتل الخطوة دي عشان الرامات خلصت")
        if LOW_MEM_AFTER_OOM and not _low_mem:
            _low_mem = True
            print("   هجرّب المرة الجاية بإعدادات أخف")
    elif rc != 0:
        print(f"⚠️ الخطوة فشلت (code {rc})")
    if rc == 0:
        _ok_streak += 1
        if _low_mem and _ok_streak >= 15:
            _low_mem, _ok_streak = False, 0
    else:
        _ok_streak = 0
    return rc


def prefer_victim():
    """في عملية الخطوة بس: لو السيرفر عايز يقتل حاجة عشان الرامات، يقتلها هي مش البوت الرئيسي (اللي بيرد على الزراير)."""
    try:
        os.nice(10)
    except Exception:
        pass
    try:
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("500")
    except Exception:
        pass


def main():
    if "--step" in sys.argv:
        prefer_victim()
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
    print(f"البوت شغال - حلقة كل {POST_EVERY_HOURS:g} ساعة. ابعت /start للبوت في الخاص عشان لوحة التحكم.")
    fails = 0
    while True:
        try:
            state = load_state()
            if process_yt_queue(state):        # رفع حلقة مستنية على يوتيوب لو ينفع
                continue
            # لو في طابور يوتيوب، نصحى بدري عشان نرفع أول ما ينفع
            max_wait = 3600
            if yt_enabled() and state.get("yt_queue"):
                max_wait = min(3600, max(30, yt_next_upload_at(state) - time.time() + 5))
            if needs_new_story(state) and int(state.get("series_quota", 0)) <= 0:
                notify_pause(state)
                wait_and_poll(max_wait)
                continue
            job = state.get("job")
            if job and job.get("stage") in WAITING_STAGES:
                remind_approval(state, job)
                wait_and_poll(min(300, max_wait))   # بيصحى فوراً أول ما تدوس زرار أو تبعت ملاحظات
                continue
            if not state.get("job"):
                if yt_enabled() and len(state.get("yt_queue", [])) >= yt_queue_limit(state):
                    print(f"طابور يوتيوب فيه {len(state['yt_queue'])} حلقات - هستنى قبل ما أعمل حلقات جديدة")
                    wait_and_poll(600)
                    continue
                wait = state.get("last_post", 0) + interval - time.time()
                if wait > 0:
                    print(f"الحلقة الجاية بعد {wait / 60:.0f} دقيقة")
                    wait_and_poll(min(wait, max_wait))
                    continue
        except Exception:
            traceback.print_exc()
            time.sleep(60)
            continue
        del state
        rc = run_step_process()
        poll_updates(1)   # نرد على الزراير بين الخطوات
        if rc == 0:
            fails = 0
            continue
        fails += 1
        if fails >= 3:
            print(f"فشلت 3 مرات ورا بعض - هستنى {RETRY_AFTER_ERROR_MIN:g} دقيقة")
            wait_and_poll(RETRY_AFTER_ERROR_MIN * 60)
            fails = 0
        else:
            wait_and_poll(30)


if __name__ == "__main__":
    main()
