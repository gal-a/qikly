"""
The standard library json module against orjson, each made to take one string
and raise on invalid input.
"""

import json

import orjson


def _no_constant(name):
    raise ValueError("non-standard constant " + name)


def _no_surrogates(value):
    if isinstance(value, str):
        value.encode("utf-8")  # a lone surrogate raises a ValueError subclass
    elif isinstance(value, list):
        for item in value:
            _no_surrogates(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            _no_surrogates(key)
            _no_surrogates(item)


def stdlib(text):
    # json accepts NaN, Infinity and lone surrogates on purpose. They are
    # turned into rejections here so that they do not fill the report.
    value = json.loads(text, parse_constant=_no_constant)
    _no_surrogates(value)
    return value


def orjson_side(text):
    return orjson.loads(text)
