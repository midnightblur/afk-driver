"""Structured text that a page shows formatted: a text that holds a JSON object or array, in a table cell or a
`text` component, shows as an indented block that the page's copy of highlight.js colours
(`shell/highlight/run.js`). Registers no type.

The block keeps every value as written: a number keeps its digits, and a string its characters. A string value
that itself holds a JSON object or array shows that value expanded in place, after the comment `NESTED`, which
the JSON grammar of highlight.js colours as a comment. A text with a repeated key stays as written, because a
parsed copy would drop one of the values."""

import json
from html import escape

from components.text_lines import language_mark

LONG = 60
INDENT = "  "
NESTED = "/* JSON in a string */ "
CELL_BLOCK = '<pre class="afkv2-data"><code class="afkv2-data-text{}"{}>{}</code></pre>'


class _Number(str):
    """A number as its text in the source."""


class _Object(list):
    """An object as its key and value pairs, in source order."""


class _Repeated(ValueError):
    pass


def _pairs(pairs):
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise _Repeated
    return _Object(pairs)


def _constant(name):
    raise ValueError(name)


def _write(value, depth):
    pad, inner = INDENT * depth, INDENT * (depth + 1)
    if isinstance(value, _Object):
        if not value:
            return "{}"
        rows = [f"{inner}{json.dumps(key, ensure_ascii=False)}: {_write(item, depth + 1)}" for key, item in value]
        return "{\n" + ",\n".join(rows) + f"\n{pad}}}"
    if isinstance(value, list) and value:
        return "[\n" + ",\n".join(inner + _write(item, depth + 1) for item in value) + f"\n{pad}]"
    if isinstance(value, list):
        return "[]"
    if isinstance(value, _Number):
        return str(value)
    inside = _parsed(value) if isinstance(value, str) else None
    if inside:
        return NESTED + _write(inside, depth)
    return json.dumps(value, ensure_ascii=False)


def _parsed(text):
    """The object or array that the text holds, or None."""
    source = text.strip()
    if source[:1] not in ("{", "["):
        return None
    try:
        return json.loads(source, object_pairs_hook=_pairs, parse_float=_Number, parse_int=_Number,
                          parse_constant=_constant)
    except ValueError:
        return None


def formatted_json(text):
    """The text indented by 2 spaces when it holds a JSON object or array, and is 60 characters or more or
    already spans lines; else None."""
    source = text.strip()
    if len(source) < LONG and "\n" not in source:
        return None
    value = _parsed(source)
    return _write(value, 0) if value else None


def data_block(text):
    """The HTML of a structured text, or None when the text holds no structure."""
    found = formatted_json(text)
    if found is None:
        return None
    css, attrs = language_mark("json")
    return CELL_BLOCK.format(css, attrs, escape(found, quote=False))
