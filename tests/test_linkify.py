from src.scrape.base import linkify


def test_plain_text_is_escaped():
    assert linkify("Open <b> & clear") == "Open &lt;b&gt; &amp; clear"
    assert linkify("") == ""


def test_url_becomes_short_link():
    url = "https://www.hidot.hawaii.gov/blog/closure/?a=1&fbclid=" + "x" * 200
    assert linkify(f"Closed. Details: {url}") == (
        "Closed. Details: "
        f'<a href="{url.replace("&", "&amp;")}">hidot.hawaii.gov</a>'
    )


def test_trailing_punctuation_stays_outside_link():
    assert linkify("(see https://example.com/a).") == (
        '(see <a href="https://example.com/a">example.com</a>).'
    )
    assert linkify("https://example.com/a_(b)") == (
        '<a href="https://example.com/a_(b)">example.com</a>'
    )


def test_quotes_cannot_break_out_of_href():
    out = linkify('https://example.com/"onmouseover="x')
    assert out.startswith('<a href="https://example.com/">example.com</a>&quot;')


def test_limit_never_cuts_a_url():
    url = "https://example.com/" + "p" * 100
    assert linkify(f"abc {url} tail", limit=8) == f'abc <a href="{url}">example.com</a>'
    assert linkify(f"abcdefgh {url}", limit=5) == "abcde"
    assert linkify("abcdef", limit=6) == "abcdef"


def test_malformed_url_is_left_as_text():
    assert linkify("go https://[bad now") == "go https://[bad now"
