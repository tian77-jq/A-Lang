# -*- coding: utf-8 -*-
"""Assemble slides + narration into a 1080p Bilibili launch video."""
import math
import subprocess
import wave
from pathlib import Path
import imageio_ffmpeg

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
OUT = ROOT / "A-Lang_Bilibili_3min.mp4"
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

PRE = 0.65
POST = 0.55
SILENCE_RATE = 22050


def read_wav(path):
    with wave.open(str(path), "rb") as w:
        ch, sw, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        data = w.readframes(n)
        print(path.name, "ch", ch, "width", sw, "rate", sr, "sec", round(n / sr, 2))
        if (ch, sw, sr) != (1, 2, SILENCE_RATE):
            raise RuntimeError(f"unexpected wav format: {ch} {sw} {sr}")
        return data, n / sr


def main():
    parts, durations = [], []
    silence_pre = b"\x00\x00" * int(PRE * SILENCE_RATE)
    silence_post = b"\x00\x00" * int(POST * SILENCE_RATE)
    for i in range(1, 9):
        data, sec = read_wav(BUILD / f"voice{i:02d}.wav")
        parts.append(silence_pre + data + silence_post)
        durations.append(sec + PRE + POST)
    narration = BUILD / "narration.wav"
    with wave.open(str(narration), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SILENCE_RATE)
        w.writeframes(b"".join(parts))
    total = sum(durations)
    print("total duration:", round(total, 2), "s =", f"{int(total//60)}:{int(total%60):02d}")

    lines = []
    for i, dur in enumerate(durations, 1):
        lines.append(f"file '{(BUILD / f'slide{i:02d}.png').as_posix()}'")
        lines.append(f"duration {dur:.3f}")
    lines.append(f"file '{(BUILD / 'slide08.png').as_posix()}'")
    concat = BUILD / "slides.ffconcat"
    concat.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cmd = [
        FFMPEG, "-y", "-hide_banner", "-loglevel", "warning",
        "-f", "concat", "-safe", "0", "-i", str(concat),
        "-i", str(narration),
        "-vf", f"drawbox=x=0:y=1072:w='max(2,iw*t/{total:.3f})':h=8:color=0x52E5FF@0.9:t=fill,format=yuv420p",
        "-r", "15", "-tune", "stillimage",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        "-af", f"loudnorm=I=-16:TP=-1.5:LRA=11,atrim=0:{total:.3f}",
        "-t", f"{total:.3f}",
        "-shortest", "-movflags", "+faststart", str(OUT),
    ]
    print("encoding...")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    print("returncode", proc.returncode)
    if proc.stderr.strip():
        print(proc.stderr[-2000:])
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)
    print("output", OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()