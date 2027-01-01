# Check that values survive an import

An import can keep every row and still turn two customer IDs into one.
A caller using those IDs as dictionary keys would overwrite one customer's
record. Here the importer promises to return the exact values in order,
including missing entries.

## Try it with two adjacent IDs

In an empty directory with qikly and pytest in the same environment,
save this as `customers.py`. No model or API key is needed.

```python
import json


def read_ids(payload):
    return json.loads(payload)
```

Save this as `test_customers.py`. The first test checks ordinary values.
The second checks only the row count and the positions of missing IDs.
It deliberately leaves the large values unchecked.

```python
import json

from customers import read_ids


def test_ordinary_ids():
    assert read_ids("[17, null, 18]") == [17, None, 18]


def test_large_ids():
    ids = [2**53, None, 2**53 + 1]
    actual = read_ids(json.dumps(ids))
    assert [value is None for value in actual] == [False, True, False]
```

What if a new reader treated all numbers as floats? Use Python's
[`parse_int` option](https://docs.python.org/3/library/json.html#json.JSONDecoder)
to simulate that change. Save this line as `faults.jsonl`. Review supplied
edits before running them because they execute as Python code.

```json
{"file":"customers.py","original":"json.loads(payload)","replacement":"json.loads(payload, parse_int=float)","why":"read integer IDs as floats"}
```

```bash
python -m pytest -q test_customers.py
qikly --score customers.py --with-tests test_customers.py --extra-faults faults.jsonl --max-missed extra=0
```

Both tests pass on the original code. Expect qikly to report **1 missed**
and exit 3. With the change, `17.0 == 17` and `18.0 == 18` still hold.
At `2**53`, adjacent integers can round to the same float. Both large IDs
become `9007199254740992.0` and the missing value stays in the middle.

Add this line at the end of `test_large_ids` and rerun both commands.

```python
    assert actual == ids
```

The original still passes. Expect qikly to report **1 of 1 caught** and
exit 0. With the fault in place, the last ID is `9007199254740992.0`
instead of `9007199254740993`. Converting the expected IDs to floats
would hide the error.

The catch shows that this test notices this one conversion. It does not
show that the importer is correct, or that other conversions (strings,
missing values, normalization) are checked.

## Apply it to your pipeline

- Keep a copy of the original values. Write them through the real exporter
  and read them as a caller would. Compare against that copy. Two readers
  can agree on a wrong result if they share a conversion step.
- Try the same IDs with and without a missing ID. Some readers infer a
  different numeric type when a value is missing. Check zero, an empty
  string and literal text such as `NA` alongside a missing value.
- Pair a newline with the literal characters `\n`, or `AB` with `ab`.
  Check that distinct keys stay distinct wherever the contract requires
  it. Allow documented normalization or rounding.
- If a value changes, inspect the stored data and each reader in turn.
  Assert on the stored form itself when another consumer relies on it,
  even if the final reader repairs the value.
- If the original passes, try `--score-kinds arguments` in a separate
  score run to see whether tests notice a dropped reader option.
  For a specific conversion like the one above, [supply your own fault](../EXISTING_CODE_AND_HELPERS.md#faults-of-your-own---extra-faults).
  Check which assertion failed and why before crediting the test.
