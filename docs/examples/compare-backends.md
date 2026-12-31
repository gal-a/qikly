# Check backend parity when both checkouts fail

A patch can get past one failure and expose another. Here the fast backend
should agree with Python membership for exact numeric IDs. The old code
rejects mixed types. The patch accepts them by converting IDs to floats.

In an empty directory with Qikly and pytest installed, create two small
versions of the same module.

```sh
mkdir before after
cat > before/catalog.py <<'PY'
def contains(value, choices):
    if any(type(x) is not type(value) for x in choices):
        raise TypeError("mixed types")
    return value in choices
PY
cat > after/catalog.py <<'PY'
def contains(value, choices):
    return float(value) in [float(x) for x in choices]
PY
```

Save this as `before/test_catalog.py`. Check a known match and a known
miss so an implementation that always returns the same answer fails the
control. Put the call and the comparison on separate lines in the trigger.

```python
import catalog


def test_control():
    assert catalog.contains(1, [1, 2])
    assert not catalog.contains(3, [1, 2])


def test_exact_id():
    value = 2**53 + 1
    choices = [float(2**53)]
    expected = value in choices
    assert not expected
    actual = catalog.contains(value, choices)
    assert actual == expected
```

Run the same test file on both versions.

```sh
cp before/test_catalog.py after/
qikly --compare-checkouts base=before patch=after module=catalog \
  control=test_catalog.py::test_control trigger=test_catalog.py::test_exact_id
```

Expect exit 1, verdict `inconclusive` and reason `both_fail`. The two
fields explain how far the trigger got.

| Field | `exception` | `test_line` | Where it failed |
| --- | --- | --- | --- |
| `observed_failure` | `TypeError` | 14 | The base rejected the call. |
| `observed_patch_failure` | `AssertionError` | 15 | The patch returned a match for a different ID. |

Converting the larger integer to a float rounds it down to the listed ID.
The base never reached the comparison, so this run alone cannot establish
whether the patch introduced the precision problem. Try changing the patch's
return statement to `return value in choices` and run the comparison again.
Expect `candidate` with a null `observed_patch_failure`.

For a real project, first check that both backends promise the same
semantics for this input. If the public API can silently fall back to
another backend, verify dispatch on the trigger too. For example, if
`catalog.contains` calls `catalog.fast_contains`, replace the `actual` line
in both test files with this block, indented inside the test.

```python
from unittest.mock import patch

with patch.object(catalog, "fast_contains", wraps=catalog.fast_contains) as fast:
    actual = catalog.contains(value, choices)
fast.assert_called_once_with(value, choices)
```

This checks that the intended function ran with the supplied arguments.
The result assertion still checks what the caller received.
