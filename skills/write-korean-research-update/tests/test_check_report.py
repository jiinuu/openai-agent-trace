"""Offline behavior checks for the published writing helper."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.check_report import check_report


def document(body):
    return "# 연구 진행\n\n<details>\n<summary>검증</summary>\n\n" + body + "\n\n</details>\n"


class ReportChecks(unittest.TestCase):
    def codes(self, text, **options):
        return {issue["code"] for issue in check_report(text, **options)}

    def test_nested_sections_and_literal_code(self):
        text = document('<details>\n<summary>예시</summary>\n\n'
                        '```html\n<details>\n````\n\n</details>')
        self.assertEqual(check_report(text), [])

    def test_unclosed_code_is_not_a_valid_document(self):
        self.assertIn("unclosed_fence", self.codes(document("설명") + "\n```python\nprint(1)"))

    def test_unclosed_math_is_not_a_valid_document(self):
        self.assertIn("unclosed_math", self.codes(document("설명") + "\n$$\nx=1"))

    def test_forward_reference_rejects_local_image(self):
        self.assertIn("image_not_https", self.codes(document(
            '![그림][fig]\n\n[fig]: ./local.png'), public=True))

    def test_https_reference_with_title_and_collapsed_label(self):
        text = document('![그림][]\n\n[그림]: <https://example.org/a.png> "설명"')
        self.assertEqual(check_report(text, public=True), [])

    def test_inline_image_parentheses_and_title(self):
        text = document('![그림](https://example.org/a_(1).png "설명")')
        self.assertEqual(check_report(text, public=True), [])

    def test_invalid_url_returns_an_issue(self):
        for target in ("https://[broken/a.png", "https://example.org:bad/a.png"):
            with self.subTest(target=target):
                self.assertIn("image_not_https", self.codes(
                    document(f"![그림]({target})"), public=True))

    def test_indented_code_does_not_open_html_sections(self):
        self.assertEqual(check_report(document(
            '    <details>\n    <summary>코드 예시</summary>')), [])

    def test_html_image_uses_the_same_public_requirement(self):
        self.assertIn("image_not_https", self.codes(
            document('<img src="./local.png" alt="그림">'), public=True))

    def test_checker_makes_no_network_requests(self):
        with patch("socket.socket", side_effect=AssertionError("network forbidden")):
            self.assertEqual(check_report(document(
                '![그림](https://example.org/a.png)'), public=True), [])

    def test_line_limit_and_override(self):
        text = document("가" * 42)
        self.assertIn("line_length", self.codes(text))
        self.assertNotIn("line_length", self.codes(text, max_chars=80))

    def test_cli_rejects_bad_input_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.md"
            path.write_text(document('![그림](https://[broken/a.png)'), encoding="utf-8")
            helper = Path(__file__).resolve().parents[1] / "scripts/check_report.py"
            result = subprocess.run([sys.executable, "-X", "utf8", str(helper),
                                     str(path), "--public"], capture_output=True,
                                    text=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertFalse(json.loads(result.stdout)["ok"])
            self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
