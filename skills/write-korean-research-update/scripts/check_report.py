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
    def __init__(self, add_issue, check_image=None):
        super().__init__(convert_charrefs=True)
        self.add_issue = add_issue
        self.frames: list[dict] = []
        self.sections = 0
        self.in_summary = False
        self.summary_line = 0
        self.source_line = 0
        self.check_image = check_image

    def handle_starttag(self, tag, attrs):
        if tag == "img" and self.check_image:
            self.check_image(dict(attrs).get("src", ""), self.source_line)
        elif tag == "details":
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


def destination(text: str) -> str:
    """Read a Markdown destination, excluding an optional quoted title."""
    text = text.strip()
    if text.startswith("<"):
        end = text.find(">")
        return text[1:end] if end >= 0 else text
    return text.split(maxsplit=1)[0] if text else ""


def reference_id(text: str) -> str:
    return " ".join(text.split()).casefold()


def markdown_images(line: str):
    """Yield inline destinations or reference labels with forward references."""
    for match in re.finditer(r"!\[([^\]]*)\]", line):
        rest = line[match.end():]
        if rest.startswith("("):
            # Keep parentheses that belong to a bare URL; ignore the title.
            depth, escaped, end = 1, False, len(rest)
            for index, char in enumerate(rest[1:], 1):
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1
                    if depth == 0:
                        end = index
                        break
            yield "inline", destination(rest[1:end])
        elif rest.startswith("["):
            end = rest.find("]", 1)
            if end >= 0:
                yield "reference", reference_id(rest[1:end] or match.group(1))
        elif match.group(1):
            yield "reference", reference_id(match.group(1))


def check_report(text: str, max_chars: int = 41,
                 public: bool = False) -> list[dict]:
    issues: list[dict] = []

    def add(code, line, message):
        issues.append({"code": code, "line": line, "message": message})

    def check_image(target, number):
        try:
            address = urlsplit(unescape(target or ""))
            valid = (address.scheme == "https" and address.hostname
                     and not re.search(r"\s", target or ""))
            address.port  # Malformed ports are reported rather than crashing.
        except ValueError:
            valid = False
        if not valid:
            add("image_not_https", number,
                "shared images need a valid HTTPS URL, verified separately")

    parser = DetailChecker(add, check_image if public else None)
    fence = None
    fence_line = 0
    frontmatter = False
    display_math = None
    math_line = 0
    prose_lines = []
    for number, line in enumerate(text.splitlines(), 1):
        if number == 1 and line.strip() == "---":
            frontmatter = True
            continue
        if frontmatter:
            if line.strip() == "---":
                frontmatter = False
            continue
        # Indented code is literal; its HTML must not affect real sections.
        if line.startswith(("    ", "\t")) and fence is None:
            continue
        marker = re.match(r"^\s*(`{3,}|~{3,})(.*)$", line)
        if marker:
            token, rest = marker.groups()
            if fence is None:
                fence = (token[0], len(token))
                fence_line = number
            elif token[0] == fence[0] and len(token) >= fence[1] and not rest.strip():
                fence = None
            continue
        if fence is not None:
            continue
        if display_math:
            if line.strip() == display_math:
                display_math = None
            continue
        if line.strip() in ("$$", r"\["):
            display_math = "$$" if line.strip() == "$$" else r"\]"
            math_line = number
            continue

        if re.match(r"^\s{0,3}#{2,6}\s+", line) and not parser.frames:
            add("heading_outside_toggle", number,
                "put major sections inside details/summary")
        parser.source_line = number
        parser.feed(line + "\n")

        prose_lines.append((number, line))

        if line.startswith(("    ", "\t")) or line.lstrip().startswith("|"):
            continue
        visible = visible_text(line)
        if len(visible) > max_chars:
            add("line_length", number,
                f"{len(visible)} visible characters exceeds {max_chars}")
    if fence:
        add("unclosed_fence", fence_line, "code fence has no closing marker")
    if display_math:
        add("unclosed_math", math_line, "display math has no closing marker")
    if frontmatter:
        add("unclosed_frontmatter", 1, "frontmatter has no closing marker")
    if public:
        definitions = {}
        for number, line in prose_lines:
            definition = re.match(r"^\s{0,3}\[([^\]]+)\]:\s*(.*)$", line)
            if definition:
                # Markdown uses the first definition for repeated labels.
                definitions.setdefault(reference_id(definition[1]),
                                       destination(definition[2]))
        for number, line in prose_lines:
            for kind, target in markdown_images(line):
                if kind == "reference":
                    if target not in definitions:
                        add("missing_image_reference", number,
                            "image reference has no destination definition")
                        continue
                    target = definitions[target]
                check_image(target, number)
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
