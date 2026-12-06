import pytest

import click
from click.testing import CliRunner


def _make_cli(prefix="@"):
    @click.command(context_settings={"response_file_prefix": prefix})
    @click.option("--name", multiple=True)
    @click.option("--verbose", is_flag=True)
    @click.argument("rest", nargs=-1)
    def cli(name, verbose, rest):
        click.echo(f"name={list(name)} verbose={verbose} rest={list(rest)}")

    return cli


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def write(name, text):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    return write


def test_disabled_by_default(workdir):
    @click.command()
    @click.argument("rest", nargs=-1)
    def cli(rest):
        click.echo(repr(list(rest)))

    workdir("args.txt", "--nope")
    result = CliRunner().invoke(cli, ["@args.txt"])
    assert result.output == "['@args.txt']\n"


def test_context_default_is_none():
    @click.command()
    def cli():
        pass

    assert click.Context(cli).response_file_prefix is None


def test_prefix_must_be_single_character():
    @click.command()
    def cli():
        pass

    with pytest.raises(ValueError):
        click.Context(cli, response_file_prefix="@@")


def test_basic_expansion(workdir):
    workdir("args.txt", "--name alice\n--verbose\n")
    result = CliRunner().invoke(_make_cli(), ["@args.txt", "extra"])
    assert result.exit_code == 0, result.output
    assert result.output == "name=['alice'] verbose=True rest=['extra']\n"


def test_quotes_and_comments(workdir):
    workdir("args.txt", '# a comment line\n--name "Ada Lovelace"  # trailing\n')
    result = CliRunner().invoke(_make_cli(), ["@args.txt"])
    assert result.output == "name=['Ada Lovelace'] verbose=False rest=[]\n"


def test_expansion_keeps_position(workdir):
    workdir("mid.txt", "--name b")
    result = CliRunner().invoke(
        _make_cli(), ["--name", "a", "@mid.txt", "--name", "c"]
    )
    assert result.output == "name=['a', 'b', 'c'] verbose=False rest=[]\n"


def test_nested_response_files(workdir):
    workdir("inner.txt", "--verbose")
    workdir("outer.txt", "--name x @inner.txt")
    result = CliRunner().invoke(_make_cli(), ["@outer.txt"])
    assert result.output == "name=['x'] verbose=True rest=[]\n"


def test_self_inclusion_is_an_error(workdir):
    workdir("a.txt", "@b.txt")
    workdir("b.txt", "@a.txt")
    result = CliRunner().invoke(_make_cli(), ["@a.txt"])
    assert result.exit_code == 2
    assert "includes itself" in result.output


def test_same_file_twice_is_not_a_cycle(workdir):
    workdir("v.txt", "--name v")
    result = CliRunner().invoke(_make_cli(), ["@v.txt", "@v.txt"])
    assert result.exit_code == 0, result.output
    assert result.output == "name=['v', 'v'] verbose=False rest=[]\n"


def test_missing_file_is_usage_error(workdir):
    result = CliRunner().invoke(_make_cli(), ["@missing.txt"])
    assert result.exit_code == 2
    assert "Could not read response file 'missing.txt'" in result.output
    assert "Usage:" in result.output


def test_double_prefix_is_literal():
    result = CliRunner().invoke(_make_cli(), ["@@handle"])
    assert result.exit_code == 0, result.output
    assert result.output == "name=[] verbose=False rest=['@handle']\n"


def test_lone_prefix_is_literal():
    result = CliRunner().invoke(_make_cli(), ["@"])
    assert result.output == "name=[] verbose=False rest=['@']\n"


def test_no_expansion_after_double_dash(workdir):
    workdir("args.txt", "--verbose")
    result = CliRunner().invoke(
        _make_cli(), ["@args.txt", "--", "@args.txt", "@@x", "plain"]
    )
    assert result.output == "name=[] verbose=True rest=['@args.txt', '@@x', 'plain']\n"


def test_custom_prefix(workdir):
    workdir("args.txt", "--verbose")
    result = CliRunner().invoke(_make_cli(prefix="+"), ["+args.txt", "@args.txt"])
    assert result.output == "name=[] verbose=True rest=['@args.txt']\n"


def test_subcommand_arguments_expanded_once(workdir):
    @click.group(context_settings={"response_file_prefix": "@"})
    def cli():
        pass

    @cli.command()
    @click.argument("items", nargs=-1)
    def show(items):
        click.echo(repr(list(items)))

    workdir("sub.txt", "show one @@two")
    result = CliRunner().invoke(cli, ["@sub.txt"])
    assert result.exit_code == 0, result.output
    assert result.output == "['one', '@two']\n"


def test_subcontext_inherits_prefix():
    @click.group(context_settings={"response_file_prefix": "@"})
    def cli():
        pass

    @cli.command()
    @click.pass_context
    def show(ctx):
        click.echo(ctx.response_file_prefix)

    result = CliRunner().invoke(cli, ["show"])
    assert result.output == "@\n"


def test_relative_paths_resolve_from_cwd(workdir):
    workdir("conf/args.txt", "--name fromdir")
    result = CliRunner().invoke(_make_cli(), ["@conf/args.txt"])
    assert result.output == "name=['fromdir'] verbose=False rest=[]\n"
