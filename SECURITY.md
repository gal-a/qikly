# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Use GitHub's private reporting instead: open the
[Security tab](https://github.com/gal-a/qikly/security) of this repository and
choose "Report a vulnerability". Only the maintainer can see the report.

Please include:

- what you found and what an attacker could do with it
- the qikly version (`qikly --version`) and your operating system
- the smallest steps or files that reproduce it

qikly is maintained by one person. I aim to reply within 7 days, and to tell you
what I plan to do about it within 30 days. A fix ships in the next patch release,
and I credit you in the changelog unless you prefer not to be named.

## What is covered

The latest release on [PyPI](https://pypi.org/project/qikly/) is supported. Older
releases are not patched: upgrade first and check whether the problem remains.

In scope:

- the `qikly` command line and its MCP server
- the GitHub Action (`action.yml`) and the workflow template in `docs/examples/`
- how qikly handles API keys, files it reads and files it writes

Out of scope:

- a bug in a library that qikly was run against: report it to that library
- qikly running the code and tests you point it at: it does this by design, so run
  it on code you trust, in an environment you are happy to have it run in
- a missed fault or a weak test suite: those are ordinary issues, not security
  problems

## Disclosure

Please give me a reasonable time to fix a problem before you publish it. I will
tell you when the fix is released.
