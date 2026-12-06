# Add command aliases to Click groups

Users of large CLIs want short alternative names for subcommands (`rm` for
`remove`, `ls` for `list`). Today this requires subclassing `click.Group`.
Add first-class alias support to Click.

The repository is checked out at `/app` (Click 8.5.1). Implement the feature in
the library source under `src/click/`.

## API

`click.Command.__init__` (and therefore `click.Group`, `@click.command(...)`,
`@group.command(...)` and `@group.group(...)`) accepts a new keyword argument:

```python
aliases: Sequence[str] | None = None
```

- It is stored on the command as `cmd.aliases`, always a **tuple** of strings.
  The default is the empty tuple `()`.
- Passing a single string (for example `aliases="rm"`) is an error. Raise
  `TypeError`.

## Behaviour

1. **Resolution.** `Group.get_command(ctx, name)` returns the command whose
   registered name is `name`. If there is none, it returns the command that
   lists `name` among its aliases. If neither exists, it returns `None`.
2. **Canonical name.** When a subcommand is invoked through an alias, the
   group still treats it as invoked under the name it is registered with.
   `ctx.invoked_subcommand` on the parent context and `info_name` on the
   subcommand's context are the registered name, not the alias.
3. **Chained groups and nested groups.** Aliases work in `chain=True` groups
   and for groups registered inside other groups.
4. **Listing.** `Group.list_commands()` is unchanged. It returns only
   registered names, never aliases.
5. **Help output.** In the `Commands:` section of a group's `--help`, a
   command with aliases is shown as `name (alias1, alias2)`, with aliases in
   declaration order. Commands without aliases are shown exactly as before.
6. **Unknown names.** An unknown name still fails with the usual
   `No such command '<name>'.` usage error (exit code 2).
7. **Conflicts.** `Group.add_command()` raises `ValueError` when:
   - an alias of the new command equals the name of a command already
     registered on the group,
   - an alias of the new command is already an alias of another registered
     command, or
   - the new command's name equals an alias of another registered command.

   Registering the same command object again under the same name is allowed.

## Example

```python
@click.group()
def cli(): ...

@cli.command(aliases=["rm", "del"])
@click.argument("name")
def remove(name):
    click.echo(f"removing {name}")
```

```
$ cli rm notes.txt
removing notes.txt
$ cli --help
...
Commands:
  remove (rm, del)
```

## Out of scope

- Shell-completion changes and prefix or abbreviation matching.
- Changes to `to_info_dict()` output.
