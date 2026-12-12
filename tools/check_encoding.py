# -*- coding: utf-8 -*-
"""
tools/check_encoding.py — بوابة ترميز (encoding gate)

السبب (2026-12-11): ملفّا `multi_bot/config.py` و`multi_bot/guard.py`
تحوّل تعليقاتهما العربية إلى mojibake بسبب قراءة UTF-8 بترميز خاطئ
مرّتين (`cp1256`)، فأُضيف BOM وأُدخل `U+FFFD` (فقدان بيانات لا يُسترجَع).
الكتاب العربية نفسها سليمة، والكود كان سليماً — لذا مرّ الفساد دون أن
يكسر البناء.

هذه الأداة تفشل (exit 1) عند أي من:
  R1) الملف ليس UTF-8 صالحاً
  R2) BOM ‏UTF-8 في البداية
  R3) وجود `U+FFFD` (علامة استبدال = فقدان)
  R4) أثر قراءة UTF-8 كـ latin-1: محارف U+00E2 U+20AC، أو U+00C3/U+00C2
      متبوعة بنطاق 0x80-0xBF
  R5) حرف عربي ملاصق لأحد رموز الانهيار المميّزة (أثر `cp1256`)

الاستخدام:
    python tools/check_encoding.py            # فحص المستودع
    python tools/check_encoding.py path ...   # فحص مسارات محدّدة
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

EXTENSIONS = {".py", ".md", ".yml", ".yaml", ".txt", ".cfg", ".ini", ".toml"}
SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", "data",
             ".agent-handoff", ".pytest_cache", ".ruff_cache"}
SKIP_FILES = {".gitignore", "token.json"}

# رموز الانهيار: ظهرت فعلياً في الملفات المتضرّرة (latin-1/cp1256)
ARTIFACTS = "·¸§¬¯²³£±¶©†€"

# أثر قراءة UTF-8 كـ latin-1: (U+00E2,U+20AC) أو (U+00C3|U+00C2) متبوعة بـ 0x80-0xBF.
# تُبنى من نقاط الكود كي لا تُسبّب هذه الأداة نفسها إنذاراً كاذباً.
_RE_A = chr(0xE2) + chr(0x20AC)
_RE_B = "[" + chr(0xC3) + chr(0xC2) + r"][\x80-\xbf]"
RE_LATIN1 = re.compile(_RE_A + "|" + _RE_B)
RE_ARABIC_GLUE = re.compile(
    r"[\u0600-\u06ff][" + re.escape(ARTIFACTS) + r"]"
    r"|[" + re.escape(ARTIFACTS) + r"][\u0600-\u06ff]"
)


def iter_files(paths):
    for path in paths:
        if os.path.isfile(path):
            yield path
            continue
        for dirpath, dirnames, filenames in os.walk(path):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in sorted(filenames):
                if name in SKIP_FILES:
                    continue
                if os.path.splitext(name)[1] not in EXTENSIONS:
                    continue
                yield os.path.join(dirpath, name)


def check_file(path):
    """إرجاع قائمة الأخطاء (سطر، القاعدة، المقتطف)."""
    problems = []
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        return [(-1, "R0", "unreadable: %s" % exc)]

    if raw.startswith(b"\xef\xbb\xbf"):
        problems.append((1, "R2", "UTF-8 BOM"))
        raw = raw[3:]

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        problems.append((exc.start, "R1", "not valid UTF-8: %s" % exc.reason))
        return problems

    for lineno, line in enumerate(text.splitlines(), 1):
        if "\ufffd" in line:
            problems.append((lineno, "R3", line.strip()[:70]))
            continue
        m = RE_LATIN1.search(line)
        if m:
            problems.append((lineno, "R4", line.strip()[:70]))
            continue
        m = RE_ARABIC_GLUE.search(line)
        if m:
            problems.append((lineno, "R5", line.strip()[:70]))
    return problems


def main(argv):
    targets = argv[1:] or [ROOT]
    targets = [os.path.abspath(t) for t in targets]
    total = bad = 0
    for path in iter_files(targets):
        total += 1
        problems = check_file(path)
        if not problems:
            continue
        bad += 1
        try:
            rel = os.path.relpath(path, ROOT)
        except ValueError:
            # أقراص مختلفة (المستودع D:\ و tmp C:\ في السحابة) — relpath
            # يرمي ValueError؛ نعرض المسار المطلق كي لا ينهار التقرير.
            rel = path
        print("FAIL %s" % rel)
        for lineno, rule, excerpt in problems:
            print("     L%s [%s] %s" % (lineno, rule, excerpt))
    print("encoding check: %d files, %d failed" % (total, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
