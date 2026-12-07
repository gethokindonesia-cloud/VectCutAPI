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
SHUTTER = 0.96          # bagian dari 1 frame (~shutter 350 derajat, sekuat blur video asli; <1 supaya ketikan tetap dikunci per frame)
PX_PER_SUB = 2.0        # 1 sub-frame tiap 2 px gerakan -> blur halus & konsisten antar frame
CUTS = [2.47, 4.295, 5.44, 8.63, 11.81]   # sub-frame blur tidak boleh melewati potongan adegan
ELEMENT_WINDOWS = [(0.15, 0.5), (3.08, 3.36)]
NO_BLUR = [(8.53, 8.63)]  # glitch sebelum chat: di video asli tajam (tanpa blur gerak)


def blur_plan(t, cam_speed, fps):
    if any(a <= t < b for a, b in NO_BLUR):
        return (0.0, 1)
    speed = cam_speed * SHUTTER
    if any(a <= t <= b for a, b in ELEMENT_WINDOWS):
        speed = max(speed, 40.0)
    n = int(min(32, np.ceil(speed / PX_PER_SUB)))
    return (SHUTTER / fps, n) if n >= 2 else (0.0, 1)


VS_ROW = 990            # baris sumber garis (setinggi caption, frame 324)
VS_TOP = 780            # garis hanya di bawah baris ini (seperti video asli)
_vs = {}


def vsmear(img, f, rng):
    """Glitch 'garis vertikal' frame 324-329: kolom-kolom di bagian bawah ditarik ke bawah
    dari satu baris caption (diambil sebelum potongan, jadi garis putih/abu tetap ada sesudahnya)."""
    if 'row' not in _vs:
        _vs['row'] = img[VS_ROW:VS_ROW + 1].astype(np.float32).mean(axis=2, keepdims=True).repeat(3, axis=2)  # abu-abu
        bands, x = [], 0
        while x < W:
            w = int(rng.integers(6, 60))
            if rng.random() < 0.5:
                bands.append((x, w, 0.5 + 0.5 * rng.random()))
            x += w
        _vs['bands'] = bands
    p = float(np.interp(f, [323.5, 324.5, 325.5, 326.5, 327.5, 328.5, 329.5], [0, .35, .8, .85, .7, .45, 0]))
    out = img.astype(np.float32)
    ramp = np.clip((np.arange(H - VS_TOP) / 160.0), 0, 1)[:, None, None]
    for x, w, a in _vs['bands']:
        k = a * p * ramp
        out[VS_TOP:, x:x + w] = out[VS_TOP:, x:x + w] * (1 - k) + _vs['row'][:, x:x + w] * k
    return out.clip(0, 255).astype(np.uint8)


_wg = {}


def wave_glitch(img, f):
    """Glitch frame 514-517 (8.56s): tiap baris digeser horizontal membentuk gerigi/gelombang,
    tepi warna merah/ungu, makin terang, dan di frame terakhir ada smear horizontal."""
    k = float(np.interp(f, [513.5, 514, 515, 516, 517, 517.5], [0, 8, 11, 14, 16, 16]))
    gain = float(np.interp(f, [515, 516, 517], [1.0, 1.15, 1.32]))
    y = np.arange(H)
    ph = 0.37 * f
    if 'noise' not in _wg:
        r = np.random.default_rng(11)
        n = r.normal(0, 1, H + 64)
        _wg['noise'] = np.convolve(n, np.ones(9) / 9, mode='same')[:H] * 2.2
        _wg['ph'] = np.repeat(r.random(H // 48 + 1), 48)[:H]
    tri = 2 * np.abs(((y / 30.0 + _wg['ph'] + ph) % 1.0) - 0.5) * 2 - 1   # gigi gergaji tak beraturan
    dx = k * (0.55 * tri + 0.45 * np.clip(_wg['noise'], -1.5, 1.5) + 0.3 * np.sin(2 * np.pi * y / 230.0 + 1.7 * f))
    src = img.astype(np.float32)
    out = np.empty_like(src)
    xs = np.arange(W)
    for c, off in ((0, 4), (1, 0), (2, -4)):                          # R & B sedikit bergeser -> tepi merah/ungu
        sh = np.rint(dx + off * (k / 30.0)).astype(int)
        idx = np.clip(xs[None, :] - sh[:, None], 0, W - 1)
        out[:, :, c] = np.take_along_axis(src[:, :, c], idx, axis=1)
    if f >= 516.5:                                                     # smear horizontal di frame terakhir
        kk = 25
        cs = np.cumsum(np.pad(out, ((0, 0), (kk, 0), (0, 0)), mode='edge'), axis=1)
        out = (cs[:, kk:] - cs[:, :-kk]) / kk
    out = (out - 128) * gain + 128 + 18 * (gain - 1) / 0.32
    return out.clip(0, 255).astype(np.uint8)


def render_parallel(a, nframes, out):
    """Bagi frame ke beberapa proses, gabungkan frame-akurat, lalu encode final + audio."""
    import tempfile
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='render_'))
    cuts = [round(nframes * k / a.workers) for k in range(a.workers + 1)]
    procs, parts = [], []
    for k in range(a.workers):
        f0, f1 = cuts[k], cuts[k + 1]
        part = tmp / f'part{k}.mkv'
        parts.append(part)
        cmd = [sys.executable, __file__, '--photos', *a.photos, '--name', a.name, '--fps', str(a.fps),
               '--grain', str(a.grain), '--workers', '1', '--crf', '0',
               '--start', repr(a.start + f0 / a.fps), '--end', repr(a.start + f1 / a.fps), '--out', str(part)]
        if a.avatar:
            cmd += ['--avatar', a.avatar]
        if a.chromium:
            cmd += ['--chromium', a.chromium]
        procs.append(subprocess.Popen(cmd))
    if any(p.wait() for p in procs):
        sys.exit('Render gagal di salah satu proses.')
    lst = tmp / 'list.txt'
    lst.write_text(''.join(f"file '{p}'\n" for p in parts))
    cmd = ['ffmpeg', '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', str(lst)]
    if a.audio:
        apath = str(pathlib.Path(a.audio).resolve())
        acodec = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                                 'stream=codec_name', '-of', 'csv=p=0', apath], capture_output=True, text=True).stdout.strip()
        cmd += ['-ss', str(a.start), '-i', apath, '-map', '0:v', '-map', '1:a:0']
        cmd += ['-c:a', 'copy'] if acodec == 'aac' else ['-c:a', 'aac', '-b:a', '320k', '-ac', '2']
    cmd += ['-c:v', 'libx264', '-preset', 'slow', '-crf', str(a.crf), '-pix_fmt', 'yuv420p', '-r', str(a.fps),
            '-maxrate', '16M', '-bufsize', '32M', '-t', f'{a.end - a.start:.3f}', '-movflags', '+faststart', str(out)]
    subprocess.run(cmd, check=True)
    print('Selesai:', out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--photos', nargs='+', required=True)
    ap.add_argument('--avatar')
    ap.add_argument('--audio', help='lagu / video asli (audio dipakai apa adanya)')
    ap.add_argument('--out', default='hasil_9x16.mp4')
    ap.add_argument('--fps', type=int, default=60)
    ap.add_argument('--crf', type=int, default=18)
    ap.add_argument('--name', default='my sun🌞', help='nama akun (caption & chat)')
    ap.add_argument('--grain', type=float, default=2.5, help='intensitas grain (0 = mati)')
    ap.add_argument('--start', type=float, default=0.0, help='debug: mulai detik ke-')
    ap.add_argument('--end', type=float, default=DURATION, help='debug: selesai detik ke-')
    ap.add_argument('--workers', type=int, default=max(1, min(4, os.cpu_count() or 1)), help='render paralel (proses)')
    ap.add_argument('--chromium', default=os.environ.get('CHROMIUM_PATH'), help='path chromium (opsional)')
    a = ap.parse_args()

    def uri(p):
        q = pathlib.Path(p).expanduser().resolve()
        if not q.exists():
            sys.exit(f'File tidak ditemukan: {p}')
        return q.as_uri()

    cfg = {'photos': [uri(p) for p in a.photos], 'avatar': uri(a.avatar) if a.avatar else None, 'name': a.name, 'renderMode': True}

    nframes = int(round((a.end - a.start) * a.fps))
    out = pathlib.Path(a.out).resolve()
    if a.workers > 1 and nframes > 60:
        return render_parallel(a, nframes, out)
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
    rate = ['-maxrate', '16M', '-bufsize', '32M'] if a.crf > 0 else []
    cmd += ['-c:v', 'libx264', '-preset', 'slow' if a.crf > 0 else 'ultrafast', '-crf', str(a.crf), '-pix_fmt', 'yuv420p',
            *rate, '-t', f'{a.end - a.start:.3f}', '-movflags', '+faststart', str(out)]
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
        page.add_init_script(f'window.CFG = {json.dumps(cfg, ensure_ascii=False)};')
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
                    ts = t - s / 2 + s * k / (n - 1)
                    for c in CUTS:
                        if ts < c <= t: ts = c
                        elif t < c <= ts: ts = c - 1e-4
                    acc += shot(ts)
                img = (acc / n).astype(np.uint8)
            else:
                img = shot(t)
            if 323.5 <= t * 60 < 329.5:   # frame 324-329 (sama dengan video asli)
                img = vsmear(img, t * 60, rng)
            if 513.5 <= t * 60 < 517.5:   # frame 514-517 (sama dengan video asli)
                img = wave_glitch(img, t * 60)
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
