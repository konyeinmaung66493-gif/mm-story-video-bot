import asyncio
import json
import math
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import edge_tts
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ==========================================
# 1. CONFIGURATION & CONSTANTS
# ==========================================
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "9151092727:AAHah6MO03tQHDr-vFQ4XYUAYZWMRV9aFmo")
WORK_DIR = Path("bot_workspace")
WORK_DIR.mkdir(parents=True, exist_ok=True)

MAX_SCRIPT_SECONDS = 60 * 60          # 00:60:00 (၆၀ မိနစ် / ၁ နာရီ)
MAX_SINGLE_VIDEO_SECONDS = 20 * 60    # 00:20:00 (ဗီဒီယိုတစ်ပိုင်း အများဆုံး ၂၀ မိနစ်)
DEFAULT_MIN_VIDEO_SECONDS = 60        # 00:01:00 (၁ မိနစ်)

# မြန်မာစကားပြော အသံ (Free Edge TTS Burmese Voices)
BURMESE_VOICES = {
    "male": "my-MM-ThihaNeural",
    "female": "my-MM-NilarNeural",
}


@dataclass
class SceneCue:
    start_sec: int
    end_sec: int
    camera_motion: str
    face_and_body_motion: str
    burmese_dialogue: str
    speaker_gender: str = "male"


# နမူနာ ၁၅ စက္ကန့် ဟာသဇာတ်ညွှန်း (မြန်မာစကားပြော)
DEFAULT_15S_COMEDY_SCENES: List[SceneCue] = [
    SceneCue(
        start_sec=0,
        end_sec=5,
        camera_motion="medium_wide_steady",
        face_and_body_motion="မီးခိုးရောင်အင်္ကျီဝတ်သူ ပြုံးရယ်ရင်း လယ်ကွင်းဘက် ခေါင်းစောင်းကြည့်၊ ကျန်သူငယ်ချင်းများ အံ့ဩတကြီး လှည့်ကြည့်",
        burmese_dialogue="ဟေ့ကောင်တွေ... ဟိုလယ်ကွင်းထဲမှာ ရွှေထုပ်ကြီး ကျနေသလားပဲ!",
        speaker_gender="male",
    ),
    SceneCue(
        start_sec=5,
        end_sec=10,
        camera_motion="slow_push_in",
        face_and_body_motion="အနက်ရောင်အင်္ကျီဝတ်သူ မျက်လုံးပြူးပြီး ရှေ့ကိုင်းလာ၊ အပြာရောင်အင်္ကျီဝတ်သူ မျက်မှောင်ကြုတ်ပြီး ခေါင်းခါပြ",
        burmese_dialogue="ဟုတ်လို့လားကွာ... သွားကောက်ကြရအောင်! မယုံပါဘူးကွာ၊ မင်းကလည်း လျှောက်ပြောနေပြန်ပြီ။",
        speaker_gender="male",
    ),
    SceneCue(
        start_sec=10,
        end_sec=15,
        camera_motion="comedic_snap_zoom",
        face_and_body_motion="မီးခိုးရောင်အင်္ကျီဝတ်သူ ဟက်ဟက်ပက်ပက် ရယ်မောပြီး ခေါင်းနောက်လန်၊ ကျန်သုံးယောက် စိတ်ပျက်ရယ်မောကြ",
        burmese_dialogue="ဟားဟား... လယ်ကွင်းထဲ ရွှေထုပ်လာရှာနေကြတယ်ကွာ!",
        speaker_gender="male",
    ),
]


# ==========================================
# 2. TIME FORMATTING & SPLITTING LOGIC
# ==========================================
def format_hms(total_seconds: int) -> str:
    """စက္ကန့်ကို HH:MM:SS ပုံစံပြောင်းသည်။"""
    total_seconds = max(0, int(total_seconds))
    h = total_seconds // 3600
    m = (total_seconds % 3600) // 60
    s = total_seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def parse_duration_input(text: str) -> Tuple[Optional[int], Optional[str]]:
    """
    အသုံးပြုသူရိုက်ထည့်သော အချိန်ကို စက္ကန့်အဖြစ် ပြောင်းသည်။
    - ၆၀ မိနစ် (၃၆၀၀ စက္ကန့်) ကျော်ပါက သတ်မှတ်စာသားအတိုင်း ပယ်ချသည်။
    """
    cleaned = text.strip().lower()

    # HH:MM:SS သို့မဟုတ် MM:SS format
    if ":" in cleaned:
        parts = cleaned.split(":")
        try:
            nums = [int(p.strip()) for p in parts]
        except ValueError:
            return None, "အချိန်ဖော်မက် မှားယွင်းနေပါသည်။ ဥပမာ- 00:00:15, 00:00:45, 00:15:00, 00:60:00"

        if len(nums) == 3:
            seconds = nums[0] * 3600 + nums[1] * 60 + nums[2]
        elif len(nums) == 2:
            # MM:SS (ဥပမာ 60:00 ဆိုလျှင် ၆၀ မိနစ် = ၃၆၀၀ စက္ကန့်)
            seconds = nums[0] * 60 + nums[1]
        else:
            return None, "အချိန်ဖော်မက် မှားယွင်းနေပါသည်။"
    else:
        # ဂဏန်းသက်သက် သို့မဟုတ် စက္ကန့်/မိနစ် စာသား
        digits = "".join(ch for ch in cleaned if ch.isdigit())
        if not digits:
            return None, "ကျေးဇူးပြု၍ အချိန်ကို မှန်ကန်စွာ ထည့်သွင်းပါ။"
        val = int(digits)
        if "မိနစ်" in cleaned or "min" in cleaned:
            seconds = val * 60
        elif "နာရီ" in cleaned or "hour" in cleaned or "hr" in cleaned:
            seconds = val * 3600
        else:
            seconds = val

    if seconds <= 0:
        return None, "အချိန်သည် 0 ထက် ကြီးရပါမည်။"

    if seconds > MAX_SCRIPT_SECONDS:
        return None, "အချိန် ၆၀:၀၀ မီနစ်အထက် video များလက်မခံသေးပါ"

    return seconds, None


def get_split_options_for_duration(total_sec: int) -> List[Tuple[str, int]]:
    """
    ဇာတ်ညွှန်အရှည် (စက္ကန့် / မိနစ်) ပေါ်မူတည်ပြီး အပိုင်းခွဲရွေးချယ်စရာ (label, chunk_seconds) ထုတ်ပေးသည်။
    - ဗီဒီယိုတစ်ပိုင်းချင်းစီသည် MAX_SINGLE_VIDEO_SECONDS (၁၂၀၀ စက္ကန့် = ၂၀ မိနစ်) ထက် မကျော်ရ။
    """
    if total_sec <= 60:
        # ၁ မိနစ်အောက် (ဥပမာ 00:00:15, 00:00:45): အပိုင်းခွဲမလား သို့မဟုတ် တစ်ပိုင်းတည်းလား မေးမည်
        options: List[Tuple[str, int]] = [(f"အပိုင်းခွဲမည် ({total_sec // 2}s စီ - ၂ ပိုင်း)", max(1, total_sec // 2))]
        if total_sec >= 15:
            options.append(("တစ်ပိုင်းတည်း (ခွဲမည်မဟုတ်ပါ)", total_sec))
        return options

    # ၁ မိနစ်အထက် (ဥပမာ 15m, 60m) -> အများဆုံး 20m (1200s) အထိသာ တစ်ပိုင်းချင်း ခွင့်ပြု
    candidate_chunks = [5 * 60, 10 * 60, 15 * 60, 20 * 60]
    options = []
    for chunk in candidate_chunks:
        if chunk <= total_sec and chunk <= MAX_SINGLE_VIDEO_SECONDS:
            part_count = math.ceil(total_sec / chunk)
            options.append((f"{chunk // 60} မိနစ်စီ ({part_count} ပိုင်း)", chunk))

    if not options:
        capped = min(total_sec, MAX_SINGLE_VIDEO_SECONDS)
        options.append((f"{format_hms(capped)} စီ ({math.ceil(total_sec / capped)} ပိုင်း)", capped))

    return options


def build_segments(total_sec: int, chunk_sec: int) -> List[Tuple[int, int, int]]:
    """
    (part_number, start_sec, end_sec) list ထုတ်ပေးသည်။
    တစ်ပိုင်းချင်းစီသည် 00:20:00 (1200s) ထက် မကျော်စေရ။
    """
    safe_chunk = max(1, min(chunk_sec, MAX_SINGLE_VIDEO_SECONDS))
    segments: List[Tuple[int, int, int]] = []
    part_num = 1
    current = 0
    while current < total_sec:
        end = min(current + safe_chunk, total_sec)
        segments.append((part_num, current, end))
        current = end
        part_num += 1
    return segments


def expand_scenes_to_duration(base_scenes: List[SceneCue], target_sec: int) -> List[SceneCue]:
    """ဇာတ်ညွှန်အရှည်အလိုက် scene များကို ညှိပေးသည်။"""
    base_total = sum(max(1, s.end_sec - s.start_sec) for s in base_scenes)
    if base_total <= 0:
        return [SceneCue(0, target_sec, "medium_wide_steady", "သဘာဝအတိုင်း စကားပြောလှုပ်ရှားခြင်း", "မင်္ဂလာပါခင်ဗျာ။", "male")]

    expanded: List[SceneCue] = []
    cursor = 0
    idx = 0
    while cursor < target_sec:
        src = base_scenes[idx % len(base_scenes)]
        dur = max(1, src.end_sec - src.start_sec)
        end = min(cursor + dur, target_sec)
        expanded.append(
            SceneCue(
                start_sec=cursor,
                end_sec=end,
                camera_motion=src.camera_motion,
                face_and_body_motion=src.face_and_body_motion,
                burmese_dialogue=src.burmese_dialogue,
                speaker_gender=src.speaker_gender,
            )
        )
        cursor = end
        idx += 1
    return expanded


# ==========================================
# 3. BURMESE VOICE (TTS) & VIDEO RENDERING
# ==========================================
async def synthesize_burmese_voice(text: str, out_mp3: Path, gender: str = "male") -> None:
    """မြန်မာစကားပြော အသံဖိုင် (MP3) ကို edge-tts ဖြင့် ပီပီသသ ထုတ်ပေးသည်။"""
    voice = BURMESE_VOICES.get(gender, BURMESE_VOICES["male"])
    communicate = edge_tts.Communicate(text=text, voice=voice)
    await communicate.save(str(out_mp3))


def get_media_duration_seconds(media_path: Path) -> float:
    """ffprobe ဖြင့် audio/video ကြာချိန်ကို စစ်ဆေးသည်။"""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(res.stdout.strip())


def build_motion_filter(motion_type: str, duration_sec: int, width: int = 1280, height: int = 720) -> str:
    """
    ဓာတ်ပုံငြိမ်ကြီး မဖြစ်စေရန် ဇာတ်ညွှန်အလိုက် ကင်မရာ/မြင်ကွင်း လှုပ်ရှားမှု filter တည်ဆောက်သည်။
    (မှတ်ချက်: စာတန်း drawtext လုံးဝမထည့်ပါ)
    """
    fps = 24
    total_frames = max(24, int(duration_sec * fps))

    if motion_type == "slow_push_in":
        zoom_expr = f"1+0.12*(on/{total_frames})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion_type == "comedic_snap_zoom":
        zoom_expr = f"1+0.18*sin(min(1,on/({total_frames}*0.35))*3.14159/2)"
        x_expr = f"iw/2-(iw/zoom/2)+sin(on*0.7)*8"
        y_expr = f"ih/2-(ih/zoom/2)+cos(on*0.9)*5"
    else:
        # သဘာဝအသက်ရှူ/လှုပ်ရှားဟန် gentle breathing pan/zoom
        zoom_expr = f"1+0.05*sin(on/{max(1, total_frames)}*3.14159)"
        x_expr = f"iw/2-(iw/zoom/2)+sin(on*0.08)*12"
        y_expr = f"ih/2-(ih/zoom/2)+cos(on*0.06)*6"

    return (
        f"scale={width*2}:{height*2},"
        f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':d={total_frames}:s={width}x{height}:fps={fps},"
        f"format=yuv420p"
    )


async def render_single_video_part(
    photo_path: Path,
    scenes: List[SceneCue],
    part_num: int,
    start_sec: int,
    end_sec: int,
    out_mp4: Path,
) -> None:
    """
    သတ်မှတ်အပိုင်း (start_sec -> end_sec) အတွက် မြန်မာစကားပြော အသံနှင့် လှုပ်ရှားမှု ဗီဒီယိုကို ပေါင်းစပ်ထုတ်ပေးသည်။
    """
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg မရှိသေးပါ။ ကျေးဇူးပြု၍ ffmpeg ကို install လုပ်ပါ။")

    part_dir = WORK_DIR / f"part_{part_num}_{start_sec}_{end_sec}"
    part_dir.mkdir(parents=True, exist_ok=True)

    clip_files: List[Path] = []
    segment_dur = max(1, end_sec - start_sec)

    # သက်ဆိုင်ရာ အချိန်အပိုင်းအတွင်း ကျရောက်သော scene များကို စစ်ထုတ်
    overlapping = [
        s for s in scenes if s.end_sec > start_sec and s.start_sec < end_sec
    ]
    if not overlapping:
        overlapping = [
            SceneCue(start_sec, end_sec, "medium_wide_steady", "သဘာဝအတိုင်း စကားပြောခြင်း", "မင်္ဂလာပါခင်ဗျာ။", "male")
        ]

    for idx, cue in enumerate(overlapping):
        s_start = max(cue.start_sec, start_sec)
        s_end = min(cue.end_sec, end_sec)
        dur = max(1, s_end - s_start)

        voice_mp3 = part_dir / f"voice_{idx}.mp3"
        await synthesize_burmese_voice(cue.burmese_dialogue, voice_mp3, cue.speaker_gender)

        # အသံဖိုင်ကို သတ်မှတ်စက္ကန့် (dur) နဲ့ ကိုက်ညီအောင် ညှိခြင်း (pad or trim)
        aligned_audio = part_dir / f"aligned_{idx}.aac"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(voice_mp3),
                "-af",
                f"apad,atrim=0:{dur},asetpts=PTS-STARTPTS",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                str(aligned_audio),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        # ဓာတ်ပုံ + လှုပ်ရှားမှု (camera motion) + မြန်မာအသံ ပေါင်းစပ်
        vf_filter = build_motion_filter(cue.camera_motion, dur)
        clip_mp4 = part_dir / f"clip_{idx}.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                str(photo_path),
                "-i",
                str(aligned_audio),
                "-vf",
                vf_filter,
                "-t",
                str(dur),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(clip_mp4),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        clip_files.append(clip_mp4)

    # Clip များကို တစ်ဆက်တည်း ပေါင်းစပ် (စာတန်း လုံးဝမပါ)
    concat_list = part_dir / "concat.txt"
    with concat_list.open("w", encoding="utf-8") as f:
        for cf in clip_files:
            f.write(f"file '{cf.resolve()}'\n")

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-t",
            str(segment_dur),
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(out_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


# ==========================================
# 4. TELEGRAM BOT HANDLERS
# ==========================================
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.clear()
    msg = (
        "မင်္ဂလာပါ! ကျေးလက်ဟာသ ဗီဒီယိုဖန်တီးသူ Bot မှ ကြိုဆိုပါတယ်။ (အခမဲ့စနစ်)\n\n"
        "စတင်ရန် အဆင့်များ:\n"
        "1️⃣ ဓာတ်ပုံတစ်ပုံ ပို့ပေးပါ။\n"
        "2️⃣ ဇာတ်ညွှန်အရှည် (ဥပမာ `00:00:15`, `00:00:45`, `00:15:00`, `00:60:00`) ရိုက်ထည့်ပါ။\n"
        "   *(မှတ်ချက်: ၆၀:၀၀ မိနစ်အထက် ဗီဒီယိုများ လက်မခံပါ)*\n\n"
        "ကျေးဇူးပြု၍ ဓာတ်ပုံကို အရင်ပို့ပေးပါ။"
    )
    await update.message.reply_text(msg)


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    photo = update.message.photo[-1]
    tg_file = await photo.get_file()
    user_id = update.effective_user.id
    photo_path = WORK_DIR / f"user_{user_id}_photo.jpg"
    await tg_file.download_to_drive(custom_path=str(photo_path))

    context.user_data["photo_path"] = str(photo_path)
    context.user_data["scenes"] = DEFAULT_15S_COMEDY_SCENES

    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("00:00:15 (၁၅ စက္ကန့်)", callback_data="dur_15"),
                InlineKeyboardButton("00:00:45 (၄၅ စက္ကန့်)", callback_data="dur_45"),
            ],
            [
                InlineKeyboardButton("00:15:00 (၁၅ မိနစ်)", callback_data="dur_900"),
                InlineKeyboardButton("00:60:00 (၆၀ မိနစ်)", callback_data="dur_3600"),
            ],
        ]
    )

    await update.message.reply_text(
        "ဓာတ်ပုံကို လက်ခံရရှိပါပြီ။\n"
        "ဇာတ်ညွှန်အရှည်ကို ရွေးချယ်ပါ သို့မဟုတ် အချိန်ရိုက်ထည့်ပါ (ဥပမာ `00:00:15`၊ `00:00:45`၊ `00:15:00`၊ `00:60:00`):",
        reply_markup=keyboard,
    )


async def _process_selected_duration(update: Update, context: ContextTypes.DEFAULT_TYPE, total_sec: int, reply_target) -> None:
    if total_sec > MAX_SCRIPT_SECONDS:
        await reply_target.reply_text("အချိန် ၆၀:၀၀ မီနစ်အထက် video များလက်မခံသေးပါ")
        return

    context.user_data["total_sec"] = total_sec
    options = get_split_options_for_duration(total_sec)

    buttons = [
        [InlineKeyboardButton(label, callback_data=f"split_{chunk_sec}")]
        for label, chunk_sec in options
    ]

    formatted_dur = format_hms(total_sec)
    if total_sec == 15:
        question = "00:00:15 စက္ကန့်ကို အပိုင်းခွဲခြားချင်ပါသလား?"
    elif total_sec == 45:
        question = "00:00:45 စက္ကန့်ကို အပိုင်းခွဲခြားချင်သလား?"
    else:
        question = f"{formatted_dur} အရှည်အတွက် မည်သို့ အပိုင်းခွဲခြားလိုပါသလဲ? (ဗီဒီယိုတစ်ပိုင်းလျှင် 00:20:00 အထိသာ ထုတ်ပေးပါမည်)"

    await reply_target.reply_text(question, reply_markup=InlineKeyboardMarkup(buttons))


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text.strip()
    if "photo_path" not in context.user_data:
        await update.message.reply_text("ကျေးဇူးပြု၍ ဓာတ်ပုံကို အရင်ပို့ပေးပါ။")
        return

    seconds, err = parse_duration_input(text)
    if err:
        await update.message.reply_text(err)
        return

    await _process_selected_duration(update, context, seconds, update.message)


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    data = query.data

    if "photo_path" not in context.user_data:
        await query.message.reply_text("ဓာတ်ပုံပြန်ပို့ပြီး ထပ်မံကြိုးစားပါ။")
        return

    if data.startswith("dur_"):
        total_sec = int(data.split("_")[1])
        await _process_selected_duration(update, context, total_sec, query.message)
        return

    if data.startswith("split_"):
        chunk_sec = int(data.split("_")[1])
        total_sec = int(context.user_data.get("total_sec", 15))
        photo_path = Path(context.user_data["photo_path"])
        base_scenes: List[SceneCue] = context.user_data.get("scenes", DEFAULT_15S_COMEDY_SCENES)

        segments = build_segments(total_sec, chunk_sec)
        full_scenes = expand_scenes_to_duration(base_scenes, total_sec)

        await query.message.reply_text(
            f"စုစုပေါင်း အပိုင်း ({len(segments)}) ပိုင်း ခွဲခြားပြီး မြန်မာစကားပြော အသံနှင့် လှုပ်ရှားမှု ဗီဒီယိုများကို စတင်ထုတ်လုပ်နေပါသည်..."
        )

        for part_num, s_start, s_end in segments:
            out_video = WORK_DIR / f"out_part_{part_num}.mp4"
            try:
                await render_single_video_part(
                    photo_path=photo_path,
                    scenes=full_scenes,
                    part_num=part_num,
                    start_sec=s_start,
                    end_sec=s_end,
                    out_mp4=out_video,
                )
                caption = (
                    f"အပိုင်း {part_num}/{len(segments)} "
                    f"({format_hms(s_start)} - {format_hms(s_end)})"
                )
                with out_video.open("rb") as vf:
                    await query.message.reply_video(video=vf, caption=caption)
            except Exception as exc:
                await query.message.reply_text(f"အပိုင်း {part_num} ထုတ်လုပ်ရာတွင် အခက်အခဲရှိခဲ့ပါသည်: {exc}")


def main() -> None:
    if BOT_TOKEN == "YOUR_BOT_TOKEN_HERE":
        raise ValueError("TELEGRAM_BOT_TOKEN environment variable သို့မဟုတ် BOT_TOKEN ကို ထည့်သွင်းပါ။")

    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(CallbackQueryHandler(handle_callback))

    print("Burmese Comedy Video Bot is running...")
    app.run_polling()


if __name__ == "__main__":
    main()
