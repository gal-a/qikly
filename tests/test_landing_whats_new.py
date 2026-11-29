"""
The landing page's "What's new" pointer and section name the version that is current.

The page says "New in 0.6.7" at the top and "qikly 0.6.7" in the section. Without this, the
first release after it would leave both pointing at a version that is no longer the latest.
The fix is to update the section in the release pull request: this test is the reminder.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        return handle.read()


def _version():
    return re.search(r'^version\s*=\s*"([^"]+)"', _read("pyproject.toml"), re.M).group(1)


def test_the_pointer_and_the_section_name_the_current_version():
    page, version = _read(os.path.join("docs", "index.html")), _version()
    assert 'id="whats-new"' in page, "the What's new section is gone"
    assert "New in %s" % version in page, (
        "the pointer under the hero does not say 'New in %s': update docs/index.html in the release" % version)
    section = page[page.index('id="whats-new"'):]
    assert "<h2>qikly %s" % version in section[:400], (
        "the What's new heading does not name %s: update docs/index.html in the release" % version)


def test_the_pointer_links_to_the_section_below_the_found_list():
    page = _read(os.path.join("docs", "index.html"))
    assert 'href="#whats-new"' in page
    assert page.index('id="found"') < page.index('id="whats-new"'), "What's new must come after the Found section"
