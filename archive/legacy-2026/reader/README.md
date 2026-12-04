# Legacy reader (retired 2026-12-04)

`docs/reader.html` and `docs/go/reader/index.html` served the pre-v7 24k-word draft with live AI narration
(Puter.js / Web Speech). Retired on 2026-12-04 with Nico's approval (TNW launch plan, project rule: no AI voices).
Both URLs now return a small page that redirects to `/book.html#sample` (Chapter 1 of the official v7.1 edition).

The previous pages are kept verbatim here (not served: only `docs/` is published). `docs/go/reader/books-data.json`
is left in place, unused by any page. `scripts/build_static_reader.py` refuses to run unless `READER_LEGACY=1`.
