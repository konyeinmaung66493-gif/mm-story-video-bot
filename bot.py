from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import re
import subprocess
import threading

import edge_tts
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

DURATION_CHOICES = [
    ("00:10", "00:10 စက္ကန့်", 10),
    ("00:15", "00:15 စက္ကန့်", 15),
    ("00:20", "00:20 စက္ကန့်", 20),
    ("00:30", "00:30 စက္ကန့်", 30),
    ("00:45", "00:45 စက္ကန့်", 45),
    ("01:00", "01:00 မိနစ်", 60),
]

MYANMAR_DECORATIVE_FONTS = [
    {
        "key": "noto_modern",
        "mm_name": "နိုတို ခေတ်မီအလှစာလုံး",
        "filename": "NotoSansMyanmar-Regular.ttf",
        "urls": [
            "https://github.com/google/fonts/raw/main/ofl/notosansmyanmar/NotoSansMyanmar%5Bwght%5D.ttf",
        ],
    },
    {
        "key": "padauk_art",
        "mm_name": "ပိတောက် အနုပညာအလှစာလုံး",
        "filename": "Padauk-Regular.ttf",
        "urls": [
            "https://github.com/google/fonts/raw/main/ofl/padauk/Padauk-Regular.ttf",
        ],
    },
    {
        "key": "padauk_bold",
        "mm_name": "ပိတောက် ထင်ရှားလှပစာလုံး",
        "filename": "Padauk-Bold.ttf",
        "urls": [
            "https://github.com/google/fonts/raw/main/ofl/padauk/Padauk-Bold.ttf",
        ],
    },
    {
        "key": "noto_serif_mm",
        "mm_name": "နိုတို ဆဲရစ်ဖ် စာလုံးသွယ်အလှ",
        "filename": "NotoSerifMyanmar-Regular.ttf",
        "urls": [
            "https://github.com/google/fonts/raw/main/ofl/notoserifmyanmar/NotoSerifMyanmar-Regular.ttf",
        ],
    },
    {
        "key": "noto_serif_mm_bold",
        "mm_name": "နိုတို ဆဲရစ်ဖ် ခန့်ညားအလှ",
        "filename": "NotoSerifMyanmar-Bold.ttf",
        "urls": [
            "https://github.com/google/fonts/raw/main/ofl/notoserifmyanmar/NotoSerifMyanmar-Bold.ttf",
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
  choices = []
  for spec in MYANMAR_DECORATIVE_FONTS:
    p = ensure_decorative_font(spec)
    choices.append({
        "key": spec["key"],
        "name": spec["mm_name"],
        "path": p,
    })
  return choices


def is_guest_question(text: str) -> bool:
  t = text.strip().lower()
  question_markers = [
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
      "can i",
  ]
  has_marker = any(m in t for m in question_markers)
  looks_like_script = (
      "\n" in text
      or len(text) > 90
      or any(k in text for k in ("ဇာတ်ကောင်", "ဇာတ်ဝင်ခန်း", "Scene", "ဇာတ်ညွှန်"))
  )
  return has_marker and not looks_like_script


def answer_guest_question(text: str) -> str:
  t = text.lower()
  if "ကြာချိန်" in text or "စက္ကန့်" in text or "မိနစ်" in text:
    return (
        "ဂရုတစိုက် ဖြေကြားပေးပါတယ်ရှင့်—\n"
        "Video ကြာချိန်ကို 00:10 စက္ကန့်၊ 00:15 စက္ကန့်၊ 00:20 စက္ကန့်၊ 00:30 စက္ကန့်၊ "
        "00:45 စက္ကန့် နှင့် 01:00 မိနစ် အထိ ရွေးချယ်နိုင်ပါတယ်။ ဇာတ်ညွှန်ရှည်နေရင်လည်း "
        "အပိုင်းခြားပြီး ထုတ်မလား၊ ၁ မိနစ် ဇာတ်ညွှန်အပြည့် ဖန်တီးမလား ရွေးချယ်နိုင်ပါတယ်။"
    )
  if "စာတန်း" in text or "ဖောင့်" in text or "font" in t:
    return (
        "ဂရုတစိုက် ဖြေကြားပေးပါတယ်ရှင့်—\n"
        "ဇာတ်လမ်းဖန်တီးရာမှာ စာတန်းထိုးမယ်၊ မထိုးဘူး ဆိုတာ ရွေးချယ်နိုင်ပါတယ်။ "
        "စာတန်းထိုးမယ်ဆိုရင် မြန်မာအလှဖောင့်မျိုးစုံထဲက ကြိုက်နှစ်သက်ရာ မြန်မာဖောင့်နာမည်ကို "
        "ရွေးချယ်ပြီး မြန်မာစာ မှန်ကန်စွာ ထိုးပေးပါမယ်။"
    )
  if "ဓာတ်ပုံ" in text or "ဇာတ်ညွှန်" in text or "photo" in t:
    return (
        "ဂရုတစိုက် ဖြေကြားပေးပါတယ်ရှင့်—\n"
        "ဇာတ်လမ်း ဇာတ်ညွှန်စာသားနဲ့ ဓာတ်ပုံတွေကို ပို့ပေးပါ။ Bot က ဇာတ်ညွှန်နဲ့ ဓာတ်ပုံကို "
        "သေချာစစ်ဆေးပြီး ဇာတ်လမ်းအစီအစဉ်အတိုင်း မြန်မာစကားပြော AI ဇာတ်လမ်း video အတိုလေး "
        "အမြန်ဖန်တီးပေးပါမယ်။"
    )
  return (
      "မင်္ဂလာပါရှင့်၊ မေးခွန်းအတွက် ကျေးဇူးတင်ပါတယ်။\n"
      "ဒီ Bot မှာ ဇာတ်လမ်း ဇာတ်ညွှန် နဲ့ ဓာတ်ပုံတွေ ပို့ပြီး မြန်မာစကားပြော AI ဇာတ်လမ်း video "
      "အမြန်ဖန်တီးနိုင်ပါတယ်။ ဇာတ်ညွှန်ပို့ပြီးနောက် ကြာချိန်၊ အပိုင်းခွဲ/အပြည့်၊ စာတန်းထိုး/မထိုး နဲ့ "
      "မြန်မာအလှဖောင့်များကို အဆင့်ဆင့် ရွေးချယ်နိုင်ပါတယ်ရှင့်။"
  )


def verify_and_inspect_inputs(
    script_lines: list[str], photos: list[str]
) -> tuple[bool, str]:
  valid_lines = [ln.strip() for ln in script_lines if ln.strip()]
  valid_photos = [p for p in photos if Path(p).exists()]

  if not valid_lines and not valid_photos:
    return (
        False,
        "ဇာတ်ညွှန်စာသား နှင့် ဓာတ်ပုံများ မတွေ့ရှိသေးပါ။ ဇာတ်လမ်း ဇာတ်ညွှန်နှင့် ဓာတ်ပုံကို အရင်ပို့ပေးပါ။",
    )
  if not valid_lines:
    return (
        False,
        "ဇာတ်လမ်း ဇာတ်ညွှန်စာသား မပါဝင်သေးပါ။ ဇာတ်လမ်းစာသားကို ရိုက်ပို့ပေးပါ။",
    )

  report = (
      "ဇာတ်ညွှန်နှင့် ဓာတ်ပုံ စစ်ဆေးမှု ပြီးပါပြီ-\n"
      f"• ဇာတ်ညွှန် အပိုင်း/စာကြောင်း: {len(valid_lines)} ခု\n"
      f"• ဓာတ်ပုံ အရေအတွက်: {len(valid_photos)} ပုံ\n"
      "• ဇာတ်လမ်းအစီအစဉ်အတိုင်း စီစဉ်ပြီးပါပြီ။"
  )
  return True, report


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
    # စာကြောင်းအလွန်ရှည်ရင် ဝါကျ/ပုဒ်ဖြတ်အလိုက် ခွဲယူသည်
    for sub in re.split(r"[။.!?]+", b):
      s = sub.strip()
      if s:
        parts.append(s)
  return parts[:12]


async def text_to_mm_audio(
    text: str, out_mp3: Path, voice: str = "my-MM-NilarNeural"
):
  communicate = edge_tts.Communicate(text=text, voice=voice)
  await communicate.save(str(out_mp3))


def prepare_scene_image(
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

    short_sub = scene_text.strip()[:38]
    draw.rectangle([(36, h - 250), (w - 36, h - 100)], fill=(0, 0, 0))
    draw.text((54, h - 205), short_sub, fill="#FACC15", font=font)

  img.save(out_img)


def render_fast_scene_clip(
    img_path: Path, audio_path: Path, seg_duration: float, out_mp4: Path
):
  dur = max(1.5, round(seg_duration, 2))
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
      "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,setsar=1",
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


def concat_scene_clips(clip_paths: list[Path], out_final: Path):
  list_file = out_final.parent / f"{out_final.stem}_list.txt"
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
      str(out_final),
  ]
  subprocess.run(cmd, capture_output=True, text=True, check=True)
  list_file.unlink(missing_ok=True)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
  context.user_data.clear()
  await update.message.reply_text(
      "မင်္ဂလာပါ! မြန်မာစကားပြော AI ဇာတ်လမ်း Video Bot မှ ကြိုဆိုပါတယ်။\n\n"
      "• ဇာတ်လမ်း ဇာတ်ညွှန်စာသား နှင့် ဓာတ်ပုံများ ပို့ပေးပါ။\n"
      "• ပြီးလျှင် 'ဒီဇာတ်လမ်း video ဖန်တီးပေးပါ' လို့ ပို့ပါ သို့မဟုတ် ခလုတ်နှိပ်ပါ။\n"
      "• မေးခွန်းများလည်း ဂရုတစိုက် မေးမြန်းနိုင်ပါတယ်ရှင့်။"
  )


async def ask_duration_choice(msg):
  rows = [
      [
          InlineKeyboardButton(DURATION_CHOICES[0][1], callback_data="dur_00:10"),
          InlineKeyboardButton(DURATION_CHOICES[1][1], callback_data="dur_00:15"),
          InlineKeyboardButton(DURATION_CHOICES[2][1], callback_data="dur_00:20"),
      ],
      [
          InlineKeyboardButton(DURATION_CHOICES[3][1], callback_data="dur_00:30"),
          InlineKeyboardButton(DURATION_CHOICES[4][1], callback_data="dur_00:45"),
          InlineKeyboardButton(DURATION_CHOICES[5][1], callback_data="dur_01:00"),
      ],
  ]
  await msg.edit_text(
      "Video ဇာတ်လမ်း ကြာချိန်ကို ရွေးချယ်ပါ-",
      reply_markup=InlineKeyboardMarkup(rows),
  )


async def ask_split_or_full(msg, ud: dict):
  lines = ud.get("script_lines", [])
  total_chars = sum(len(x) for x in lines)
  if len(lines) >= 3 or total_chars >= 140:
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "အပိုင်းခြားပြီး ထုတ်မည်", callback_data="split_parts"
            )
        ],
        [
            InlineKeyboardButton(
                "၁ မိနစ် ဇာတ်ညွှန်အပြည့်ပဲ ဖန်တီးမည်", callback_data="split_full_1m"
            )
        ],
    ])
    await msg.edit_text(
        "ဇာတ်ညွှန်က ရှည်လျားနေပါသည် (၁ မိနစ်ဝန်းကျင်/အပိုင်းများစွာ ပါဝင်နိုင်ပါသည်)။\n"
        "အပိုင်းခြားပြီး ထုတ်မလား၊ ၁ မိနစ် ဇာတ်ညွှန်အပြည့်ပဲ ဖန်တီးမလား ရွေးချယ်ပါ-",
        reply_markup=kb,
    )
  else:
    ud["split_mode"] = "full"
    await ask_subtitle_choice(msg)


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
  rows = []
  for idx, item in enumerate(choices):
    rows.append([
        InlineKeyboardButton(
            f"ဖောင့်: {item['name']}", callback_data=f"mmfont_{idx}"
        )
    ])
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
      ok, report = verify_and_inspect_inputs(script_lines, photos)
      if not ok:
        await update.message.reply_text(report)
        return
      status = await update.message.reply_text(report)
      await ask_duration_choice(status)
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
    ok, report = verify_and_inspect_inputs(
        ud.get("script_lines", []), ud.get("photos", [])
    )
    if not ok:
      await query.message.edit_text(report)
      return
    await query.message.edit_text(report)
    await ask_duration_choice(query.message)

  elif data.startswith("dur_"):
    dur_code = data.split("_", 1)[1]
    matched = next(
        (d for d in DURATION_CHOICES if d[0] == dur_code), DURATION_CHOICES[2]
    )
    ud["duration_label"] = matched[1]
    ud["target_seconds"] = matched[2]
    await ask_split_or_full(query.message, ud)

  elif data == "split_parts":
    ud["split_mode"] = "parts"
    await ask_subtitle_choice(query.message)

  elif data == "split_full_1m":
    ud["split_mode"] = "full_1m"
    ud["target_seconds"] = 60
    ud["duration_label"] = "01:00 မိနစ်"
    await ask_subtitle_choice(query.message)

  elif data == "sub_no":
    ud["add_subtitle"] = False
    ud["selected_font_path"] = None
    await generate_story_video(query.message, ud)

  elif data == "sub_yes":
    ud["add_subtitle"] = True
    await ask_myanmar_font_choice(query.message)

  elif data.startswith("mmfont_"):
    idx = int(data.split("_", 1)[1])
    choices = get_myanmar_font_choices()
    chosen = choices[idx] if idx < len(choices) else choices[0]
    ud["selected_font_path"] = str(chosen["path"]) if chosen["path"] else None
    await query.message.edit_text(
        f"ရွေးချယ်ထားသော မြန်မာအလှဖောင့်: {chosen['name']}\nVideo ကို အမြန်ဖန်တီးနေပါသည်..."
    )
    await generate_story_video(query.message, ud)


async def generate_story_video(msg, ud: dict):
  ok, _report = verify_and_inspect_inputs(
      ud.get("script_lines", []), ud.get("photos", [])
  )
  if not ok:
    await msg.reply_text(
        "ဇာတ်ညွှန်စာသား မရှိသေးပါ။ ကျေးဇူးပြု၍ ဇာတ်ညွှန်ပို့ပြီး ထပ်စမ်းပါ။"
    )
    return

  status = await msg.reply_text(
      "ဇာတ်လမ်း၊ ဓာတ်ပုံ နှင့် ရွေးချယ်ချက်များကို စစ်ဆေးပြီး Video အမြန်ဖန်တီးနေပါသည်..."
  )
  all_lines = [ln.strip() for ln in ud.get("script_lines", []) if ln.strip()]
  photos = [Path(p) for p in ud.get("photos", []) if Path(p).exists()]
  target_sec = float(ud.get("target_seconds", 20))
  split_mode = ud.get("split_mode", "full")
  add_subtitle = bool(ud.get("add_subtitle", False))
  font_p = (
      Path(ud["selected_font_path"]) if ud.get("selected_font_path") else None
  )
  voice = MM_VOICES.get(ud.get("voice_key", "nilar"), "my-MM-NilarNeural")

  if split_mode == "parts" and len(all_lines) > 3:
    batches = [all_lines[i : i + 3] for i in range(0, len(all_lines), 3)][:3]
  else:
    batches = [all_lines[:6]]

  for b_idx, batch_lines in enumerate(batches):
    clips: list[Path] = []
    per_scene_sec = max(2.0, target_sec / max(len(batch_lines), 1))
    try:
      for s_idx, line in enumerate(batch_lines):
        mp3_p = WORK_DIR / f"{msg.chat_id}_b{b_idx}_s{s_idx}.mp3"
        img_p = WORK_DIR / f"{msg.chat_id}_b{b_idx}_s{s_idx}.jpg"
        clip_p = WORK_DIR / f"{msg.chat_id}_b{b_idx}_s{s_idx}.mp4"

        await text_to_mm_audio(line, mp3_p, voice=voice)
        chosen_photo = photos[s_idx % len(photos)] if photos else None
        prepare_scene_image(
            chosen_photo, line, img_p, add_subtitle=add_subtitle, font_path=font_p
        )
        render_fast_scene_clip(img_p, mp3_p, per_scene_sec, clip_p)

        clips.append(clip_p)
        mp3_p.unlink(missing_ok=True)
        img_p.unlink(missing_ok=True)

      out_mp4 = WORK_DIR / f"{msg.chat_id}_story_{b_idx}.mp4"
      concat_scene_clips(clips, out_mp4)

      part_note = (
          f" (အပိုင်း {b_idx + 1}/{len(batches)})" if len(batches) > 1 else ""
      )
      with open(out_mp4, "rb") as vid_fp:
        await msg.reply_video(
            video=vid_fp,
            caption=f"မြန်မာစကားပြော ဇာတ်လမ်း Video ပြီးပါပြီ{part_note}!",
        )
      out_mp4.unlink(missing_ok=True)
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
