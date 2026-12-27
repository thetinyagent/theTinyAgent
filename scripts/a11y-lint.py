#!/usr/bin/env python3
"""a11y-lint - check a built HTML tree for machine-checkable accessibility basics.

Reads generated HTML (a Hugo public/ tree or any static site) and reports what
a screen reader or keyboard-only visitor would trip on. It never edits files.

Errors
  <html lang> missing; title missing/empty; no <main> (or more than one);
  no <h1> or more than one; empty heading; <img> without alt;
  link, button or form control with no accessible name; iframe without title;
  duplicate id; focusable element under aria-hidden="true"; label pointing at
  no control; empty label
Warnings
  heading level skipped; generic link text ("here", "click here"...); link
  without href; positive tabindex; table without header cells; aria-labelledby
  pointing at a missing id; no skip-to-content link before a <nav> (reported
  once for the site); duplicate page titles (reported once for the site)

Hugo alias pages (a meta refresh with no <main>) are skipped and counted.

Exit 0 clean (warnings allowed), 1 errors, 2 usage.
Usage: python3 a11y-lint.py PUBLIC_DIR
"""
import argparse
import sys
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path

VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
        'link', 'meta', 'param', 'source', 'track', 'wbr'}
HEADINGS = ('h1', 'h2', 'h3', 'h4', 'h5', 'h6')
NO_LABEL_INPUTS = {'hidden', 'submit', 'button', 'reset', 'image'}
GENERIC_LINK_TEXT = {'here', 'click here', 'read more', 'more', 'link', 'this', 'click'}
RAW_TEXT = {'script', 'style', 'template'}


class Node:
    __slots__ = ('tag', 'attrs', 'children', 'parent', 'line')

    def __init__(self, tag, attrs, parent, line):
        self.tag = tag
        self.attrs = attrs
        self.children = []
        self.parent = parent
        self.line = line


class Dom(HTMLParser):
    """Tolerant stack parser: unquoted attributes and void elements are fine."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node('#root', {}, None, 1)
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        self._push(tag, attrs, void=tag in VOID)

    def handle_startendtag(self, tag, attrs):
        self._push(tag, attrs, void=True)

    def _push(self, tag, attrs, void):
        parent = self.stack[-1]
        node = Node(tag, {k: (v if v is not None else '') for k, v in attrs},
                    parent, self.getpos()[0])
        parent.children.append(node)
        if not void:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def descendants(node):
    for child in node.children:
        if isinstance(child, Node):
            yield child
            yield from descendants(child)


def hidden(node):
    while node is not None:
        if node.attrs.get('aria-hidden') == 'true':
            return True
        node = node.parent
    return False


def text_of(node):
    if isinstance(node, str):
        return node
    if node.tag in RAW_TEXT or node.attrs.get('aria-hidden') == 'true':
        return ''
    return ''.join(text_of(c) for c in node.children)


def text_with_alts(node):
    """Like text_of, but an img contributes its alt text (as AT does)."""
    if isinstance(node, str):
        return node
    if node.tag in RAW_TEXT or node.attrs.get('aria-hidden') == 'true':
        return ''
    if node.tag == 'img':
        return node.attrs.get('alt', '')
    if node.tag == 'input':
        return ''
    label = node.attrs.get('aria-label', '').strip()
    if label:
        return label
    return ''.join(text_with_alts(c) for c in node.children)


def acc_name(node, ids):
    label = node.attrs.get('aria-label', '').strip()
    if label:
        return label
    refs = node.attrs.get('aria-labelledby', '').split()
    if refs:
        named = ' '.join(text_of(ids[i]) for i in refs if i in ids).strip()
        if named:
            return ' '.join(named.split())
    name = ' '.join(text_with_alts(node).split())
    if name:
        return name
    title = node.attrs.get('title', '').strip()
    if title:
        return title
    if node.tag == 'input' and node.attrs.get('type', '').lower() in ('submit', 'button', 'reset'):
        return node.attrs.get('value', '').strip()
    return ''


def is_focusable(node):
    ti = node.attrs.get('tabindex')
    if ti is not None:
        try:
            if int(ti) < 0:
                return False
        except ValueError:
            pass
    if node.tag == 'a':
        return 'href' in node.attrs
    if node.tag in ('button', 'select', 'textarea'):
        return True
    if node.tag == 'input':
        return node.attrs.get('type', 'text').lower() != 'hidden'
    return ti is not None


def lint_page(html, rel, issues, seen):
    """Lint one page; appends (severity, rel, line, msg) tuples to issues.
    Returns 'alias' for a Hugo redirect page, else 'page'."""
    parser = Dom()
    parser.feed(html)
    parser.close()
    root = parser.root
    htmls = [n for n in root.children if isinstance(n, Node) and n.tag == 'html']
    page = htmls[0] if htmls else root
    metas = [n for n in descendants(page) if n.tag == 'meta']
    mains = [n for n in descendants(page) if n.tag == 'main']
    refresh = any(m.attrs.get('http-equiv', '').lower() == 'refresh' for m in metas)
    if refresh and not mains:
        return 'alias'

    def err(line, msg):
        issues.append(('error', rel, line, msg))

    def warn(line, msg):
        issues.append(('warning', rel, line, msg))

    if not page.attrs.get('lang', '').strip():
        err(1, '<html> has no lang attribute; screen readers have to guess the language')

    titles = [n for n in descendants(page) if n.tag == 'title']
    title = ' '.join(text_of(titles[0]).split()) if titles else ''
    if not title:
        err(titles[0].line if titles else 1, 'page has no <title>')
    else:
        seen['titles'].setdefault(title, []).append(rel)

    if not mains:
        err(1, 'no <main> landmark; screen reader users cannot jump to the content')
    elif len(mains) > 1:
        err(mains[1].line, f'{len(mains)} <main> landmarks; a page should have one')

    ids = {}
    for n in descendants(page):
        i = n.attrs.get('id', '')
        if not i:
            continue
        if i in ids:
            err(n.line, f'duplicate id "{i}" (first at line {ids[i].line})')
        else:
            ids[i] = n

    headings = [n for n in descendants(page) if n.tag in HEADINGS and not hidden(n)]
    h1s = [n for n in headings if n.tag == 'h1']
    if not h1s:
        err(1, 'no <h1>; the page has no top-level heading')
    elif len(h1s) > 1:
        err(h1s[1].line, f'{len(h1s)} <h1> headings; use one and step down with h2, h3')
    prev = None
    for h in headings:
        level = int(h.tag[1])
        if not text_of(h).strip() and not any(n.tag == 'img' for n in descendants(h)):
            err(h.line, f'empty <{h.tag}> heading')
        if prev is not None and level > prev + 1:
            warn(h.line, f'heading level jumps from h{prev} to h{level}; a skipped level reads as a gap')
        prev = level

    for img in (n for n in descendants(page) if n.tag == 'img'):
        if 'alt' not in img.attrs:
            src = img.attrs.get('src', '?')
            err(img.line, f'<img src="{src}"> has no alt attribute (use alt="" if decorative)')

    for a in (n for n in descendants(page) if n.tag == 'a'):
        if hidden(a):
            continue
        if 'href' not in a.attrs:
            warn(a.line, '<a> has no href; use a <button> for actions')
        name = acc_name(a, ids)
        if not name:
            err(a.line, 'link has no accessible name (no text, no aria-label, no img alt)')
        elif name.lower() in GENERIC_LINK_TEXT:
            warn(a.line, f'link text "{name}" says nothing out of context')

    for btn in (n for n in descendants(page) if n.tag == 'button'):
        if not hidden(btn) and not acc_name(btn, ids):
            err(btn.line, '<button> has no accessible name')

    for btn in (n for n in descendants(page) if n.tag == 'input'
                and n.attrs.get('type', '').lower() in ('submit', 'button', 'reset')):
        if not hidden(btn) and not acc_name(btn, ids):
            err(btn.line, f'<input type="{btn.attrs.get("type")}"> has no accessible name (value or aria-label)')

    for_ids = defaultdict(list)
    for label in (n for n in descendants(page) if n.tag == 'label'):
        target = label.attrs.get('for', '')
        if target:
            for_ids[target].append(label)
            if target not in ids:
                err(label.line, f'<label for="{target}"> points at no element with that id')
            elif not text_with_alts(label).strip() and not label.attrs.get('aria-label', '').strip():
                err(label.line, f'<label for="{target}"> has no text')

    for ctrl in (n for n in descendants(page)
                 if n.tag in ('input', 'select', 'textarea') and not hidden(n)):
        if ctrl.tag == 'input' and ctrl.attrs.get('type', 'text').lower() in NO_LABEL_INPUTS:
            continue
        if ctrl.attrs.get('aria-label', '').strip() or ctrl.attrs.get('aria-labelledby', '').strip() \
                or ctrl.attrs.get('title', '').strip():
            continue
        parent = ctrl.parent
        wrapped = None
        while parent is not None:
            if parent.tag == 'label':
                wrapped = parent
                break
            parent = parent.parent
        if wrapped is not None:
            if not text_with_alts(wrapped).strip():
                err(ctrl.line, f'<{ctrl.tag}> sits in an empty <label>')
            continue
        if ctrl.attrs.get('id', '') in for_ids:
            continue
        err(ctrl.line, f'<{ctrl.tag}> has no label (wrap it in <label>, or use for/id, aria-label)')

    for frame in (n for n in descendants(page) if n.tag == 'iframe'):
        if not frame.attrs.get('title', '').strip():
            err(frame.line, '<iframe> has no title; screen readers announce it as "frame"')

    for n in descendants(page):
        if n.attrs.get('aria-hidden') == 'true':
            found = next((f for f in [n, *descendants(n)] if is_focusable(f)), None)
            if found is not None:
                err(found.line, f'focusable <{found.tag}> is inside aria-hidden="true"; keyboard users can reach it but screen readers cannot see it')

    for n in descendants(page):
        ti = n.attrs.get('tabindex')
        if ti is not None:
            try:
                if int(ti) > 0:
                    warn(n.line, f'tabindex="{ti}" takes the element out of natural focus order')
            except ValueError:
                pass
        refs = n.attrs.get('aria-labelledby', '').split()
        for ref in refs:
            if ref not in ids:
                warn(n.line, f'aria-labelledby="{ref}" points at no id on the page')

    for table in (n for n in descendants(page) if n.tag == 'table'):
        if table.attrs.get('role') == 'presentation':
            continue
        if not any(d.tag == 'th' for d in descendants(table)):
            warn(table.line, '<table> has no <th> header cells')

    order = list(descendants(page))
    first_nav = next((i for i, n in enumerate(order) if n.tag == 'nav'), None)
    has_skip = False
    if first_nav is not None:
        for i, n in enumerate(order[:first_nav]):
            href = n.attrs.get('href', '') if n.tag == 'a' else ''
            if href.startswith('#') and href[1:] in ids:
                has_skip = True
                break
        if not has_skip:
            seen['skip'].append(rel)
    return 'page'


def lint(root):
    root = Path(root)
    issues = []
    seen = {'titles': defaultdict(list), 'skip': []}
    pages = aliases = 0
    for path in sorted(root.rglob('*.html')):
        rel = path.relative_to(root).as_posix()
        html = path.read_text(encoding='utf-8', errors='replace')
        kind = lint_page(html, rel, issues, seen)
        if kind == 'alias':
            aliases += 1
        else:
            pages += 1
    aggregates = []
    if seen['skip']:
        aggregates.append(('warning', '(site)', 0,
                           f'no skip-to-content link before the <nav> on {len(seen["skip"])} of {pages} pages '
                           f'(e.g. {seen["skip"][0]}); keyboard users tab through the whole menu on every page'))
    dups = {t: paths for t, paths in seen['titles'].items() if len(paths) > 1}
    if dups:
        title, paths = next(iter(dups.items()))
        aggregates.append(('warning', '(site)', 0,
                           f'{sum(len(p) for p in dups.values())} pages reuse the same <title>: '
                           f'"{title}" on {", ".join(paths[:3])}'))
    issues.sort(key=lambda it: (it[1].startswith('('), 0 if it[0] == 'error' else 1, it[1], it[2]))
    return pages, aliases, issues, aggregates


def main(argv=None):
    ap = argparse.ArgumentParser(description='Lint a built HTML tree for accessibility basics.')
    ap.add_argument('root', help='built HTML directory, e.g. public')
    args = ap.parse_args(argv)
    if not Path(args.root).is_dir():
        print(f'a11y-lint: no such directory: {args.root}', file=sys.stderr)
        return 2
    pages, aliases, issues, aggregates = lint(args.root)
    all_issues = issues + aggregates
    for sev, path, line, msg in all_issues:
        where = f'{path}:{line}' if line else path
        print(f'{sev.upper():7} {where}: {msg}')
    errors = sum(1 for i in all_issues if i[0] == 'error')
    warnings = len(all_issues) - errors
    skip_note = f' ({aliases} redirect pages skipped)' if aliases else ''
    tail = 'clean' if not all_issues else f'{errors} error(s), {warnings} warning(s)'
    print(f'a11y-lint: {pages} pages checked{skip_note}, {tail}')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
