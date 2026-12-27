#!/usr/bin/env python3
"""Tests for a11y-lint.py - stdlib only: python3 a11y-lint_test.py"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    'a11y_lint', Path(__file__).with_name('a11y-lint.py'))
al = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(al)

GOOD_BODY = (
    '<a class="skip" href="#main">Skip to content</a>'
    '<header><nav aria-label="Primary"><a href="/">Home</a></nav></header>'
    '<main id="main"><h1>Title</h1><p>Hello <a href="/x">world</a>.</p>'
    '<img src="x.png" alt="A cat"><h2>Sub</h2></main>'
    '<footer><p>f</p></footer>'
)


def page(body=GOOD_BODY, head='<title>Page</title>', html_attr=' lang="en"'):
    return (f'<!doctype html><html{html_attr}><head><meta charset="utf-8">{head}</head>'
            f'<body>{body}</body></html>')


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def check(self, html):
        issues, seen = [], {'titles': {}, 'skip': []}
        kind = al.lint_page(html, 'p.html', issues, seen)
        return kind, [(sev, msg) for sev, _, _, msg in issues]

    def assertHas(self, issues, sev, needle):
        hits = [m for s, m in issues if s == sev and needle in m]
        self.assertTrue(hits, f'no {sev} containing {needle!r} in {issues}')

    def assertClean(self, issues):
        self.assertEqual(issues, [])


class CleanTest(Base):
    def test_good_page_is_clean(self):
        self.assertClean(self.check(page())[1])

    def test_hugo_minified_unquoted_attributes(self):
        html = ('<!doctype html><html lang=en><head><meta charset=utf-8><title>P</title></head>'
                '<body><a href=#main>Skip</a><nav aria-label=Primary><a href=/>Home</a></nav>'
                '<main id=main><h1>Hi</h1><img src=x.png alt=cat></main></body></html>')
        self.assertClean(self.check(html)[1])

    def test_aria_hidden_decorates_text(self):
        body = GOOD_BODY.replace('<a href="/x">world</a>',
                                 '<a href="/x"><span aria-hidden="true">-></span>world</a>')
        self.assertClean(self.check(page(body))[1])

    def test_decorative_img_empty_alt_string(self):
        body = GOOD_BODY.replace('alt="A cat"', 'alt=""')
        self.assertClean(self.check(page(body))[1])

    def test_hidden_input_needs_no_label(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<form><input type="hidden" name="t" value="1"><h2>Sub</h2></form>')
        self.assertClean(self.check(page(body))[1])

    def test_presentation_table_needs_no_th(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<table role="presentation"><tr><td>x</td></tr></table>')
        self.assertClean(self.check(page(body))[1])

    def test_tabindex_minus_one_outside_hidden_is_fine(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<div tabindex="-1">x</div>')
        self.assertClean(self.check(page(body))[1])

    def test_no_nav_means_no_skip_link_needed(self):
        body = GOOD_BODY.replace('<header><nav aria-label="Primary"><a href="/">Home</a></nav></header>', '')
        body = body.replace('<a class="skip" href="#main">Skip to content</a>', '')
        self.assertClean(self.check(page(body))[1])


class AliasTest(Base):
    def test_hugo_alias_is_skipped(self):
        html = ('<!doctype html><html lang=en><head><title>https://x/</title>'
                '<meta charset=utf-8><meta http-equiv=refresh content="0; url=https://x/"></head></html>')
        kind, issues = self.check(html)
        self.assertEqual(kind, 'alias')
        self.assertClean(issues)

    def test_refresh_with_main_is_linted(self):
        head = '<title>P</title><meta http-equiv="refresh" content="5">'
        self.assertEqual(self.check(page(head=head))[0], 'page')

    def test_title_without_explicit_head_element(self):
        # Hugo's minifier may drop the optional <head> tag entirely
        html = ('<!doctype html><html lang=en><meta charset=utf-8><title>Flat</title>'
                '<body><a href=#main>Skip</a><nav aria-label=Primary><a href=/>Home</a></nav>'
                '<main id=main><h1>Hi</h1></main></body></html>')
        self.assertClean(self.check(html)[1])


class StructureTest(Base):
    def test_missing_lang(self):
        _, issues = self.check(page(html_attr=''))
        self.assertHas(issues, 'error', 'lang')

    def test_missing_title(self):
        _, issues = self.check(page(head=''))
        self.assertHas(issues, 'error', 'no <title>')

    def test_empty_title(self):
        _, issues = self.check(page(head='<title>  </title>'))
        self.assertHas(issues, 'error', 'no <title>')

    def test_no_main(self):
        body = GOOD_BODY.replace('<main id="main">', '<div id="main">').replace('</main>', '</div>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'no <main>')

    def test_two_mains(self):
        body = GOOD_BODY.replace('</main>', '</main><main><p>again</p></main>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', '2 <main>')

    def test_no_h1(self):
        body = GOOD_BODY.replace('<h1>Title</h1>', '')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'no <h1>')

    def test_two_h1(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<h1>Second</h1>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', '<h1>')

    def test_skipped_heading_level(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<h3>Jumped</h3>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'warning', 'jumps from h1 to h3')

    def test_empty_heading(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<h2> </h2>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'empty <h2>')

    def test_heading_with_image_only_is_not_empty(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<h2><img src="x.png" alt="Wordmark"></h2>')
        self.assertClean(self.check(page(body))[1])


class MediaTest(Base):
    def test_img_without_alt(self):
        body = GOOD_BODY.replace(' alt="A cat"', '')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'x.png')
        self.assertHas(issues, 'error', 'no alt')

    def test_empty_alt_attribute_is_valid(self):
        body = GOOD_BODY.replace('alt="A cat"', 'alt=""')
        self.assertClean(self.check(page(body))[1])

    def test_iframe_without_title(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<iframe src="https://example.test"></iframe>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', '<iframe> has no title')

    def test_iframe_with_title_ok(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<iframe title="Map" src="/m"></iframe>')
        self.assertClean(self.check(page(body))[1])


class LinkTest(Base):
    def test_link_with_no_accessible_name(self):
        body = GOOD_BODY.replace('<a href="/x">world</a>', '<a href="/x"><span></span></a>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'link has no accessible name')

    def test_link_named_by_aria_label(self):
        body = GOOD_BODY.replace('<a href="/x">world</a>', '<a href="/x" aria-label="The world"><span></span></a>')
        self.assertClean(self.check(page(body))[1])

    def test_link_named_by_img_alt(self):
        body = GOOD_BODY.replace('<a href="/x">world</a>', '<a href="/x"><img src="i.png" alt="RSS feed"></a>')
        self.assertClean(self.check(page(body))[1])

    def test_link_whose_only_text_is_aria_hidden(self):
        body = GOOD_BODY.replace('<a href="/x">world</a>', '<a href="/x"><span aria-hidden="true">x</span></a>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'link has no accessible name')

    def test_generic_link_text(self):
        body = GOOD_BODY.replace('<a href="/x">world</a>', '<a href="/x">Read more</a>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'warning', 'says nothing out of context')

    def test_link_without_href(self):
        body = GOOD_BODY.replace('<a href="/x">world</a>', '<a>world</a>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'warning', 'no href')

    def test_hidden_link_is_ignored(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<div aria-hidden="true"><a href="/x" tabindex="-1"></a></div>')
        # hidden from AT and out of the tab order: no name error and no focusable error
        self.assertClean(self.check(page(body))[1])


class ControlTest(Base):
    def test_button_without_name(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<button><svg></svg></button>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', '<button> has no accessible name')

    def test_button_named_by_aria_label(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<button aria-label="Close"><span>x</span></button>')
        self.assertClean(self.check(page(body))[1])

    def test_submit_input_named_by_value(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<input type="submit" value="Send">')
        self.assertClean(self.check(page(body))[1])

    def test_submit_input_without_value(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<input type="submit">')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'has no accessible name')

    def test_unlabelled_text_input(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<input type="text" name="q">')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', '<input> has no label')

    def test_input_labelled_by_for(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<label for="q">Search</label><input id="q" type="search">')
        self.assertClean(self.check(page(body))[1])

    def test_input_labelled_by_wrapping(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<label>Search <input type="search"></label>')
        self.assertClean(self.check(page(body))[1])

    def test_input_labelled_by_aria_label(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<input type="text" aria-label="Search">')
        self.assertClean(self.check(page(body))[1])

    def test_textarea_and_select_need_labels(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<textarea></textarea><select><option>a</option></select>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', '<textarea> has no label')
        self.assertHas(issues, 'error', '<select> has no label')

    def test_label_pointing_nowhere(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<label for="missing">Search</label>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'points at no element')

    def test_empty_label(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<label for="q"></label><input id="q" type="text">')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'has no text')

    def test_empty_wrapping_label(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<label><input type="text"></label>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'empty <label>')

    def test_aria_labelledby_gives_the_name(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<span id="fl">Search the site</span><input type="text" aria-labelledby="fl">')
        self.assertClean(self.check(page(body))[1])

    def test_aria_labelledby_missing_id(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<input type="text" aria-labelledby="nope">')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'warning', 'aria-labelledby="nope" points at no id')


class IdAndFocusTest(Base):
    def test_duplicate_id(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<h2 id="dup">A</h2><p id="dup">B</p>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'duplicate id "dup"')

    def test_focusable_inside_aria_hidden(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<div aria-hidden="true"><a href="/x">link</a></div>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'error', 'inside aria-hidden')

    def test_focusable_with_tabindex_minus_one_inside_hidden_is_fine(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<div aria-hidden="true"><a href="/x" tabindex="-1">link</a></div>')
        self.assertClean(self.check(page(body))[1])

    def test_positive_tabindex(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<a href="/x" tabindex="3">third</a>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'warning', 'tabindex="3"')

    def test_table_without_th(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<table><tr><td>a</td></tr></table>')
        _, issues = self.check(page(body))
        self.assertHas(issues, 'warning', 'no <th>')

    def test_table_with_th_ok(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<table><tr><th>a</th></tr><tr><td>b</td></tr></table>')
        self.assertClean(self.check(page(body))[1])


class TreeTest(Base):
    def write(self, rel, html):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(html, encoding='utf-8')

    def test_counts_pages_and_aliases(self):
        self.write('index.html', page())
        self.write('old/index.html', '<!doctype html><html lang=en><head><meta http-equiv=refresh content="0; url=/">'
                                     '</head><body></body></html>')
        pages, aliases, issues, agg = al.lint(self.root)
        self.assertEqual((pages, aliases), (1, 1))
        self.assertEqual(issues, [])
        self.assertEqual(agg, [])

    def test_missing_skip_link_is_reported_once_for_the_site(self):
        body = GOOD_BODY.replace('<a class="skip" href="#main">Skip to content</a>', '')
        self.write('a/index.html', page(body))
        self.write('b/index.html', page(body, head='<title>Other</title>'))
        pages, _, issues, agg = al.lint(self.root)
        self.assertEqual(issues, [])
        self.assertEqual(len(agg), 1)
        self.assertIn('2 of 2 pages', agg[0][3])

    def test_in_page_link_after_nav_is_not_a_skip_link(self):
        body = GOOD_BODY.replace('<a class="skip" href="#main">Skip to content</a>', '')
        body = body.replace('<h1>Title</h1>', '<h1 id="top">Title</h1>')
        body = body.replace('<h2>Sub</h2>', '<p><a href="#top">Back to top</a></p><h2>Sub</h2>')
        self.write('index.html', page(body))
        _, _, _, agg = al.lint(self.root)
        self.assertEqual(len(agg), 1)
        self.assertIn('no skip-to-content', agg[0][3])

    def test_duplicate_titles_across_pages(self):
        self.write('a/index.html', page())
        self.write('b/index.html', page())
        _, _, _, agg = al.lint(self.root)
        self.assertEqual(len(agg), 1)
        self.assertIn('reuse the same <title>', agg[0][3])
        self.assertIn('Page', agg[0][3])

    def test_different_titles_no_warning(self):
        self.write('a/index.html', page())
        self.write('b/index.html', page(head='<title>Other</title>'))
        _, _, _, agg = al.lint(self.root)
        self.assertEqual(agg, [])


class ExitCodeTest(Base):
    def run_main(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = al.main(args)
        return code, out.getvalue(), err.getvalue()

    def test_clean_exits_zero(self):
        (self.root / 'index.html').write_text(page(), encoding='utf-8')
        code, out, _ = self.run_main([str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn('1 pages checked, clean', out)

    def test_warning_only_exits_zero(self):
        body = GOOD_BODY.replace('<h2>Sub</h2>', '<h3>Skipped</h3>')
        (self.root / 'index.html').write_text(page(body), encoding='utf-8')
        code, out, _ = self.run_main([str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn('1 warning(s)', out)

    def test_error_exits_one(self):
        body = GOOD_BODY.replace(' alt="A cat"', '')
        (self.root / 'index.html').write_text(page(body), encoding='utf-8')
        code, out, _ = self.run_main([str(self.root)])
        self.assertEqual(code, 1)
        self.assertIn('1 error(s)', out)

    def test_alias_note_in_summary(self):
        (self.root / 'a.html').write_text('<!doctype html><html lang=en><head><meta http-equiv=refresh content="0"></head></html>', encoding='utf-8')
        (self.root / 'index.html').write_text(page(), encoding='utf-8')
        code, out, _ = self.run_main([str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn('1 redirect pages skipped', out)

    def test_missing_dir_exits_two(self):
        code, _, err = self.run_main([str(self.root / 'nope')])
        self.assertEqual(code, 2)
        self.assertIn('no such directory', err)


if __name__ == '__main__':
    unittest.main()
