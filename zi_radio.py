# Rahal Radio - 24/7 YouTube live encoder (runs on a free Kaggle CPU kernel).
# Pulls the public catalogue from studio.irahal.online, builds one continuous
# audio loop, renders a branded video frame with a live waveform and pushes
# RTMP to YouTube Live. Restarts ffmpeg on failure; exits cleanly before the
# 12h Kaggle session cap so the next session can take over.

import json
import os
import subprocess
import sys
import time
import urllib.request

API = "https://studio.irahal.online/api/tracks?scope=public&limit=200"
SITE = "https://studio.irahal.online"
STREAM_KEY = "7tg0-1fm5-f0jh-cxts-a037"
RTMP_BASE = os.environ.get("RTMP_BASE", "rtmp://a.rtmp.youtube.com/live2")
MAX_SECONDS = int(os.environ.get("MAX_SECONDS", str(11 * 3600 + 15 * 60)))
WORK = "/kaggle/working/radio" if os.path.isdir("/kaggle/working") else "/tmp/radio"
START = time.time()


def log(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)


def fetch(url, dest=None, timeout=120, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "zi-radio/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
            if dest:
                with open(dest, "wb") as f:
                    f.write(data)
            return data
        except Exception as e:  # noqa: BLE001
            last = e
            log("fetch failed", url, repr(e), "try", i + 1)
            time.sleep(5)
    raise RuntimeError("fetch failed for %s: %s" % (url, last))


def get_tracks():
    data = json.loads(fetch(API))
    out = []
    for t in data.get("tracks", []):
        audio = t.get("audioUrl")
        if not audio:
            continue
        if audio.startswith("/"):
            audio = SITE + audio
        cover = t.get("coverUrl") or ""
        if cover.startswith("/"):
            cover = SITE + cover
        out.append({
            "id": t.get("id"),
            "title": (t.get("title") or "Untitled").strip(),
            "audio": audio,
            "cover": cover,
        })
    return out


def make_brand(cover_path, out_path):
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    W, H = 1280, 720
    cover = Image.open(cover_path).convert("RGB")
    bg = cover.resize((W, H)).filter(ImageFilter.GaussianBlur(45)).point(lambda v: int(v * 0.40)).copy()
    art_size = 400
    art = cover.resize((art_size, art_size), Image.LANCZOS)
    ax, ay = (W - art_size) // 2, 34
    bg.paste(art, (ax, ay))
    d = ImageDraw.Draw(bg)
    d.rectangle([ax - 1, ay - 1, ax + art_size, ay + art_size], outline=(168, 85, 247), width=2)

    def font(size, bold=True):
        for p in (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ):
            if os.path.exists(p):
                return ImageFont.truetype(p, size)
        return ImageFont.load_default()

    rows = [
        ("RAHAL", font(58), (212, 160, 23), 452),
        ("DORGHAM RADIO  \u00b7  24/7", font(28), (230, 237, 243), 524),
        ("studio.irahal.online", font(21, False), (150, 162, 176), 566),
    ]
    for txt, f, col, y in rows:
        w = d.textlength(txt, font=f)
        d.text(((W - w) // 2, y), txt, font=f, fill=col)
    bg.save(out_path, "PNG")


def probe_duration(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True,
    )
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def build(tracks):
    os.makedirs(WORK, exist_ok=True)
    paths = []
    for i, t in enumerate(tracks):
        p = os.path.join(WORK, "%03d-%s.mp3" % (i, t["id"]))
        if not os.path.exists(p) or os.path.getsize(p) < 20000:
            fetch(t["audio"], p)
        paths.append(p)

    cover = os.path.join(WORK, "cover.png")
    if not os.path.exists(cover) or os.path.getsize(cover) < 5000:
        for t in tracks:
            if t["cover"]:
                try:
                    fetch(t["cover"], cover)
                    break
                except Exception as e:  # noqa: BLE001
                    log("cover failed", repr(e))
    if not os.path.exists(cover):
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x0b0e11:s=1200x1200:d=1",
             "-frames:v", "1", cover], check=False)

    brand = os.path.join(WORK, "brand.png")
    try:
        make_brand(cover, brand)
    except Exception as e:  # noqa: BLE001
        log("brand build failed", repr(e), "- using raw cover")
        brand = cover

    lst = os.path.join(WORK, "list.txt")
    with open(lst, "w") as f:
        for p in paths:
            f.write("file '%s'\n" % p)

    playlist = os.path.join(WORK, "playlist.mp3")
    r = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat",
         "-safe", "0", "-i", lst, "-ac", "2", "-ar", "44100", "-b:a", "192k", playlist],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise RuntimeError("concat failed: " + r.stderr[-400:])
    return playlist, brand, probe_duration(playlist)


def ffmpeg_cmd(playlist, brand, target):
    graph = (
        "[0:a]showwaves=s=1100x120:mode=cline:colors=0xD4A017:scale=sqrt:rate=25[wv];"
        "[1:v]scale=1280:720[bg];"
        "[bg][wv]overlay=(W-w)/2:596[v]"
    )
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin",
        "-re", "-stream_loop", "-1", "-i", playlist,
        "-loop", "1", "-framerate", "25", "-i", brand,
        "-filter_complex", graph,
        "-map", "[v]", "-map", "0:a",
        "-c:v", "libx264", "-preset", "veryfast", "-b:v", "1600k",
        "-maxrate", "1600k", "-bufsize", "3200k", "-pix_fmt", "yuv420p",
        "-g", "50", "-r", "25",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-f", "flv", target,
    ]


def run_once(playlist, brand, target, budget):
    """Run ffmpeg until it exits or the budget runs out."""
    cmd = ffmpeg_cmd(playlist, brand, target)
    log("starting encoder, budget %ds" % budget)
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, bufsize=1)
    deadline = time.time() + budget
    for line in p.stdout:
        line = line.rstrip()
        if line:
            log("ffmpeg:", line[:300])
        if time.time() > deadline:
            log("budget reached, stopping encoder")
            p.terminate()
            try:
                p.wait(timeout=25)
            except subprocess.TimeoutExpired:
                p.kill()
            return
    p.wait()
    log("encoder exited with", p.returncode)


def main():
    log("work dir", WORK)
    target = RTMP_BASE.rstrip("/") + "/" + STREAM_KEY
    tracks = get_tracks()
    if not tracks:
        log("no public tracks - nothing to stream")
        sys.exit(1)
    log("tracks", len(tracks), [t["title"][:24] for t in tracks])
    playlist, brand, dur = build(tracks)
    log("playlist", round(dur, 1), "seconds")

    failures = 0
    while True:
        left = MAX_SECONDS - (time.time() - START)
        if left < 120:
            log("session budget spent, exiting for the next session")
            return
        run_once(playlist, brand, target, int(left))
        failures += 1
        if failures % 10 == 0:
            log("re-downloading catalogue after", failures, "encoder restarts")
            try:
                tracks = get_tracks()
                playlist, brand, dur = build(tracks)
            except Exception as e:  # noqa: BLE001
                log("refresh failed", repr(e))
        time.sleep(5)


if __name__ == "__main__":
    main()
