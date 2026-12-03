"""
Two backends of ijson: the C one (yajl2_c) and the pure Python one.
basic_parse is lazy, so list() makes it read the whole input.
"""

import io

import ijson

C = ijson.get_backend("yajl2_c")
PYTHON = ijson.get_backend("python")


def _events(backend, text):
    data = io.BytesIO(text.encode("utf-8", "surrogatepass"))
    return list(backend.basic_parse(data))


def c_backend(text):
    return _events(C, text)


def python_backend(text):
    return _events(PYTHON, text)
