"""
PyYAML's two safe loaders: CSafeLoader (libyaml) and SafeLoader (pure Python).
load_all is lazy, so list() makes it read every document.
"""

import yaml


def c_loader(text):
    return list(yaml.load_all(text, Loader=yaml.CSafeLoader))


def python_loader(text):
    return list(yaml.load_all(text, Loader=yaml.SafeLoader))
