#!/usr/bin/env python3
"""Astral Age Sprint — build the pilot video end to end.

Reads the eight original scene stills in assets/ (generated for this entry),
assembles them into a 61-second vertical video (1080x1920, H.264 + AAC)
with slow Ken Burns moves, crossfades, title cards, and an original
synthesised ambient soundtrack (pure standard library, no samples).

Usage:  python3 make_video.py
Output: video.mp4 in this directory, and prints its path.
Requires ffmpeg/ffprobe on PATH.
"""

import math
import os
import random
import struct
import subprocess
import sys
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
OUT_MP4 = os.path.join(HERE, "video.mp4")
AUDIO_WAV = os.path.join(HERE, "audio.wav")

W, H = 1080, 1920
FPS = 30
SCENE_S = 8.5          # seconds per scene clip
FADE_S = 1.0           # crossfade seconds
N_SCENES = 8
TOTAL_S = N_SCENES * SCENE_S - (N_SCENES - 1) * FADE_S   # 61.0
SR = 44100

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


# ---------------------------------------------------------------- audio
# Chord progression: Am9 -> Fmaj7 -> Cmaj7 -> G6, one chord per quarter.
CHORDS = [
    [110.00, 130.81, 164.81, 246.94],   # Am9
    [87.31, 110.00, 130.81, 164.81],    # Fmaj7
    [130.81, 164.81, 196.00, 246.94],   # Cmaj7
    [98.00, 123.47, 146.83, 164.81],    # G6
]
PENTA = [440.00, 523.25, 587.33, 659.25, 783.99, 880.00]


def _pad_sample(t, chord_idx, note_idx, freq, stereo_detune):
    """One pad voice: slow attack, gentle tremolo, soft harmonics."""
    chord_len = TOTAL_S / len(CHORDS)
    local = t - chord_idx * chord_len
    # crossfade window: 3 s in/out at chord edges
    env = min(1.0, local / 3.0, (chord_len - local) / 3.0)
    env = max(0.0, env)
    f = freq * stereo_detune
    trem = 0.85 + 0.15 * math.sin(2 * math.pi * 0.07 * t + note_idx)
    v = (math.sin(2 * math.pi * f * t)
         + 0.45 * math.sin(2 * math.pi * 2 * f * t + 0.3)
         + 0.20 * math.sin(2 * math.pi * 3.01 * f * t))
    return env * trem * v / 1.65


def synth_audio(path):
    rng = random.Random(20261207)
    n = int(TOTAL_S * SR)
    chord_len = TOTAL_S / len(CHORDS)
    # deterministic sparkle plucks: (start, freq, decay)
    plucks = []
    t = 1.5
    while t < TOTAL_S - 2.0:
        plucks.append((t, rng.choice(PENTA) * rng.choice([1.0, 1.0, 2.0]),
                       rng.uniform(0.9, 1.6)))
        t += rng.uniform(1.1, 2.6)

    frames = bytearray()
    for i in range(n):
        t = i / SR
        # pad: sum over chords with crossfade, two stereo voices
        left = right = 0.0
        ci = min(len(CHORDS) - 1, int(t / chord_len))
        for c in (ci, ci - 1):
            if c < 0:
                continue
            for ni, freq in enumerate(CHORDS[c]):
                left += 0.16 * _pad_sample(t, c, ni, freq, 1.0)
                right += 0.16 * _pad_sample(t, c, ni, freq, 1.002)
        # sub bass on the chord root
        root = CHORDS[ci][0] / 2
        left += 0.14 * math.sin(2 * math.pi * root * t)
        right += 0.14 * math.sin(2 * math.pi * root * t)
        # sparkle plucks
        for (pt, pf, dec) in plucks:
            dt = t - pt
            if 0.0 <= dt < 2.5:
                a = math.exp(-dt / dec) * 0.22
                left += a * (math.sin(2 * math.pi * pf * dt)
                             + 0.4 * math.sin(2 * math.pi * 2 * pf * dt))
                right += a * (math.sin(2 * math.pi * pf * 1.001 * dt)
                              + 0.4 * math.sin(2 * math.pi * 2 * pf * dt))
        # global fade in/out
        g = min(1.0, t / 2.0, (TOTAL_S - t) / 2.5)
        left *= max(0.0, g)
        right *= max(0.0, g)
        # soft clip + quantise
        l = math.tanh(left * 1.1) * 0.85
        r = math.tanh(right * 1.1) * 0.85
        frames += struct.pack("<hh", int(l * 32767), int(r * 32767))

    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(bytes(frames))
    print("wrote", path)


# ---------------------------------------------------------------- video
def build_video():
    # Pass 1: render each scene to its own clip (robust timestamps).
    clip_files = []
    for i in range(1, N_SCENES + 1):
        img = os.path.join(ASSETS, "scene-%02d.webp" % i)
        clip = os.path.join(HERE, "clip-%02d.mp4" % i)
        clip_files.append(clip)
        zoom_in = (i % 2 == 1)
        nframes = int(SCENE_S * FPS) - 1
        z = ("1+0.12*on/%d" % nframes) if zoom_in else ("1.12-0.12*on/%d" % nframes)
        vf = ("scale=2160:3840:force_original_aspect_ratio=increase,"
              "crop=2160:3840,"
              "zoompan=z='%s':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
              "d=1:s=%dx%d:fps=%d,format=yuv420p" % (z, W, H, FPS))
        subprocess.run(["ffmpeg", "-v", "error", "-y",
                        "-loop", "1", "-framerate", str(FPS),
                        "-t", str(SCENE_S), "-i", img,
                        "-vf", vf, "-c:v", "libx264", "-preset", "medium",
                        "-crf", "20", "-pix_fmt", "yuv420p", "-an", clip],
                       check=True)
        print("wrote", clip)

    # Pass 2: crossfade the clips, add titles, mix in the soundtrack.
    inputs = []
    for clip in clip_files:
        inputs += ["-i", clip]
    filters = []
    cur = "0:v"
    off = SCENE_S - FADE_S
    for k in range(1, N_SCENES):
        nxt = "x%d" % k
        filters.append("[%s][%d:v]xfade=transition=fade:duration=%.1f:"
                       "offset=%.2f[%s]" % (cur, k, FADE_S, off, nxt))
        cur = nxt
        off += SCENE_S - FADE_S
    filters.append(
        "[%s]drawtext=fontfile=%s:text='ASTRAL AGE':fontsize=96:"
        "fontcolor=white:borderw=2:bordercolor=black@0.6:"
        "x=(w-text_w)/2:y=h*0.20:enable='between(t,0.8,6.5)',"
        "drawtext=fontfile=%s:text='One Minute of Star Magic':fontsize=44:"
        "fontcolor=0xE8D8FF:borderw=1:bordercolor=black@0.6:"
        "x=(w-text_w)/2:y=h*0.27:enable='between(t,0.8,6.5)',"
        "drawtext=fontfile=%s:text='The journey has only begun.':fontsize=48:"
        "fontcolor=white:borderw=2:bordercolor=black@0.6:"
        "x=(w-text_w)/2:y=h*0.80:enable='between(t,55,60.5)',"
        "fade=t=in:st=0:d=0.8,fade=t=out:st=%.1f:d=0.8,format=yuv420p[vout]"
        % (cur, FONT, FONT, FONT, TOTAL_S - 0.8))

    cmd = (["ffmpeg", "-v", "error", "-y"] + inputs
           + ["-i", AUDIO_WAV,
              "-filter_complex", ";".join(filters),
              "-map", "[vout]", "-map", "%d:a" % N_SCENES,
              "-c:v", "libx264", "-preset", "medium", "-crf", "20",
              "-pix_fmt", "yuv420p", "-r", str(FPS),
              "-c:a", "aac", "-b:a", "160k",
              "-t", str(TOTAL_S), OUT_MP4])
    print("running ffmpeg (pass 2) ...")
    subprocess.run(cmd, check=True)
    print("wrote", OUT_MP4)


def main():
    if not os.path.exists(AUDIO_WAV):
        synth_audio(AUDIO_WAV)
    else:
        print("reusing", AUDIO_WAV)
    build_video()
    # verify
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration,size:stream=codec_type,codec_name,width,height",
         "-of", "default=nw=1", OUT_MP4],
        capture_output=True, text=True, check=True)
    print(probe.stdout)
    print(OUT_MP4)


if __name__ == "__main__":
    main()
