#!/usr/bin/env python3
"""Tạo file giọng nhân vật tiếng Việt cho game HỒ SƠ SỐ 017 bằng Microsoft Edge Neural TTS (edge-tts).

Miễn phí, không cần API key. Có thể chạy trên GitHub Actions (xem .github/workflows/voices.yml)
hoặc trực tiếp trên máy cá nhân sau khi cài: pip install edge-tts

Biến môi trường:
  VOICE_TIERS      nhóm câu cần đọc, mặc định "core,narr" (core = lời nhân vật, narr = lời dẫn truyện)
  FORCE            "true" để tạo lại cả những câu đã có file
  VOICE_DELAY      thời gian nghỉ giữa mỗi câu (giây), mặc định "0.2"
  VOICE_MAX_CHARS  giới hạn số ký tự dùng trong một lần chạy (0 = không giới hạn)
"""
import asyncio
import datetime
import json
import os
import pathlib
import sys
import time

try:
    import edge_tts
except ImportError:
    edge_tts = None

ROOT = pathlib.Path(__file__).resolve().parent
TIERS = [t.strip() for t in os.environ.get("VOICE_TIERS", "core,narr").split(",") if t.strip()]
FORCE = os.environ.get("FORCE", "false").strip().lower() in ("1", "true", "yes")
DELAY = float(os.environ.get("VOICE_DELAY", "0.2"))
MAX_CHARS = int(os.environ.get("VOICE_MAX_CHARS", "0") or 0)
AUDIO = ROOT / "audio"


def load(name):
    with open(ROOT / name, encoding="utf-8") as f:
        return json.load(f)


def write_index(cfg):
    AUDIO.mkdir(exist_ok=True)
    ids = sorted(p.stem for p in AUDIO.glob("*.mp3") if p.stat().st_size > 0)
    updated = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    with open(AUDIO / "index.json", "w", encoding="utf-8") as f:
        json.dump({"v": 1, "model": cfg.get("model_id", "edge-tts"), "updated": updated, "ids": ids}, f, ensure_ascii=False)
    return len(ids)


async def synth_to_bytes(text, voice, rate="+0%", pitch="+0Hz"):
    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    chunks = []
    async for msg in comm.stream():
        if msg.get("type") == "audio":
            chunks.append(msg["data"])
    return b"".join(chunks)


async def run_all():
    cfg = load("voices.json")
    lines = [l for l in load("voice-lines.json") if l["tier"] in TIERS]
    AUDIO.mkdir(exist_ok=True)

    if edge_tts is None:
        print("LỖI: chưa cài thư viện edge-tts. Chạy: pip install edge-tts")
        write_index(cfg)
        return 2

    voices = cfg["voices"]
    todo = [
        l for l in lines
        if FORCE or not (AUDIO / (l["id"] + ".mp3")).exists() or (AUDIO / (l["id"] + ".mp3")).stat().st_size == 0
    ]
    print("Nhóm: %s | tổng %d câu | cần tạo %d câu | đã có %d câu" % (
        ",".join(TIERS), len(lines), len(todo), len(lines) - len(todo)
    ))

    used, done, failed, stop = 0, 0, [], None
    for l in todo:
        v = voices.get(l["speaker"]) or voices["narrator"]
        voice_name = v.get("voice")
        if not voice_name:
            failed.append((l["id"], "thiếu tên giọng (voice) cho " + l["speaker"]))
            continue
        if MAX_CHARS and used + len(l["text"]) > MAX_CHARS:
            stop = "đạt giới hạn %d ký tự cho lần chạy này" % MAX_CHARS
            break

        rate = v.get("rate", "+0%")
        pitch = v.get("pitch", "+0Hz")
        ok = False
        last_err = ""
        for attempt in range(4):
            try:
                data = await asyncio.wait_for(synth_to_bytes(l["text"], voice_name, rate=rate, pitch=pitch), timeout=60)
                if data:
                    out_file = AUDIO / (l["id"] + ".mp3")
                    tmp_file = AUDIO / (l["id"] + ".mp3.tmp")
                    tmp_file.write_bytes(data)
                    tmp_file.replace(out_file)
                    used += len(l["text"])
                    done += 1
                    ok = True
                    print("  ✓ %-14s %-9s %3d ký tự (%d bytes)" % (l["id"], l["speaker"], len(l["text"]), len(data)))
                    break
                last_err = "phản hồi âm thanh rỗng"
            except Exception as e:
                last_err = str(e)
            await asyncio.sleep(min(15, 1.5 * (2 ** attempt)))

        if not ok:
            failed.append((l["id"], last_err or "lỗi sau 4 lần thử"))

        if DELAY > 0:
            await asyncio.sleep(DELAY)

    total = write_index(cfg)
    print("Xong: tạo mới %d câu (%d ký tự) | tổng số file giọng hiện có: %d" % (done, used, total))
    for i, why in failed:
        print("  ✗ %s: %s" % (i, why))
    if stop:
        print("DỪNG SỚM: " + stop)
        return 3
    return 1 if failed else 0


def main():
    return asyncio.run(run_all())


if __name__ == "__main__":
    sys.exit(main())
