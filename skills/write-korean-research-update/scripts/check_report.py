#!/usr/bin/env python3
"""Read-only Markdown checks for short Korean research updates; no network."""

from __future__ import annotations

import argparse
from html import unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


class DetailChecker(HTMLParser):
    def __init__(self, add_issue):
        super().__init__(convert_charrefs=True)
        self.add_issue = add_issue
        self.frames: list[dict] = []
        self.sections = 0
        self.in_summary = False
        self.summary_line = 0
        self.source_line = 0

    def handle_starttag(self, tag, attrs):
        if tag == "details":
            self.sections += 1
            self.frames.append({"line": self.source_line, "summaries": 0})
        elif tag == "summary":
            if not self.frames or self.in_summary:
                self.add_issue("summary_structure", self.source_line,
                               "summary must belong to one details section")
            else:
                self.frames[-1]["summaries"] += 1
            self.in_summary = True
            self.summary_line = self.source_line

    def handle_endtag(self, tag):
        if tag == "summary":
            if not self.in_summary:
                self.add_issue("summary_structure", self.source_line,
                               "summary closing tag has no opening tag")
            self.in_summary = False
        elif tag == "details":
            if self.in_summary:
                self.add_issue("summary_structure", self.summary_line,
                               "summary has no closing tag")
                self.in_summary = False
            if not self.frames:
                self.add_issue("details_structure", self.source_line,
                               "details closing tag has no opening tag")
                return
            frame = self.frames.pop()
            if frame["summaries"] != 1:
                self.add_issue("details_summary", frame["line"],
                               "each details section needs one summary")

    def finish(self):
        if self.in_summary:
            self.add_issue("summary_structure", self.summary_line,
                           "summary has no closing tag")
        for frame in self.frames:
            self.add_issue("details_structure", frame["line"],
                           "details has no closing tag")
        if not self.sections:
            self.add_issue("missing_sections", 1,
                           "no collapsible major sections found")


def visible_text(line: str) -> str:
    line = re.sub(r"!\[[^\]]*\]\([^\n]*?\)", "", line)
    line = re.sub(r"\[([^\]]*)\]\([^\n]*?\)", r"\1", line)
    line = re.sub(r"<(?:https?://|mailto:)[^>]+>", "", line)
    line = re.sub(r"<[^>]+>", "", line)
    line = re.sub(r"https?://\S+", "", line)
    line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
    line = line.replace("**", "").replace("__", "").replace("`", "")
    return unescape(line).rstrip()


def check_report(text: str, max_chars: int = 41,
                 public: bool = False) -> list[dict]:
    issues: list[dict] = []

    def add(code, line, message):
        issues.append({"code": code, "line": line, "message": message})

    parser = DetailChecker(add)
    fence = None
    frontmatter = False
    display_math = False
    for number, line in enumerate(text.splitlines(), 1):
        if number == 1 and line.strip() == "---":
            frontmatter = True
            continue
        if frontmatter:
            if line.strip() == "---":
                frontmatter = False
            continue
        marker = re.match(r"^\s*(`{3,}|~{3,})(.*)$", line)
        if marker:
            token, rest = marker.groups()
            if fence is None:
                fence = (token[0], len(token))
            elif token[0] == fence[0] and len(token) >= fence[1] and not rest.strip():
                fence = None
            continue
        if fence is not None:
            continue
        if line.strip() in ("$$", r"\[", r"\]"):
            display_math = not display_math
            continue
        if display_math:
            continue

        if re.match(r"^\s{0,3}#{2,6}\s+", line) and not parser.frames:
            add("heading_outside_toggle", number,
                "put major sections inside details/summary")
        parser.source_line = number
        parser.feed(line + "\n")

        if public:
            for target in re.findall(r"!\[[^\]]*\]\(([^\n]*?)\)", line):
                target = target.strip().strip("<>")
                address = urlsplit(target)
                if address.scheme != "https" or not address.netloc:
                    add("image_not_https", number,
                        "shared images need an HTTPS URL, verified separately")

        if line.startswith(("    ", "\t")) or line.lstrip().startswith("|"):
            continue
        visible = visible_text(line)
        if len(visible) > max_chars:
            add("line_length", number,
                f"{len(visible)} visible characters exceeds {max_chars}")
    parser.close()
    parser.finish()
    return issues


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("report", type=Path)
    cli.add_argument("--max-chars", type=int, default=41)
    cli.add_argument("--public", action="store_true",
                     help="Require HTTPS image addresses; does not fetch them")
    args = cli.parse_args()
    if args.max_chars < 1:
        cli.error("--max-chars must be positive")
    try:
        text = args.report.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as error:
        cli.exit(2, f"Cannot read report: {error}\n")
    issues = check_report(text, args.max_chars, args.public)
    print(json.dumps({"ok": not issues, "issues": issues},
                     ensure_ascii=False, indent=2))
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
