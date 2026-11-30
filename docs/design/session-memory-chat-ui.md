# Desain — memori sesi & composer terpisah

Status: designed — gerbang desain untuk spec `docs/specs/session-memory-chat-ui.md`. Melengkapi `docs/design/rag-chef-resep-indonesia.md`, `docs/design/tanya-resep-penemuan.md`, dan `docs/design/persona-profesional-tanya-resep.md`; tidak menggantinya.
Spec: `docs/specs/session-memory-chat-ui.md` | Tanggal: 2026-11-25
Mockup: `docs/design/session-memory-chat-ui.html` (mandiri, satu file, tanpa jaringan)
Pratinjau: `docs/design/session-memory-chat-ui-1440.png`, `docs/design/session-memory-chat-ui-1429.png`, `docs/design/session-memory-chat-ui-390.png`

## Apa yang dilihat user, dan kenapa salah

User melihat jawaban terpotong: thread hanya 540px di 1440×900 dan 324px di 1429×684, sementara mockup yang disetujui memberi 578px. Ruang yang hilang jadi band krem di atas composer, jadi yang paling menonjol bukan jawaban. User juga melihat tombol `Kirim` seolah menimpa kolom teks. Pengukuran DOM menunjukkan bukan tumpang tindih geometris: Streamlit membungkus textarea dan tombol dalam satu latar `ground` yang sama, sehingga keduanya terbaca sebagai satu kontrol beige. Dua keluhan ini berbeda secara visual: satu soal alokasi tinggi, satu soal pemisahan permukaan. Keduanya diperbaiki di sini tanpa mengubah persona, copy, atau warna.

## Dua keputusan final

### 1. Tinggi thread — `calc(100vh - 322px)`

| Viewport | Sebelumnya | Mockup lama | Final | Selisih |
|---|---|---|---|---|
| 1440×900 | 540px | 578px | **578px** | +38px |
| 1429×684 | 324px | — | **362px** | +38px |
| 390×844 | auto | auto | auto, tanpa tinggi tetap | — |

Angka 322 bukan angka acak. Di mockup terukur: header 84px + band tunjangan chrome 150px + dock composer 88px = 322px. Saat bilah "Sedang dibahas" muncul, band menyusut jadi 74px dan bilah mengambil 76px, sehingga total tetap 322px. Rumus lama memakai 360px; selisih 38px itulah ruang mati yang dikembalikan ke thread. Nilai 578px @1440×900 persis menyamai mockup yang dipakai user sebagai acuan. `min-height: 300px` dipertahankan sebagai lantai untuk jendela sangat pendek; tidak aktif pada kedua viewport di atas.

`st.container(key="thread", border=False, autoscroll=True, height=322)` di `ui/app.py`: argumen `height` numerik 322 dipertahankan hanya untuk menghasilkan `pixelHeight` — bundel Streamlit 1.67 yang terpasang mengirim `pixelHeight` hanya bila `height` numerik ada, sehingga menghilangkannya membuat `autoscroll=True` diabaikan. Aturan CSS `height:calc(100vh - 322px)!important` di `ui/styles.py` tetap menjadi satu-satunya pemilik tinggi visual.

### 2. Kolom teks dan `Kirim` bukan satu latar beige

Beige hanya di dalam kolom teks. Tombol hijau berdiri di atas dock putih, dipisah 12px (`--s3`), dan tidak ada beige yang menyambung di bawah tombol. Warna tidak berubah: `ground #F6F4EE` untuk kolom, `surface #FFFFFF` untuk dock, `accent #2E6B4E` untuk tombol. Yang berubah adalah **siapa yang mengecat latar**.

Di mockup terukur: textarea `rgb(246,244,238)`, tombol `rgb(46,107,78)`, dock `rgb(255,255,255)`, jarak 12px, bounding box tidak beririsan, keduanya 48px tinggi. Karena beda `ground`–`surface` sengaja halus, pemisahan mengandalkan warna tombol + jarak, bukan garis atau shadow — sesuai aturan skill `design-taste` (tanpa hairline, tanpa shadow saat diam).

## Alur (delta memori)

```
sebelumnya: "resep aslinya" → should_use_context() mengira resep baru → last_recipe_id dibuang → lele muncul lagi
sekarang:   tiap pertanyaan → resolusi recipe_id:
              1. dua token nama masakan bukan stopword cocok dengan recent_recipes → entri itu
              2. bentuk `-nya` dari penanda sumber menang; bentuk polos kalah bila ada penanda resep baru → entri paling baru
              3. should_use_context() yang ada → entri paling baru
              4. selainnya → None
            → jawaban dengan recipe_id memindahkan entri ke posisi pertama (maks 5)
            → bilah "Sedang dibahas" mengikuti entri paling baru
            → Hapus mengunci fallback sampai resep baru benar-benar tiba
```

Urutan ini sengaja deterministik. Cacat datang dari pendeteksi frasa, bukan dari model, jadi tidak ada LLM judge tambahan. Penemuan dan klarifikasi statis tidak menghapus `recent_recipes`; reload mengosongkannya. Predikat sumber `is_source_reference()` di `rag/answer.py` dipakai bersama oleh UI dan RAG; bentuk polos (`tautan`, `link`, `sumber`, `source`, `postingan`) hanya dihitung sebagai referensi sumber bila tidak ada penanda resep baru **dan** seluruh kata pertanyaan masuk himpunan penanda polos plus kata permintaan yang dikenal (`kasih`, `minta`, `tolong`, `boleh`, `beri`, `kirim`, `tampilkan`, `dong`, `ya`, `sih`, `deh`, `mana`, `yang`) — jadi `kasih tautan`, `minta link dong`, `beri link`, `kirim tautan`, dan `tampilkan tautan` memakai resep terakhir, sedangkan `kasih link ayam goreng` tidak. Frontend meneruskan `recipe_id` sebagai petunjuk retrieval, dan `answer()` boleh mengabaikannya; kartu resep mengikuti id pada jawaban, bukan id yang dikirim.

## Hierarki

1. Paling menonjol: jawaban di thread — judul resep, `Bahan`, `Cara`, atau prosa penemuan.
2. Kedua: bilah "Sedang dibahas" tepat di atas thread (tempat user membutuhkan pengingat saat mengetik).
3. Ketiga: composer — kolom teks dan satu aksi `Kirim`.
4. Paling sunyi: sidebar, header, asal resep, chip saran, footnote.

Satu primary action per state: `Kirim`, `Coba lagi`, atau pilih saran. Tinggi thread tidak mengubah hierarki ini; ia hanya mengembalikan ruang ke elemen paling menonjol.

## Token dan aturan CSS untuk `ui/styles.py`

Tidak ada token warna, ukuran, radius, atau dependency baru. Seluruh nilai memakai token yang sudah ada di `docs/design/rag-chef-resep-indonesia.md` dan `ui/styles.py`.

**Thread** — ganti satu baris:

```css
.st-key-thread, div.st-key-thread{
  height:calc(100vh - 322px)!important; /* sebelumnya calc(100vh - 360px) */
  min-height:300px;
  flex:0 0 auto!important;
  overflow-y:auto;
}
```

**Composer** — beige pindah dari wrapper ke textarea; wrapper jadi transparan:

```css
[data-testid="stChatInput"]{background:transparent;border:0;box-shadow:none;padding:0;}
[data-testid="stChatInput"] > div{background:transparent;border:0;box-shadow:none;padding:0;}
[data-testid="stChatInput"] > div > div{
  background:transparent;              /* sebelumnya var(--rq-ground) — ini penyebab beige menyambung */
  border:0;border-radius:0;min-height:48px;
  padding:0;gap:var(--rq-s3);
}
[data-testid="stChatInput"] textarea{
  background:var(--rq-ground);         /* beige hanya di kolom teks */
  color:var(--rq-ink);border:0;border-radius:var(--rq-r);
  font-size:16px;min-height:48px;max-height:48px;
  padding:var(--rq-s3) var(--rq-s4);
}
[data-testid="stChatInputSubmitButton"]{
  background:var(--rq-accent);color:var(--rq-surface);
  border:0;border-radius:var(--rq-r);height:48px;min-height:48px;
  padding:0 var(--rq-s6);
}
```

Hapus dua aturan fokus lama yang menggambar outline di wrapper (`... > div > div:has(textarea:focus-visible)`) dan yang mematikan outline textarea (`textarea:focus-visible{outline:none}`). Fokus harus mendarat di kontrol yang dipakai user:

```css
[data-testid="stChatInput"] textarea:focus-visible,
[data-testid="stChatInputSubmitButton"]:focus-visible{
  outline:3px solid var(--rq-accent)!important;outline-offset:2px!important;
}
@media (max-width:420px){
  [data-testid="stChatInput"] > div > div{flex-direction:column;align-items:stretch;}
  [data-testid="stChatInputSubmitButton"]{width:100%;justify-content:center;}
}
```

Dock tetap `[data-testid="stBottom"]{background:var(--rq-surface)}`. Jangan menambah padding, garis, atau bayangan pada tombol untuk "memisahkan" — itu menambah dekorasi tanpa alasan. Kontras diukur ulang dengan `scripts/contrast.py`: `muted/ground` 7.06:1, `ink/surface` 16.04:1, `putih/accent` 6.31:1 (terburuk), `accent-ink/accent-soft` 7.85:1, `guard-ink/guard-soft` 8.25:1. Semua lolos WCAG AA untuk body.

## Matriks state

| State | Pemicu | Yang dilihat user | Perilaku sistem |
|---|---|---|---|
| Kosong | Buka app / Percakapan baru | Welcome + 3 saran; tanpa bilah | `recent_recipes` kosong; belum ada `answer()` |
| Lele | `resep lele rica rica kemangi` | Judul lele + bahan/cara/asal; bilah lele | Entri lele di posisi pertama. Frasa asli pemilik dengan `gampang sekali` masuk state penemuan (A18) dan tidak menyimpan entri |
| Bandeng lewat nama | `resep bandeng pindang serani` setelah lele | Bilah dan judul pindah ke bandeng | Dua token `bandeng pindang` mengalahkan entri terbaru |
| Sumber/link | `kasih link source postingannya dong gw mau liat resep aslinya` | Bilah, judul, sumber = **Bandeng masak pindang serani**; nol jejak lele | Penanda `aslinya` → entri paling baru; `last_recipe_id` tidak dibuang |
| Bandeng setelah lele | `bandeng pindang` tanpa kata `resep` | Bilah bandeng | Pencocokan token inti, bukan `should_use_context()` |
| Rendang lanjutan | `berapa lama diungkepnya?` setelah rendang | Jawaban merujuk rendang; tanpa h3 diulang | `should_use_context()` → entri paling baru |
| Entri keenam | Pertanyaan resep ketujuh | Tidak ada daftar memori di layar | Entri terlama gusur; maksimal lima |
| Memuat | Kirim / Coba lagi | Skeleton + label, `aria-busy=true` | Thread autoscroll; satu `answer()` per rerun aktif; bilah tidak berubah |
| Penuh | Guardrail PASS + resep ketemu | Judul → Bahan → Cara → tips → asal | Entri naik ke posisi pertama |
| Error | Exception pgvector/LLM | Panel error + `Coba lagi` | Prompt dan riwayat identik; `recent_recipes` tidak berubah |
| Guardrail / nol hasil | off_topic, REVIEW, retrieve 0 | Satu copy standar / "belum menemukan" | 0 koki, 0 judge; memori tidak dihapus |
| Tepi — teks panjang | Pertanyaan/judul sangat panjang | Bilah elipsis, prosa wrap ≤62ch, tanpa scroll horizontal | Resolusi tetap memakai token inti |
| Tepi — riwayat panjang | 15.641 resep, banyak giliran | Thread scroll internal; autoscroll ke bawah | Tanpa daftar koleksi, tanpa infinite list |

## Catatan perilaku untuk engineer

1. Thread memakai satu sumber tinggi (CSS `calc(100vh - 322px)`). Jangan menyimpan angka 560/578/362 di konstanta Python — itu hasil ukur, bukan input.
2. Pertahankan `autoscroll=True`. Tanpa itu, giliran terakhir terpotong di bawah tepi thread dan terbaca sebagai potongan teks.
3. Kunci bahwa beige hanya pada textarea. Jika setelah render wrapper `stChatInput` masih ber-background `ground`, berarti aturan lama belum tergantikan — ukur `getComputedStyle` sebelum mengclaim selesai.
4. Fokus keyboard: Tab dari chip saran → textarea → `Kirim`; outline `3px accent`, offset `2px`. Jangan membungkus `st.chat_input` dengan HTML yang memotong fokus.
5. Di ≤420px kolom dan tombol ditumpuk, keduanya 48px penuh lebar; jarak vertikal 12px. Target sentuh tetap ≥44px; jangan mengecilkan tombol bar konteks "Hapus".
6. Resolusi `recipe_id` terjadi di frontend sebelum memanggil `answer()`. Kirim `None` eksplisit untuk penemuan/klarifikasi; jangan mengandalkan deteksi ulang di `rag/answer.py`.
7. Tanpa dependency UI baru. `st.chat_input`, `st.button`, `st.container`, `st.html` sudah cukup.

## Verifikasi mockup (browser nyata, bukan perkiraan)

File `docs/design/session-memory-chat-ui.html` dibuka langsung; 12 state bisa dipilih, chip dan `Coba lagi` interaktif. Diukur dengan CDP pada tiga viewport:

- Thread `clientHeight`: **578px @1440×900**, **362px @1429×684**; keduanya naik 38px dari kondisi 540/324. Header terukur 84px, band 150px tanpa bilah / 74px dengan bilah, dock 88px — jumlahnya 322px.
- Composer: textarea 817×48 dan tombol 84×48 di desktop, jarak horizontal **12px**, `overlap=False`; latar terender `rgb(246,244,238)` / `rgb(46,107,78)` / `rgb(255,255,255)`. Di 390px keduanya 311×48, ditumpuk, `overlap=False`.
- `scrollWidth` 1425 < 1440, 1414 < 1429, 375 < 390 — nol overflow horizontal di semua state yang diuji.
- State `sumber`: tiga giliran user, bilah `Bandeng masak pindang serani`, jawaban terakhir mengandung judul bandeng dan tidak mengandung "lele"; bubble terakhir sepenuhnya di atas tepi thread (bawah 1122 < tepi 1146 di 1440; 906 < 930 di 1429) berkat autoscroll.
- Tab sungguhan lewat CDP: ke-16 mendarat di textarea dengan outline `rgb(46,107,78) solid 3px`, offset `2px`; Tab berikutnya di `Kirim` dengan outline sama.
- Kontras terburuk 6.31:1 (putih di `accent`), semua pasangan lolos AA untuk body.

NEEDS: frontend Terapkan rumus tinggi thread dan pemindahan latar beige dari wrapper ke textarea sesuai aturan CSS di atas; acuan visual `docs/design/session-memory-chat-ui.html`, token `docs/design/rag-chef-resep-indonesia.md`, state `docs/specs/session-memory-chat-ui.md`. Jangan mulai sebelum gerbang lead/reviewer selesai.
