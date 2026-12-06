# Group options under custom headings in `--help`

Commands with many options are hard to scan when every option is listed under
one `Options:` heading. Let CLI authors sort options into named sections.

The repository is checked out at `/app` (Click 8.5.1). Implement the feature in
`src/click/core.py`.

## API

`click.Option.__init__` (and so `@click.option(...)`) accepts a new keyword
argument:

```python
help_group: str | None = None
```

- It is stored as `option.help_group`. The default is `None`, which means the
  option stays in the normal `Options` section.
- An empty or whitespace-only string is invalid. Raise `ValueError`.

## Help rendering

Change `Command.format_options` so that:

1. Options without a `help_group` (including the automatic `--help` option)
   are listed under the existing `Options` heading, as before.
2. Each distinct `help_group` gets its own section, and the group string is
   used **verbatim** as the section heading. For example,
   `help_group="Connection"` renders a `Connection:` heading.
3. The default `Options` section comes first. Group sections follow, in the
   order in which each group is **first used** by the command's parameters.
4. Within a section, options keep their declaration order.
5. Hidden options are not shown. A group whose options are all hidden
   produces no section, and if no ungrouped option is visible there is no
   `Options` section.
6. For `click.Group`, the option sections come before the `Commands` section,
   as the `Options` section does today.
7. Arguments are unaffected. `help_group` does not change parsing, defaults or
   values in any way.

## Example

```python
@click.command()
@click.option("--host", help="Server host.", help_group="Connection")
@click.option("--verbose", is_flag=True, help="Chatty output.")
@click.option("--port", type=int, help="Server port.", help_group="Connection")
@click.option("--user", help="Login name.", help_group="Authentication")
def cli(host, verbose, port, user): ...
```

```
Usage: cli [OPTIONS]

Options:
  --verbose  Chatty output.
  --help     Show this message and exit.

Connection:
  --host TEXT     Server host.
  --port INTEGER  Server port.

Authentication:
  --user TEXT  Login name.
```

## Out of scope

- Grouping arguments or subcommands.
- Changes to `to_info_dict()` output.
