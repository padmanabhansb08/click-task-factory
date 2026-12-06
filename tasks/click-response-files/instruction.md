# Support response files (`@args.txt`) on the command line

Long command lines are easier to keep in a file. Many tools (argparse's
`fromfile_prefix_chars`, compilers, linkers) support *response files*: an
argument `@path` is replaced by the arguments stored in `path`. Add opt-in
response-file support to Click.

The repository is checked out at `/app` (Click 8.5.1). Implement the feature in
`src/click/core.py`.

## API

`click.Context.__init__` accepts a new keyword argument, so it can be set
through `context_settings`:

```python
response_file_prefix: str | None = None
```

- It is stored as `ctx.response_file_prefix`. The default is `None`, which
  means the feature is off and Click behaves exactly as before.
- When it is `None` and the context has a parent, the value is inherited from
  the parent context.
- If set, it must be exactly one character. Otherwise raise `ValueError`.

Usage:

```python
@click.command(context_settings={"response_file_prefix": "@"})
```

## Expansion rules

Expansion happens **once, for the whole command line, in the outermost
command's context** (a context without a parent). It is done in
`Command.make_context` before the arguments are parsed. Subcommands receive
the already-expanded arguments and never expand them again.

Arguments are processed left to right:

1. `--` stops expansion. It is kept, and every later argument is passed
   through untouched.
2. An argument that is just the prefix (`"@"`), or that does not start with
   the prefix, is passed through unchanged.
3. An argument starting with the prefix twice (`"@@text"`) is an escape. It is
   passed through as the literal `"@text"` (one prefix character removed) and
   is not expanded.
4. Any other `@path` argument is replaced, **in place**, by the arguments read
   from `path`:
   - The path is relative to the current working directory.
   - The file is read as UTF-8 and split with `shlex.split(text,
     comments=True)`. This means POSIX shell quoting, and `#` starts a
     comment that runs to the end of the line.
   - The resulting arguments are themselves expanded with these same rules,
     so a response file can include other response files.
5. If a response file includes itself, directly or through other files, raise
   `click.UsageError` with this message:

   ```
   Response file '<path>' includes itself.
   ```

   Using the same file several times side by side (`@a.txt @a.txt`) is
   allowed.
6. If a file cannot be opened or read, raise `click.UsageError` with this
   message:

   ```
   Could not read response file '<path>': <reason>
   ```

   `<reason>` is the OS error's `strerror`.

In both messages `<path>` is the path exactly as written after the prefix,
formatted with `repr()`. Both errors are normal usage errors: exit code 2, and
the `Usage:` header is shown.

## Example

`args.txt`:

```
# defaults for the nightly job
--name "Ada Lovelace"
--verbose
```

```
$ tool @args.txt extra
# equivalent to: tool --name "Ada Lovelace" --verbose extra
$ tool @@handle
# passes the literal argument "@handle"
```

## Out of scope

- Expansion inside `CliRunner` beyond what `main()` / `make_context()`
  already do.
- Shell completion.
