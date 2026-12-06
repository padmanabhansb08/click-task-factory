import pytest

import click
from click.testing import CliRunner


def _make_cli():
    @click.group()
    @click.pass_context
    def cli(ctx):
        pass

    @cli.command(aliases=["rm", "del"])
    @click.argument("name")
    @click.pass_context
    def remove(ctx, name):
        click.echo(f"{ctx.info_name}:{ctx.parent.invoked_subcommand}:{name}")

    @cli.command()
    def status():
        """Show status."""
        click.echo("ok")

    return cli


@pytest.mark.parametrize("token", ["remove", "rm", "del"])
def test_command_reachable_by_name_and_alias(token):
    result = CliRunner().invoke(_make_cli(), [token, "x"])
    assert result.exit_code == 0, result.output
    assert result.output == "remove:remove:x\n"


def test_aliases_default_to_empty_tuple():
    @click.command()
    def plain():
        pass

    assert plain.aliases == ()


def test_aliases_are_stored_as_tuple():
    cmd = click.Command("remove", aliases=["rm", "del"])
    assert cmd.aliases == ("rm", "del")


def test_string_aliases_rejected():
    with pytest.raises(TypeError):
        click.Command("remove", aliases="rm")


def test_get_command_resolves_alias():
    cli = _make_cli()
    ctx = click.Context(cli)
    assert cli.get_command(ctx, "rm") is cli.commands["remove"]
    assert cli.get_command(ctx, "nope") is None


def test_list_commands_only_canonical_names():
    cli = _make_cli()
    assert cli.list_commands(click.Context(cli)) == ["remove", "status"]


def test_help_lists_aliases_next_to_name():
    result = CliRunner().invoke(_make_cli(), ["--help"])
    assert result.exit_code == 0
    assert "remove (rm, del)" in result.output
    lines = [line.strip() for line in result.output.splitlines()]
    assert any(line.startswith("status") and "Show status." in line for line in lines)
    assert "status (" not in result.output


def test_unknown_command_still_errors():
    result = CliRunner().invoke(_make_cli(), ["rmm", "x"])
    assert result.exit_code == 2
    assert "No such command 'rmm'" in result.output


def test_alias_conflicting_with_existing_command_rejected():
    cli = _make_cli()
    with pytest.raises(ValueError):
        cli.add_command(click.Command("other", aliases=["status"]))


def test_alias_used_by_two_commands_rejected():
    cli = _make_cli()
    with pytest.raises(ValueError):
        cli.add_command(click.Command("erase", aliases=["rm"]))


def test_command_name_conflicting_with_existing_alias_rejected():
    cli = _make_cli()
    with pytest.raises(ValueError):
        cli.add_command(click.Command("rm"))


def test_reregistering_same_command_is_allowed():
    cli = _make_cli()
    cli.add_command(cli.commands["remove"])
    assert cli.get_command(click.Context(cli), "del") is cli.commands["remove"]


def test_alias_on_nested_group():
    @click.group()
    def cli():
        pass

    @cli.group(aliases=["cfg"])
    def config():
        pass

    @config.command("list", aliases=["ls"])
    def list_():
        click.echo("listing")

    result = CliRunner().invoke(cli, ["cfg", "ls"])
    assert result.exit_code == 0, result.output
    assert result.output == "listing\n"


def test_alias_works_in_chain_mode():
    @click.group(chain=True)
    def cli():
        pass

    @cli.command(aliases=["a"])
    def alpha():
        click.echo("alpha")

    @cli.command(aliases=["b"])
    def beta():
        click.echo("beta")

    result = CliRunner().invoke(cli, ["a", "b", "alpha"])
    assert result.exit_code == 0, result.output
    assert result.output == "alpha\nbeta\nalpha\n"
