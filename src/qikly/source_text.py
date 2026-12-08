"""
Reading a module in the encoding Python would read it in.

A module may declare Latin-1 or another encoding on its first lines. Read as
UTF-8, its non-ASCII text turns into replacement characters, every planted copy
then differs in more than the planted fault, and a test that checks that text
fails whatever the fault was: the fault was counted as caught.
"""

import tokenize


def encoding_of(path):
    """The encoding Python would use. UTF-8 when it cannot tell."""
    try:
        with open(path, "rb") as handle:
            found = tokenize.detect_encoding(handle.readline)[0]
    except (OSError, SyntaxError, LookupError):
        return "utf-8-sig"
    # utf-8-sig reads a file with a byte-order mark or without one.
    return "utf-8-sig" if found == "utf-8" else found


def read_source(path):
    """The module's text, without a byte-order mark."""
    with open(path, encoding=encoding_of(path), errors="replace") as handle:
        return handle.read()
