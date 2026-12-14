from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import re
import subprocess
import threading

import edge_tts
from gtts import gTTS
from PIL import Image, ImageDraw, ImageFont
import requests
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "9151092727:AAHah6MO03tQHDr-vFQ4XYUAYZWMRV9aFmo")
WORK_DIR = Path("story_work")
FONT_DIR = Path("fonts")
WORK_DIR.mkdir(exist_ok=True)
FONT_DIR.mkdir(exist_ok=True)

MM_VOICES = {
    "nilar": "my-MM-NilarNeural",
    "thiha": "my-MM-ThihaNeural",
}

DURATION_OPTIONS = [
    ("sec_10", "00:10 စက္ကန့်", 10, "sec"),
    ("sec_15", "00:15 စက္ကန့်", 15, "sec"),
    ("sec_20", "00:20 စက္ကန့်", 20, "sec"),
    ("sec_30", "00:30 စက္ကန့်", 30, "sec"),
    ("sec_45", "00:45 စက္ကန့်", 45, "sec"),
    ("min_15", "00:15:00 မိနစ်", 900, "min"),
    ("min_20", "00:20:00 မိနစ်", 1200, "min"),
    ("min_60", "00:60:00 မိနစ်", 3600, "min"),
]

MYANMAR_DECORATIVE_FONTS = [
    {
        "key": "noto_modern",
        "mm_name": "နိုတို ခေတ်မီအလှစာလုံး",
        "filename": "NotoSansMyanmar-Regular.ttf",
        "urls": [
            "https://github.com/google/fonts/raw/main/ofl/notosansmyanmar/NotoSansMyanmar%5Bwght%5D.ttf"
        ],
    },
    {
        "key": "padauk_art",
        "mm_name": "ပိတောက် အနုပညာအလှစာလုံး",
        "filename": "Padauk-Regular.ttf",
        "urls": [
            "https://github.com/google/fonts/raw/main/ofl/padauk/Padauk-Regular.ttf"
        ],
    },
    {
        "key": "padauk_bold",
        "mm_name": "ပိတောက် ထင်ရှားလှပစာလုံး",
        "filename": "Padauk-Bold.ttf",
        "urls": [
            "https://github.com/google/fonts/raw/main/ofl/padauk/Padauk-Bold.ttf"
        ],
    },
    {
        "key": "noto_serif_mm",
        "mm_name": "နိုတို ဆဲရစ်ဖ် စာလုံးသွယ်အလှ",
        "filename": "NotoSerifMyanmar-Regular.ttf",
        "urls": [
            "https://github.com/google/fonts/raw/main/ofl/notoserifmyanmar/NotoSerifMyanmar-Regular.ttf"
        ],
    },
]


def start_health_server():
  port = int(os.environ.get("PORT", 10000))

  class HealthHandler(BaseHTTPRequestHandler):

    def do_GET(self):
      self.send_response(200)
      self.end_headers()
      self.wfile.write(b"OK")

    def do_HEAD(self):
      self.send_response(200)
      self.end_headers()

    def log_message(self, format, *args):
      return

  server = HTTPServer(("0.0.0.0", port), HealthHandler)
  threading.Thread(target=server.serve_forever, daemon=True).start()


def ensure_decorative_font(font_spec: dict) -> Path | None:
  local_file = FONT_DIR / font_spec["filename"]
  if local_file.exists() and local_file.stat().st_size > 10000:
    return local_file
  for url in font_spec.get("urls", []):
    try:
      resp = requests.get(url, timeout=20)
      if resp.status_code == 200 and len(resp.content) > 10000:
        local_file.write_bytes(resp.content)
        return local_file
    except Exception:
      continue
  for fallback in (
      "/usr/share/fonts/truetype/noto/NotoSansMyanmar-Regular.ttf",
      "/usr/share/fonts/truetype/padauk/Padauk-Regular.ttf",
  ):
    if Path(fallback).exists():
      return Path(fallback)
  return None


def get_myanmar_font_choices() -> list[dict]:
  return [
      {
          "key": spec["key"],
          "name": spec["mm_name"],
          "path": ensure_decorative_font(spec),
      }
      for spec in MYANMAR_DECORATIVE_FONTS
  ]


def check_over_60_minutes(text: str) -> bool:
  # ၆၀ မိနစ်အထက် သို့မဟုတ် ၁ နာရီအထက် ရည်ညွှန်းထားခြင်း ရှိမရှိ စစ်ဆေးသည်
  m_min = re.findall(
      r"(?:0?([6-9]\d|\d{3,}):\d{2}:\d{2}|\b([6-9]\d|\d{3,})\s*မိနစ်)", text
  )
  if m_min:
    return True
  if re.search(
      r"(၁\s*နာရီ\s*အထက်|တစ်နာရီ\s*အထက်|1\s*hour\s*above|over\s*1\s*hour)",
      text,
      re.IGNORECASE,
  ):
    return True
  return False


def is_guest_question(text: str) -> bool:
  t = text.strip().lower()
  markers = [
      "ဘယ်လို",
      "ဘာလဲ",
      "ဘယ်သူ",
      "ဘယ်အချိန်",
      "ရလား",
      "ရမလား",
      "ကူညီ",
      "မေး",
      "အကူအညီ",
      "?",
      "？",
      "how",
      "what",
      "help",
  ]
  has_marker = any(m in t for m in markers)
  looks_like_script = (
      "\n" in text
      or len(text) > 100
      or any(k in text for k in ("ဇာတ်ကောင်", "ဇာတ်ဝင်ခန်း", "Scene", "ဇာတ်ညွှန်"))
  )
  return has_marker and not looks_like_script


def answer_guest_question(text: str) -> str:
  if "အချိန်" in text or "မိနစ်" in text or "စက္ကန့်" in text:
    return (
        "ဂရုတစိုက် ဖြေကြားပေးပါတယ်ရှင့်—\n"
        "Video ကို 00:10၊ 00:15၊ 00:20၊ 00:30၊ 00:45 စက္ကန့်များ နှင့် 00:15:00၊ 00:20:00၊ "
        "00:60:00 မိနစ်များအထိ ရွေးချယ်ဖန်တီးနိုင်ပါတယ်။ အချိန် ၆၀:၀၀ မိနစ်အထက် video များ "
        "လက်မခံသေးပါရှင့်။ ရွေးချယ်ထားတဲ့ စက္ကန့်/မိနစ်ပေါ်မူတည်ပြီး အပိုင်းခွဲမလား မေးပေးပါတယ်။"
    )
  if "အသံ" in text or "စကား" in text or "လှုပ်ရှား" in text:
    return (
        "ဂရုတစိုက် ဖြေကြားပေးပါတယ်ရှင့်—\n"
        "ဓာတ်ပုံကို zoom/pan လှုပ်ရှားမှုများနှင့် ပေါင်းစပ်ပြီး မြန်မာစကားကို "
        "ပီပီသသ ပြောဆိုနိုင်အောင် မြန်မာ TTS အသံစနစ်ဖြင့် ထုတ်ပေးပါတယ်ရှင့်။"
    )
  return (
      "မင်္ဂလာပါရှင့်၊ ဂရုတစိုက် ဖြေကြားပေးပါတယ်—\n"
      "ဇာတ်ညွှန်စာသားနှင့် ဓာတ်ပုံများ ပို့ပေးပါ။ ဇာတ်ညွှန်အရှည်နှင့် အချိန်အလိုက် "
      "အပိုင်းခွဲခြင်း၊ စာတန်းထိုး/မထိုး နဲ့ မြန်မာအလှဖောင့်များကို ရွေးချယ်ပြီး "
      "ဇာတ်လမ်း video ကို အပိုင်းနံပါတ်များဖြင့် ဖန်တီးပေးပါမယ်ရှင့်။"
  )


def parse_script_scenes(script_text: str) -> list[str]:
  cleaned = re.sub(
      r"(ဒီဇာတ်လမ်း\s*video\s*ဖန်တီးပေးပါ|video\s*ဖန်တီးပေးပါ|ဖန်တီးပေးပါ)",
      "",
      script_text,
      flags=re.IGNORECASE,
  ).strip()
  parts = []
  for block in re.split(r"\n+", cleaned):
    b = block.strip()
    if not b:
      continue
    for sub in re.split(r"[။.!?]+", b):
      s = sub.strip()
      if s:
        parts.append(s)
  return parts


def verify_story_inputs(
    script_lines: list[str], photos: list[str]
) -> tuple[bool, str]:
  valid_lines = [x.strip() for x in script_lines if x.strip()]
  valid_photos = [p for p in photos if Path(p).exists()]
  if not valid_lines:
    return (
        False,
        "ဇာတ်ညွှန်စာသား မပါဝင်သေးပါ။ ဇာတ်ညွှန်စာသားနှင့် ဓာတ်ပုံကို ပို့ပေးပါ။",
    )
  summary = (
      "ဇာတ်ညွှန်နှင့် ဓာတ်ပုံများကို စစ်ဆေးပြီးပါပြီ-\n"
      f"• ဇာတ်ညွှန် အပိုင်း/စာကြောင်း: {len(valid_lines)} ခု\n"
      f"• ဓာတ်ပုံ အရေအတွက်: {len(valid_photos)} ပုံ\n"
      "• ဇာတ်လမ်းအစီအစဉ်အတိုင်း စီစဉ်ပြီးပါပြီ။"
  )
  return True, summary


async def synthesize_clear_myanmar_speech(
    text: str, out_mp3: Path, voice: str = "my-MM-NilarNeural"
):
  clean_speak = re.sub(r"\s+", " ", text).strip()
  if not clean_speak:
    clean_speak = "မင်္ဂလာပါ။"
  try:
    communicate = edge_tts.Communicate(text=clean_speak, voice=voice, rate="+0%")
    await communicate.save(str(out_mp3))
    if out_mp3.exists() and out_mp3.stat().st_size > 1500:
      return
  except Exception:
    pass

  # edge-tts မအောင်မြင်ပါက မြန်မာစာ ပီပီသသ ထွက်စေရန် gTTS (lang='my') ဖြင့် ထုတ်ပေးသည်
  tts = gTTS(text=clean_speak, lang="my", slow=False)
  tts.save(str(out_mp3))


def prepare_scene_still(
    photo_path: Path | None,
    scene_text: str,
    out_img: Path,
    add_subtitle: bool,
    font_path: Path | None,
):
  w, h = 720, 1280
  if photo_path and photo_path.exists():
    img = Image.open(photo_path).convert("RGB").resize((w, h))
  else:
    img = Image.new("RGB", (w, h), color="#0F172A")

  if add_subtitle and scene_text.strip():
    draw = ImageDraw.Draw(img)
    active_font = font_path or ensure_decorative_font(
        MYANMAR_DECORATIVE_FONTS[0]
    )
    try:
      font = (
          ImageFont.truetype(str(active_font), 34)
          if active_font and active_font.exists()
          else ImageFont.load_default()
      )
    except Exception:
      font = ImageFont.load_default()

    sub_txt = scene_text.strip()[:38]
    draw.rectangle([(36, h - 250), (w - 36, h - 105)], fill=(0, 0, 0))
    draw.text((54, h - 202), sub_txt, fill="#FACC15", font=font)

  img.save(out_img)


def render_motion_scene_clip(
    img_path: Path,
    audio_path: Path,
    seg_sec: float,
    scene_idx: int,
    out_mp4: Path,
):
  dur = max(2.0, round(seg_sec, 2))
  # ဓာတ်ပုံကို ငြိမ်မနေစေဘဲ zoom + pan လှုပ်ရှားမှု ထည့်သွင်းသည်
  if scene_idx % 2 == 0:
    motion_vf = (
        "scale=864:1536,zoompan=z='min(zoom+0.0012,1.18)':"
        "x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:s=720x1280:fps=24,setsar=1"
    )
  else:
    motion_vf = (
        "scale=864:1536,zoompan=z='1.14':"
        "x='if(gte(on,1),min(iw-iw/zoom,(iw-iw/zoom)*on/60),0)':"
        "y='(ih-ih/zoom)/2':d=1:s=720x1280:fps=24,setsar=1"
    )

  cmd = [
      "ffmpeg",
      "-y",
      "-loop",
      "1",
      "-i",
      str(img_path),
      "-i",
      str(audio_path),
      "-t",
      str(dur),
      "-vf",
      motion_vf,
      "-c:v",
      "libx264",
      "-preset",
      "ultrafast",
      "-crf",
      "27",
      "-threads",
      "2",
      "-c:a",
      "aac",
      "-b:a",
      "128k",
      "-pix_fmt",
      "yuv420p",
      "-shortest",
      str(out_mp4),
  ]
  subprocess.run(cmd, capture_output=True, text=True, check=True)


def concat_clips(clip_paths: list[Path], out_mp4: Path):
  list_file = out_mp4.parent / f"{out_mp4.stem}_list.txt"
  with open(list_file, "w", encoding="utf-8") as fp:
    for p in clip_paths:
      fp.write(f"file '{p.resolve().as_posix()}'\n")
  cmd = [
      "ffmpeg",
      "-y",
      "-f",
      "concat",
      "-safe",
      "0",
      "-i",
      str(list_file),
      "-c",
      "copy",
      str(out_mp4),
  ]
  subprocess.run(cmd, capture_output=True, text=True, check=True)
  list_file.unlink(missing_ok=True)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
  context.user_data.clear()
  await update.message.reply_text(
      "မင်္ဂလာပါ! မြန်မာစကားပြော AI ဇာတ်လမ်း Video Bot မှ ကြိုဆိုပါတယ်။\n\n"
      "• ဇာတ်ညွှန်စာသား နှင့် ဓာတ်ပုံများ ပို့ပေးပါ။\n"
      "• ပြီးလျှင် 'ဒီဇာတ်လမ်း video ဖန်တီးပေးပါ' လို့ ပို့ပါ သို့မဟုတ် ခလုတ်နှိပ်ပါ။\n"
      "• ကြာချိန် (00:10 စက္ကန့် မှ 00:60:00 မိနစ်အထိ) နှင့် အပိုင်းခွဲခြင်းကို "
      "ရွေးချယ်ချက်အလိုက် စစ်ဆေးမေးမြန်းပေးပါမယ်။"
  )


async def ask_duration_choice(msg, ud: dict):
  lines = ud.get("script_lines", [])
  total_chars = sum(len(x) for x in lines)

  # ဇာတ်ညွှန်အရှည်အလိုက် သင့်တော်သော အချိန်ရွေးချယ်စရာများကို ဦးစားပေးပြသသည်
  if total_chars > 250 or len(lines) >= 6:
    ordered = [
        DURATION_OPTIONS[5],
        DURATION_OPTIONS[6],
        DURATION_OPTIONS[7],
        DURATION_OPTIONS[4],
        DURATION_OPTIONS[3],
        DURATION_OPTIONS[2],
    ]
  else:
    ordered = DURATION_OPTIONS

  rows = []
  for i in range(0, len(ordered), 2):
    row = []
    for key, label, _sec, _kind in ordered[i : i + 2]:
      row.append(InlineKeyboardButton(label, callback_data=f"dur_{key}"))
    rows.append(row)

  await msg.edit_text(
      "ဇာတ်ညွှန်အရှည်အလိုက် Video ကြာချိန်ကို ရွေးချယ်ပါ-",
      reply_markup=InlineKeyboardMarkup(rows),
  )


async def ask_split_for_selected_duration(msg, ud: dict):
  dur_label = ud.get("duration_label", "00:15 စက္ကန့်")
  kb = InlineKeyboardMarkup([
      [
          InlineKeyboardButton(
              f"{dur_label} ကို အပိုင်းခွဲခြားမည်", callback_data="split_yes"
          )
      ],
      [
          InlineKeyboardButton(
              "အပိုင်းမခွဲဘဲ တစ်ဆက်တည်း ထုတ်မည်", callback_data="split_no"
          )
      ],
  ])
  await msg.edit_text(
      f"{dur_label} ကို အပိုင်းခွဲခြားချင်ပါသလား?",
      reply_markup=kb,
  )


async def ask_subtitle_choice(msg):
  kb = InlineKeyboardMarkup([
      [InlineKeyboardButton("စာတန်းထိုးမယ်", callback_data="sub_yes")],
      [InlineKeyboardButton("မလုပ်ဘူး (စာတန်းမထိုးပါ)", callback_data="sub_no")],
  ])
  await msg.edit_text(
      "ဒီ video ကို စာတန်းထိုးခြင်း လုပ်ဆောင်မည်လား?",
      reply_markup=kb,
  )


async def ask_myanmar_font_choice(msg):
  choices = get_myanmar_font_choices()
  rows = [
      [
          InlineKeyboardButton(
              f"ဖောင့်: {item['name']}", callback_data=f"mmfont_{idx}"
          )
      ]
      for idx, item in enumerate(choices)
  ]
  await msg.reply_text(
      "မြန်မာစာ မှန်ကန်စွာ စာတန်းထိုးရန် မြန်မာအလှဖောင့်ကို ရွေးချယ်ပါ-",
      reply_markup=InlineKeyboardMarkup(rows),
  )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
  ud = context.user_data
  photos = ud.setdefault("photos", [])
  script_lines = ud.setdefault("script_lines", [])

  if update.message.photo:
    photo = update.message.photo[-1]
    p_file = WORK_DIR / f"{update.effective_user.id}_photo_{len(photos)}.jpg"
    tg_file = await photo.get_file()
    await tg_file.download_to_drive(custom_path=str(p_file))
    photos.append(str(p_file))
    await update.message.reply_text(
        f"ဓာတ်ပုံ ({len(photos)} ပုံ) ကို စစ်ဆေးမှတ်သားပြီးပါပြီ။\n"
        "ဇာတ်ညွှန်ပို့ပြီး 'ဒီဇာတ်လမ်း video ဖန်တီးပေးပါ' လို့ ပို့နိုင်ပါတယ်။"
    )
    return

  if update.message.text:
    txt = update.message.text.strip()

    if check_over_60_minutes(txt):
      await update.message.reply_text(
          "အချိန် ၆၀:၀၀ မိနစ်အထက် video များလက်မခံသေးပါ။\n"
          "00:10 စက္ကန့် မှ 00:60:00 မိနစ်အတွင်းသာ ဖန်တီးနိုင်ပါသည်။"
      )
      return

    trigger_create = bool(
        re.search(
            r"(ဒီဇာတ်လမ်း\s*video\s*ဖန်တီးပေးပါ|video\s*ဖန်တီးပေးပါ|ဖန်တီးပေးပါ)",
            txt,
            re.IGNORECASE,
        )
    )

    if not trigger_create and not script_lines and is_guest_question(txt):
      await update.message.reply_text(answer_guest_question(txt))
      return

    parsed = parse_script_scenes(txt)
    if parsed:
      script_lines.extend(parsed)

    if trigger_create:
      ok, summary = verify_story_inputs(script_lines, photos)
      if not ok:
        await update.message.reply_text(summary)
        return
      status = await update.message.reply_text(summary)
      await ask_duration_choice(status, ud)
      return

    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "ဒီဇာတ်လမ်း video ဖန်တီးပေးပါ", callback_data="start_story_flow"
        )
    ]])
    await update.message.reply_text(
        f"ဇာတ်ညွှန်ကို စစ်ဆေးမှတ်သားပြီးပါပြီ (စာကြောင်း {len(script_lines)} ခု၊ ဓာတ်ပုံ {len(photos)} ပုံ)။\n"
        "အောက်ပါခလုတ်ကို နှိပ်ပါ သို့မဟုတ် 'ဒီဇာတ်လမ်း video ဖန်တီးပေးပါ' လို့ ရိုက်ပို့ပါ။",
        reply_markup=kb,
    )


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
  query = update.callback_query
  await query.answer()
  ud = context.user_data
  data = query.data

  if data == "start_story_flow":
    ok, summary = verify_story_inputs(
        ud.get("script_lines", []), ud.get("photos", [])
    )
    if not ok:
      await query.message.edit_text(summary)
      return
    await query.message.edit_text(summary)
    await ask_duration_choice(query.message, ud)

  elif data.startswith("dur_"):
    dkey = data.split("_", 1)[1]
    opt = next((x for x in DURATION_OPTIONS if x[0] == dkey), DURATION_OPTIONS[1])
    if opt[2] > 3600:
      await query.message.edit_text(
          "အချိန် ၆၀:၀၀ မိနစ်အထက် video များလက်မခံသေးပါ။"
      )
      return
    ud["dur_key"] = opt[0]
    ud["duration_label"] = opt[1]
    ud["total_seconds"] = opt[2]
    ud["dur_kind"] = opt[3]
    await ask_split_for_selected_duration(query.message, ud)

  elif data in ("split_yes", "split_no"):
    ud["split_enabled"] = data == "split_yes"
    await ask_subtitle_choice(query.message)

  elif data == "sub_no":
    ud["add_subtitle"] = False
    ud["selected_font_path"] = None
    await create_story_parts(query.message, ud)

  elif data == "sub_yes":
    ud["add_subtitle"] = True
    await ask_myanmar_font_choice(query.message)

  elif data.startswith("mmfont_"):
    idx = int(data.split("_", 1)[1])
    choices = get_myanmar_font_choices()
    chosen = choices[idx] if idx < len(choices) else choices[0]
    ud["selected_font_path"] = str(chosen["path"]) if chosen["path"] else None
    await query.message.edit_text(
        f"ရွေးချယ်ထားသော ဖောင့်: {chosen['name']}\n"
        "မြန်မာအသံ နှင့် လှုပ်ရှားမှု video ကို စတင်ဖန်တီးနေပါသည်..."
    )
    await create_story_parts(query.message, ud)


def build_part_batches(ud: dict) -> list[tuple[str, list[str], float]]:
  lines = [x.strip() for x in ud.get("script_lines", []) if x.strip()]
  if not lines:
    lines = ["မင်္ဂလာပါ။ မြန်မာစကားပြော ဇာတ်လမ်းလေး စတင်ပါပြီ။"]

  total_sec = float(ud.get("total_seconds", 15))
  dur_kind = ud.get("dur_kind", "sec")
  split_enabled = bool(ud.get("split_enabled", False))

  # အချိန်အကန့် ၀၀:၂၀:၀၀ မိနစ်အထိသာ video ထုတ်ပေးရန် ညှိသည်
  effective_sec = min(total_sec, 1200.0)

  if not split_enabled:
    part_title = ud.get("duration_label", "00:15 စက္ကန့်")
    return [(part_title, lines, min(effective_sec, 60.0))]

  if dur_kind == "min":
    if total_sec >= 3600:
      num_parts = 3  # ဇာတ်ညွှန် ၆၀ မိနစ်ဖြစ်ပါက အပိုင်း ၃ ခု အမြင့်ဆုံး
    elif total_sec >= 1200:
      num_parts = 4  # ၁၅ မိနစ်အလိုက် ခွဲပါက အပိုင်း ၄ ပိုင်း
    else:
      num_parts = 4
  else:
    num_parts = 3 if len(lines) >= 3 else max(1, len(lines))

  chunk_size = max(1, (len(lines) + num_parts - 1) // num_parts)
  chunks = [lines[i : i + chunk_size] for i in range(0, len(lines), chunk_size)][
      :num_parts
  ]
  per_part_sec = max(6.0, min(60.0, effective_sec / max(len(chunks), 1)))

  result = []
  for idx, ch in enumerate(chunks, start=1):
    result.append((f"အပိုင်း {idx}", ch, per_part_sec))
  return result


async def create_story_parts(msg, ud: dict):
  status = await msg.reply_text(
      "မြန်မာအသံ ပီပီသသ ထွက်စေရန် နှင့် ဓာတ်ပုံလှုပ်ရှားမှုများကို စစ်ဆေးပေါင်းစပ်နေပါသည်..."
  )
  photos = [Path(p) for p in ud.get("photos", []) if Path(p).exists()]
  add_subtitle = bool(ud.get("add_subtitle", False))
  font_p = (
      Path(ud["selected_font_path"]) if ud.get("selected_font_path") else None
  )
  voice = MM_VOICES.get(ud.get("voice_key", "nilar"), "my-MM-NilarNeural")

  part_batches = build_part_batches(ud)
  total_parts = len(part_batches)

  for p_idx, (part_name, batch_lines, part_sec) in enumerate(
      part_batches, start=1
  ):
    clips: list[Path] = []
    per_scene_sec = max(2.5, part_sec / max(len(batch_lines), 1))
    try:
      for s_idx, line in enumerate(batch_lines):
        mp3_p = WORK_DIR / f"{msg.chat_id}_p{p_idx}_s{s_idx}.mp3"
        img_p = WORK_DIR / f"{msg.chat_id}_p{p_idx}_s{s_idx}.jpg"
        clip_p = WORK_DIR / f"{msg.chat_id}_p{p_idx}_s{s_idx}.mp4"

        await synthesize_clear_myanmar_speech(line, mp3_p, voice=voice)
        chosen_photo = photos[s_idx % len(photos)] if photos else None
        prepare_scene_still(
            chosen_photo,
            line,
            img_p,
            add_subtitle=add_subtitle,
            font_path=font_p,
        )
        render_motion_scene_clip(img_p, mp3_p, per_scene_sec, s_idx, clip_p)

        clips.append(clip_p)
        mp3_p.unlink(missing_ok=True)
        img_p.unlink(missing_ok=True)

      final_part_p = WORK_DIR / f"{msg.chat_id}_part_{p_idx}.mp4"
      concat_clips(clips, final_part_p)

      label_text = (
          f"{part_name} ({p_idx}/{total_parts})"
          if total_parts > 1
          else part_name
      )
      with open(final_part_p, "rb") as vid_fp:
        await msg.reply_video(
            video=vid_fp,
            caption=f"မြန်မာစကားပြော ဇာတ်လမ်း Video ပြီးပါပြီ ({label_text})!",
        )
      final_part_p.unlink(missing_ok=True)
    finally:
      for c in clips:
        c.unlink(missing_ok=True)

  for p in photos:
    p.unlink(missing_ok=True)
  await status.delete()
  ud.clear()


def main():
  start_health_server()
  app = Application.builder().token(BOT_TOKEN).build()
  app.add_handler(CommandHandler("start", start))
  app.add_handler(CallbackQueryHandler(on_callback))
  app.add_handler(
      MessageHandler(filters.ALL & ~filters.COMMAND, handle_message)
  )
  app.run_polling()


if __name__ == "__main__":
  main()
