# Seed packs for `--bad-inputs`

`qikly --bad-inputs` needs valid inputs to break, called seeds. A seed pack is a
folder of them for one kind of data, ready to use:

```
qikly --bad-inputs target=mymodule:parse seeds=docs/bad_input_seeds/dates_and_times
```

Pair a pack with a catalog of the same theme from
[docs/bad_input_catalogs/](../bad_input_catalogs/) to try the families written
for that data: `catalog=docs/bad_input_catalogs/dates_and_times.yaml`.

| Pack | What is in it |
|---|---|
| [dates_and_times](dates_and_times/) | an ISO 8601 date, date-times with and without an offset or fraction, a time |
| [urls](urls/) | a plain URL, one with user, port, query and fragment, one with an IPv6 host |
| [semver](semver/) | SemVer 2.0.0 versions: core, prerelease, build metadata, both, larger numbers |
| [identifiers](identifiers/) | a UUID, an IPv4 and an IPv6 address (bare, full-length, with IPv4 inside, with a prefix length and with a port), an email address |
| [json](json/) | a small object, an array, a string and an object of numbers |
| [toml](toml/) | keys and arrays, tables, the four string forms, numbers and dates |
| [yaml](yaml/) | block and flow collections, scalars, an anchor with a merge key |
| [indian_numbers_and_currency](indian_numbers_and_currency/) | amounts in Indian notation: lakh/crore grouping, `₹`, `Rs. .../-`, paise decimals |

To compare two implementations of one format, see
[docs/bad_input_pairs/](../bad_input_pairs/).

## Adding a pack or a seed

- **One seed per file, one folder per kind of data.** At most 200 files in a
  folder and 64 KB a file are what the tool accepts; keep seeds small, under 2 KB,
  because every edited input is a full copy of the seed.
- **Every seed must be valid.** The point is to break a good input one edit at
  a time. A seed that is already invalid makes every result about the seed.
- **No trailing newline**, unless you mean it: the file is the seed, newline
  included. The test refuses a trailing newline for that reason. Save the file
  as UTF-8, with Unix line endings and no byte order mark (the folder's
  `.gitattributes` stops Git from changing them).
- **Use realistic values and values you are free to publish.** Examples are
  `example.com`, `2001:db8::` and made-up names, never real people or accounts.
- **Name the folder after the data**, the way the catalogs are named, and add a
  row to the table above. `tests/test_bad_input_seeds.py` checks all of this.
- Sign off your commits and say if an AI assistant helped; see
  [CONTRIBUTING.md](../../CONTRIBUTING.md#adding-bad-input-families).
