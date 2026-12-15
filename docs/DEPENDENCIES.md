# What qikly installs

`pip install qikly` brings in four packages. Everything else is optional.
The exact version ranges are in
[`pyproject.toml`](https://github.com/gal-a/qikly/blob/main/pyproject.toml).

## Always installed

| Package | Versions | What qikly uses it for |
|---|---|---|
| [PyYAML](https://pypi.org/project/PyYAML/) | 6 up to 7 | Reads and writes the task file |
| [google-genai](https://pypi.org/project/google-genai/) | 2 up to 3 | Talks to Gemini, the default model provider |
| [pytest](https://pypi.org/project/pytest/) | 8 up to 10 | Runs the generated tests and your own tests |
| [rich](https://pypi.org/project/rich/) | 13 up to 16 | Formats what qikly prints in the terminal |

Every package, here and below, has an upper bound on purpose. A major version
of the Anthropic package once removed an argument that qikly passes, and the
bound stops that from reaching you without a qikly release that has been
tested against it.

## Optional, install only the one you use

| Extra | Command | When you need it |
|---|---|---|
| OpenAI | `pip install "qikly[openai]"` | You use an OpenAI model instead of Gemini |
| Anthropic | `pip install "qikly[anthropic]"` | You use an Anthropic model instead of Gemini |
| Both | `pip install "qikly[all-providers]"` | You switch between providers |
| MCP server | `pip install "qikly[mcp]"` | You use qikly from a coding agent through [MCP](https://github.com/gal-a/qikly/blob/main/docs/mcp.md) |

Everything the MCP server exposes also works from the command line, so you
lose nothing by leaving it out. Getting a key for each provider is in
[PROVIDER_KEY_SETUP.md](https://github.com/gal-a/qikly/blob/main/docs/PROVIDER_KEY_SETUP.md).

## Not shipped to you

People who work on qikly itself install two more packages, `pytest-xdist`
(parallel tests) and `build` (making the release files). They are in a
development group that never reaches `pip install qikly`. The linter and the
type checker run as pinned tools in CI and are not dependencies at all.

## What leaves your machine

Your specification and code go only to the model provider you configured,
using your own key. The one other network call is a version check against two
public package indexes. `QIKLY_NO_VERSION_CHECK=1` turns it off. See
[PRIVACY.md](https://github.com/gal-a/qikly/blob/main/PRIVACY.md).

## Your own project's packages

qikly runs your tests with the Python it is installed in. If your code needs
its own packages, they must be installed in that same environment. See
[installing with uv](https://github.com/gal-a/qikly/blob/main/docs/GUIDE.md#installing-with-uv).
