"""
tomli against tomlkit. Both claim TOML 1.1.0.
"""

import tomli
import tomlkit


def tomli_side(text):
    return tomli.loads(text)


def tomlkit_side(text):
    return tomlkit.parse(text).unwrap()
