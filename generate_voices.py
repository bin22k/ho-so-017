#!/usr/bin/env python3
"""Tạo file giọng nhân vật cho game HỒ SƠ SỐ 017 bằng ElevenLabs.

Chạy trên GitHub Actions (xem .github/workflows/voices.yml). Khóa API lấy từ biến môi trường
ELEVENLABS_API_KEY (GitHub Secrets), không bao giờ nằm trong trang web.
Chỉ dùng thư viện chuẩn của Python, không cần cài thêm gì.

Biến môi trường:
  ELEVENLABS_API_KEY   bắt buộc
  VOICE_TIERS          nhóm câu cần đọc, mặc định "core,narr" (core = lời nhân vật, narr = lời dẫn truyện)
  FORCE                "true" để tạo lại cả những câu đã có file
  VOICE_MAX_CHARS      giới hạn số ký tự dùng trong một lần chạy (0 = không giới hạn)
  ELEVENLABS_API_BASE  chỉ dùng khi thử nghiệm
"""
import json, os, sys, time, pathlib, datetime
import urllib.request, urllib.error

ROOT = pathlib.Path(__file__).resolve().parent
API = os.environ.get("ELEVENLABS_API_BASE", "https://api.elevenlabs.io").rstrip("/")
KEY = os.environ.get("ELEVENLABS_API_KEY", "").strip()
TIERS = [t.strip() for t in os.environ.get("VOICE_TIERS", "core,narr").split(",") if t.strip()]
FORCE = os.environ.get("FORCE", "false").strip().lower() in ("1", "true", "yes")
DELAY = float(os.environ.get("VOICE_DELAY", "0.4"))
MAX_CHARS = int(os.environ.get("VOICE_MAX_CHARS", "0") or 0)
AUDIO = ROOT / "audio"


def load(name):
    with open(ROOT / name, encoding="utf-8") as f:
        return json.load(f)


def detail_of(body):
    """Lấy (status, message) từ phản hồi lỗi của ElevenLabs."""
    try:
        j = json.loads(body)
    except Exception:
        return "", body[:200]
    d = j.get("detail", j) if isinstance(j, dict) else j
    if isinstance(d, dict):
        return str(d.get("status", "")), str(d.get("message", ""))
    return "", str(d)[:200]


def request(voice_id, text, cfg, vs, with_lang):
    url = "%s/v1/text-to-speech/%s?output_format=%s" % (API, voice_id, cfg.get("output_format", "mp3_44100_64"))
    payload = {"text": text, "model_id": cfg.get("model_id", "eleven_flash_v2_5"), "voice_settings": vs}
    if with_lang and cfg.get("language_code"):
        payload["language_code"] = cfg["language_code"]
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"xi-api-key": KEY, "Content-Type": "application/json", "Accept": "audio/mpeg"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # lỗi mạng
        return 0, str(e)


def voice_settings(v):
    vs = {"stability": v.get("stability", 0.5), "similarity_boost": v.get("similarity_boost", 0.75),
          "style": v.get("style", 0.0), "use_speaker_boost": v.get("use_speaker_boost", True)}
    if "speed" in v:
        vs["speed"] = v["speed"]
    return vs


def write_index(cfg):
    AUDIO.mkdir(exist_ok=True)
    ids = sorted(p.stem for p in AUDIO.glob("*.mp3") if p.stat().st_size > 0)
    with open(AUDIO / "index.json", "w", encoding="utf-8") as f:
        json.dump({"v": 1, "model": cfg.get("model_id"), "updated": datetime.datetime.utcnow().isoformat() + "Z", "ids": ids}, f, ensure_ascii=False)
    return len(ids)


def main():
    cfg = load("voices.json")
    lines = [l for l in load("voice-lines.json") if l["tier"] in TIERS]
    AUDIO.mkdir(exist_ok=True)
    if not KEY:
        print("LỖI: chưa có ELEVENLABS_API_KEY. Hãy thêm vào GitHub: Settings > Secrets and variables > Actions.")
        write_index(cfg)
        return 2
    voices = cfg["voices"]
    todo = [l for l in lines if FORCE or not (AUDIO / (l["id"] + ".mp3")).exists() or (AUDIO / (l["id"] + ".mp3")).stat().st_size == 0]
    print("Nhóm: %s | tổng %d câu | cần tạo %d câu | đã có %d câu" % (",".join(TIERS), len(lines), len(todo), len(lines) - len(todo)))
    used, done, failed, stop = 0, 0, [], None
    for l in todo:
        v = voices.get(l["speaker"]) or voices["narrator"]
        if not v.get("voice_id"):
            failed.append((l["id"], "thiếu voice_id cho " + l["speaker"]))
            continue
        if MAX_CHARS and used + len(l["text"]) > MAX_CHARS:
            stop = "đạt giới hạn %d ký tự cho lần chạy này" % MAX_CHARS
            break
        vs, with_lang, ok = voice_settings(v), True, False
        for attempt in range(4):
            status, body = request(v["voice_id"], l["text"], cfg, vs, with_lang)
            if status == 200 and body:
                (AUDIO / (l["id"] + ".mp3")).write_bytes(body)
                used += len(l["text"]); done += 1; ok = True
                print("  ✓ %-14s %-9s %3d ký tự" % (l["id"], l["speaker"], len(l["text"])))
                break
            st, msg = detail_of(body if isinstance(body, str) else "")
            if status in (401, 403) or st in ("detected_unusual_activity", "quota_exceeded", "insufficient_credits"):
                if st == "quota_exceeded" or st == "insufficient_credits":
                    stop = "hết hạn mức ký tự của tài khoản ElevenLabs (" + msg + ")"
                elif st == "detected_unusual_activity":
                    stop = ("ElevenLabs chặn gói Free khi gọi từ máy chủ của GitHub (unusual activity). "
                            "Cần nâng lên gói trả phí để dùng GitHub Actions.")
                else:
                    stop = "khóa API bị từ chối (%s %s)" % (status, msg)
                break
            if status in (400, 422) and with_lang and "language" in (msg or "").lower():
                with_lang = False
                continue
            if status == 429 or status >= 500 or status == 0:
                time.sleep(min(30, 1.5 * (2 ** attempt)))
                continue
            failed.append((l["id"], "%s %s" % (status, msg or body[:120] if isinstance(body, str) else status)))
            break
        else:
            failed.append((l["id"], "lỗi mạng hoặc máy chủ sau 4 lần thử"))
        if stop:
            break
        if not ok and not stop:
            pass
        time.sleep(DELAY)
    total = write_index(cfg)
    print("Xong: tạo mới %d câu (%d ký tự) | tổng số file giọng hiện có: %d" % (done, used, total))
    for i, why in failed:
        print("  ✗ %s: %s" % (i, why))
    if stop:
        print("DỪNG SỚM: " + stop)
        return 3
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
