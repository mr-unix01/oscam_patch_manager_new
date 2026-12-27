"""Best-effort redaction of recognized credentials in displayed log messages.

Do not use these helpers on URLs, configuration or commands before execution.
The original values remain available to the actual operation. Arbitrary
unlabelled secrets and raw build logs are outside this filter's scope.
"""
import html
import re
from html.parser import HTMLParser


MASK = "***"
_KEYS = (
    r"(?:password|passwd|passphrase|passwort|pwd|"
    r"(?:(?:github|gitlab|access|refresh|auth|private|personal[ _-]?access|"
    r"api|oauth|session)[_-]?)?token|"
    r"api[_-]?key|client[_-]?secret|secret[_-]?key|"
    r"aws[_-]?secret[_-]?access[_-]?key)"
)
# Values may be JSON/Python strings (including spaces and escaped quotes),
# URL query parameters, or unquoted command arguments.
_VALUE = r"""(?:"(?P<double>(?:\\.|[^"\\\r\n])*)"|'(?P<single>(?:\\.|[^'\\\r\n])*)'|(?P<bare>\S+))"""
_FIELD = re.compile(
    rf"""(?<![\w?&-])(?:--)?{_KEYS}["']?(?![\w-])[ \t]*(?::|=)[ \t]*{_VALUE}""",
    re.IGNORECASE,
)
_OPTION = re.compile(rf"(?<![\w-])--{_KEYS}[ \t]+{_VALUE}", re.IGNORECASE)
_QUERY = re.compile(
    rf"""(?<=[?&]){_KEYS}=(?P<value>[^\s&#<>"']+)""", re.IGNORECASE,
)
_AUTH = re.compile(
    r"""(?<![\w-])(?:proxy[-_ ]?)?authorization["']?\s*[:=]\s*["']?"""
    r"""(?:basic|bearer|token)\s+(?P<value>[^\s,;}"'<>&]+)""",
    re.IGNORECASE,
)
_URL = re.compile(
    r"""\b(?P<scheme>https?|ftps?|sftp|ssh|wss?)://(?P<userinfo>[^/\s?#<>"']+)@(?=[^/\s?#<>"']+)""",
    re.IGNORECASE,
)
_GITHUB = re.compile(r"(?<![\w])(?:gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{16,})(?![\w])")


def _spans(text):
    spans = []
    for pattern in (_FIELD, _OPTION):
        for match in pattern.finditer(text):
            for name in ("double", "single", "bare"):
                if match.group(name) is not None:
                    if match.group(name) not in ("", MASK):
                        spans.append(match.span(name))
                    break
    for pattern in (_AUTH, _QUERY):
        for match in pattern.finditer(text):
            if match["value"] != MASK:
                spans.append(match.span("value"))
    for match in _URL.finditer(text):
        userinfo = match["userinfo"]
        if userinfo != MASK and (":" in userinfo or match["scheme"].lower() in
                                 ("http", "https", "ftp", "ftps", "ws", "wss")):
            spans.append(match.span("userinfo"))
    spans.extend(match.span() for match in _GITHUB.finditer(text))
    merged = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def mask_text(value):
    text = str(value)
    spans = _spans(text)
    if not spans:
        return text
    parts, last = [], 0
    for start, end in spans:
        parts.extend((text[last:start], MASK))
        last = end
    parts.append(text[last:])
    return "".join(parts)


class _Fragment(HTMLParser):
    """Keep existing tags/styles, while detecting values across inline tags."""
    _BREAKS = frozenset(("br", "p", "div", "li", "tr", "td", "th", "hr", "pre",
                         "h1", "h2", "h3", "h4", "h5", "h6"))

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.tokens = []
        self.logical = []
        self._text_offset = 0
        self.changed = False

    def _markup(self, raw):
        self.tokens.append((raw, None, self._text_offset))

    def _text(self, raw, decoded):
        self.tokens.append((raw, decoded, self._text_offset))
        self.logical.append(decoded)
        self._text_offset += len(decoded)

    def _break(self, tag):
        if tag in self._BREAKS:
            self.logical.append("\n")
            self._text_offset += 1

    def _start(self, tag, attrs, closed):
        self._break(tag)
        # HTMLParser decodes entities in attribute values. Retain the exact
        # original tag unless an attribute actually needs redaction.
        clean = [(name, mask_text(value) if value is not None else None)
                 for name, value in attrs]
        if clean == attrs:
            self._markup(self.get_starttag_text())
        else:
            self.changed = True
            attributes = "".join(
                " " + name if value is None else
                " " + name + '="' + html.escape(value, quote=True) + '"'
                for name, value in clean
            )
            self._markup("<" + tag + attributes + ("/>" if closed else ">"))

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs, False)

    def handle_startendtag(self, tag, attrs):
        self._start(tag, attrs, True)

    def handle_endtag(self, tag):
        self._markup("</" + tag + ">")
        self._break(tag)

    def handle_data(self, data):
        self._text(data, data)

    def handle_entityref(self, name):
        raw = "&" + name + ";"
        self._text(raw, html.unescape(raw))

    def handle_charref(self, name):
        raw = "&#" + name + ";"
        self._text(raw, html.unescape(raw))

    def handle_comment(self, data):
        clean = mask_text(data)
        self.changed |= clean != data
        self._markup("<!--" + clean + "-->")

    def handle_decl(self, decl):
        self._markup("<!" + decl + ">")

    def handle_pi(self, data):
        self._markup("<?" + data + ">")

    def unknown_decl(self, data):
        self._markup("<![" + data + "]>")

    def render(self, original):
        spans = _spans("".join(self.logical))
        if not spans and not self.changed:
            return original
        output = []
        index = 0
        for raw, decoded, start in self.tokens:
            if decoded is None:
                output.append(raw)
                continue
            end = start + len(decoded)
            while index < len(spans) and spans[index][1] <= start:
                index += 1
            if index >= len(spans) or spans[index][0] >= end:
                output.append(raw)
                continue
            parts, offset = [], 0
            j = index
            while j < len(spans) and spans[j][0] < end:
                lo, hi = spans[j]
                parts.append(decoded[offset:max(0, lo - start)])
                if lo >= start:
                    parts.append(MASK)
                offset = min(end, hi) - start
                j += 1
            parts.append(decoded[offset:])
            output.append(html.escape("".join(parts), quote=False))
        return "".join(output)


def mask_html(fragment):
    """Redact text and URL attributes without flattening the rich-text markup."""
    fragment = str(fragment)
    parser = _Fragment()
    try:
        parser.feed(fragment)
        parser.close()
        return parser.render(fragment)
    except (ValueError, AssertionError):
        # Malformed HTML is shown as escaped, redacted plain text instead.
        return html.escape(mask_text(html.unescape(fragment)), quote=False)
