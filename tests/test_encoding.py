# -*- coding: utf-8 -*-
"""
بوابة الترميز كاختبار: أي mojibake أو BOM أو `U+FFFD` يُسقط الفحص.

السبب (2026-12-11): تعليقات عربيّة في ملفَّي `multi_bot` تحوّلت إلى نص
غير مقروء بسبب قراءة UTF-8 بترميز خاطئ، ومرّ الفساد دون أن يكسر البناء.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECKER = os.path.join(ROOT, "tools", "check_encoding.py")


def _run(target):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, CHECKER, target],
                          cwd=ROOT, env=env, capture_output=True)
    out = (proc.stdout + proc.stderr).decode("utf-8", "replace")
    return proc.returncode, out


def test_encoding_gate_is_green_for_the_whole_repo():
    code, out = _run(ROOT)
    assert code == 0, "ملفات متضرّرة:\n" + out


def test_checker_rejects_a_replacement_character(tmp_path):
    bad = tmp_path / "broken.py"
    bad.write_text("# -*- coding: utf-8 -*-\n# نصّ تالف \ufffd هنا\n",
                   encoding="utf-8")
    code, out = _run(str(bad))
    assert code == 1
    assert "R3" in out


def test_checker_rejects_a_bom(tmp_path):
    bad = tmp_path / "bom.py"
    bad.write_bytes(b"\xef\xbb\xbf# -*- coding: utf-8 -*-\n")
    code, out = _run(str(bad))
    assert code == 1
    assert "R2" in out


def test_checker_rejects_arabic_glued_to_latin1_artifacts(tmp_path):
    bad = tmp_path / "glue.md"
    # حرف عربي ملاصق (بلا مسافة) لرمز انهيار cp1256 كلاسيكي — مطابق لما رُصد فعلياً
    bad.write_text("# \u0627\u0644\u0646\u0635\u00b7\u00a7\n", encoding="utf-8")
    code, out = _run(str(bad))
    assert code == 1
    assert "R5" in out


def test_checker_accepts_clean_arabic(tmp_path):
    good = tmp_path / "clean.md"
    good.write_text("# حالة مزامنة السجل — تُقرأ في البوابة (fail-closed)\n",
                    encoding="utf-8")
    code, out = _run(str(good))
    assert code == 0, out


def test_checker_survives_a_cross_drive_relpath(monkeypatch, tmp_path):
    """فشل فعلي في السحابة (2026-12-12): المستودع على D:\\ و tmp على C:\\ —
    os.path.relpath يرمي ValueError وينهار التقرير قبل طباعة القاعدة."""
    import tools.check_encoding as checker
    bad = tmp_path / "cross_drive.py"
    bad.write_bytes(b"\xef\xbb\xbf# -*- coding: utf-8 -*-\n")

    def _raise(a, start=None):
        raise ValueError("path is on mount 'C:', start on mount 'D:'")

    monkeypatch.setattr(checker.os.path, "relpath", _raise)
    code = checker.main(["check_encoding.py", str(bad)])
    assert code == 1          # يبقى الفشل صحيحاً (BOM) — بلا انهيار
