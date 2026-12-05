# Bad-input catalogs

A catalog is a YAML file of extra edits for one kind of data. `qikly --bad-inputs` makes small mechanical
edits to valid inputs (the seeds). The built-in edits are generic; a catalog adds the ones that only make sense
for the data, such as month 13 for a date or a space in a host name.

```
qikly --bad-inputs target=mymodule:parse seeds=docs/bad_input_seeds/dates_and_times catalog=docs/bad_input_catalogs/dates_and_times.yaml
```

Pair a catalog with the seed pack for the same kind of data in [docs/bad_input_seeds/](../bad_input_seeds/).
Every entry is `expected: report_only`: accepting an edited input is a bug only if a published rule says it must
be rejected, and only a maintainer upgrades an entry.

| File | Data | Standard or format | Contributed by |
|---|---|---|---|
| [example.yaml](example.yaml) | the file format, with generic number edits | not a standard | maintainer |
| [dates_and_times.yaml](dates_and_times.yaml) | dates and times | ISO 8601 and RFC 3339 style | maintainer |
| [urls.yaml](urls.yaml) | URLs | RFC 3986 | maintainer |
| [semver.yaml](semver.yaml) | version strings | SemVer 2.0.0 | @md1qamar, #29 |
| [indian_numbers_and_currency.yaml](indian_numbers_and_currency.yaml) | amounts in Indian notation | lakh and crore digit grouping | @anuragb-gif, #33 |
| [uuid.yaml](uuid.yaml) | canonical UUID text | RFC 9562, 8-4-4-4-12 | @azmifauzan, #37 |
| [email.yaml](email.yaml) | email addresses | RFC 5321 and RFC 5322, `local@domain` | @Tejas3545, #42 |
| [ip_addresses.yaml](ip_addresses.yaml) | IPv4 and IPv6 addresses | RFC 3986 and RFC 4291 | @Tejas3545, #44 |
| [json_numbers.yaml](json_numbers.yaml) | numbers inside JSON | RFC 8259 | maintainer |
| [phone_numbers.yaml](phone_numbers.yaml) | phone numbers in international form | E.164 | @yogeshchoudhary555, #38 |
| [toml.yaml](toml.yaml) | TOML documents | TOML 1.0.0 | @jseiden12, #64 |

## Adding a catalog

- **Claim the theme first** on [issue #28](https://github.com/gal-a/qikly/issues/28), so two people do not pick
  the same one. The table at the top of that issue shows what is done, taken and open.
- **One file per kind of data**, named after the data or the standard (`semver.yaml`, not `versions.yaml`).
  Start from [example.yaml](example.yaml), which explains the format.
- **Every entry has an `example`**: one seed and the result the entry must produce. The test checks it.
- **ASCII only.** Write any non-ASCII character as a \u escape (for example the rupee sign is \u20b9), so none is hidden
  in the file, and check the bytes before you push.
- Sign off your commits (`git commit -s`) and say in the pull request if an AI assistant helped. The details are in
  [CONTRIBUTING.md](../../CONTRIBUTING.md#adding-bad-input-families).

The folder is flat on purpose: the catalog test lists the files directly in it. When it grows past about 25 files
it will be grouped by kind of data, and the old paths will keep working for a release.
