import pytest

import click
from click.testing import CliRunner


def _make_cli():
    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["as_yaml"])
    @click.option("--yaml", "as_yaml", is_flag=True)
    @click.option("--output", envvar="APP_OUTPUT", conflicts_with=["stdout"])
    @click.option("--stdout", is_flag=True, envvar="APP_STDOUT")
    @click.option("--level", default="info", conflicts_with=["quiet"])
    @click.option("--quiet", is_flag=True)
    def cli(as_json, as_yaml, output, stdout, level, quiet):
        click.echo(f"json={as_json} yaml={as_yaml} output={output} stdout={stdout}")

    return cli


def test_conflicts_default_empty():
    opt = click.Option(["--x"])
    assert opt.conflicts_with == ()


def test_conflicts_stored_as_tuple():
    opt = click.Option(["--x"], conflicts_with=["y", "z"])
    assert opt.conflicts_with == ("y", "z")


def test_string_conflicts_rejected():
    with pytest.raises(TypeError):
        click.Option(["--x"], conflicts_with="y")


def test_each_option_alone_is_fine():
    runner = CliRunner()
    assert runner.invoke(_make_cli(), ["--json"]).exit_code == 0
    assert runner.invoke(_make_cli(), ["--yaml"]).exit_code == 0
    assert runner.invoke(_make_cli(), []).exit_code == 0


def test_both_on_command_line_fails():
    result = CliRunner().invoke(_make_cli(), ["--json", "--yaml"])
    assert result.exit_code == 2
    assert "Option '--json' cannot be used together with '--yaml'." in result.output
    assert "Usage:" in result.output


def test_conflict_is_detected_regardless_of_order():
    result = CliRunner().invoke(_make_cli(), ["--yaml", "--json"])
    assert result.exit_code == 2
    assert "cannot be used together with" in result.output


def test_conflict_declared_on_one_side_only_is_enough():
    # Only --output declares the conflict; --stdout does not.
    result = CliRunner().invoke(_make_cli(), ["--stdout", "--output", "f.txt"])
    assert result.exit_code == 2
    assert "Option '--output' cannot be used together with '--stdout'." in result.output


def test_environment_value_counts_as_supplied():
    result = CliRunner().invoke(
        _make_cli(), ["--stdout"], env={"APP_OUTPUT": "from-env.txt"}
    )
    assert result.exit_code == 2
    assert "cannot be used together with" in result.output


def test_default_value_does_not_count():
    # --level has a default of "info" but was not supplied explicitly.
    result = CliRunner().invoke(_make_cli(), ["--quiet"])
    assert result.exit_code == 0, result.output


def test_explicit_value_equal_to_default_still_counts():
    result = CliRunner().invoke(_make_cli(), ["--level", "info", "--quiet"])
    assert result.exit_code == 2
    assert "Option '--level' cannot be used together with '--quiet'." in result.output


def test_default_map_does_not_count():
    result = CliRunner().invoke(
        _make_cli(), ["--yaml"], default_map={"as_json": True}
    )
    assert result.exit_code == 0, result.output


def test_unknown_conflict_target_is_a_programming_error():
    @click.command()
    @click.option("--a", conflicts_with=["missing"])
    def cli(a):
        pass

    result = CliRunner().invoke(cli, ["--a", "1"])
    assert isinstance(result.exception, TypeError)


def test_resilient_parsing_skips_check():
    cli = _make_cli()
    ctx = cli.make_context("cli", ["--json", "--yaml"], resilient_parsing=True)
    assert ctx.params["as_json"] is True
    assert ctx.params["as_yaml"] is True


def test_conflict_with_argument():
    @click.command()
    @click.option("--all", "all_", is_flag=True, conflicts_with=["names"])
    @click.argument("names", nargs=-1)
    def cli(all_, names):
        click.echo("ok")

    runner = CliRunner()
    assert runner.invoke(cli, ["--all"]).exit_code == 0
    assert runner.invoke(cli, ["a", "b"]).exit_code == 0
    result = runner.invoke(cli, ["--all", "a"])
    assert result.exit_code == 2
    assert "Option '--all' cannot be used together with '[NAMES]...'." in result.output
