# Add a `click.Duration` parameter type

Many CLIs take time spans (`--timeout 90s`, `--every 1h30m`). Add a built-in
parameter type that converts such values into `datetime.timedelta`.

The repository is checked out at `/app` (Click 8.5.1). Implement the type in
`src/click/types.py` and export it as `click.Duration`.

## API

```python
click.Duration(min: timedelta | None = None, max: timedelta | None = None)
```

- `name` is `"duration"`.
- `repr()` is `"Duration"`.
- `get_metavar()` returns `"DURATION"`. Help therefore shows
  `--timeout DURATION`.
- `to_info_dict()` returns the usual `ParamType` info (`param_type` is
  `"Duration"`, `name` is `"duration"`) plus `min` and `max` keys holding the
  configured bounds, or `None`.

## Conversion rules

`convert(value, param, ctx)` returns a `datetime.timedelta`.

1. A `timedelta` value is returned unchanged (the same object).
2. A non-negative `int` or `float` is a number of seconds.
3. Strings are stripped of surrounding whitespace, then parsed:
   - **A bare non-negative number** (`"45"`, `"2.5"`) is seconds.
   - **Otherwise** the string is one or more components `<number><unit>`.
     `<number>` is digits with an optional fractional part (`1`, `1.5`).
     Units are case-insensitive:

     | unit | meaning      |
     |------|--------------|
     | `w`  | weeks        |
     | `d`  | days         |
     | `h`  | hours        |
     | `m`  | minutes      |
     | `s`  | seconds      |
     | `ms` | milliseconds |

   - Whitespace is allowed between components (`"1h 30m 15s"`).
   - Each unit may appear **at most once**, and units must appear **from
     largest to smallest**. `"30m1h"` and `"1h1h"` are invalid.
   - The total is the sum of all components (`"1.5h"` is 90 minutes and
     `"2D3H"` is 2 days 3 hours).
4. Anything else is invalid. That includes the empty string, unknown units
   (`"5min"`, `"10x"`), a unit without a number (`"s"`), negative values
   (`"-5s"`), a malformed number (`"1.h"`) and a unit before its number
   (`"h1"`). An invalid value fails via `self.fail(...)`, which raises
   `click.BadParameter`, with this message:

   ```
   '<value>' is not a valid duration.
   ```

   `<value>` is the original input formatted with `repr()`.

## Bounds

When `min` is set and the result is smaller, fail with:

```
'<value>' is shorter than the minimum of <min>.
```

When `max` is set and the result is larger, fail with:

```
'<value>' is longer than the maximum of <max>.
```

Bounds are inclusive. `<min>` and `<max>` are rendered with `str()` of the
`timedelta`.

## Integration

The type must work everywhere Click types work: command-line values, string
defaults (`default="5m"`) and environment variables (`envvar=...`). Errors
must surface as the normal `Invalid value for '--opt': ...` usage error with
exit code 2.

## Example

```python
@click.command()
@click.option("--timeout", type=click.Duration(max=timedelta(hours=1)))
def cli(timeout):
    click.echo(timeout.total_seconds())
```

```
$ cli --timeout 1h30m
Error: Invalid value for '--timeout': '1h30m' is longer than the maximum of 1:00:00.
$ cli --timeout 15m
900.0
```
