# Parser pairs for `--bad-inputs`

When two implementations claim the same format, each can referee the other: an
edited input one rejects and the other accepts is worth a look, and often one of
the two is wrong. This folder has four pairs ready to run, for
[issue #35](https://github.com/gal-a/qikly/issues/35).

## Run one

From a clone of this repository:

```bash
pip install qikly ijson orjson PyYAML tomli tomlkit
qikly --bad-inputs docs/bad_input_pairs/json_vs_orjson.yaml
```

Each config runs the pair in both directions on a seed pack from
[docs/bad_input_seeds/](../bad_input_seeds/). No model is called and nothing of
yours is modified. A wrapper imports its packages, so each one has to be
installed for the same Python as qikly.

| Pair | Config | Wrapper | Documented differences left out |
|---|---|---|---|
| `json` and `orjson` | [json_vs_orjson.yaml](json_vs_orjson.yaml) | [json_vs_orjson.py](json_vs_orjson.py) | the wrapper rejects `NaN`, `Infinity` and lone surrogates, which `json` accepts on purpose |
| ijson, `yajl2_c` and `python` | [ijson_backends.yaml](ijson_backends.yaml) | [ijson_backends.py](ijson_backends.py) | the Python backend has no C-style comments, so the seeds have none |
| PyYAML, `CSafeLoader` and `SafeLoader` | [yaml_loaders.yaml](yaml_loaders.yaml) | [yaml_loaders.py](yaml_loaders.py) | none; `CSafeLoader` exists only if `yaml.__with_libyaml__` is true |
| `tomli` and `tomlkit` | [toml_libraries.yaml](toml_libraries.yaml) | [toml_libraries.py](toml_libraries.py) | the standard library `tomllib` is TOML 1.0, so it is not paired with them |

## Read the result

The report lists the edited inputs the referee rejects and the target accepts.
These are candidates, not bugs. "other error" counts inputs where a side raised
something outside the `reject` list, which can be worth a look of its own.

Before you report anything to a library's maintainers, reproduce it by hand
without qikly, search their issues and pull requests (open and closed), and
check whether their documentation promises the behaviour. If you are not sure,
post it on [issue #35](https://github.com/gal-a/qikly/issues/35) first.

## What these have shown

Run on 2026-12-01 with qikly 0.6.7, Python 3.10 on Windows, ijson 3.6.0,
orjson 3.13.0, PyYAML 6.0.4, tomli 2.5.0 and tomlkit 0.15.3, generic edits only:

- `json` and `orjson`, `tomli` and `tomlkit`: no disagreement.
- ijson: the Python backend accepted U+001C to U+001F between values
  (fixed in [ijson #202](https://github.com/ICRAR/ijson/pull/202), after
  3.6.0), and the C backend accepted an unterminated string, already reported
  as [ijson #210](https://github.com/ICRAR/ijson/issues/210).
- PyYAML: the loaders disagree about some tabs, related to
  [PyYAML #594](https://github.com/yaml/pyyaml/issues/594).

So expect these four to show you nothing new on the same versions. They are
worked examples to copy for the next pair.

## Make your own pair

Copy a wrapper and its config. A side is a function that takes one string and
raises on invalid input; if the library is lazy, make the function read the whole
result. In the config, set `seeds` to valid inputs for the format and `reject`
to the exception class names that mean "invalid". Then propose the pair on the
issue, whether or not it found anything.
