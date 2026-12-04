#!/usr/bin/env python3
"""[for Feb 8 sprint] Banned-strings guard for reader-facing copy (The Neural Wars launch).

Scans visible text of built pages (dist/**/*.html) or source pages (src/pages/*.html)
against tools/banned_strings.json and prints every hit with file, rule and context.

Usage:
  python3 tools/check_banned_strings.py [PATH ...] [--rules tools/banned_strings.json] [--strict] [--json]

Exit codes: 0 = no blocking hits (or report mode), 1 = blocking hits with --strict, 2 = bad input.
Report mode is the default until the Feb 8 sprint rewrites the copy; CI flips to --strict then.
"""
import argparse, html, json, os, re, sys
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
SKIP_TAGS = {"script", "style", "noscript", "template"}


class TextExtractor(HTMLParser):
    """Collects visible text plus alt/title/aria-label/meta description (what readers and crawlers see)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self._skip += 1
        a = dict(attrs)
        for k in ("alt", "title", "aria-label"):
            if a.get(k):
                self.parts.append(a[k])
        if tag == "meta" and (a.get("name") in ("description", "twitter:description") or a.get("property") in ("og:description", "og:title")):
            self.parts.append(a.get("content") or "")

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def visible_text(markup: str) -> str:
    p = TextExtractor()
    p.feed(markup)
    return re.sub(r"\s+", " ", html.unescape(" ".join(p.parts))).strip()


def load_rules(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    rules = []
    for r in data.get("rules", []):
        if r.get("severity") not in ("block", "warn"):
            raise ValueError(f"rule {r.get('id')}: severity must be block|warn")
        allow = r.get("allow_if_preceded_by")
        rules.append({**r, "rx": re.compile(r["pattern"], re.IGNORECASE),
                      "allow_rx": re.compile(allow, re.IGNORECASE) if allow else None})
    if not rules:
        raise ValueError("no rules")
    return rules


def iter_files(paths):
    for p in paths:
        if os.path.isfile(p):
            yield p
        elif os.path.isdir(p):
            for root, _, files in os.walk(p):
                for fn in sorted(files):
                    if fn.endswith(".html"):
                        yield os.path.join(root, fn)


def scan_text(text, rules, ctx=60):
    hits = []
    for r in rules:
        for m in r["rx"].finditer(text):
            # disclaimers such as "never as an investment" are compliant, not violations
            if r.get("allow_rx") and r["allow_rx"].search(text[max(0, m.start() - 80): m.start()]):
                continue
            hits.append({"rule": r["id"], "severity": r["severity"], "match": m.group(0),
                         "context": text[max(0, m.start() - ctx): m.end() + ctx], "reason": r["reason"]})
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*", default=[os.path.join(os.path.dirname(HERE), "src", "pages")])
    ap.add_argument("--rules", default=os.path.join(HERE, "banned_strings.json"))
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        rules = load_rules(a.rules)
    except (OSError, ValueError, re.error) as e:
        print(f"bad rules file: {e}", file=sys.stderr)
        return 2
    files = list(iter_files(a.paths))
    if not files:
        print("no html files found", file=sys.stderr)
        return 2
    report = {}
    for fp in files:
        with open(fp, encoding="utf-8", errors="replace") as f:
            hits = scan_text(visible_text(f.read()), rules)
        if hits:
            report[fp] = hits
    blocks = sum(h["severity"] == "block" for hs in report.values() for h in hs)
    warns = sum(h["severity"] == "warn" for hs in report.values() for h in hs)
    if a.json:
        print(json.dumps({"files": len(files), "block": blocks, "warn": warns, "hits": report}, indent=2))
    else:
        for fp, hs in report.items():
            for h in hs:
                print(f"{h['severity'].upper():5} {fp} [{h['rule']}] …{h['context']}…")
        print(f"scanned {len(files)} files: {blocks} block, {warns} warn" + ("" if a.strict else " (report mode)"))
    return 1 if (a.strict and blocks) else 0


if __name__ == "__main__":
    sys.exit(main())
