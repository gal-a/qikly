"""Read key=value words or a single YAML/JSON config for local CLI modes."""

import os


def parse_spec(words, cwd, usage, config=False):
    """Return the mapping, its base directory and the config path for diagnostics.

    config=True reads a single word as a config path even when it contains =.
    """
    words = list(words or [])
    if not words:
        raise ValueError(usage)
    if len(words) == 1 and (config or "=" not in words[0]):
        path = os.path.join(cwd, words[0])
        if not (words[0].lower().endswith((".yaml", ".yml", ".json")) or os.path.isfile(path)):
            raise ValueError(
                "Expected key=value words or the path of a config file, got %r.\n%s"
                % (words[0], usage)
            )
        import yaml

        try:
            with open(path, encoding="utf-8") as handle:
                data = yaml.safe_load(handle)
        except (OSError, UnicodeError) as exc:
            raise ValueError("Cannot read the config file %s: %s" % (path, exc))
        except yaml.YAMLError as exc:
            raise ValueError("The config file %s is not valid YAML or JSON: %s" % (path, exc))
        if not isinstance(data, dict):
            raise ValueError("The config file %s must be a mapping of keys." % path)
        base = os.path.dirname(os.path.abspath(path))
        return data, base, path
    raw = {}
    for word in words:
        key, eq, value = word.partition("=")
        if not eq or not key:
            raise ValueError("Expected key=value, got %r.\n%s" % (word, usage))
        if key in raw:
            raise ValueError("The key %r is given twice." % key)
        raw[key] = value
    return raw, cwd, None
