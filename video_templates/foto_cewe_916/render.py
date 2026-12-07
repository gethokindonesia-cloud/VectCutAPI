#!/usr/bin/env python3
"""Render template "I'll remember - when I do" ke MP4 9:16 (1080x1920, 60fps).

Contoh:
  python render.py --photos foto1.jpg foto2.jpg foto3.jpg foto4.jpg foto5.jpg \
                   --avatar profil.jpg --audio video_asli.mp4 --out hasil.mp4

  --photos  1 sampai 5 foto (urutan slide postingan). Kalau kurang dari 5,
            foto diulang. Cukup 1 foto juga bisa.
  --avatar  foto profil bulat (opsional, default = foto ke-2 / foto pertama).
  --audio   file lagu atau video asli (audionya diambil apa adanya).

Butuh: pip install playwright numpy pillow  (+ `playwright install chromium`), ffmpeg.
"""
import argparse
import io
import json
import os
import pathlib
import subprocess
import sys

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).resolve().parent
W, H = 1080, 1920
DURATION = 12.416

# Motion blur: kamera -> otomatis dari kecepatan kamera (window.camSpeed di template).
# Gerakan elemen (bukan kamera) -> daftar manual di bawah: (mulai, selesai).
SHUTTER = 0.75          # bagian dari 1 frame (0.75 = shutter 270 derajat)
PX_PER_SUB = 4.0        # 1 sub-frame tiap 4 px gerakan -> blur halus tanpa bayangan ganda
ELEMENT_WINDOWS = [(0.15, 0.34), (3.04, 3.28), (6.36, 6.58), (6.92, 7.10), (7.44, 7.64), (8.555, 8.63)]


def blur_plan(t, cam_speed, fps):
    speed = cam_speed * SHUTTER
    if any(a <= t <= b for a, b in ELEMENT_WINDOWS):
        speed = max(speed, 40.0)
    n = int(min(24, np.ceil(speed / PX_PER_SUB)))
    return (SHUTTER / fps, n) if n >= 2 else (0.0, 1)


def vsmear(img, p, rng):
    """Transisi glitch 'garis vertikal' (5.4s): kolom-kolom ditarik vertikal."""
    out = img.astype(np.float32)
    y0 = int(H * (0.35 + 0.3 * rng.random()))
    row = out[y0:y0 + 1]
    x = 0
    while x < W:
        w = int(rng.integers(12, 90))
        if rng.random() < 0.55:
            a = min(1.0, 0.4 + p)
            out[:, x:x + w] = out[:, x:x + w] * (1 - a) + row[:, x:x + w] * a
        x += w
    return out.clip(0, 255).astype(np.uint8)


def rgb_smear(img, p):
    """Transisi glitch RGB + smear horizontal (8.5s)."""
    f = img.astype(np.float32)
    k = max(1, int(8 + 90 * p))
    cs = np.cumsum(np.pad(f, ((0, 0), (k, 0), (0, 0)), mode='edge'), axis=1)
    sm = (cs[:, k:] - cs[:, :-k]) / k
    d = int(10 + 40 * p)
    out = sm.copy()
    out[:, :, 0] = np.roll(sm[:, :, 0], d, axis=1)
    out[:, :, 2] = np.roll(sm[:, :, 2], -d, axis=1)
    out = out * (1 - 0.35 * p) + 255 * 0.35 * p * (np.sin(np.arange(H) / 3.0)[:, None, None] > 0.6)
    return out.clip(0, 255).astype(np.uint8)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--photos', nargs='+', required=True)
    ap.add_argument('--avatar')
    ap.add_argument('--audio', help='lagu / video asli (audio dipakai apa adanya)')
    ap.add_argument('--out', default='hasil_9x16.mp4')
    ap.add_argument('--fps', type=int, default=60)
    ap.add_argument('--crf', type=int, default=16)
    ap.add_argument('--grain', type=float, default=4.0, help='intensitas grain (0 = mati)')
    ap.add_argument('--start', type=float, default=0.0, help='debug: mulai detik ke-')
    ap.add_argument('--end', type=float, default=DURATION, help='debug: selesai detik ke-')
    ap.add_argument('--chromium', default=os.environ.get('CHROMIUM_PATH'), help='path chromium (opsional)')
    a = ap.parse_args()

    def uri(p):
        q = pathlib.Path(p).expanduser().resolve()
        if not q.exists():
            sys.exit(f'File tidak ditemukan: {p}')
        return q.as_uri()

    cfg = {'photos': [uri(p) for p in a.photos], 'avatar': uri(a.avatar) if a.avatar else None, 'renderMode': True}

    nframes = int(round((a.end - a.start) * a.fps))
    out = pathlib.Path(a.out).resolve()
    cmd = ['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
           '-r', str(a.fps), '-i', '-']
    if a.audio:
        apath = str(pathlib.Path(a.audio).resolve())
        acodec = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                                 'stream=codec_name', '-of', 'csv=p=0', apath],
                                capture_output=True, text=True).stdout.strip()
        cmd += ['-ss', str(a.start), '-i', apath, '-map', '0:v', '-map', '1:a:0']
        # Lagu dipakai apa adanya: AAC disalin tanpa encode ulang (kualitas identik dengan aslinya).
        cmd += ['-c:a', 'copy'] if acodec == 'aac' else ['-c:a', 'aac', '-b:a', '320k', '-ac', '2']
    cmd += ['-c:v', 'libx264', '-preset', 'slow', '-crf', str(a.crf), '-pix_fmt', 'yuv420p',
            '-t', f'{a.end - a.start:.3f}', '-movflags', '+faststart', str(out)]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    rng = np.random.default_rng(7)
    grains = [rng.normal(0, a.grain, (H // 2, W // 2, 1)).repeat(2, 0).repeat(2, 1).astype(np.float32)
              for _ in range(6)] if a.grain > 0 else None

    launch = {'args': ['--force-color-profile=srgb', '--disable-lcd-text', '--font-render-hinting=none']}
    if a.chromium:
        launch['executable_path'] = a.chromium
    elif os.path.exists('/opt/pw-browsers/chromium'):
        launch['executable_path'] = '/opt/pw-browsers/chromium'

    with sync_playwright() as pw:
        br = pw.chromium.launch(**launch)
        page = br.new_page(viewport={'width': W, 'height': H}, device_scale_factor=1)
        page.add_init_script(f'window.CFG = {json.dumps(cfg)};')
        page.goto((HERE / 'template.html').as_uri())
        page.evaluate('window.ready')

        def shot(t):
            page.evaluate(f'render({t:.5f})')
            png = page.screenshot(type='png', clip={'x': 0, 'y': 0, 'width': W, 'height': H})
            return np.asarray(Image.open(io.BytesIO(png)).convert('RGB'))

        for i in range(nframes):
            t = a.start + i / a.fps
            s, n = blur_plan(t, page.evaluate(f'camSpeed({t:.5f})'), a.fps)
            if s > 0:
                acc = np.zeros((H, W, 3), np.float32)
                for k in range(n):
                    acc += shot(t - s / 2 + s * k / (n - 1))
                img = (acc / n).astype(np.uint8)
            else:
                img = shot(t)
            if 5.39 <= t < 5.44:          # frame 324-326 (sama dengan video asli)
                img = vsmear(img, (t - 5.39) / 0.05, rng)
            if 8.555 <= t < 8.63:         # frame 514-517
                img = rgb_smear(img, (t - 8.555) / 0.075)
            if grains is not None and t < 11.86:
                img = (img.astype(np.float32) + grains[i % len(grains)]).clip(0, 255).astype(np.uint8)
            ff.stdin.write(img.tobytes())
            if i % 60 == 0:
                print(f'frame {i}/{nframes}  t={t:.2f}s', flush=True)
        br.close()
    ff.stdin.close()
    ff.wait()
    print('Selesai:', out)


if __name__ == '__main__':
    main()
