# Support mutually exclusive options with `conflicts_with`

CLI authors often need options that cannot be combined (`--json` vs
`--yaml`, `--output FILE` vs `--stdout`). Today every command has to check
this by hand. Add declarative support to `click.Option`.

The repository is checked out at `/app` (Click 8.5.1). Implement the feature in
`src/click/core.py`.

## API

`click.Option.__init__` (and so `@click.option(...)`) accepts a new keyword
argument:

```python
conflicts_with: Sequence[str] | None = None
```

- The entries are the **parameter names** (the Python identifiers as found in
  `ctx.params`, for example `"as_yaml"`), not option flags. They may name
  options or arguments of the same command.
- It is stored as `option.conflicts_with`, always a **tuple**. The default is
  `()`.
- Passing a single string is an error. Raise `TypeError`.

## Behaviour

After all parameters of a command have been processed, during
`Command.parse_args`, Click checks every option that declares conflicts:

1. A parameter counts as **supplied** only when its value came from the
   command line (`ParameterSource.COMMANDLINE`) or from an environment
   variable (`ParameterSource.ENVIRONMENT`). Values from `default`, from
   `default_map`, or from a prompt do not count. An explicitly passed value
   counts even when it equals the default.
2. If the option is supplied and any parameter in its `conflicts_with` is
   supplied too, raise `click.UsageError` (exit code 2, with the usual
   `Usage:` header) with this message:

   ```
   Option <A> cannot be used together with <B>.
   ```

   `<A>` and `<B>` are each parameter's `get_error_hint(ctx)` value. Examples:
   `Option '--json' cannot be used together with '--yaml'.` and, for an
   argument, `Option '--all' cannot be used together with '[NAMES]...'.`
3. Declaring the conflict on **one** side is enough. The order of the options
   on the command line does not matter.
4. A name in `conflicts_with` that is not a parameter of the command is a
   programming error. Raise `TypeError` when the check runs.
5. When `ctx.resilient_parsing` is true (for example during shell completion),
   the check is skipped entirely.

## Example

```python
@click.command()
@click.option("--json", "as_json", is_flag=True, conflicts_with=["as_yaml"])
@click.option("--yaml", "as_yaml", is_flag=True)
def export(as_json, as_yaml): ...
```

```
$ export --json --yaml
Usage: export [OPTIONS]
Try 'export --help' for help.

Error: Option '--json' cannot be used together with '--yaml'.
```

## Out of scope

- Showing conflicts in `--help` output.
- Changes to `to_info_dict()` output.
