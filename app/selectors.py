"""KONFIGURASI SELECTOR SITUS KOMIKU.ORG — EDIT FILE INI SAAT STRUKTUR BERUBAH.

Semua selector di bawah ditulis berdasarkan hasil inspeksi HTML nyata
komiku.org (Februari 2026):

  Halaman detail  : /manga/{slug}/
    Info lengkap   : <table class="inftable"><tr><td>Label:</td><td>nilai</td></tr>...
    Sinopsis       : <h2>Sinopsis</h2> <p class="desc" itemprop="description">...
    Genre/Tipe/Status: <meta itemprop="genre|additionalType|creativeWorkStatus" content="...">
    Poster         : <img itemprop="image" src="https://thumbnail.komiku.org/...">
    Daftar chapter : <table id="Daftar_Chapter"><tbody><tr itemprop="itemListElement">
                       <td class="judulseries"><a itemprop="url" href="/{slug}-chapter-N/"><span itemprop="name">Chapter N</span></a>
                       <td class="tanggalseries">tanggal

  Halaman baca    : /{slug}-chapter-N/
    Gambar         : <div id="Baca_Komik"> <img src="https://img.komiku.org/..." class="klazy ww">
    Prev/Next      : <a aria-label="Prev" href="..."> / <a aria-label="Next" href="...">

  Beranda (latest): /
    Item teratas   : <article class="ls4"><div class="ls4v"><a href="/manga/..."><img data-src="...">
                       <div class="ls4j"><h4><a href="/manga/...">Judul</a><span class="ls4s">Genre · views</span>
                       <a href="/{slug}-chapter-N/" class="ls24">Chapter N</a>

  Pencarian       : /?post_type=manga&s={query}  (hasil dimuat lewat JS/hTMX)
    Item hasil     : <div class="bge"><div class="bgei"><a href="/manga/..."><img ...>
                       <div class="kan"><h3>Judul</h3><div class="new1"><a href="...-chapter-N/">Terbaru
"""

# ──────────────────────────── URL BUILDERS ────────────────────────────

SEARCH_URL = "{base}/?post_type=manga&s={query}"
DETAIL_URL = "{base}/manga/{slug}/"
CHAPTER_URL = "{base}/{slug}/"
LATEST_URL = "{base}/"                    # beranda = daftar teratas

# ──────────────────── LIST (beranda .ls4 & pencarian .bge) ────────────

LIST_CONTAINERS = [
    ".ls4",      # item beranda (server-rendered)
    ".bge",      # item hasil pencarian (dirender JS)
]

LIST = {
    # Semua tautan dalam satu item; skrip memisahkan otomatis:
    # href mengandung "-chapter-N" => tautan chapter, sisanya => tautan manga.
    "link": "a[href]",

    # Judul
    "title": [
        ".ls4j h4 a",   # beranda
        ".kan h3",      # pencarian
        "h4 a",
        "h3",
    ],

    # Thumbnail (data-src untuk lazy-load ditangani otomatis)
    "thumbnail": "img",

    # Teks chapter terakhir (fallback bila tautan chapter tidak terdeteksi)
    "latest_chapter_text": [
        ".ls24",        # beranda: <a class="ls24">Chapter N</a>
        ".new1 a",      # pencarian: <a>Terbaru</a>
    ],

    # Label tipe/genre (beranda: "Fantasi · 55.6jt views" -> token pertama)
    "type_label": [".ls4s", ".ls4 .ls4s"],

    "rating": [],
}

# ──────────────────────────── DETAIL MANGA ────────────────────────────

DETAIL = {
    # Judul: <table class="inftable"><tr><td>Judul:</td><td>Solo Leveling</td></tr>
    "title": ["table.inftable tr:first-child td:last-child", "h1"],

    # Poster
    "thumbnail": "img[itemprop=image]",

    # Status: <meta itemprop="creativeWorkStatus" content="End"> -> dinormalisasi
    "status": "meta[itemprop=creativeWorkStatus]",

    # Sinopsis
    "synopsis": ["p.desc", "p.desc[itemprop=description]"],

    # Genre: <meta itemprop="genre" content="Action">
    "genres": "meta[itemprop=genre]",

    # Judul alternatif (baris "Judul Alternatif:" di tabel info, diparse via meta)
    # Tipe: <meta itemprop="additionalType" content="Manhwa">
    "type_meta": "meta[itemprop=additionalType]",

    # Tanggal rilis: <meta itemprop="datePublished" content="2021-10-15T...">
    "released_meta": "meta[itemprop=datePublished]",

    # Tabel info generik: label -> nilai
    "meta_items": "table.inftable tr",
    "meta_label": "td:first-child",
    "meta_pill": "td:last-child",

    # Daftar chapter: <table id="Daftar_Chapter"><tbody><tr itemprop="itemListElement">
    "chapters_list": "#Daftar_Chapter tbody tr[itemprop=itemListElement]",
    "chapter_link": "a[itemprop=url]",
    "chapter_title": "span[itemprop=name]",
    "chapter_date": "td.tanggalseries",
}

# ──────────────────────────── CHAPTER (BACA) ────────────────────────────

CHAPTER = {
    # Judul chapter: <h1>Solo Leveling Chapter 180</h1>
    "title": ["h1", ".judulbaca"],

    # Container gambar: <div id="Baca_Komik"><img class="klazy ww" src="...">
    "container": ["#Baca_Komik", ".content"],
    "image": "img",

    # Navigasi prev/next: <a aria-label="Prev" href="...">
    "prev": ["a[aria-label=Prev]", "a[rel=prev]"],
    "next": ["a[aria-label=Next]", "a[rel=next]"],
}
