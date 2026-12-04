#!/usr/bin/env python3
"""
Builds docs/reader.html and docs/go/reader/index.html with embedded manuscripts of Book 1 & Book 2,
including AI HD Neural voices + Web Speech Synthesis fallback, 432 Hz Solfeggio generator, and polished UI.
"""
import os
import glob
import json
import re

# RETIRED 2026-12-04 (Nico-approved TNW launch plan): the legacy reader shipped AI narration and the
# pre-v7 draft. /go/reader/ and /reader.html now redirect to /book.html#sample. See
# archive/legacy-2026/reader/README.md. Set READER_LEGACY=1 only to rebuild the archived copy.
if os.environ.get("READER_LEGACY") != "1":
    raise SystemExit("build_static_reader.py is retired (2026-12-04): reader pages redirect to /book.html#sample")

# Repo-relative paths so the export is reproducible off-VPS (issue #879).
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
base_trilogy = os.path.join(REPO_ROOT, "docs", "publishing", "the_neural_wars_trilogy")
SAMPLE_DIR = os.path.join(base_trilogy, "BOOK_01_FRACTURED_CODE", "SAMPLE")

def load_book_chapters(book_folder_name, edition_subfolder):
    folder = os.path.join(base_trilogy, book_folder_name, edition_subfolder)
    files = sorted([
        f for f in glob.glob(os.path.join(folder, "*.md"))
        if not os.path.basename(f).startswith("README") and not os.path.basename(f).startswith("MANUSCRIPT")
        and (os.path.basename(f) in ["FC-00-Prologue_2026.md", "FC-01-Chapter_2026.md", "ENS-00-Prologue_2026.md", "ENS-01-Chapter_2026.md",
                                       "FC-00-Prologue_2026_EN.md", "FC-01-Chapter_2026_EN.md", "ENS-00-Prologue_2026_EN.md", "ENS-01-Chapter_2026_EN.md"])
    ])
    chapters = []
    for idx, f in enumerate(files):
        with open(f, "r", encoding="utf-8") as fh:
            content = fh.read()
        lines = [l.strip() for l in content.split("\n") if l.strip()]
        title = lines[0].replace("# ", "") if lines else f"Chapter {idx}"
        words = len(content.split())
        read_time = f"{max(1, round(words / 200))} min"
        chapters.append({
            "id": f"ch-{idx}",
            "index": idx,
            "title": title,
            "readTime": read_time,
            "wordCount": words,
            "content": content
        })
    return chapters

b1_es = load_book_chapters("BOOK_01_FRACTURED_CODE", "EDICION_2026")
b1_en = load_book_chapters("BOOK_01_FRACTURED_CODE", "ENGLISH_EDITION_2026")

# Book 2 chapters are NOT needed - only Book 1 (prologue + chapter 1) for the sample
# b2_es = load_book_chapters("BOOK_02_EARTHS_NEW_SONG", "EDICION_2026")
# b2_en = load_book_chapters("BOOK_02_EARTHS_NEW_SONG", "ENGLISH_EDITION_2026")

# Load pricing information from manifest
import os

def get_pricing_info():
    manifest_path = os.path.join(REPO_ROOT, "data", "publishing", "kdp_manifest.json")
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, 'r', encoding='utf-8') as f:
                manifest = json.load(f)
            return manifest.get('pricing', {
                "preorder_usd": 0.99,
                "regular_usd": 2.99,
                "kindle_unlimited": True
            })
        except Exception as e:
            print(f"Warning: Could not load pricing manifest: {e}")
    return {
        "preorder_usd": 0.99,
        "regular_usd": 2.99,
        "kindle_unlimited": True
    }

pricing_info = get_pricing_info()

books_payload = [
    {
        "id": "the-neural-wars-book-1",
        "title": {"es": "The Neural Wars: Código Fracturado (Libro 1)", "en": "The Neural Wars: Fractured Code (Book 1)"},
        "subtitle": {"es": "Edición Definitiva de Autor 2026", "en": "2026 Definitive Author Edition"},
        "chapters": {"es": b1_es, "en": b1_en}
    }
]

# The cosmic prologue that shipped with the condensed editions was cut from the book
# (2026-09-10 forensic audit: 2/10, spoils the arc, no scene). The sample now opens on the
# rewritten cold open kept in SAMPLE/. Falls back to the edition text when absent.
def _sample_prologue(lang):
    path = os.path.join(SAMPLE_DIR, "prologue_%s.md" % lang)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    return None


for _book in books_payload:
    for _lang in ("es", "en"):
        _txt = _sample_prologue(_lang)
        _chs = _book.get("chapters", {}).get(_lang) or []
        if _txt and _chs:
            _chs[0]["title"] = "PRÓLOGO" if _lang == "es" else "PROLOGUE"
            _chs[0]["content"] = _txt
            _chs[0]["wordCount"] = len(_txt.split())
            _chs[0]["readTime"] = max(1, round(len(_txt.split()) / 220))

# --- Static first paint -------------------------------------------------------------
# The page's first paint can happen before the (large) inline script executes, so any
# content the script injects late shows up as layout shift (CLS) and delays LCP.
# Server-render the DEFAULT view (English, chapter 0) into the markup with the exact
# same strings/HTML renderChapter()+updateSampleCopy() produce client-side; init()
# then re-renders identical content (no visual change, no shift) and wires behavior.
SAMPLE_COPY = {
    "es": {"line": "Muestra gratuita: Prólogo y Capítulo 1.", "cta": "Ver preventa y novedades",
           "note": "El libro completo sale en preventa. Aquí solo se publican el Prólogo y el Capítulo 1.",
           "pre": "Preventa", "reg": "Precio normal", "ku": "En Kindle Unlimited"},
    "en": {"line": "Free sample: Prologue and Chapter 1.", "cta": "Preorder and release news",
           "note": "The complete book launches with a preorder. Only the Prologue and Chapter 1 are published here.",
           "pre": "Preorder", "reg": "Regular", "ku": "In Kindle Unlimited"},
}


def render_chapter_body(content):
    """Mirror of the client-side markdown renderer in renderChapter()."""
    out = []
    for l in content.split("\n\n"):
        t = l.strip()
        if not t:
            continue
        if t.startswith("# "):
            out.append("<h1>%s</h1>" % t.replace("# ", "", 1))
        elif t.startswith("## "):
            out.append("<h2>%s</h2>" % t.replace("## ", "", 1))
        elif t.startswith("### "):
            out.append("<h3>%s</h3>" % t.replace("### ", "", 1))
        elif t.startswith("---") or t.startswith("***"):
            out.append("<hr />")
        elif t.startswith(">"):
            out.append("<blockquote>%s</blockquote>" % re.sub(r"^>\s*", "", t))
        else:
            cls = "dialogue" if (t.startswith("—") or t.startswith("-")) else ""
            out.append('<p class="%s">%s</p>' % (cls, t))
    return "".join(out)


def read_time_text(rt):
    return ("%s min" % rt) if isinstance(rt, (int, float)) else str(rt)


_b0 = books_payload[0]
_ch0 = _b0["chapters"]["en"][0]
_pre = float(pricing_info.get("preorder_usd", 0.99))
_reg = float(pricing_info.get("regular_usd", 2.99))
static_fill = {
    "%%BOOK_OPTIONS%%": "".join(
        '<option value="%s"%s>%s</option>'
        % (b["id"], " selected" if b["id"] == _b0["id"] else "", b["title"].get("en") or b["title"].get("es"))
        for b in books_payload
    ),
    "%%SAMPLE_LINE%%": SAMPLE_COPY["en"]["line"] + " $%.2f preorder · $%.2f after" % (_pre, _reg),
    "%%PRICE_PREORDER%%": "$%.2f" % _pre,
    "%%PRICE_REGULAR%%": "$%.2f" % _reg,
    "%%SAMPLE_CTA%%": SAMPLE_COPY["en"]["cta"],
    "%%SAMPLE_NOTE%%": SAMPLE_COPY["en"]["note"],
    "%%META_TAG%%": "%s • %s" % (_b0["title"].get("en") or _b0["title"].get("es"), _ch0["title"]),
    "%%META_TIME%%": "%s read • %d words" % (read_time_text(_ch0["readTime"]), _ch0["wordCount"]),
    "%%BODY%%": render_chapter_body(_ch0["content"]),
    "%%PAGE_NUM%%": "1 / %d" % len(_b0["chapters"]["en"]),
    "%%SAMPLE_COPY%%": json.dumps(SAMPLE_COPY, ensure_ascii=False),
}

html_template = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>GoalWorld Kindle E-Reader & HD Audiobook • The Neural Wars Saga</title>
  <meta name="description" content="Immersive reader and free audiobook with HD AI voices by GoalWorld for The Neural Wars Trilogy." />
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=Merriweather:wght@400&display=optional" rel="stylesheet">
  <link rel="preload" href="/go/reader/books-data.json" as="fetch" crossorigin>
  <script>
    // Deep-link pre-paint guard (?book/?lang/?ch): hide the page until init()
    // renders the requested view — no wrong-view flash, no layout shift. The
    // timeout falls back to the static default view if the main script dies.
    (function () {
      var p = new URLSearchParams(location.search);
      if (p.get('book') || p.get('lang') || p.get('ch')) {
        var d = document.documentElement;
        d.className += ' dl-guard';
        setTimeout(function () { d.classList.remove('dl-guard'); }, 8000);
      }
    })();
  </script>
  <style>
    :root {
      --bg: #0a0a10;
      --text: #f1f5f9;
      --header-bg: rgba(15, 17, 26, 0.95);
      --border: rgba(255, 255, 255, 0.08);
      --accent: #a855f7;
      --accent-glow: rgba(168, 85, 247, 0.35);
      --muted: #94a3b8;
      --active-hl: rgba(168, 85, 247, 0.14);
      --font-family: 'Merriweather', Georgia, serif;
      --font-size: 18px;
      --max-width: 760px;
    }

    body.theme-sepia {
      --bg: #fbf0d9;
      --text: #3b2f20;
      --header-bg: rgba(246, 235, 210, 0.98);
      --border: rgba(150, 91, 37, 0.15);
      --accent: #965b25;
      --accent-glow: rgba(150, 91, 37, 0.3);
      --muted: #7a6552;
      --active-hl: rgba(150, 91, 37, 0.12);
    }

    body.theme-light {
      --bg: #f8fafc;
      --text: #0f172a;
      --header-bg: rgba(248, 250, 252, 0.98);
      --border: rgba(0, 0, 0, 0.08);
      --accent: #6366f1;
      --accent-glow: rgba(99, 102, 241, 0.3);
      --muted: #64748b;
      --active-hl: rgba(99, 102, 241, 0.08);
    }

    body.theme-cosmic {
      --bg: #05060b;
      --text: #ede9fe;
      --header-bg: rgba(10, 11, 22, 0.98);
      --border: rgba(168, 85, 247, 0.25);
      --accent: #38bdf8;
      --accent-glow: rgba(56, 189, 248, 0.4);
      --muted: #a78bfa;
      --active-hl: rgba(56, 189, 248, 0.15);
    }

    * { box-sizing: border-box; margin: 0; padding: 0; }
    /* Deep-link pre-paint guard (see head script): while 'dl-guard' is on <html>,
       nothing paints until init() has rendered the requested view. */
    html.dl-guard body > * { visibility: hidden; }
    .data-error-note { margin: 1rem 0; padding: 0.75rem 1rem; border: 1px solid var(--border); border-radius: 8px; color: var(--muted); font-size: 0.95rem; text-align: center; }
    body {
      background: var(--bg);
      color: var(--text);
      font-family: var(--font-family);
      line-height: 1.85;
      font-size: var(--font-size);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      transition: background 0.3s ease, color 0.3s ease;
    }

    header {
      position: sticky;
      top: 0;
      z-index: 30;
      background: var(--header-bg);
      border-bottom: 1px solid var(--border);
      padding: 0.8rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      backdrop-filter: blur(16px);
      font-family: 'Inter', sans-serif;
    }

    .audio-panel {
      background: var(--header-bg);
      border-bottom: 1px solid var(--border);
      padding: 0.85rem 1.5rem;
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 1rem;
      font-family: 'Inter', sans-serif;
      font-size: 0.82rem;
      box-shadow: 0 10px 25px rgba(0,0,0,0.3);
    }

    .btn {
      background: rgba(255, 255, 255, 0.05);
      border: 1px solid var(--border);
      color: var(--text);
      padding: 6px 12px;
      border-radius: 8px;
      font-size: 0.82rem;
      font-weight: 700;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      transition: all 0.2s;
    }
    .btn:hover {
      background: rgba(255, 255, 255, 0.12);
      border-color: var(--accent);
    }
    .btn-primary {
      background: linear-gradient(135deg, #a855f7 0%, #38bdf8 100%);
      color: #fff;
      border: none;
      box-shadow: 0 4px 12px rgba(168, 85, 247, 0.4);
    }

    .vip-badge {
      background: linear-gradient(135deg, rgba(234, 179, 8, 0.2), rgba(249, 115, 22, 0.2));
      border: 1px solid rgba(234, 179, 8, 0.4);
      color: #fbbf24;
      font-weight: 800;
      font-size: 0.75rem;
      padding: 4px 10px;
      border-radius: 20px;
      letter-spacing: 0.5px;
      display: flex;
      align-items: center;
      gap: 4px;
    }

    .picker {
      background: rgba(255, 255, 255, 0.05);
      border: 1px solid var(--border);
      color: var(--text);
      padding: 6px 10px;
      border-radius: 8px;
      font-size: 0.82rem;
      font-weight: 600;
      outline: none;
      cursor: pointer;
    }

    .sidebar {
      position: fixed;
      top: 0; left: 0; bottom: 0;
      width: 340px;
      background: var(--header-bg);
      border-right: 1px solid var(--border);
      z-index: 50;
      transform: translateX(-100%);
      transition: transform 0.25s ease-in-out;
      display: flex;
      flex-direction: column;
      box-shadow: 20px 0 50px rgba(0,0,0,0.6);
      backdrop-filter: blur(20px);
      font-family: 'Inter', sans-serif;
    }
    .sidebar.open { transform: translateX(0); }

    .toc-item {
      padding: 12px 16px;
      border-bottom: 1px solid var(--border);
      cursor: pointer;
      font-size: 0.88rem;
      color: var(--muted);
      transition: all 0.2s;
    }
    .toc-item:hover, .toc-item.active {
      background: var(--active-hl);
      color: var(--accent);
      font-weight: 700;
      border-left: 4px solid var(--accent);
    }

    main {
      flex: 1;
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 2.5rem 1.5rem 5rem;
    }

    article {
      width: 100%;
      max-width: var(--max-width);
    }

    .chapter-header {
      text-align: center;
      margin-bottom: 2.5rem;
      padding-bottom: 1.5rem;
      border-bottom: 1px solid var(--border);
      font-family: 'Inter', sans-serif;
    }
    .chapter-tag {
      color: var(--accent);
      font-size: 0.88rem;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 1.5px;
      margin-bottom: 0.5rem;
    }

    .reader-body p {
      margin-bottom: 1.4em;
      text-align: justify;
      text-indent: 1.8em;
      transition: background 0.3s, border-left 0.3s;
    }
    .reader-body p.dialogue {
      text-indent: 0;
    }
    .reader-body p.spoken-active {
      background: var(--active-hl);
      border-left: 4px solid var(--accent);
      padding: 8px 12px;
      border-radius: 8px;
      box-shadow: 0 0 15px var(--accent-glow);
    }
    .reader-body h1, .reader-body h2, .reader-body h3 {
      font-family: 'Inter', sans-serif;
      margin-top: 2rem;
      margin-bottom: 0.8rem;
      color: var(--accent);
      text-align: left;
    }
    .reader-body hr {
      border: none;
      text-align: center;
      margin: 2.5rem 0;
    }
    .reader-body hr::after {
      content: '✦ ✦ ✦';
      color: var(--accent);
      opacity: 0.6;
      font-size: 0.9rem;
      letter-spacing: 8px;
    }

    footer {
      position: fixed;
      bottom: 0; left: 0; right: 0;
      z-index: 30;
      background: var(--header-bg);
      border-top: 1px solid var(--border);
      padding: 0.5rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 0.75rem;
      color: var(--muted);
      backdrop-filter: blur(16px);
      font-family: 'Inter', sans-serif;
    }

    .progress-bar-wrap {
      width: 200px;
      height: 4px;
      background: rgba(255,255,255,0.1);
      border-radius: 2px;
      overflow: hidden;
    }
    .progress-bar-fill {
      height: 100%;
      background: var(--accent);
      width: 0%;
      transition: width 0.1s linear;
    }
  </style>
</head>
<body>
  <div id="sidebar" class="sidebar">
    <div style="padding: 1.2rem; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center;">
      <h3 style="font-size: 1rem; font-weight: 800; color: var(--accent);">Chapter Index</h3>
      <button class="btn" onclick="toggleToc()">✕</button>
    </div>
    <div id="toc-list" style="flex: 1; overflow-y: auto;"></div>
  </div>

  <header>
    <div style="display: flex; align-items: center; gap: 0.75rem;">
      <a href="/goalworld.html" class="btn">← GoalWorld</a>
      <button class="btn" onclick="toggleToc()">☰ Chapters</button>
      <select id="book-select" class="picker" aria-label="Select book" onchange="changeBook(this.value)">%%BOOK_OPTIONS%%</select>
    </div>

    <div style="display: flex; align-items: center; gap: 0.8rem;">
      <div class="vip-badge">★ VIP PASS ACTIVE</div>
      <div style="display: flex; border: 1px solid var(--border); border-radius: 8px; overflow: hidden;">
        <button id="btn-lang-es" class="btn" style="border:none; border-radius:0;" onclick="changeLang('es')">🇪🇸 ES</button>
        <button id="btn-lang-en" class="btn" style="border:none; border-radius:0; background:#9333ea; color:#fff;" onclick="changeLang('en')">🇺🇸 EN</button>
      </div>
      <button class="btn" id="btn-audio-toggle" onclick="toggleAudioPanel()" style="color:var(--accent);">🎧 Audiobook</button>
    </div>

    <div style="display: flex; align-items: center; gap: 0.5rem;">
      <button class="btn" onclick="toggleTheme()">🎨 Theme</button>
      <button class="btn" onclick="changeFontSize(-1)">A-</button>
      <button class="btn" onclick="changeFontSize(1)">A+</button>
    </div>
  </header>

  <!-- AUDIOBOOK CONTROL BAR -->
  <div id="audio-bar" class="audio-panel" style="display: none;">
    <div style="display: flex; align-items: center; gap: 8px;">
      <button id="btn-tts-play" class="btn btn-primary" onclick="toggleTtsPlay()">▶ Start Narration</button>
      <button id="btn-tts-stop" class="btn" style="display:none; background:rgba(239,68,68,0.2); border-color:#ef4444; color:#ef4444;" onclick="stopTts()">⏹ Stop</button>
      <span id="tts-status" style="color: var(--muted); font-size: 0.8rem; font-weight:700;"></span>
    </div>

    <div style="display: flex; align-items: center; flex-wrap:wrap; gap: 10px;">
      <!-- Engine Selector -->
      <div style="display: flex; border: 1px solid var(--border); border-radius: 6px; overflow: hidden;">
        <button id="btn-engine-ai" class="btn" style="padding:3px 8px; font-size:0.75rem; border:none; border-radius:0; background:#9333ea; color:#fff;" onclick="setEngine('ai')">✨ HD AI Voices</button>
        <button id="btn-engine-browser" class="btn" style="padding:3px 8px; font-size:0.75rem; border:none; border-radius:0;" onclick="setEngine('browser')">💻 Browser</button>
      </div>

      <div id="browser-voice-wrap" style="display:none;">
        <span style="color: var(--muted); font-size: 0.75rem;">Voice:</span>
        <select id="tts-voice-select" class="picker" aria-label="Narrator voice" style="padding: 4px 8px; font-size: 0.75rem;" onchange="onVoiceChange()"></select>
      </div>

      <div style="display: flex; align-items: center; gap: 4px;">
        <span style="color: var(--muted); font-size: 0.75rem;">Speed:</span>
        <select id="tts-rate-select" class="picker" aria-label="Narration speed" style="padding: 4px 6px; font-size: 0.75rem;" onchange="onRateChange(this.value)">
          <option value="0.8">0.8x</option>
          <option value="1.0" selected>1.0x</option>
          <option value="1.2">1.2x</option>
          <option value="1.5">1.5x</option>
        </select>
      </div>

      <button id="btn-solfeggio" class="btn" onclick="toggleSolfeggioAudio()" style="font-size: 0.75rem;">🌊 Solfeggio 432 Hz</button>
    </div>
  </div>

  <main>
  <!-- SAMPLE + BUY GATE (issue #879): honest copy, real prices from kdp_manifest.json.
       No fake purchase link while the Amazon ASIN is still a placeholder, and no fake
       "email capture" button (there is no backend endpoint: the old one just reloaded
       this same page). -->
  <div class="pricing-section" style="display: flex; justify-content: center; align-items: center; padding: 2rem 0; margin-bottom: 2rem; background: var(--header-bg); border: 1px solid var(--border); border-radius: 12px; box-shadow: 0 4px 20px rgba(0,0,0,0.3);">
    <div style="text-align: center; max-width: 500px; padding: 0 1.5rem;">
      <h2 style="color: var(--accent); font-size: 1.2rem; margin-bottom: 0.8rem; font-family: 'Inter', sans-serif;">The Neural Wars: Fractured Code</h2>
      <p id="sample-copy" style="color: var(--muted); margin-bottom: 1.5rem; font-size: 0.9rem;">%%SAMPLE_LINE%%</p>
      <div style="display: flex; justify-content: center; gap: 1.5rem; margin-bottom: 1.5rem; flex-wrap: wrap;">
        <div style="text-align: center;">
          <div id="price-preorder-label" style="font-size: 0.8rem; color: var(--muted); text-transform: uppercase; letter-spacing: 1px;">Preorder</div>
          <div id="price-preorder" style="font-size: 1.5rem; font-weight: 800; color: var(--accent);">%%PRICE_PREORDER%%</div>
        </div>
        <div style="text-align: center;">
          <div id="price-regular-label" style="font-size: 0.8rem; color: var(--muted); text-transform: uppercase; letter-spacing: 1px;">Regular</div>
          <div id="price-regular" style="font-size: 1.5rem; font-weight: 800; color: var(--text);">%%PRICE_REGULAR%%</div>
        </div>
        <div id="ku-block" style="text-align: center;">
          <div style="font-size: 0.8rem; color: var(--muted); text-transform: uppercase; letter-spacing: 1px;">Kindle Unlimited</div>
          <div style="font-size: 1rem; font-weight: 800; color: #fbbf24;">&#10003;</div>
        </div>
      </div>
      <a id="sample-cta" href="/goalworld.html" style="display: inline-block; text-decoration: none; background: linear-gradient(135deg, #a855f7 0%, #38bdf8 100%); color: white; border: none; padding: 0.8rem 2rem; border-radius: 8px; font-size: 1rem; font-weight: 700; cursor: pointer; box-shadow: 0 4px 12px rgba(168, 85, 247, 0.4); transition: all 0.2s;">%%SAMPLE_CTA%%</a>
      <p id="sample-note" style="font-size: 0.75rem; color: var(--muted); margin-top: 0.8rem;">%%SAMPLE_NOTE%%</p>
    </div>
  </div>

  <article>
    <div class="chapter-header">
      <div class="chapter-tag" id="chapter-meta-tag">%%META_TAG%%</div>
      <div id="chapter-meta-time" style="font-size: 0.85rem; color: var(--muted); margin-top: 0.5rem;">%%META_TIME%%</div>
    </div>
    <div class="reader-body" id="reader-body">%%BODY%%</div>

      <nav style="margin-top: 4.5rem; padding-top: 2rem; border-top: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; font-family: 'Inter', sans-serif;">
        <button id="btn-prev" class="btn" onclick="navigateChapter(-1)" disabled>◀ Previous</button>
        <span id="chapter-page-num" style="font-size: 0.85rem; color: var(--muted);">%%PAGE_NUM%%</span>
        <button id="btn-next" class="btn btn-primary" onclick="navigateChapter(1)">Next ▶</button>
      </nav>
    </article>
  </main>

  <footer>
    <div id="footer-chapter-title"></div>
    <div style="display: flex; align-items: center; gap: 0.8rem;">
      <div class="progress-bar-wrap">
        <div id="scroll-progress-fill" class="progress-bar-fill"></div>
      </div>
      <span id="scroll-progress-text">0%</span>
    </div>
  </footer>

        <script>
    // Book content ships OUTSIDE the HTML as /go/reader/books-data.json (issue
    // #877 size budget: this page must stay under 60 KB). The <link rel=preload>
    // in <head> fetches it in parallel with the HTML, and the server-rendered
    // default view above means the first paint never waits for it.
    let BOOKS_DATA = null;
    let dataReady = null;
    function loadBooksData() {
      if (!dataReady) {
        dataReady = fetch('/go/reader/books-data.json', { credentials: 'same-origin' })
          .then(function (r) {
            if (!r.ok) throw new Error('books-data.json HTTP ' + r.status);
            return r.json();
          })
          .then(function (d) { BOOKS_DATA = d; return d; });
      }
      return dataReady;
    }
    // Clicks can land before the JSON arrives (user interacts during load):
    // run the action once the data is in instead of dropping it or crashing.
    function withData(fn) {
      if (BOOKS_DATA) { fn(); return; }
      loadBooksData().then(fn).catch(function () {});
    }
    // Data fetch failed: the server-rendered sample stays visible, but chapter
    // navigation needs the book data — say so and disable it instead of failing
    // silently.
    function showDataError() {
      var note = document.createElement('p');
      note.className = 'data-error-note';
      note.setAttribute('role', 'status');
      note.textContent = state.lang === 'es'
        ? 'No se pudo cargar el contenido del libro. Recarga la página para seguir leyendo.'
        : 'Book content could not be loaded. Refresh the page to keep reading.';
      var body = document.getElementById('reader-body');
      if (body) body.insertBefore(note, body.firstChild);
      ['btn-prev', 'btn-next', 'book-select', 'btn-lang-es', 'btn-lang-en', 'btn-tts-play'].forEach(function (id) {
        var el = document.getElementById(id);
        if (el) el.disabled = true;
      });
    }
    
    // Real prices from data/publishing/kdp_manifest.json (issue #879).
    const PRICING = """ + json.dumps({"preorder_usd": pricing_info.get("preorder_usd", 0.99), "regular_usd": pricing_info.get("regular_usd", 2.99), "kindle_unlimited": bool(pricing_info.get("kindle_unlimited", True))}, separators=(",", ":")) + """;
    const SAMPLE_COPY = %%SAMPLE_COPY%%;
    function updateSampleCopy(lang) {
      const c = SAMPLE_COPY[lang] || SAMPLE_COPY.en;
      const set = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = txt; };
      set('sample-copy', c.line + ' ' + (lang === 'es' ? 'Preventa $' + PRICING.preorder_usd.toFixed(2) + ' · después $' + PRICING.regular_usd.toFixed(2) : '$' + PRICING.preorder_usd.toFixed(2) + ' preorder · $' + PRICING.regular_usd.toFixed(2) + ' after'));
      set('sample-cta', c.cta);
      set('sample-note', c.note);
      set('price-preorder-label', c.pre);
      set('price-regular-label', c.reg);
      set('price-preorder', '$' + PRICING.preorder_usd.toFixed(2));
      set('price-regular', '$' + PRICING.regular_usd.toFixed(2));
      const ku = document.getElementById('ku-block');
      if (ku) ku.style.display = PRICING.kindle_unlimited ? '' : 'none';
    }
    updateSampleCopy('en');

    let state = {
      bookId: 'the-neural-wars-book-1',
      lang: 'en',
      chapterIndex: 0,
      theme: 'dark',
      fontSize: 18,
      isTtsPlaying: false,
      isTtsPaused: false,
      speechRate: 1.0,
      activeParaIdx: 0,
      engine: 'ai',
      voices: [],
      solfeggioActive: false,
      isCanceled: false
    };

    let audioCtx = null;
    let solfeggioOsc = null;
    let solfeggioGain = null;
    let currentAiAudio = null;

    // Puter.js (135 KB) powers AI narration only — load on demand so the reading
    // experience doesn't pay for it up front (and ad-blocked/offline readers still
    // get the browser TTS fallback).
    let puterLoading = null;
    function loadPuter() {
      if (window.puter) return Promise.resolve(window.puter);
      if (!puterLoading) {
        puterLoading = new Promise(function (resolve, reject) {
          var s = document.createElement('script');
          s.src = 'https://js.puter.com/v2/';
          s.async = true;
          s.onload = function () { resolve(window.puter); };
          s.onerror = function () { reject(new Error('puter.js failed to load')); };
          document.head.appendChild(s);
        });
      }
      return puterLoading;
    }

    function init() {
      try {
        const urlParams = new URLSearchParams(window.location.search);
        if (urlParams.get('book')) state.bookId = urlParams.get('book');
        if (urlParams.get('lang')) state.lang = urlParams.get('lang');
        const chIdx = parseInt(urlParams.get('ch'), 10);
        if (!isNaN(chIdx) && chIdx >= 0) state.chapterIndex = chIdx;
        document.documentElement.lang = state.lang;
        updateLangButtons();
        updateSampleCopy(state.lang);

        loadVoices();
        if (window.speechSynthesis) {
          window.speechSynthesis.onvoiceschanged = loadVoices;
        }

        // Book content is external (books-data.json, preloaded in <head>):
        // render as soon as it arrives; early clicks queue via withData().
        loadBooksData().then(function () {
          populateBookSelect();
          renderChapter();
        }).catch(function () {
          showDataError();
        }).finally(function () {
          // Lift the deep-link guard only after the requested view renders
          // (first paint = final content); on fetch failure the static default
          // view shows instead (never a blank page).
          document.documentElement.classList.remove('dl-guard');
        });
        window.addEventListener('scroll', updateProgress);
        window.addEventListener('popstate', function () { withData(applyStateFromUrl); });
      } catch (e) {
        // Even if init throws, never leave the guard up (never a blank page).
        document.documentElement.classList.remove('dl-guard');
      }
    }

    function toggleAudioPanel() {
      const bar = document.getElementById('audio-bar');
      bar.style.display = bar.style.display === 'none' ? 'flex' : 'none';
    }

    function setEngine(eng) {
      stopTts();
      state.engine = eng;
      document.getElementById('btn-engine-ai').style.background = eng === 'ai' ? '#9333ea' : 'transparent';
      document.getElementById('btn-engine-ai').style.color = eng === 'ai' ? '#fff' : 'var(--muted)';
      document.getElementById('btn-engine-browser').style.background = eng === 'browser' ? '#9333ea' : 'transparent';
      document.getElementById('btn-engine-browser').style.color = eng === 'browser' ? '#fff' : 'var(--muted)';
      document.getElementById('browser-voice-wrap').style.display = eng === 'browser' ? 'block' : 'none';
    }

    function loadVoices() {
      if (!window.speechSynthesis) return;
      state.voices = window.speechSynthesis.getVoices();
      const select = document.getElementById('tts-voice-select');
      select.innerHTML = '';

      const filtered = state.voices.filter(v => v.lang.toLowerCase().startsWith(state.lang));
      filtered.forEach((v) => {
        const opt = document.createElement('option');
        opt.value = v.voiceURI;
        opt.textContent = `${v.name} (${v.lang})`;
        select.appendChild(opt);
      });
    }

    function toggleTtsPlay() {
      if (!BOOKS_DATA) { withData(function () { toggleTtsPlay(); }); return; }
      const btn = document.getElementById('btn-tts-play');
      const stopBtn = document.getElementById('btn-tts-stop');
      const status = document.getElementById('tts-status');

      if (state.isTtsPlaying) {
        if (state.isTtsPaused) {
          if (currentAiAudio) {
            currentAiAudio.play();
          } else if (window.speechSynthesis) {
            window.speechSynthesis.resume();
          }
          state.isTtsPaused = false;
          btn.textContent = '⏸ Pause';
          status.textContent = ' ▂▃▅';
        } else {
          if (currentAiAudio) {
            currentAiAudio.pause();
          } else if (window.speechSynthesis) {
            window.speechSynthesis.pause();
          }
          state.isTtsPaused = true;
          btn.textContent = '▶ Resume';
          status.textContent = '(Paused)';
        }
        return;
      }

      // Start narration
      stopTts();
      state.isCanceled = false;
      const book = BOOKS_DATA.find(b => b.id === state.bookId);
      const ch = book.chapters[state.lang][state.chapterIndex];
      const paras = ch.content.split('\\n\\n').map(p => p.trim()).filter(p => p && !p.startsWith('#') && !p.startsWith('---'));

      state.isTtsPlaying = true;
      state.isTtsPaused = false;
      btn.textContent = '⏸ Pause';
      stopBtn.style.display = 'inline-flex';
      status.textContent = ' ▂▃▅▆▇';

      if (state.engine === 'ai') {
        status.textContent = '⏳ Loading AI...';
        loadPuter().then(function () {
          if (state.isCanceled) return;
          if (window.puter && window.puter.ai) playNextAI(paras, 0);
          else playNextBrowser(paras, 0);
        }).catch(function () {
          if (!state.isCanceled) playNextBrowser(paras, 0);
        });
      } else {
        playNextBrowser(paras, 0);
      }
    }

    async function playNextAI(paras, idx) {
      if (state.isCanceled || idx >= paras.length) {
        stopTts();
        return;
      }

      state.activeParaIdx = idx;
      highlightPara(idx);

      const clean = paras[idx].replace(/[#*`_>—]/g, '').trim();
      const status = document.getElementById('tts-status');

      try {
        status.textContent = '⏳ Loading AI...';
        const audio = await window.puter.ai.txt2speech(clean, {
          provider: 'aws-polly',
          voice: state.lang === 'es' ? 'Lucia' : 'Joanna'
        });

        if (state.isCanceled) return;

        currentAiAudio = audio;
        audio.playbackRate = state.speechRate;
        status.textContent = ' ▂▃▅▆▇ (HD Voice)';

        audio.onended = () => {
          if (!state.isCanceled) playNextAI(paras, idx + 1);
        };
        audio.onerror = () => playNextBrowser(paras, idx);
        audio.play();
      } catch (e) {
        console.warn('AI TTS error, fallback to browser:', e);
        playNextBrowser(paras, idx);
      }
    }

    function playNextBrowser(paras, idx) {
      if (state.isCanceled || idx >= paras.length) {
        stopTts();
        return;
      }

      state.activeParaIdx = idx;
      highlightPara(idx);

      const clean = paras[idx].replace(/[#*`_>—]/g, '').trim();
      const utt = new SpeechSynthesisUtterance(clean);
      utt.rate = state.speechRate;

      const voiceUri = document.getElementById('tts-voice-select').value;
      const voice = state.voices.find(v => v.voiceURI === voiceUri);
      if (voice) utt.voice = voice;

      utt.onend = () => {
        if (!state.isCanceled) playNextBrowser(paras, idx + 1);
      };
      utt.onerror = () => stopTts();

      window.speechSynthesis.speak(utt);
    }

    function stopTts() {
      state.isCanceled = true;
      if (currentAiAudio) {
        currentAiAudio.pause();
        currentAiAudio.currentTime = 0;
        currentAiAudio = null;
      }
      if (window.speechSynthesis) window.speechSynthesis.cancel();
      state.isTtsPlaying = false;
      state.isTtsPaused = false;
      document.getElementById('btn-tts-play').textContent = '▶ Start Narration';
      document.getElementById('btn-tts-stop').style.display = 'none';
      document.getElementById('tts-status').textContent = '';
      highlightPara(-1);
    }

    function onVoiceChange() {
      if (state.isTtsPlaying) {
        stopTts();
        toggleTtsPlay();
      }
    }

    function onRateChange(val) {
      state.speechRate = parseFloat(val) || 1.0;
      if (currentAiAudio) {
        currentAiAudio.playbackRate = state.speechRate;
      }
    }

    function toggleSolfeggioAudio() {
      const btn = document.getElementById('btn-solfeggio');
      if (state.solfeggioActive) {
        if (solfeggioGain && audioCtx) {
          solfeggioGain.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 1);
          setTimeout(() => {
            if (solfeggioOsc) solfeggioOsc.stop();
          }, 1000);
        }
        state.solfeggioActive = false;
        btn.textContent = '🌊 Solfeggio 432 Hz';
        btn.style.color = 'var(--text)';
      } else {
        const AudioContext = window.AudioContext || window.webkitAudioContext;
        audioCtx = new AudioContext();
        if (audioCtx.state === 'suspended') audioCtx.resume();

        solfeggioOsc = audioCtx.createOscillator();
        solfeggioGain = audioCtx.createGain();

        solfeggioOsc.type = 'sine';
        solfeggioOsc.frequency.setValueAtTime(432, audioCtx.currentTime);

        solfeggioGain.gain.setValueAtTime(0.001, audioCtx.currentTime);
        solfeggioGain.gain.exponentialRampToValueAtTime(0.03, audioCtx.currentTime + 2);

        solfeggioOsc.connect(solfeggioGain);
        solfeggioGain.connect(audioCtx.destination);
        solfeggioOsc.start();

        state.solfeggioActive = true;
        btn.textContent = '🌊 432 Hz Active';
        btn.style.color = '#38bdf8';
      }
    }

    function highlightPara(targetIdx) {
      const paras = document.querySelectorAll('.reader-body p');
      paras.forEach((p, i) => {
        if (i === targetIdx) {
          p.classList.add('spoken-active');
          p.scrollIntoView({ behavior: 'smooth', block: 'center' });
        } else {
          p.classList.remove('spoken-active');
        }
      });
    }

    function populateBookSelect() {
      const select = document.getElementById('book-select');
      select.innerHTML = '';
      BOOKS_DATA.forEach(b => {
        const opt = document.createElement('option');
        opt.value = b.id;
        opt.textContent = b.title[state.lang] || b.title.es;
        if (b.id === state.bookId) opt.selected = true;
        select.appendChild(opt);
      });
    }

    function changeBook(bookId) {
      if (!BOOKS_DATA) { withData(function () { changeBook(bookId); }); return; }
      stopTts();
      state.bookId = bookId;
      state.chapterIndex = 0;
      syncUrl(true);
      renderChapter();
    }

    function changeLang(lang) {
      if (!BOOKS_DATA) { withData(function () { changeLang(lang); }); return; }
      stopTts();
      state.lang = lang;
      document.documentElement.lang = lang;
      updateLangButtons();
      populateBookSelect();
      updateSampleCopy(lang);
      loadVoices();
      syncUrl(true);
      renderChapter();
    }

    function toggleToc() {
      document.getElementById('sidebar').classList.toggle('open');
    }

    function renderChapter() {
      const book = BOOKS_DATA.find(b => b.id === state.bookId) || BOOKS_DATA[0];
      const chapters = book.chapters[state.lang] || book.chapters.es;
      if (!(state.chapterIndex >= 0 && state.chapterIndex < chapters.length)) state.chapterIndex = 0;

      const ch = chapters[state.chapterIndex];

      document.getElementById('chapter-meta-tag').textContent = `${book.title[state.lang] || book.title.es} • ${ch.title}`;
      document.getElementById('chapter-meta-time').textContent = `${typeof ch.readTime === 'number' ? ch.readTime + ' min' : ch.readTime} read • ${ch.wordCount} words`;
      document.getElementById('footer-chapter-title').textContent = ch.title;
      document.getElementById('chapter-page-num').textContent = `${state.chapterIndex + 1} / ${chapters.length}`;

      document.getElementById('btn-prev').disabled = state.chapterIndex === 0;
      document.getElementById('btn-next').disabled = state.chapterIndex === chapters.length - 1;

      // Render Markdown
      const body = document.getElementById('reader-body');
      const lines = ch.content.split('\\n\\n');
      let html = '';

      lines.forEach(l => {
        const trimmed = l.trim();
        if (!trimmed) return;

        if (trimmed.startsWith('# ')) {
          html += `<h1>${trimmed.replace('# ', '')}</h1>`;
        } else if (trimmed.startsWith('## ')) {
          html += `<h2>${trimmed.replace('## ', '')}</h2>`;
        } else if (trimmed.startsWith('### ')) {
          html += `<h3>${trimmed.replace('### ', '')}</h3>`;
        } else if (trimmed.startsWith('---') || trimmed.startsWith('***')) {
          html += `<hr />`;
        } else if (trimmed.startsWith('>')) {
          html += `<blockquote>${trimmed.replace(/^>\\s*/, '')}</blockquote>`;
        } else {
          const isDialogue = trimmed.startsWith('—') || trimmed.startsWith('-');
          html += `<p class="${isDialogue ? 'dialogue' : ''}">${trimmed}</p>`;
        }
      });

      body.innerHTML = html;

      // Render Sidebar TOC
      const tocList = document.getElementById('toc-list');
      tocList.innerHTML = '';
      chapters.forEach((c, idx) => {
        const item = document.createElement('div');
        item.className = `toc-item ${idx === state.chapterIndex ? 'active' : ''}`;
        item.innerHTML = `<div>${c.title}</div><div style="font-size:0.75rem; color:var(--muted);">${typeof c.readTime === 'number' ? c.readTime + ' min' : c.readTime} • ${c.wordCount} words</div>`;
        item.onclick = () => {
          stopTts();
          state.chapterIndex = idx;
          toggleToc();
          syncUrl(true);
          renderChapter();
          window.scrollTo({ top: 0, behavior: 'smooth' });
        };
        tocList.appendChild(item);
      });

      window.scrollTo({ top: 0 });
      updateProgress();
    }

    function navigateChapter(dir) {
      if (!BOOKS_DATA) { withData(function () { navigateChapter(dir); }); return; }
      stopTts();
      const book = BOOKS_DATA.find(b => b.id === state.bookId) || BOOKS_DATA[0];
      const chapters = book.chapters[state.lang] || book.chapters.es;
      const next = state.chapterIndex + dir;
      if (next >= 0 && next < chapters.length) {
        state.chapterIndex = next;
        syncUrl(true);
        renderChapter();
      }
    }

    // URL sync: every book/lang/chapter view gets a shareable short URL — only
    // non-default params are written (?ch=N, ?lang=es&ch=N, ?book=ID&ch=N) and an
    // all-default view syncs to the clean param-less URL. Absent params parse as
    // defaults (init()/applyStateFromUrl), so full-triple links keep working.
    // Back/forward walk viewed chapters; init() never rewrites the URL.
    function syncUrl(push) {
      const defaultBook = (BOOKS_DATA && BOOKS_DATA[0]) ? BOOKS_DATA[0].id : null;
      const parts = [];
      if (state.bookId !== defaultBook) parts.push('book=' + encodeURIComponent(state.bookId));
      if (state.lang !== 'en') parts.push('lang=' + encodeURIComponent(state.lang));
      if (state.chapterIndex !== 0) parts.push('ch=' + state.chapterIndex);
      const target = parts.length ? '?' + parts.join('&') : location.pathname;
      try {
        if (push) history.pushState(null, '', target);
        else history.replaceState(null, '', target);
      } catch (e) { /* file:// or sandboxed contexts: sync is best-effort */ }
    }

    function updateLangButtons() {
      const esOn = state.lang === 'es';
      const bEs = document.getElementById('btn-lang-es');
      const bEn = document.getElementById('btn-lang-en');
      // Empty string drops the inline override: .btn CSS default = initial markup.
      bEs.style.background = esOn ? '#9333ea' : '';
      bEs.style.color = esOn ? '#fff' : '';
      bEn.style.background = esOn ? '' : '#9333ea';
      bEn.style.color = esOn ? '' : '#fff';
    }

    // popstate: re-apply URL state (absent params = defaults), no URL write back.
    function applyStateFromUrl() {
      stopTts();
      const p = new URLSearchParams(location.search);
      state.bookId = p.get('book') || BOOKS_DATA[0].id;
      state.lang = p.get('lang') || 'en';
      const chIdx = parseInt(p.get('ch'), 10);
      state.chapterIndex = (!isNaN(chIdx) && chIdx >= 0) ? chIdx : 0;
      document.documentElement.lang = state.lang;
      updateLangButtons();
      populateBookSelect();
      updateSampleCopy(state.lang);
      loadVoices();
      renderChapter();
    }

    function toggleTheme() {
      const themes = ['dark', 'sepia', 'light', 'cosmic'];
      const curIdx = themes.indexOf(state.theme);
      state.theme = themes[(curIdx + 1) % themes.length];
      document.body.className = `theme-${state.theme}`;
    }

    function changeFontSize(delta) {
      state.fontSize = Math.min(32, Math.max(14, state.fontSize + delta));
      document.documentElement.style.setProperty('--font-size', `${state.fontSize}px`);
    }

    function updateProgress() {
      const h = document.documentElement;
      const b = document.body;
      const st = 'scrollTop' in h ? h.scrollTop : b.scrollTop;
      const sh = 'scrollHeight' in h ? h.scrollHeight : b.scrollHeight;
      const percent = Math.min(100, Math.max(0, Math.round((st / (sh - h.clientHeight)) * 100))) || 0;
      document.getElementById('scroll-progress-fill').style.width = `${percent}%`;
      document.getElementById('scroll-progress-text').textContent = `${percent}%`;
    }

    // Script sits at end of body. The default view is server-rendered (no
    // late-injection layout shift, faster LCP); init() wires behavior once the
    // preloaded books-data.json arrives.
    init();
  </script>
</body>
</html>
"""

# --- Size budget (issue #879: keep the sample page under 60 KB) ----------------------
# CSS comments/whitespace and HTML comments carry no meaning for the reader; the sample
# text is what the page is for. Never touch <script> (minifying JS by regex is unsafe).
def minify_for_delivery(html):
    def css_repl(m):
        css = re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S)
        css = re.sub(r"\s+", " ", css)
        css = re.sub(r"\s*([{}:;,>])\s*", r"\1", css)
        return "<style>" + css.replace(";}", "}").strip() + "</style>"

    html = re.sub(r"<style>(.*?)</style>", css_repl, html, flags=re.S)
    html = re.sub(r"[ \t]*<!--(?!\[if).*?-->[ \t]*\n?", "", html, flags=re.S)
    html = re.sub(r"\n{3,}", "\n\n", html)
    # Collapse newline+indent between HTML tags (scripts stay verbatim — the size
    # budget of issue #879 must hold with the static-first-paint body included).
    parts = re.split(r"(<script>.*?</script>)", html, flags=re.S)
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(r"\n\s*", "", parts[i])
    return "".join(parts)


html_template = minify_for_delivery(html_template)

# Fill the static-first-paint placeholders (after minify: it strips HTML comments and
# would not touch tokens, but content must survive verbatim — so replace last).
for _tok, _val in static_fill.items():
    if _tok not in html_template:
        raise SystemExit("missing template token %s" % _tok)
    html_template = html_template.replace(_tok, _val)
if re.findall(r"%%[A-Z_]+%%", html_template):
    raise SystemExit("unresolved template tokens left in output: %s" % re.findall(r"%%[A-Z_]+%%", html_template))

# Write reader.html and go/reader/index.html (repo-relative, same reason as above)
out_reader = os.path.join(REPO_ROOT, "docs", "reader.html")
with open(out_reader, "w", encoding="utf-8") as f:
    f.write(html_template)
print(f"[+] Wrote {out_reader}")

out_go_reader = os.path.join(REPO_ROOT, "docs", "go", "reader", "index.html")
os.makedirs(os.path.dirname(out_go_reader), exist_ok=True)
with open(out_go_reader, "w", encoding="utf-8") as f:
    f.write(html_template)
print(f"[+] Wrote {out_go_reader}")
print(f"[+] Size: {len(html_template)} chars ({'OK <60KB' if len(html_template) < 60000 else 'OVER BUDGET'})")

# Book content ships as an external JSON next to the /go/reader/ mirror (issue
# #877 size budget): the reader fetches it via the <head> preload link. Writing
# it as a file also removes the "</script> in book text" injection risk the old
# inline <script> const had.
out_books = os.path.join(REPO_ROOT, "docs", "go", "reader", "books-data.json")
books_json = json.dumps(books_payload, ensure_ascii=False, separators=(",", ":"))
with open(out_books, "w", encoding="utf-8") as f:
    f.write(books_json)
print(f"[+] Wrote {out_books} ({len(books_json.encode('utf-8'))} bytes)")
