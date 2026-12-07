# Template video "I'll remember — when I do" (9:16)

Template ini dibuat ulang dari video referensi berformat 1:1 (1080×1080). Hasilnya video
**1080×1920 (9:16), 60fps, 12,4 detik**. Timeline, teks, animasi, dan lagunya sama dengan
video asli. Yang bisa diganti cuma **foto cewe** di postingan dan **foto profil** bulatnya.

Urutan adegan (sama persis dengan aslinya):

| Detik | Adegan |
|---|---|
| 0.0 – 1.0 | Folder app iPhone, ikon kalender dizoom |
| 1.0 – 2.4 | "Tue 1" lalu kalender, judul **DECEMBER** diketik, tanggal 14 ditandai |
| 2.4 – 4.3 | Tombol keypad, bubble biru "I'll" dan "remember" |
| 4.3 – 5.4 | Postingan: caption "Want you to see it" diketik |
| 5.4 – 8.5 | Header "when I do", lalu foto slide 1 → 5 |
| 8.5 – 11.8 | Chat "Rajaska — God knows", lalu "I do." |
| 11.8 – 12.4 | Flash putih, lalu layar hitam |

## Cara pakai

```bash
pip install playwright numpy pillow
playwright install chromium        # sekali saja
# ffmpeg juga harus terpasang

python render.py \
  --photos foto1.jpg foto2.jpg foto3.jpg foto4.jpg foto5.jpg \
  --avatar profil.jpg \
  --audio video_asli.mp4 \
  --out hasil_9x16.mp4
```

- `--photos`: 1 sampai 5 foto, sesuai urutan slide postingan. Kalau fotonya kurang dari 5,
  foto akan diulang. Satu foto saja juga bisa: `--photos cewe.jpg`.
  - Foto 1: bagian bawahnya terlihat saat caption diketik (4.3–5.4 dtk)
  - Foto 2: close-up di bawah tulisan "when I do" (5.5–6.4 dtk)
  - Foto 3, 4, 5: slide berikutnya (6.5–8.5 dtk). Foto 5 tampil paling lama.
  - Foto dipotong otomatis jadi **persegi (crop tengah)**, jadi wajah sebaiknya di tengah.
- `--avatar`: foto profil bulat di header postingan dan chat (opsional; default = foto ke-2).
- `--audio`: lagu, atau video asli langsung (audionya diambil tanpa diubah).
- `--name`: nama akun di caption postingan dan di chat (default `my sun🌞`). Nama yang panjang
  otomatis dikecilkan sedikit di chat supaya jam "11:19 AM" tidak terpotong.
- `--workers`: jumlah proses render paralel (default = jumlah core, maks. 4).

Untuk preview cepat tanpa render, buka `template.html` di Chrome. Animasinya akan diputar
berulang (pakai foto kosong kalau tidak dijalankan lewat `render.py`).

## Catatan teknis

- Semua animasi ada di `template.html`. Fungsi `render(t)` menggambar frame pada detik `t`.
- Gerakan kamera (zoom, geser, putar) **diukur dari video asli frame per frame** (optical flow +
  jangkar SIFT, dikalibrasi ke layout template) dan disimpan di `TRACK`. Karena itu gerak dan
  timing transisinya sama dengan aslinya, termasuk zoom pelan saat adegan terlihat diam.
- Animasi elemen (ikon muncul, zoom ikon kalender, ketikan per huruf, bubble "remember", tombol keypad,
  hati merah, slide foto, lingkaran story, letterbox, kilatan putih) juga **diukur frame per frame dari
  video asli** dan disimpan sebagai kurva per frame (`spl`, spline monoton) di `template.html`.
- Motion blur dihitung otomatis dari kecepatan kamera tiap frame (`camSpeed`); sub-frame tidak pernah
  melewati potongan adegan, dan ketikan dikunci per frame supaya huruf tidak berbayang.
- `render.py` mengambil screenshot tiap frame lewat Playwright, menambahkan motion blur
  (sub-frame) di bagian kamera yang bergerak cepat, glitch transisi (garis vertikal 5,4 dtk, gelombang gerigi 8,56 dtk, blok penutup 11,78 dtk), dan grain halus, lalu
  meng-encode-nya ke H.264 bersama audio.
- Font: Plus Jakarta Sans (lisensi SIL OFL, lihat `fonts/OFL-LICENSE.txt`).
- Lagu dan foto dari video referensi **tidak** disimpan di repo.
