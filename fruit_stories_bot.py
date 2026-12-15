"""
بوت مسلسل الفواكه الدرامي - كل قصة 10 حلقات، وكل حلقة شورت من 30 لـ 40 ثانية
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

التشغيل:
  البوت بيفضل شغال على طول، وبينزل حلقة كل POST_EVERY_HOURS ساعة (افتراضي 6).
  RUN_ONCE=1 = حلقة واحدة وبعدين يقفل.

اللغة:
  STORY_LANG=en (الافتراضي) = الحلقات بالإنجليزي للجمهور الغربي: القصة والحوار والأصوات والكتابة على الفيديو والصورة المصغرة وعنوان يوتيوب.
  STORY_LANG=ar = عربي مصري زي الأول. التغيير بيشتغل على أول مسلسل جديد، والمسلسل اللي شغال بيكمّل بلغته.
  (رسايل لوحة التحكم والسيناريو اللي بتوصلك في الخاص بتفضل عربي في الحالتين.)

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

RUN_ONCE = os.getenv("RUN_ONCE", "0") == "1"
# 1 = السيناريو يتبعتلك وانت توافق/تعدّل/ترفض قبل ما البوت يشتغل عليه. (في RUN_ONCE مفيش موافقة لأن مفيش تفاعل)
APPROVAL_ENABLED = os.getenv("REQUIRE_APPROVAL", "1") == "1" and not RUN_ONCE
WAITING_STAGES = ("await_approval", "await_feedback")
# نسخة مكتبة الخلفيات. تغييرها بيخلي البوت يرسم خلفيات جديدة (الأرض ظاهرة تحت). سيبها فاضية عشان تفضل على القديم
BG_VERSION = os.getenv("BG_VERSION", "v2").strip()
# الآيدي بتاعك على تليجرام (اختياري). لو فاضي، أول واحد يبعت /start للبوت في الخاص بيبقى صاحبه
ADMIN_ID = os.getenv("ADMIN_ID", "").strip()
# لغة المسلسلات الجديدة: "en" = إنجليزي للجمهور الغربي (الافتراضي) | "ar" = عربي مصري زي الأول
# كل مسلسل بيفضل بلغته اللي اتكتب بيها لحد ما يخلص، والتغيير بيشتغل على أول مسلسل جديد
STORY_LANG = os.getenv("STORY_LANG", "en").strip().lower()
if STORY_LANG not in ("en", "ar"):
    STORY_LANG = "en"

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
# عدد حلقات كل مسلسل بيتختار عشوائي في المدى ده
MIN_EPISODES = int(os.getenv("MIN_EPISODES", "5"))
MAX_EPISODES = int(os.getenv("MAX_EPISODES", "7"))

# مدة الحلقة لازم تبقى بين 30 و 40 ثانية (إيقاع سريع يخلي المشاهد يكمّل للآخر). بنستهدف 32-38 عشان نسيب هامش أمان
MIN_SECONDS, MAX_SECONDS = 30.0, 40.0
TARGET_MIN, TARGET_MAX = 32.0, 38.0
SCENE_PAUSE = 0.12       # سكتة قصيرة جداً بعد كل جملة (مونتاج سريع)
MAX_PAUSE = 0.5          # أقصى سكتة بعد الجملة لما الحلقة تطلع قصيرة شوية
DEFAULT_WPS = 2.2        # تقدير مبدئي للكلمات في الثانية، وبيتظبط من الأصوات الحقيقية
MAX_ATTEMPTS = 3
FPS = int(os.getenv("FPS", "24"))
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
API = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
FFMPEG = None

# ===================== اللغة (STORY_LANG) =====================
NARRATOR_NAMES = {"ar": "الراوي", "en": "Narrator"}
WPS_BY_LANG = {"ar": 2.2, "en": 2.7}   # تقدير مبدئي للكلمات في الثانية، وبيتظبط من الأصوات الحقيقية
LANG = STORY_LANG


def apply_lang(lang):
    """بتظبط اللغة الشغالة (اسم الراوي وسرعة الكلام التقديرية). كل مسلسل بيفضل بلغته اللي اتكتب بيها."""
    global LANG, NARRATOR, DEFAULT_WPS
    LANG = lang if lang in NARRATOR_NAMES else "ar"
    NARRATOR = NARRATOR_NAMES[LANG]
    DEFAULT_WPS = float(os.getenv("DEFAULT_WPS", WPS_BY_LANG[LANG]))


def L(ar_text, en_text):
    """بيرجّع النص العربي أو الإنجليزي حسب لغة المسلسل الشغال."""
    return en_text if LANG == "en" else ar_text


apply_lang(STORY_LANG)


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
انت كاتب مسلسلات مصري محترف. بنكتب مسلسل فواكه من {n_total} حلقات بالعامية المصرية، وكل حلقة شورت من {min_sec} لـ {max_sec} ثانية بس.
المشاهد على الموبايل بيقرر في أول 3 ثواني يكمّل ولا يقلب، فكل جملة لازم تشده.

بيانات المسلسل:
{bible}

السر الكبير (للكاتب بس، ماتكشفوش قبل الحلقة {reveal}): {secret}

خطة المسلسل كله:
{plan}

اللي حصل فعلاً في الحلقات اللي فاتت:
{previous}

اكتب الحلقة رقم {n} من {n_total}. المفروض يحصل فيها: {beat}
(تقدر تزوّد التوتر أو تضيف تفصيلة مفاجئة، بس من غير ما تناقض اللي فات أو تبوّظ الخطة.)

الأماكن المتاحة (location هو رقم المكان): {locations}

قواعد الشد:
- {opening}
- الحلقة حوار سريع بين الشخصيات. الراوي يتكلم مرة واحدة بس، في آخر مشهد، ومايحكيش حاجة الشخصيات تقدر تقولها.
- ممنوع تماماً أي وصف للجو أو المكان أو الوقت (زي "السوق قفل" أو "العاصفة بره" أو "الليل نزل"): الشخصيات تتكلم في قلب الحدث على طول، والمكان بيظهر في الصورة.
- من غير مشاهد هادية أو تمهيد في النص: كل جملة تحمل توتر أو مفاجأة أو إفيه، ومفيش جملة بتشرح اللي المشاهد شافه.
- كل مشهد لازم يحرّك الأحداث: اتهام، كدبة، كشف، تهديد، اعتراف، قرار، خناقة. ممنوع مشاهد ترحيب أو كلام عام.
- فيه مفاجأة واحدة على الأقل في نص الحلقة، غير اللي في آخرها.
- الجمل قصيرة وحادة وفيها مشاعر حقيقية، بلهجة مصرية طبيعية زي الناس بتتكلم.
- كل شخصية تتكلم بأسلوبها (speech_style) ومفردات تناسب سنها وطباعها، بحيث المشاهد يعرف مين بيتكلم من كلامه لوحده.
- ممنوع: الحكم والمواعظ، "يا ترى إيه اللي هيحصل"، إن الشخصية تشرح مشاعرها بكلام كبير.
- الشخصية اللي comic فيها true لازم يبقى ليها مشهد على الأقل في الحلقة بإفيه أو موقف مضحك خفيف (حتى لو الحلقة متوترة)، من غير ما يبوّظ الأحداث.
- ممنوع تماماً: سب الدين، سب الدهر أو الزمن أو الدنيا (زي "نهار أسود"، "يوم أسود"، "الزمن الكلب")، الدعاء باللعن أو الخراب ("يلعن"، "يخرب بيتك")، وأي شتيمة.
- {ending}
- لازم تلتزم باللي حصل قبل كده (أسماء، أسرار، علاقات).
- من 5 لـ 7 مشاهد، كل مشهد جملة واحدة قصيرة (من 4 لـ 9 كلمات بالكتير) بمتكلم واحد، ومجموع الكلمات كلها بين {min_words} و {max_words} كلمة (مهم جداً: الحلقة لازم تبقى بين {min_sec} و {max_sec} ثانية).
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
  اختار المؤثر اللي يطابق اللي بيحصل في الجملة نفسها، واستخدمه من 3 لـ 5 مشاهد في الحلقة والباقي none (أصوات المكان بتتحط لوحدها).
  ولو fx فيه صوت أو نور لازم الجملة تكون راكبة عليه. نوّع المؤثرات ومتكررش نفس المؤثر أكتر من مرتين في الحلقة.
- props: حاجة واحدة بس من القايمة دي، ولازم تطابق بالظبط الحاجة اللي الجملة بتتكلم عنها في اللحظة دي (مثلاً علبة مانجو = box، عصير = juice،
  تورتة بس لو الكلام عن تورتة أو عيد ميلاد). لو مفيش حاجة في القايمة بتطابق الكلام، سيبها [] ومتحطش أقرب حاجة وخلاص. (اكتب الـ key بس): {props}

رجّع JSON بس:
{{"episode_title": "عنوان قصير يشد ومايحرقش المفاجأة",
  "thumb_text": "من 2 لـ 4 كلمات بس تتكتب بخط كبير على الصورة المصغرة: سؤال أو جملة صادمة تخلي المشاهد يدوس (من غير حرق المفاجأة)، زي: مين فتح التلاجة؟",
  "scenes": [{{"speaker": "الاسم", "text": "الجملة", "location": 0, "emotion": "normal", "fx": "none", "present": ["الاسم"], "props": []}}],
  "summary": "ملخص 2 لـ 3 جمل بالأحداث والأسرار اللي اتكشفت والمفاجأة اللي الحلقة خلصت بيها (للذاكرة)"}}
"""


# ===================== النسخة الإنجليزية (STORY_LANG=en): برومبتات وقوايم للجمهور الغربي =====================
STORY_PROMPT_EN = """
You are a professional writer of binge-worthy animated shorts, and your job is to make sure nobody can stop watching.
Write a short series of {n} episodes in natural, modern American English. The characters are talking fruits and vegetables.
The audience is a Western (mostly US/UK) social-media crowd watching on their phones, so the humor, pacing and references must feel familiar to them.
Family-friendly for all ages: no profanity, no politics, no religion, no gore. The thrill comes from secrets, betrayal and surprises.
Genre of this series: {genre}
The story must start from this event: {hook}
The hero can NOT be one of these fruits (they were heroes before): {avoid_heroes}
{owner_notes}

Series that were already made. Do NOT repeat the idea, the secret or the plot shape of any of them,
even if you change the names, the fruits or the setting. We want a genuinely new idea:
{used}

Before writing: think of 3 completely different ideas (mystery, family drama, competition, adventure, light crime...)
and pick the strongest and most surprising one. Return only the chosen idea.

The series must have:
- A hero with a clear goal they truly need, and something big to lose if they fail (home, love, reputation, a sibling...).
- A strong rival or obstacle standing in the way.
- A big secret (central_secret) that the viewer doesn't learn until episode {reveal}, with small hints from the first episodes.
- A character the viewer will suspect for the wrong reasons, and a character who seems nice but is hiding something.
- Concrete events: someone disappears, an anonymous note, something stolen, a will, a contest, an old photo, a scandal... not vague feelings.
- These turning points, in this order:
{schedule}
- Every item in outline: exactly what happens in the episode, then " | ENDING: " and the cliffhanger it closes on.

4 to 5 characters only (not counting the narrator), never fewer than 4. The narrator is also a wise fruit character with a look.
At least one main comic character (comic: true): quick-witted, drops funny lines and awkward moments even in tense scenes, and has a real role in the plot,
not just clowning around (they can be the one who uncovers something or helps the hero). More than one comic character is fine.
Strictly forbidden in any dialogue: profanity or insults of any kind, swearing by or mocking religion, and curses ("damn", "go to hell", "oh my god", "OMG"...).
Humor must come from situations, comparisons and light banter.
For each character:
- Vary the cast: different ages (at least one child or one elder), boys and girls, and each one with a different personality and way of talking.
  No two characters of the same fruit kind in the series, and no two with similar personalities.
- name: a short, catchy, fun English name that is easy to read aloud (a first name, optionally with a fruity pun, like "Penny Pear" or "Max Mango"). Unique within the series.
- fruit: its kind in English, exactly one of: {fruit_kinds}.
- color: body color as a hex code (example "#e63946").
- look: the character's outfit and accessory in English, 6 to 12 words, fitting their role and personality
  (example: "wearing a detective hat and a brown trench coat" or "wearing a chef apron and a tall white hat").
  No famous character names and no writing on the clothes.
- speech_style: how they talk, in one short sentence that sets them apart from the others
  (example: "talks fast and calls everyone pal" or "calm, every line hides a hint").
- age: child, teen, adult or elder.
- Fixed rule (very important): any female character whose age is teen, adult or elder must wear a neat hijab (covering all hair and neck)
  and long, loose, modest clothes with long sleeves covering arms and legs. Her look must say so clearly
  (example: "wearing a pastel hijab and a long loose dress with long sleeves"). Never describe her hair or any short or tight clothing.
  Girls who are children (child) wear normal age-appropriate clothes.
- secret: this character's secret or what they are hiding ("" if none).

Locations: choose 3 to 6 places for the events from this list only (write the key exactly as it is):
{location_keys}

Return JSON only, in this shape:
{{"title": "a catchy series title", "hashtags": "#cartoon #animation #mystery (5 to 6 English hashtags popular with the Shorts audience)",
  "logline": "one sentence: who the hero is, what they want, and what stands in their way",
  "hero_fruit": "the hero's fruit kind in English",
  "central_secret": "the big secret in full detail (for the writer only)",
  "narrator_character": {{"fruit": "pear", "color": "#...", "gender": "male or female", "age": "elder"}},
  "characters": [{{"name": "Name", "fruit": "...", "color": "#...",
                   "gender": "male or female", "age": "child or teen or adult or elder",
                   "role": "their role in the story", "personality": "their traits", "secret": "...", "comic": false,
                   "look": "wearing ...", "speech_style": "..."}}],
  "locations": ["kitchen", "garden", "market"],
  "outline": ["Episode 1 events | ENDING: ...", "... up to episode {n}"]}}
"""

REVISE_PROMPT_EN = """
You are a professional writer of binge-worthy animated shorts. This is a fruit-character series script you wrote, and the channel owner reviewed it and wants changes.

Current script:
{current}

The channel owner's notes (follow them to the letter):
{feedback}

Revision rules:
- Change only what is needed to apply the notes and leave the rest as it is.
- If you change a secret, a character or an event, update every episode it affects so there are no contradictions between episodes.
- Natural modern American English, family-friendly, no profanity, no politics, no religion, no gore.
- 4 to 5 characters only (not counting the narrator), never fewer than 4, varied in age, gender and personality, and no two of the same fruit.
- At least one main comic character (comic: true) must stay in the cast: quick-witted and dropping jokes. More than one is fine. Keep this even if the notes ask otherwise.
- No insults, no swearing by or mocking religion, no curses ("damn", "go to hell", "oh my god"...) and no profanity. fruit must be exactly one of: {fruits}.
- Every character has a look (outfit in English, 6 to 12 words) and a speech_style (how they talk). If you change a character's role, update their look and speech with it.
  Names stay short, catchy and easy to read aloud.
- Fixed rule (very important): any female character whose age is teen, adult or elder must wear a neat hijab (covering all hair and neck)
  and long, loose, modest clothes with long sleeves covering arms and legs. Her look must say so clearly
  (example: "wearing a pastel hijab and a long loose dress with long sleeves"). Never describe her hair or any short or tight clothing.
  Girls who are children (child) wear normal age-appropriate clothes.
- Locations from this list only (write the key): {location_keys}
- The number of episodes is {n} unless the notes ask for a different number (3 to 10). Every outline item: the events, then " | ENDING: " and the cliffhanger.

Return the FULL JSON (not only what changed), in exactly this shape:
{{"title": "...", "hashtags": "#...", "logline": "...", "hero_fruit": "...", "central_secret": "...",
  "narrator_character": {{"fruit": "pear", "color": "#...", "gender": "male", "age": "elder"}},
  "characters": [{{"name": "...", "fruit": "...", "color": "#...", "gender": "male or female",
                   "age": "child or teen or adult or elder", "role": "...", "personality": "...", "secret": "...", "comic": false,
                   "look": "wearing ...", "speech_style": "..."}}],
  "locations": ["kitchen"],
  "outline": ["Episode 1 events | ENDING: ...", "..."]}}
"""

EPISODE_PROMPT_EN = """
You are a professional writer of binge-worthy animated shorts. We are writing a fruit-character series of {n_total} episodes in natural, modern American English, and every episode is a vertical short of only {min_sec} to {max_sec} seconds.
Phone viewers decide in the first 3 seconds whether to stay or swipe, so every single line must hook them.

Series info:
{bible}

The big secret (for the writer only, do not reveal it before episode {reveal}): {secret}

Plan for the whole series:
{plan}

What actually happened in the previous episodes:
{previous}

Write episode {n} of {n_total}. What should happen in it: {beat}
(You can raise the tension or add a surprising detail, but never contradict what came before or break the plan.)

Available locations (location is the place number): {locations}

Hook rules:
- {opening}
- The episode is fast dialogue between the characters. The narrator speaks only once, in the last scene, and never says anything the characters could say.
- Absolutely no description of weather, place or time (like "the market closed", "the storm outside" or "night fell"): characters talk right in the middle of the action, and the place shows in the picture.
- No quiet scenes or setup in the script: every line carries tension, a surprise or a joke, and no line explains what the viewer just saw.
- Every scene must move the plot: an accusation, a lie, a reveal, a threat, a confession, a decision, a fight. No greetings or small talk.
- At least one surprise in the middle of the episode, besides the one at the end.
- Short, sharp lines with real emotion, in natural everyday American English, the way people really talk (contractions, banter). Witty and quotable.
- Each character speaks in their own style (speech_style) with vocabulary that fits their age and personality, so the viewer can tell who is talking from the words alone.
- No proverbs or moral lectures, no "I wonder what will happen next", and no characters explaining their feelings in big speeches.
- A character with comic: true must have at least one scene in the episode with a joke or a light funny moment (even in a tense episode), without hurting the plot.
- Absolutely forbidden: profanity or insults of any kind, swearing by or mocking religion, and curses ("damn", "go to hell", "oh my god", "OMG", "for God's sake"...).
- {ending}
- Stay consistent with what happened before (names, secrets, relationships).
- 6 to 9 scenes, each scene a single short line (6 to 13 words) from one speaker, and the total across all scenes must be between {min_words} and {max_words} words (very important: the episode must run between {min_sec} and {max_sec} seconds).
- speaker must be exactly a character's name from the list, or "{narrator}".
- emotion for each scene is one of: normal, angry, sad, scared, excited, whisper, shocked.
- present: the names of the characters visible on screen in that scene (1 to 3 at most, including the speaker): add whoever is standing with them, listening, or being talked about while in the place.
  Keep the same characters in scenes at the same location. If the narrator is the speaker, write [].
- fx: a cinematic effect for the scene (sound + visuals) so the viewer feels inside the action, one of: none,
  lights_off (the lights cut out), flicker (the lights flicker), thunder, heartbeat (heartbeat during tension),
  spotlight (a secret or a confession), suspense, flashback (someone remembers the past), knock (a knock at the door), ring (a phone ringing),
  magic (joy or a lovely surprise), door_creak (a door creaks open and someone walks in), footsteps (someone getting closer),
  glass_break, sting (a shock or sudden reveal with a music hit and a zoom), record_scratch (an awkward or funny moment where everyone freezes),
  photo (a camera flash), alarm (red alert), candle (warm candlelit mood for a quiet confession), rain, fog (mysterious fog),
  faint (a character gets dizzy or is about to faint), confetti (celebration and congratulations), boing (a comic bounce gag).
  Pick the effect that matches what happens in that exact line, use one in 3 to 5 scenes of the episode and none in the rest (ambient place sounds are added automatically).
  If the fx has a sound or a light change, the line must fit it. Vary the effects and never use the same one more than twice in an episode.
- props: only ONE item from this list, and it must exactly match the thing the line is talking about at that moment (for example a mango box = box, juice = juice,
  a cake only if the talk is about a cake or a birthday). If nothing in the list matches the line, leave [] and do not put the closest thing. (write the key only): {props}

Return JSON only:
{{"episode_title": "a short, punchy title that doesn't spoil the twist",
  "thumb_text": "2 to 4 words only, printed huge on the thumbnail: a shocking question or line that makes viewers tap (no spoilers), like: WHO OPENED THE FRIDGE?",
  "scenes": [{{"speaker": "Name", "text": "the line", "location": 0, "emotion": "normal", "fx": "none", "present": ["Name"], "props": []}}],
  "summary": "a 2 to 3 sentence summary of the events, the secrets revealed and the twist the episode ended on (for memory)"}}
"""

LOCATION_EN = {
    "home": "living room at home", "kitchen": "kitchen", "bedroom": "bedroom", "garden": "garden",
    "market": "market", "school": "school", "street": "neighborhood street", "beach": "beach",
    "farm": "farm field", "shop": "juice shop", "clinic": "clinic", "rooftop": "rooftop at night",
    "fridge": "inside the fridge", "juice_factory": "juice factory", "attic": "attic", "basement": "basement",
    "forest": "forest", "cave": "cave", "river": "riverside", "desert": "desert", "palace": "palace",
    "wedding": "wedding hall", "cafe": "cafe", "train": "train station", "library": "library",
    "hospital": "hospital", "stadium": "stadium", "police": "police station", "storm_night": "stormy night street",
}

PROP_EN = {
    "phone": "phone", "letter": "letter", "key": "key", "chest": "treasure chest", "map": "map",
    "magnifier": "magnifying glass", "trophy": "trophy", "book": "book or notebook", "photo": "photo",
    "cake": "cake (only for a birthday or a celebration)", "crown": "crown", "moneybag": "bag of money",
    "box": "box, carton or package", "juice": "juice carton", "icecream": "ice cream",
}

GENRES_EN = [
    "mystery and solving a puzzle", "family drama and old secrets", "a big competition or contest",
    "adventure and a trip to a faraway place", "comedy of errors with a puzzle inside",
    "light romance, jealousy and misunderstandings", "a fight over an inheritance or the family home",
    "escape and rescue", "a heist and a clever plan to get something back", "two rival shops at war on the same street",
    "identity swap: someone living under a fake identity", "best friends torn apart by a betrayal",
    "an impossible challenge against the clock", "a stranger arrives in town and turns everyone's life upside down",
]
HOOKS_EN = [
    "an anonymous note with no signature", "someone important vanishes overnight", "a strange will is read out",
    "an old photo shows someone who shouldn't be in it", "a contest whose prize would change the winner's life",
    "something priceless is stolen on the night of a big party", "a strange guest knocks on the door at night",
    "an old map found in the attic", "a key that fits no door", "a rumor spreading through the market",
    "a twin nobody knew existed", "a friend who suddenly can't remember anything",
    "the house sale contract got signed and nobody knows who signed it",
    "the fridge is about to be unplugged and everyone has to escape", "the juice factory is looking for new fruit",
    "a false report against the hero", "a storm traps everyone in one place", "a phone falls with secret messages on it",
    "an announcement: a prize for whoever finds something lost", "an engagement called off the day before the wedding",
]

EN_STOP = {"the", "and", "for", "that", "this", "with", "from", "are", "was", "were", "has", "have", "had", "his", "her",
           "its", "their", "they", "them", "who", "what", "when", "where", "into", "over", "after", "before", "but",
           "not", "out", "one", "about", "there", "then", "than", "will", "would", "can", "could", "been", "being",
           "just", "someone", "something"}

FX_WORDS_EN = (   # لو Gemini ماحددش مؤثر، بنستنتجه من كلام المشهد (الإنجليزي)
    ("lights_off", ("lights went out", "lights are out", "power's out", "power is out", "blackout", "pitch dark")),
    ("knock", ("knock", "knocking")),
    ("ring", ("phone is ringing", "phone's ringing", "phone rang", "calling me")),
    ("flashback", ("remember when", "years ago", "long ago")),
    ("thunder", ("thunder", "lightning", "storm")),
    ("spotlight", ("the truth", "i confess", "i did it", "the secret", "i admit")),
    ("door_creak", ("door opened", "door is opening", "door creaks", "door creaked", "walked in on")),
    ("footsteps", ("footsteps", "someone's coming", "someone is coming", "someone's walking")),
    ("glass_break", ("shattered", "glass broke", "smashed", "broken glass", "broke the glass")),
    ("alarm", ("alarm", "siren")),
    ("candle", ("candle",)),
    ("rain", ("rain",)),
    ("fog", ("fog", "mist")),
    ("faint", ("faint", "dizzy")),
    ("photo", ("camera", "flash", "took a photo", "snapped a photo")),
    ("confetti", ("congratulations", "happy birthday", "we won", "we did it", "celebrate", "party")),
)

_BAD_WORDS_EN = re.compile(
    r"\b(fuck\w*|shit\w*|bitch\w*|asshole|bastard|goddamn\w*|god\s+damn\w*|damn\w*|go\s+to\s+hell|piss\w*|wtf|"
    r"jesus\s+christ|oh\s+my\s+god|omg|for\s+god'?s\s+sake)\b", re.I)


def loc_label(key):
    return LOCATION_EN.get(key, key)


def loc_keys_text():
    """قايمة الأماكن اللي بتتبعت لـ Gemini (بالإنجليزي في النسخة الإنجليزي)."""
    return L("، ", ", ").join(f"{k} ({loc_label(k) if LANG == 'en' else v[0]})" for k, v in LOCATION_LIBRARY.items())


def props_text():
    return L("، ", ", ").join(f"{k} ({PROP_EN.get(k, v) if LANG == 'en' else v})" for k, v in PROP_NAMES.items())


def locations_text(story):
    out = []
    for i, l in enumerate(story_locations(story)):
        name = loc_label(l.get("key")) if LANG == "en" else l.get("name", "")
        out.append(f"{i}: {name}")
    return L("، ", ", ").join(out)


def en_opening(n):
    if n == 1:
        return ("The very first scene (from the first second) is a CHARACTER speaking, not the narrator: a shock line or a scary/strange question right in the middle "
                "of the action (4 to 9 words, like \"The fridge just opened by itself... what's moving inside?!\"), with no description of the weather or the place "
                "and no character introductions, then straight into fast dialogue.")
    return ("The very first scene (from the first second) is a CHARACTER speaking, not the narrator: continue straight from the moment the last episode cut off "
            "with a short tense line (4 to 9 words), with no recap and no scenery description, then straight into the action.")


def en_ending(last):
    if last:
        return ("Reveal every secret, stage a confrontation, and close the story with a satisfying ending that has a nice surprising touch. "
                "At the very end the narrator invites viewers to follow the channel for a brand new series.")
    return ("One scene before the end: a surprise from a character (a reveal, a shocking line, someone appearing suddenly, something vanishing) "
            "and the episode cuts off there with no resolution. The last scene is the narrator saying one very short line (about 8 words) "
            "asking viewers to guess what happens next or who the culprit is (like: Who's the traitor? Drop your guess below!), "
            "and inviting them to follow, without spoiling anything.")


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
    plan = {1: [L("حدث صادم من أول ثانية يحط البطل في مشكلة", "a shocking event from the very first second that puts the hero in trouble")]}
    for ep, text in ((2, L("مفاجأة تقلب الموازين", "a twist that flips everything")),
                     (math.ceil(n / 2), L("كشف نص الحقيقة، ويطلع إن اللي كنا فاكرينه غلط", "half the truth comes out and what we believed turns out to be wrong")),
                     (n - 2, L("أسوأ لحظة للبطل: يخسر حاجة مهمة أو حد قريب يخونه", "the hero's lowest point: they lose something important or someone close betrays them")),
                     (n - 1, L("كشف السر الكبير", "the big secret is revealed")),
                     (n, L("مواجهة ونهاية مرضية فيها لمسة مفاجئة", "a final showdown and a satisfying ending with a surprising touch"))):
        ep = min(max(ep, 2), n)
        plan.setdefault(ep, []).append(text)
    return "\n".join(f"  {L('حلقة', 'Episode')} {ep}: {' + '.join(t)}." for ep, t in sorted(plan.items()))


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
            "وبعدين", "هو", "هي", "ان", "او", "لكن", "بس", "كل", "حد", "حاجه", "يعني", "وهو", "وهي"} | EN_STOP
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

    genre = pick_least_recent(L(GENRES, GENRES_EN), [h.get("genre") for h in history])
    hook = pick_least_recent(L(HOOKS, HOOKS_EN), [h.get("hook") for h in history])
    heroes = [h.get("hero") for h in history[-6:] if h.get("hero")]
    used = "\n".join(
        f"- {h['title']}" + (f": {h['logline']}" if h.get("logline") else "")
        + (f" ({L('السر', 'secret')}: {h['secret'][:120]})" if h.get("secret") else "")
        for h in history[-25:]) or L("لا يوجد", "None yet")
    print(f"  نوع المسلسل: {genre} | البداية: {hook}")
    notes = (L(f"ملاحظات صاحب القناة بعد ما رفض فكرة قبل كده (التزم بيها): {owner_note}",
               f"The channel owner's notes after rejecting a previous idea (follow them): {owner_note}") if owner_note else "")

    best, best_score = None, 2.0
    for attempt in range(1, 4):
        story = _write_story(used, genre, hook, L("، ", ", ").join(heroes) or L("مفيش", "none"), owner_notes=notes)
        score = max([similarity(story_fingerprint(story), f"{h.get('title', '')} {h.get('logline', '')} "
                                f"{h.get('secret', '')}") for h in history] +
                    [1.0 if story["title"] in known else 0.0] + [0.0])
        print(f"  فكرة {attempt}: {story['title']} (تشابه مع القديم {score:.0%})")
        if score < best_score:
            best, best_score = story, score
        if score <= SIMILAR_LIMIT:
            break
        used += f"\n- {story['title']}: {story.get('logline', '')} " + L("(اترفضت لأنها شبه القديم)", "(rejected: too similar to an older series)")
    best["genre"], best["hook"] = genre, hook
    best["lang"] = LANG   # المسلسل بيفضل بلغته لحد ما يخلص
    history.append({"title": best["title"], "logline": best.get("logline", ""),
                    "secret": best.get("central_secret", "")[:200], "genre": genre, "hook": hook,
                    "hero": (best.get("hero_fruit") or "").strip().lower()})
    state["history"] = history[-60:]
    return best


def _write_story(used, genre, hook, avoid_heroes, owner_notes=""):
    n_eps = random.randint(MIN_EPISODES, MAX_EPISODES)
    story = ask_json(L(STORY_PROMPT, STORY_PROMPT_EN).format(
        n=n_eps, used=used, genre=genre, hook=hook, avoid_heroes=avoid_heroes, owner_notes=owner_notes,
        fruit_kinds=", ".join(FRUIT_KINDS),
        reveal=n_eps - 1, schedule=twist_schedule(n_eps),
        location_keys=loc_keys_text()))
    return _normalize_story(story, n_eps)


def _normalize_story(story, n_eps):
    """يظبط شكل القصة اللي رجعت من Gemini (للقصة الجديدة وللمعدّلة)."""
    if not story.get("characters") or len(story.get("outline", [])) < n_eps:
        raise ValueError("القصة ناقصة (شخصيات أو حلقات)")
    story["title"] = (story.get("title") or L("مسلسل الفواكه", "Fruit Stories")).strip()
    story["characters"] = [c for c in story["characters"]
                           if isinstance(c, dict) and (c.get("name") or "").strip()]
    for c in story["characters"]:
        c["name"] = c["name"].strip()
        c["comic"] = c.get("comic") is True or str(c.get("comic")).lower() == "true"
    if len(story["characters"]) < MIN_CHARACTERS:
        raise ValueError(f"الشخصيات أقل من {MIN_CHARACTERS}")
    if not any(c["comic"] for c in story["characters"]):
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
    keys = []
    for l in story.get("locations") or []:
        k = (l.get("key") if isinstance(l, dict) else str(l)).strip().lower()
        if k in LOCATION_LIBRARY and k not in keys:
            keys.append(k)
    story["locations"] = [location_from_key(k) for k in (keys[:6] or DEFAULT_LOCATION_KEYS)]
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
    }
    data = ask_json(L(REVISE_PROMPT, REVISE_PROMPT_EN).format(
        current=json.dumps(current, ensure_ascii=False, indent=1), feedback=feedback,
        n=story_len(story), fruits=", ".join(FRUIT_KINDS),
        location_keys=loc_keys_text()))
    n_eps = len(data.get("outline") or [])
    if not 3 <= n_eps <= 10:
        raise ValueError(f"عدد الحلقات بعد التعديل غريب ({n_eps})")
    new = _normalize_story(data, n_eps)
    new["genre"], new["hook"] = story.get("genre"), story.get("hook")
    new["lang"] = LANG
    return new


MIN_CHARACTERS = 4
# ألفاظ ممنوعة: سب الدين والدهر والزمن والدعاء باللعن (بتتفحص بعد توحيد شكل الحروف)
_BAD_WORDS = re.compile(
    r"نهار\s+(اسود|مهبب|منيل|زفت|ازرق|قطران|مطين|اغبر|كحل)|يوم\s+(اسود|مهبب|منيل|زفت|ازرق|قطران|مطين)|ليله\s+سود|"
    r"(الزمن|الدنيا|الدهر|الايام|الحياه)\s+(ال)?(كلب|كلبه|وحش|وحشه|زفت|خاين|خاينه|ندل|ندله|معفن|معفنه|قذر|قذره|زباله)|"
    r"يلعن|لعن[هةتك]|يخرب\s*بيت|يخرب\s*عقل|ربنا\s+ياخد|يا\s*ابن\s*ال|كسم|ك[سص]\s*[اأ]مك")


def has_bad_words(text):
    if _BAD_WORDS_EN.search(text or ""):
        return True
    t = re.sub(r"[ً-ْـ]", "", text or "")
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي"), ("ؤ", "و"), ("ئ", "ي")):
        t = t.replace(a, b)
    return bool(_BAD_WORDS.search(t))


def generate_episode(story, n, min_words, max_words):
    """بيكتب الحلقة ويعيد المحاولة (لحد 3 مرات) لو فيها ألفاظ ممنوعة."""
    for attempt in range(1, 4):
        ep = _generate_episode_once(story, n, min_words, max_words)
        bad = [s["text"] for s in ep["scenes"] if has_bad_words(s["text"])]
        if bad or has_bad_words(ep.get("summary", "")):
            print(f"  فيه ألفاظ ممنوعة في الحلقة (محاولة {attempt}/3): {bad[:2]}")
            continue
        if ep["scenes"][0]["speaker"] == NARRATOR and attempt < 3:   # الحلقة لازم تبدأ بشخصية بتتكلم مش براوي بيوصف
            print(f"  الحلقة بدأت بالراوي (محاولة {attempt}/3) - هكتبها تاني ببداية صادمة")
            continue
        return ep
    raise ValueError("الحلقة فيها ألفاظ ممنوعة بعد 3 محاولات")


def _generate_episode_once(story, n, min_words, max_words):
    bible = json.dumps(
        {"title": story["title"], "logline": story.get("logline", ""),
         "characters": [{k: c.get(k) for k in ("name", "gender", "age", "role", "personality", "secret", "speech_style", "comic")}
                        for c in story["characters"] if c["name"] != NARRATOR]},
        ensure_ascii=False,
    )
    plan = "\n".join(f"{L('حلقة', 'Episode')} {i + 1}: {o}" for i, o in enumerate(story["outline"][:story_len(story)]))
    previous = "\n".join(
        f"{L('حلقة', 'Episode')} {i + 1}: {s}" for i, s in enumerate(story["summaries"])
    ) or L("دي أول حلقة.", "This is episode 1.")
    total_eps = story_len(story)
    last = n == total_eps
    ep = ask_json(L(EPISODE_PROMPT, EPISODE_PROMPT_EN).format(
        n=n, n_total=total_eps, bible=bible, previous=previous, plan=plan, min_words=min_words, min_sec=int(MIN_SECONDS), max_sec=int(MAX_SECONDS),
        secret=story.get("central_secret") or L("مش متحدد، ابنيه من الخطة", "not set, build it from the plan"),
        reveal=total_eps - 1, props=props_text(),
        beat=story["outline"][min(n, len(story["outline"])) - 1], max_words=max_words, narrator=NARRATOR,
        locations=locations_text(story),
        opening=(en_opening(n) if LANG == "en" else "أول مشهد (من أول ثانية) شخصية بتتكلم، مش الراوي: جملة صدمة أو سؤال مرعب/غريب في قلب الحدث (من 4 لـ 8 كلمات، زي \"التلاجة اتفتحت لوحدها... إيه اللي بيتحرك جواها؟!\")، "
                  "من غير أي وصف للجو أو المكان ومن غير تعريف بالشخصيات، وبعدها على طول الحوار السريع." if n == 1 else
                  "أول مشهد (من أول ثانية) شخصية بتتكلم، مش الراوي: تكمل مباشرة من اللحظة اللي الحلقة اللي فاتت اتقطعت عندها بجملة توتر قصيرة (من 4 لـ 8 كلمات)، "
                  "من غير ملخص أو وصف للجو، وبعدها على طول في الأحداث."),
        ending=(en_ending(last) if LANG == "en" else "اكشف كل الأسرار، واعمل مواجهة، واقفل القصة بنهاية مرضية فيها لمسة مفاجئة حلوة. "
                "في الآخر الراوي يدعو المشاهد يتابع القناة لمسلسل جديد." if last else
                "قبل الآخر بمشهد: مفاجأة من شخصية (كشف، جملة صادمة، حد يظهر فجأة، حاجة تختفي) والحلقة تتقطع عندها من غير حل. "
                "آخر مشهد الراوي يقول جملة قصيرة جداً (حوالي 8 كلمات) بتسأل المشاهد يتوقع إيه اللي هيحصل أو مين المتهم "
                "(زي: تفتكر مين الخاين؟ اكتب توقعك)، وتدعو للمتابعة من غير ما تحرق حاجة."),
    ))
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
        if text:
            scenes.append({"speaker": speaker, "text": text, "location": loc, "emotion": emotion,
                           "present": present, "props": props, "fx": str(s.get("fx") or "none").strip().lower()})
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
                with open(path, "wb") as f:
                    f.write(get_blob(ref))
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


def scene_layout(n, has_prop):
    """مراكز الشخصيات (نسبة من العرض)، أقصى عرض وارتفاع للواحدة، ومكان وحجم الإكسسوار. مفيش تداخل بين الشخصيات."""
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
    prop = (sc.get("props") or [None])[0]
    centers, mw, mh, prop_cx, prop_size = scene_layout(len(cast), bool(prop))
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
    if prop and prop in PROP_NAMES:
        single = len(cast) <= 1
        bub = prop_bubble(prop, int((250 if single else 205) * RENDER_SCALE))
        cx_b = (0.84 if single else 0.5) * RW
        cy_b = (520 if single else 430) * RENDER_SCALE
        base.paste(bub, (int(cx_b - bub.width / 2), int(cy_b - bub.height / 2)), bub)
    return speaker, speaker_cx, listeners


def scene_shadows(sc):
    """مكان ضل الرجلين لكل شخصية (بالبكسل الكامل)."""
    cast = scene_cast(sc)
    centers, mw, _, _, _ = scene_layout(len(cast), bool((sc.get("props") or [None])[0]))
    return [(int(c * W), int(mw * 0.33)) for c in centers]


# ===================== 4) الصوت =====================
# (تعديل السرعة %، تعديل طبقة الصوت Hz، الصوت العالي/الواطي %)
EMOTIONS = {
    "normal": (0, 0, 0), "angry": (10, 4, 10), "sad": (-12, -8, -10), "scared": (8, 10, -5),
    "excited": (10, 12, 10), "whisper": (-8, -5, -35), "shocked": (5, 15, 5),
}


EN_MALE_VOICES = ("en-US-GuyNeural", "en-US-ChristopherNeural", "en-US-EricNeural", "en-US-SteffanNeural")
EN_FEMALE_VOICES = ("en-US-JennyNeural", "en-US-AriaNeural", "en-US-MichelleNeural", "en-GB-SoniaNeural")
EN_CHILD_FEMALE_VOICE = "en-US-AnaNeural"
EN_NARRATOR_VOICE = os.getenv("EN_NARRATOR_VOICE", "en-GB-RyanNeural")


def fallback_voice(voice):
    """الصوت البديل لو الصوت الأساسي فشل في آخر محاولة."""
    if voice.startswith("en-"):
        return "en-US-GuyNeural" if voice in EN_FEMALE_VOICES + (EN_CHILD_FEMALE_VOICE,) else "en-US-JennyNeural"
    return "ar-EG-SalmaNeural" if "Shakir" in voice else "ar-EG-ShakirNeural"


def voice_settings(story, speaker):
    if speaker == NARRATOR:
        return (EN_NARRATOR_VOICE if LANG == "en" else "ar-EG-ShakirNeural"), "-5Hz", 5
    chars = [c for c in story["characters"] if c["name"] != NARRATOR]
    idx = next((i for i, c in enumerate(chars) if c["name"] == speaker), 0)
    c = chars[idx] if chars else {}
    female = c.get("gender") == "female"
    if LANG == "en":
        # أصوات إنجليزي كتير: كل شخصية بتاخد صوت مختلف من نوعها (ولاد/بنات)، والبنت الطفلة بصوت طفولي
        pool = EN_FEMALE_VOICES if female else EN_MALE_VOICES
        same_gender = sum(1 for x in chars[:idx] if (x.get("gender") == "female") == female)
        voice = pool[same_gender % len(pool)]
        if female and c.get("age") == "child":
            voice = EN_CHILD_FEMALE_VOICE
    else:
        voice = "ar-EG-SalmaNeural" if female else "ar-EG-ShakirNeural"
    age = c.get("age", "adult")
    base_pitch, base_rate = {"child": (35, 8), "teen": (12, 5), "elder": (-15, -5)}.get(age, (0, 3))
    # فيه صوتين مصريين بس، فكل شخصية بتاخد درجة صوت وسرعة مختلفة عشان الأصوات ماتتشابهش (ثابتة طول المسلسل)
    d_pitch = (-6, 0, 6, -3, 3)[idx % 5]
    d_rate = (0, -4, 4, 2, -2)[idx % 5]
    return voice, f"{base_pitch + d_pitch:+d}Hz", base_rate + d_rate


_last_tts = 0.0


def clean_tts_text(text):
    """يشيل الإيموجي والرموز الغريبة اللي ممكن تخلي خدمة الصوت ترفض الطلب."""
    text = (text or "").replace("\u2019", "'").replace("\u2018", "'")   # don’t -> don't عشان النطق
    t = re.sub(r"[^\w\s\u0600-\u06FF.,!?؟،:;'\-…]", " ", text)
    t = re.sub(r"\s+", " ", t).strip()
    return t or (text or "").strip()


def make_audio(text, path, voice, pitch, rate, retries=5, emotion="normal"):
    """بيعمل صوت الجملة. لو خدمة edge-tts قفلت الاتصال (ضغط أو حظر مؤقت للـ IP) بيعيد المحاولة بتأخير متزايد:
    محاولتين بالإعدادات العادية، وبعدين بإعدادات محايدة (من غير تعديل سرعة/طبقة/صوت)، وآخر محاولة بالصوت التاني."""
    import asyncio
    import edge_tts
    global _last_tts
    d_rate, d_pitch, d_vol = EMOTIONS.get(emotion, EMOTIONS["normal"])
    base = (rate + d_rate, f"{int(re.sub(r'[^0-9+-]', '', pitch) or 0) + d_pitch:+d}Hz", d_vol)
    text = clean_tts_text(text)
    other = fallback_voice(voice)

    for attempt in range(1, retries + 1):
        v, (r, pt, vol) = voice, base
        if attempt >= 3:
            r, pt, vol = 0, "+0Hz", 0
        if attempt >= retries:
            v = other

        async def run():
            await edge_tts.Communicate(text, v, rate=f"{r:+d}%", pitch=pt, volume=f"{vol:+d}%").save(path)

        gap = 0.7 - (time.time() - _last_tts)   # مسافة صغيرة بين الطلبات عشان الخدمة ماتحظرناش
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
            print(f"  edge-tts فشل ({attempt}/{retries}): {str(e)[:120]}")
            time.sleep(min(30, 3 * 2 ** (attempt - 1)))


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
    if LANG == "en":
        return {"direction": "ltr", "language": "en"} if has_raqm() else {}
    return {"direction": "rtl", "language": "ar"} if has_raqm() else {}


def ar(text):
    if LANG == "en":
        return text   # إنجليزي: من غير توصيل حروف ولا قلب اتجاه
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
    for sx, half in (shadows or [(W // 2, 280)]):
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
    text = sc["text"].lower() if LANG == "en" else sc["text"]
    for name, words in (FX_WORDS_EN if LANG == "en" else FX_WORDS):
        if any(w in text for w in words):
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


def render_scene(base, sprite, amps, mp3, seg_path, blink_offset, emotion="normal", cx=None,
                 track=None, listeners=None, text="", ui=None, place=None,
                 fx="none", fade_in=False):
    """يرسم كل فريم: المتكلم بوشه وجسمه بيتحرك مع الصوت والإحساس، والمستمعين بيتنفسوا ويرمشوا ويبصوا للمتكلم."""
    from PIL import Image, ImageDraw
    cmd = [
        FFMPEG, "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{RW}x{RH}",
        "-r", str(FPS), "-i", "-", "-i", mp3,
        "-vf", f"scale={W}:{H}:flags=lanczos",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
        "-threads", "1", "-x264-params", "rc-lookahead=0:ref=1",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-shortest", seg_path,   # apad: سكتة بعد الجملة لحد آخر الفيديو
    ]
    extras = []                                       # (ملف صوت، علو) بيتمكسوا تحت صوت الكلام
    if fx in FX_SOUNDS:
        p = seg_path + ".wav"
        make_sfx(fx, p)
        extras.append((p, 0.55))
    if fade_in:                                       # تغيير المكان: whoosh خفيف
        p = seg_path + ".w.wav"
        make_sfx("whoosh", p)
        extras.append((p, 0.5))
    amb = {"rain": "rain", "fog": "wind"}.get(fx) or PLACE_AMBIENCE.get(place)
    if AMBIENCE_ON and AMBIENCE_VOL > 0 and amb:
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
            w2 = max(1, int(sprite.w * (1 - 0.035 * a) * pop * (1 - 0.15 * sq)))
            h2 = max(1, int(sprite.h * (1 + (0.09 if (rich and image_sprite) else 0.07) * a) * pop * (1 + 0.22 * sq)))
            spr = src.resize((w2, h2), Image.BICUBIC)
            # بنلف الشخصية حوالين رجليها (مش حوالين نصها) عشان الرجلين تفضل ثابتة على الأرض
            pad = int(h2 * 0.1) + 4
            canvas = Image.new("RGBA", (w2 + 2 * pad, h2 + pad), (0, 0, 0, 0))
            canvas.paste(spr, (pad, pad))
            spr = canvas.rotate(tilt, resample=Image.BICUBIC, center=(canvas.width / 2, canvas.height))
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
            d = ImageDraw.Draw(frame, "RGBA")
            draw_emotion_fx(d, emotion, speaker_x + jx, SPRITE_BOTTOM * RENDER_SCALE - h2, w2 / 2, t)
            draw_ambient(d, "storm_night" if fx == "rain" else place, t, blink_offset + 5, flash=fx != "rain")
            if fx == "fog":
                draw_fog(d, t, blink_offset + 9)
            elif fx == "confetti":
                draw_confetti(d, t, blink_offset + 11)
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
            frame = camera(frame, t, n / FPS, speaker_x, blink_offset % 2 == 0, shake, punch, bob)
            frame = apply_fx(frame, fx, emotion, t, mask)
            if fx == "magic":
                draw_emotion_fx(ImageDraw.Draw(frame, "RGBA"), "excited", speaker_x,
                                SPRITE_BOTTOM * RENDER_SCALE - h2, w2 / 2, t)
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
        err_file.seek(0)
        details = err_file.read().decode("utf-8", "ignore")[-500:]
        err_file.close()
        raise RuntimeError(f"ffmpeg فشل في تجميع المشهد (code {proc.returncode}):\n{details}")
    err_file.close()


# ===================== الصورة المصغرة (YouTube Thumbnail) =====================
THUMB_EMOTION_RANK = ("shocked", "scared", "angry", "excited", "sad", "whisper")
THUMB_MARK = {"shocked": "?!", "scared": "?!", "angry": "!!", "excited": "!", "sad": "...", "whisper": "?"}
THUMB_TEXT_COLORS = [(255, 226, 50), (255, 255, 255), (255, 226, 50)]


def thumb_text_for(job):
    """الجملة اللي بتتكتب على الصورة: thumb_text من الحلقة، وإلا عنوان الحلقة (بحد أقصى 5 كلمات)."""
    raw = (job.get("thumb_text") or job.get("title") or "").strip().strip("\"'«»“”")
    words = raw.split()[:5]
    text = " ".join(words)
    return text.upper() if LANG == "en" else text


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
    put((cx, cy - 58), L("الأخيرة", "FINALE") if n == total else L("الحلقة", "EPISODE"),
        ImageFont.truetype(FONT_PATH, L(46, 36)), (255, 255, 255), anchor="ma")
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
def new_write_job():
    return {"stage": "write", "min_words": int(TARGET_MIN * DEFAULT_WPS) - 14,
            "max_words": int(TARGET_MAX * DEFAULT_WPS) - 6, "attempt": 1, "extra_rate": 0}


def ep_label(story, n):
    return L(f"{story['title']} - الحلقة {n} من {story_len(story)}",
             f"{story['title']} - Episode {n} of {story_len(story)}")


def step_audio(story, job):
    """يعمل أصوات كل المشاهد، ويظبط السكتات عشان الحلقة تبقى بين 30 و 40 ثانية.
    يرجّع ("ok" أو "short" أو "long"، مدة الحلقة، الكلمات في الثانية)."""
    tmp = tempfile.mkdtemp()
    try:
        buf, durations = io.BytesIO(), []
        with zipfile.ZipFile(buf, "w") as z:
            for i, sc in enumerate(job["scenes"]):
                mp3 = os.path.join(tmp, f"s{i}.mp3")
                voice, pitch, rate = voice_settings(story, sc["speaker"])
                make_audio(sc["text"], mp3, voice, pitch, rate + job["extra_rate"],
                           emotion=sc.get("emotion", "normal"))
                durations.append(media_duration(mp3))
                z.write(mp3, f"s{i}.mp3")
        speech = sum(durations)
        words = sum(len(sc["text"].split()) for sc in job["scenes"])
        wps = words / speech if speech else DEFAULT_WPS
        k = len(durations)
        max_pause = job.get("max_pause", MAX_PAUSE)

        # السكتات: الافتراضي 0.3 ثانية، بتقل لو الحلقة طويلة وبتزيد لو قصيرة
        pause = SCENE_PAUSE
        if speech + k * pause > TARGET_MAX:
            pause = max(0.0, (TARGET_MAX - speech) / k)
        elif speech + k * pause < TARGET_MIN:
            pause = min(max_pause, (TARGET_MIN + 1 - speech) / k)
        total = speech + k * pause
        print(f"  الكلام: {speech:.1f} ثانية ({words} كلمة) + سكتات {pause:.2f} = {total:.1f} ثانية")
        if total > TARGET_MAX:
            return "long", total, wps
        if total < TARGET_MIN:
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
    i = job["render_i"]
    sc = job["scenes"][i]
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
        base, ui = make_base(sc, ep_label(story, job["n"]), sum(map(ord, story["title"])) + sc.get("location", 0),
                         background, shadows=scene_shadows(sc), place=place)
        del background
        sprite, cx, listeners = prepare_scene(story, sc, base)   # الساكتين والإكسسوار في الخلفية، والمتكلم بس بيتحرك
        gc.collect()
        seg = os.path.join(tmp, "seg.mp4")
        render_scene(base, sprite, amps, mp3, seg, blink_offset=i * 17, emotion=sc.get("emotion", "normal"), cx=cx,
                     track=track, listeners=listeners, text=sc["text"], ui=ui, place=place,
                     fx=pick_fx(job["scenes"], i),
                     fade_in=i > 0 and sc.get("location") != job["scenes"][i - 1].get("location"))
        del base, ui, sprite, amps, listeners, track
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
    if not (MIN_SECONDS <= final <= MAX_SECONDS):
        os.remove(EPISODE_FILE)
        delete_blob(job.get("audio_ref"))
        for ref in job.get("seg_refs", []):
            delete_blob(ref)
        return f"الحلقة طلعت {final:.1f} ثانية (لازم بين {MIN_SECONDS:g} و {MAX_SECONDS:g}) - هبدأها من الأول"
    print(f"مدة الحلقة: {final:.1f} ثانية - برفع على تليجرام...")
    n = job["n"]
    caption = (f"🎬 {ep_label(story, n)}\n{job.get('title', '')}\n\n"
               f"{story.get('hashtags', '')} #Shorts")
    send_to_telegram(EPISODE_FILE, caption)
    thumb = make_thumbnail_safe(story, job, os.path.join(BASE_DIR, "thumb.jpg"))
    send_thumb_to_group(thumb, ep_label(story, n), job.get("thumb_text"))
    if yt_enabled():
        queue_for_youtube(state, story, job, EPISODE_FILE, thumb)
    else:
        try:
            os.remove(EPISODE_FILE)
        except OSError:
            pass

    # نمسح الملفات المؤقتة من جروب التخزين
    delete_blob(job.get("audio_ref"))
    for ref in job.get("seg_refs", []):
        delete_blob(ref)

    story["summaries"].append(job.get("summary", ""))
    if len(story["summaries"]) >= story_len(story):
        state.setdefault("finished", []).append(story["title"])
        state["finished"] = state["finished"][-50:]
    state["last_post"] = time.time()
    print(f"تم نشر الحلقة {n} ✅")
    return None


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


def approval_keyboard(rev):
    return {"inline_keyboard": [
        [{"text": "✅ موافق، ابدأ", "callback_data": f"ap:yes:{rev}"}],
        [{"text": "✏️ عدّل (اكتب ملاحظاتك)", "callback_data": f"ap:edit:{rev}"}],
        [{"text": "❌ ارفض واكتب مسلسل جديد", "callback_data": f"ap:no:{rev}"}],
    ]}


def screenplay_chunks(story, rev):
    """السيناريو كنص تليجرام، متقسم على رسايل (الحد 4096 حرف للرسالة)."""
    lines = [f"📝 سيناريو مسلسل جديد (نسخة {rev})", "",
             f"🎬 {story['title']}", f"💡 {story.get('logline', '')}", ""]
    if story.get("central_secret"):
        lines += [f"🔒 السر الكبير (للكاتب بس): {story['central_secret']}", ""]
    lines.append("👥 الشخصيات:")
    for c in story["characters"]:
        if c["name"] == NARRATOR:
            continue
        extra = " | ".join(x for x in (f"طباعه: {c['personality']}" if c.get("personality") else "",
                                       f"كلامه: {c['speech_style']}" if c.get("speech_style") else "",
                                       f"شكله: {c['look']}" if c.get("look") else "",
                                       "😂 كوميدي" if c.get("comic") else "",
                                       "محجبة ✓" if needs_hijab(c) else "",
                                       f"سره: {c['secret']}" if c.get("secret") else "") if x)
        lines.append(f"• {c['name']} ({fruit_kind(c)}) - {c.get('role', '')}" + (f"\n   {extra}" if extra else ""))
    lines += ["", "📍 الأماكن: " + "، ".join(l.get("name", "") for l in story_locations(story)), "",
              f"📺 الحلقات ({story_len(story)}):"]
    for i, o in enumerate(story["outline"][:story_len(story)], 1):
        lines.append(f"{i}) {o}")
    lines += ["", "اختار: موافق، أو عدّل واكتب اللي عايزه يتغير، أو ارفض."]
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
        chunks = screenplay_chunks(story, rev)
        for i, part in enumerate(chunks):
            tg_send(chat, part, approval_keyboard(rev) if i == len(chunks) - 1 else None)
    except Exception as e:
        print("⚠️ تعذر إرسال السيناريو للموافقة - هكمل من غير موافقة:", e)
        return None
    print("📨 السيناريو اتبعت للموافقة، البوت مستني ردك")
    return {"stage": "await_approval", "rev": rev, "sent_at": time.time()}


def run_one_step():
    """بتشتغل في عملية منفصلة: تعمل خطوة واحدة، تحفظ الحالة، وتقفل."""
    state = load_state()
    story = state.get("story")
    finished = state.setdefault("finished", [])
    job = state.get("job")
    apply_lang((story or {}).get("lang") or ("ar" if story else STORY_LANG))   # مسلسل قديم من غير lang = عربي
    if not job and story and is_old_story(story):
        print(f"بقفل المسلسل القديم ({story['title']}) وببدأ مسلسل جديد...")
        finished.append(story["title"])
        story = None
    if not job:
        if not story or len(story.get("summaries", [])) >= story_len(story):
            job = {"stage": "new_story"}
        else:
            job = new_write_job()

    # مسلسل اتعمل قبل ما الخلفيات تتضاف: نرسمها الأول قبل الحلقة الجاية
    if story and job["stage"] == "write" and not story.get("bg_ready"):
        job = {"stage": "backgrounds", "bg_i": 0, "next": job}

    library = state.setdefault("library", {})   # مكتبة الصور اللي اترسمت قبل كده

    stage = job["stage"]
    # مسلسل جديد بياخد STORY_LANG، والمسلسل الشغال بيكمّل بلغته
    apply_lang(STORY_LANG if (stage == "new_story" or not story) else (story.get("lang") or "ar"))
    print(f"▶ الخطوة: {stage}" + (f" {job.get('render_i', 0) + 1}" if stage == "render" else ""))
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
            notify_admin(state, f"⚠️ معرفتش أنفذ التعديل ({str(e)[:150]}). جرب تكتب ملاحظاتك بشكل تاني، أو وافق على النسخة الحالية.",
                         approval_keyboard(rev))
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
            job = job.get("next") or new_write_job()

    elif stage == "write":
        n = len(story["summaries"]) + 1
        for k, v in new_write_job().items():   # شغل قديم متسجل قبل التحديث
            job.setdefault(k, v)
        print(f"بكتب الحلقة {n} من {story_len(story)} ({job['min_words']}-{job['max_words']} كلمة)...")
        ep = generate_episode(story, n, job["min_words"], job["max_words"])
        tt = (ep.get("thumb_text") or "").strip()
        if has_bad_words(tt):
            tt = ""
        job.update(stage="audio", n=n, title=ep.get("episode_title", ""), thumb_text=tt,
                   summary=ep.get("summary", ""), scenes=ep["scenes"])

    elif stage == "audio":
        result, total, wps = step_audio(story, job)
        if result != "ok":
            # نحسب عدد الكلمات المناسب من سرعة الكلام الحقيقية
            new_min, new_max = int(TARGET_MIN * wps) + 3, int(TARGET_MAX * wps) - 3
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
                error = f"مقدرتش أظبط الحلقة بين {MIN_SECONDS:g} و {MAX_SECONDS:g} ثانية ({total:.0f} ثانية) - هبدأها من الأول"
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
    suffix = f" | {L('الحلقة', 'Episode')} {n}"
    name = story["title"].strip()
    if len(name) + len(suffix) > 60:
        name = name[: 60 - len(suffix) - 1].rstrip() + "…"
    title = name + suffix
    description = ((f"{ep_title}\n" if ep_title else "") +
                   f"🎬 {ep_label(story, n)}\n\n" +
                   L("مسلسل كرتون مصري قصير، شخصياته فواكه. اكتب توقعك في التعليقات وتابع القناة عشان الحلقة الجاية!",
                     "A short animated series starring talking fruits. Drop your theory in the comments and follow for the next episode!") +
                   "\n\n" + f"{story.get('hashtags', '')} #Shorts")
    state.setdefault("yt_queue", []).append({
        "path": dest, "title": title, "description": description[:4900],
        "tags": (tags + ["Shorts"] + L(["كرتون", "فواكه"], ["cartoon", "fruits", "animation", "storytime"]))[:15],
        "story_title": story["title"], "lang": LANG,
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
                    "defaultLanguage": item.get("lang", "ar"), "defaultAudioLanguage": item.get("lang", "ar")},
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
                                            "defaultLanguage": item.get("lang", "ar")},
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
        return "📤 يوتيوب: مش متوصّل"
    day = state.get("yt_day", {})
    done = day.get("count", 0) if day.get("date") == pt_today() else 0
    line = f"📤 يوتيوب: اترفع النهارده {done} | مستني في الطابور {len(state.get('yt_queue', []))}"
    nxt = yt_next_upload_at(state) - time.time()
    if state.get("yt_queue") and nxt > 0:
        line += f" | الفيديو الجاي بعد {nxt / 3600:.1f} ساعة"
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
            note = "الحد اليومي ليوتيوب خلص، هكمّل الرفع بعدين."
        elif reason == "auth":
            state["yt_retry_at"] = time.time() + 6 * 3600
            note = "مفتاح يوتيوب (YT_REFRESH_TOKEN) مش شغال أو انتهى. اعمل مفتاح جديد."
        else:
            item["attempts"] = item.get("attempts", 0) + 1
            state["yt_retry_at"] = time.time() + 15 * 60
            note = f"فشل رفع حلقة على يوتيوب (محاولة {item['attempts']})."
            if item["attempts"] >= 5:
                queue.pop(0)
                note += " وقفت أحاول فيها بعد 5 مرات، والحلقة لسه موجودة على تليجرام."
                for p in (item["path"], item.get("thumb")):
                    try:
                        os.remove(p)
                    except (OSError, TypeError):
                        pass
        if not state.get("yt_error_notified") or reason == "auth":
            admin_notify(state, f"⚠️ يوتيوب: {note}\n{str(e)[:300]}")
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
                admin_notify(state, "⚠️ الفيديو اترفع بس الصورة المصغرة ماترفعتش. "
                                    "غالباً القناة محتاجة توثيق بالتليفون (youtube.com/verify) "
                                    "أو التوكن مفيهوش صلاحية youtube.\n" + str(e)[:250])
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
    admin_notify(state, f"📤 اترفعت على يوتيوب:\n{item['title']}\nhttps://youtube.com/shorts/{vid}")
    return True


# ===================== لوحة التحكم في تليجرام =====================
_update_offset = None
_wake = False


def admin_of(state):
    return str(ADMIN_ID or state.get("admin_id") or "")


def panel_keyboard():
    return {"inline_keyboard": [
        [{"text": "▶️ اشتغل على مسلسل كمان", "callback_data": "more"}],
        [{"text": f"{n} مسلسلات", "callback_data": f"count:{n}"} for n in (2, 3, 5, 10)],
        [{"text": "➖ مسلسل أقل", "callback_data": "less"},
         {"text": "❌ إلغاء كل الجاي", "callback_data": "stop"}],
        [{"text": "🛑 إلغاء المسلسل الحالي (حتى لو بدأ)", "callback_data": "cs:ask"}],
        [{"text": "🔄 تحديث الحالة", "callback_data": "status"}],
    ]}


def status_text(state, header=""):
    lines = [header, ""] if header else []
    story, job = state.get("story"), state.get("job")
    quota = int(state.get("series_quota", 0))
    if story and len(story.get("summaries", [])) < story_len(story):
        lines.append(f"🎬 المسلسل الحالي: {story['title']}")
        lines.append(f"📺 نزل {len(story['summaries'])} من {story_len(story)} حلقات")
    else:
        lines.append("🎬 مفيش مسلسل شغال دلوقتي")
    lines.append(f"📦 مسلسلات جديدة مسموح أبدأها: {quota}")
    lines.append(yt_status_line(state))
    if job and job.get("stage") in WAITING_STAGES:
        lines.append("📝 مستني موافقتك على السيناريو (شوف رسالة السيناريو فوق)")
    elif needs_new_story(state) and quota <= 0:
        lines.append("⏸ واقف ومستني تدوس زرار")
    elif job:
        lines.append("⚙️ شغال على حلقة دلوقتي")
    else:
        wait = state.get("last_post", 0) + POST_EVERY_HOURS * 3600 - time.time()
        lines.append(f"⏰ الحلقة الجاية بعد {max(0, wait) / 60:.0f} دقيقة تقريباً")
    return "\n".join(lines)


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
        tg_send(chat, "مفيش مسلسل شغال دلوقتي عشان ألغيه.")
        return False
    done, total = len(story.get("summaries", [])), story_len(story)
    tg_send(chat, f"🛑 متأكد إنك عايز تلغي مسلسل «{story['title']}»؟\n"
                  f"نزل منه {done} من {total} حلقات. اللي اتنشر هيفضل زي ما هو، والباقي مش هيتعمل.",
            {"inline_keyboard": [[{"text": "✅ أيوه، ألغي المسلسل", "callback_data": f"cs:yes:{story_slug(story)}"},
                                  {"text": "↩️ لا، كمّل", "callback_data": "cs:no"}]]})
    return True


def cancel_current_series(state):
    """يقفل المسلسل الحالي فوراً (حتى لو في نص حلقة) ويمسح ملفاته المؤقتة. يرجّع (العنوان، عدد الحلقات اللي نزلت)."""
    story, job = state.get("story"), state.get("job") or {}
    done = len(story.get("summaries", []))
    for ref in [job.get("audio_ref")] + list(job.get("seg_refs") or []):
        try:
            delete_blob(ref)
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
        answer("متأكد؟" if series_in_progress(state) else "مفيش مسلسل شغال")
        ask_cancel_series(chat, state)
    elif action == "no":
        answer("تمام، المسلسل كمّل")
        _strip_buttons(chat, mid)
    elif action == "yes":
        story = state.get("story")
        if not series_in_progress(state) or story_slug(story) != (parts[2] if len(parts) > 2 else ""):
            answer("الرسالة دي قديمة")
            _strip_buttons(chat, mid)
            return
        title, done = cancel_current_series(state)
        save_state(state)
        _wake = True
        answer("🛑 اتلغى")
        _strip_buttons(chat, mid)
        quota = int(state.get("series_quota", 0))
        nxt = (f"هبدأ مسلسل جديد بعد شوية (مسموح {quota})." if quota > 0
               else "ومفيش مسلسل جديد مسموح، دوس ▶️ لو عايزني أبدأ واحد.")
        tg_send(chat, f"🛑 اتلغى مسلسل «{title}» (نزل منه {done} حلقات، واللي اتنشر فضل زي ما هو). {nxt}",
                panel_keyboard())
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
        answer("الرسالة دي قديمة")
        _strip_buttons(chat, mid)
        return
    title = (state.get("story") or {}).get("title", "")
    if action == "yes":
        state["job"] = {"stage": "sprites", "sprite_i": 0}
        save_state(state)
        _wake = True
        answer("✅ اتعتمد")
        _strip_buttons(chat, mid)
        tg_send(chat, f"✅ اتعتمد سيناريو «{title}». هبدأ أرسم الشخصيات وأجهز الحلقة الأولى.")
    elif action == "edit":
        state["job"] = {"stage": "await_feedback", "mode": "edit", "rev": rev, "sent_at": job.get("sent_at", time.time())}
        save_state(state)
        answer("اكتب ملاحظاتك")
        tg_send(chat, "✏️ اكتبلي التعديلات اللي عايزها في رسالة واحدة (مثلاً: غيّر السر الكبير، البطل يبقى بنت، "
                      "الحلقة 3 تبقى أهدى...) وأنا هعدّل السيناريو وأبعتهولك تاني.\n"
                      "ولو غيرت رأيك دوس ✅ موافق في رسالة السيناريو.")
    elif action == "no":
        state["job"] = {"stage": "await_feedback", "mode": "reject", "rev": rev, "sent_at": job.get("sent_at", time.time())}
        save_state(state)
        answer("اكتب السبب")
        _strip_buttons(chat, mid)
        tg_send(chat, "❌ ماشي. اكتبلي سبب الرفض أو ملاحظاتك على المسلسل الجديد (مثلاً: عايزه كوميدي، بلاش خيانة...)، "
                      "أو ابعت /skip عشان أكتب مسلسل جديد خالص من غير ملاحظات.")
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
        tg_send(chat, "/skip بتنفع بس لما ترفض السيناريو. اكتب ملاحظاتك، أو دوس ✅ موافق.")
        return
    if mode == "reject":
        state["series_quota"] = int(state.get("series_quota", 0)) + 1   # المسلسل المرفوض مايتحسبش
        state["job"] = {"stage": "new_story", "owner_note": "" if skip else text}
        reply = "🔄 تمام، هكتب مسلسل جديد" + (" بملاحظاتك." if not skip else " من غير ملاحظات.") + " هبعتلك السيناريو أول ما يخلص."
    else:
        state["job"] = {"stage": "revise_story", "feedback": text, "rev": job.get("rev", 1)}
        reply = "✏️ تمام، بعدّل السيناريو حسب ملاحظاتك وهبعتهولك تاني تراجعه."
    save_state(state)
    _wake = True
    tg_send(chat, reply)


def handle_update(u):
    global _wake
    msg, cq = u.get("message"), u.get("callback_query")
    cmd = (msg.get("text") or "").split("@")[0].strip() if msg else ""
    text = (msg.get("text") or "").strip() if msg else ""
    if msg and cmd == "/cancel":
        uid, chat = str(msg["from"]["id"]), msg["chat"]["id"]
        state = load_state()
        if uid != admin_of(state):
            tg_send(chat, "⛔ البوت ده ليه صاحب.")
            return
        state["series_quota"], state["pause_notified"] = 0, False
        save_state(state)
        _wake = True
        tg_send(chat, status_text(state, "❌ اتلغت كل المسلسلات الجاية. المسلسل الحالي هيكمّل وأقف بعده."),
                panel_keyboard())
    elif msg and cmd == "/cancelseries":
        state = load_state()
        if str(msg["from"]["id"]) != admin_of(state):
            tg_send(msg["chat"]["id"], "⛔ البوت ده ليه صاحب.")
            return
        ask_cancel_series(msg["chat"]["id"], state)
    elif msg and cmd in ("/start", "/panel", "/status"):
        uid, chat = str(msg["from"]["id"]), msg["chat"]["id"]
        state = load_state()
        if not admin_of(state):
            state["admin_id"] = uid
            tg_send(chat, "👑 انت بقيت صاحب البوت، والزراير هتشتغل معاك انت بس.")
        if uid != admin_of(state):
            tg_send(chat, "⛔ البوت ده ليه صاحب.")
            return
        if state.get("admin_chat") != chat or state.get("admin_id") != uid:
            state["admin_chat"], state["admin_id"] = chat, uid
            save_state(state)
        tg_send(chat, status_text(state), panel_keyboard())
    elif msg and text and (not text.startswith("/") or cmd == "/skip"):
        # رسالة عادية: لو البوت مستني ملاحظاتك على السيناريو بتتاخد كملاحظات، غير كده بتتجاهل
        state = load_state()
        if str(msg["from"]["id"]) != admin_of(state):
            return
        handle_feedback_text(msg["chat"]["id"], text, state)
    elif cq:
        uid, data = str(cq["from"]["id"]), cq.get("data", "")
        state = load_state()
        if uid != admin_of(state):
            tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"], "text": "مش مسموح"}, retries=1)
            return
        if data.startswith("ap:"):
            handle_approval_callback(cq, state)
            return
        if data.startswith("cs:"):
            handle_cancel_series_callback(cq, state)
            return
        quota, note = int(state.get("series_quota", 0)), "اتحدّثت"
        if data == "more":
            quota += 1
            note = f"تمام، مسلسلات جديدة مسموح أبدأها: {quota}"
        elif data.startswith("count:"):
            quota = int(data.split(":")[1])
            note = f"تمام، هعمل {quota} مسلسلات وبعدين أقف"
        elif data == "less":
            quota = max(0, quota - 1)
            note = f"اتلغى مسلسل. مسلسلات جديدة مسموح أبدأها: {quota}"
        elif data == "stop":
            quota = 0
            note = "اتلغت كل المسلسلات الجاية. المسلسل الحالي هيكمّل وأقف بعده"
        if data != "status":
            state["series_quota"], state["pause_notified"] = quota, False
            save_state(state)
            _wake = True
        tg_post("answerCallbackQuery", data={"callback_query_id": cq["id"], "text": note}, retries=1)
        try:
            tg_post("editMessageText", data={
                "chat_id": cq["message"]["chat"]["id"], "message_id": cq["message"]["message_id"],
                "text": status_text(state), "reply_markup": json.dumps(panel_keyboard())}, retries=1)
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
            tg_send(chat, status_text(state, "✅ المسلسل خلص، ومستني أمرك عشان أبدأ اللي بعده."),
                    panel_keyboard())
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
    notify_admin(state, f"🔔 سيناريو «{(state.get('story') or {}).get('title', '')}» لسه مستني موافقتك. "
                        "الحلقات واقفة لحد ما تختار.", approval_keyboard(job.get("rev", 1)))
    job["reminded"] = True
    state["job"] = job
    save_state(state)


def run_step_process():
    """يشغّل خطوة واحدة في عملية بايثون جديدة، ويرجّع كود الخروج."""
    rc = subprocess.run([sys.executable, os.path.abspath(__file__), "--step"]).returncode
    if rc in (-9, 137):
        print("⚠️ السيرفر قتل الخطوة دي عشان الرامات خلصت (جرب RENDER_SCALE=0.5)")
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
                if yt_enabled() and len(state.get("yt_queue", [])) >= YT_QUEUE_MAX:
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
