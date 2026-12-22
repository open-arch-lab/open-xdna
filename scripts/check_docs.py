#!/usr/bin/env python3
"""Check documentation navigation, figures, rule coverage and generated files."""

import os
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

sys.dont_write_bytecode = True
import gen_spec

DOCS = Path("docs")
SPEC = DOCS / "spec"
PARSER = MarkdownIt().enable("table")
DEFINITION = re.compile(r"^- \*\*`([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)`\*\*：")


def slug(title):
    return "".join("-" if c == " " else c for c in title.lower()
                   if c in " _-" or unicodedata.category(c)[0] in "LMN")


class Document:
    def __init__(self, path):
        self.path = path
        text = path.read_text()
        if path == SPEC / "template.md":
            text = re.sub(r"\]\(\s*<[^>\n]+>\s*\)", "]()", text)
        self.lines = text.splitlines()
        self.anchors = set()
        self.headings = {}
        self.links = []
        self.rows = {}
        tokens = PARSER.parse(text)
        for i, token in enumerate(tokens):
            if token.type in ("fence", "code_block"):
                for j in range(*token.map):
                    self.lines[j] = ""
            if token.type != "inline":
                continue
            line = token.map[0] + 1
            if tokens[i - 1].type == "td_open":
                self.rows.setdefault(line, []).append(token.content.strip().strip("`"))
            if tokens[i - 1].type == "heading_open":
                title = "".join(c.content for c in token.children if c.type in ("text", "code_inline"))
                self.headings[line] = (int(tokens[i - 1].tag[1]), title)
                base = anchor = slug(title)
                n = 0
                while anchor in self.anchors:
                    n += 1
                    anchor = f"{base}-{n}"
                self.anchors.add(anchor)
            for child in token.children:
                if child.type in ("link_open", "image"):
                    url = child.attrGet("href" if child.type == "link_open" else "src")
                    parsed = urlsplit(url)
                    if not (parsed.scheme or parsed.netloc or parsed.path.startswith("/")):
                        target = path.parent / unquote(parsed.path) if parsed.path else path
                        self.links.append((line, Path(os.path.normpath(target)), unquote(parsed.fragment)))
                if child.type in ("softbreak", "hardbreak"):
                    line += 1

    def section(self, name):
        level = None
        for number, line in enumerate(self.lines, 1):
            if number in self.headings:
                depth, title = self.headings[number]
                if level and depth <= level:
                    return
                if re.sub(r"^[\d.]+\s*", "", title) == name:
                    level = depth
            elif level:
                yield number, line


def check_links(docs, errors):
    references = set()
    for path, doc in docs.items():
        for line, target, anchor in doc.links:
            references.add(target)
            if not target.exists():
                errors.append(f"{path}:{line}: missing link target {target}")
            elif anchor:
                if target.is_dir():
                    target /= "README.md"
                if target not in docs and target.is_file() and target.suffix == ".md":
                    anchors = Document(target).anchors
                else:
                    anchors = docs[target].anchors if target in docs else set()
                if anchor not in anchors:
                    errors.append(f"{path}:{line}: missing anchor {target}#{anchor}")

    for entry in [DOCS, *sorted(DOCS.rglob("*"))]:
        if "fig" in entry.parts:
            if entry.suffix in (".png", ".svg"):
                other = entry.with_suffix(".svg" if entry.suffix == ".png" else ".png")
                if not other.is_file():
                    errors.append(f"{entry}:1: missing figure counterpart {other.name}")
                if entry.suffix == ".png" and entry not in references:
                    errors.append(f"{entry}:1: unreferenced PNG")
            continue
        if not entry.is_dir():
            continue
        index = entry / "README.md"
        if index not in docs:
            errors.append(f"{index}:1: missing README.md")
            continue
        links = {target for _, target, _ in docs[index].links}
        for child in sorted(entry.iterdir()):
            if child == index or child.name == "fig" or child in links:
                continue
            if child.is_dir() and child / "README.md" in links:
                continue
            if child.is_dir() or child.suffix in (".yaml", ".md"):
                errors.append(f"{index}:1: missing index link to {child}")


def definitions(doc, prefix, errors):
    result = {}
    for line, text in enumerate(doc.lines, 1):
        match = DEFINITION.match(text)
        if not match:
            if re.match(r"^\s*[-*] +(?:\*\*)?`?\w+_\w+`?(?:\*\*)?\s*[:：]", text):
                errors.append(f"{doc.path}:{line}: malformed rule definition")
            continue
        name = match[1]
        if not name.startswith(prefix + "_"):
            errors.append(f"{doc.path}:{line}: wrong rule prefix for {name}, expected {prefix}_")
        if name in result:
            errors.append(f"{doc.path}:{line}: duplicate rule {name} (first at {result[name]})")
        result[name] = line
    return result


def check_rules(doc, data, symbols, shared, methods, errors):
    prefix = data["rule_prefix"]
    rules = definitions(doc, prefix, errors)
    known = set(rules) | shared | symbols
    for kind in ("registers", "parameters"):
        known.update(entry["name"] for entry in data.get(kind, []))
    pattern = re.compile(rf"(?<![a-zA-Z0-9_])(?:{prefix}|CFG)_[a-zA-Z0-9_]+")
    for line, text in enumerate(doc.lines, 1):
        for name in sorted(set(pattern.findall(text)) - known):
            errors.append(f"{doc.path}:{line}: undefined rule {name}")

    rows = {}
    for line, _ in doc.section("验证对应表"):
        if line not in doc.rows:
            continue
        cells = doc.rows[line]
        if len(cells) < 2:
            errors.append(f"{doc.path}:{line}: malformed verification row")
            continue
        name, method = cells[:2]
        if name not in rules and name not in shared:
            errors.append(f"{doc.path}:{line}: unknown verification rule {name}")
        if name in rows:
            errors.append(f"{doc.path}:{line}: duplicate verification row for {name}")
        rows[name] = line
        if method not in methods:
            errors.append(f"{doc.path}:{line}: unknown check method '{method}'")
    for name, line in rules.items():
        if name not in rows:
            errors.append(f"{doc.path}:{line}: missing verification row for {name}")
    return rules


def check():
    errors = []
    docs = {path: Document(path) for path in sorted(DOCS.rglob("*.md"))}
    check_links(docs, errors)
    spec_errors = []
    package, types, modules = gen_spec.load_specs(spec_errors)
    symbols = set(types)
    if package:
        for item in types.values():
            symbols.update(v["name"] for v in item.get("values", []))
        gen_spec.generate(package, types, modules, spec_errors, check=True)
    errors.extend(spec_errors)

    conventions = docs.get(SPEC / "conventions.md")
    if conventions:
        shared = set(definitions(conventions, "CFG", errors))
        methods = {match[1] for _, text in conventions.section("检查方式")
                   if (match := re.match(r"^- \*\*([^*]+)\*\*：", text))}
        owners = {}
        for path, data in modules.items():
            doc = docs.get(path.with_suffix(".md"))
            if doc:
                rules = check_rules(doc, data, symbols, shared, methods, errors)
                for name, line in rules.items():
                    if name in owners:
                        errors.append(f"{doc.path}:{line}: duplicate rule {name} in {owners[name]}")
                    owners[name] = doc.path
    return errors


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parents[1])
    messages = check()
    for message in messages:
        print(message, file=sys.stderr)
    sys.exit(int(bool(messages)))
