import pytest

import click
from click.testing import CliRunner


def _make_cli():
    @click.command()
    @click.option("--host", help="Server host.", help_group="Connection")
    @click.option("--verbose", is_flag=True, help="Chatty output.")
    @click.option("--port", type=int, help="Server port.", help_group="Connection")
    @click.option("--user", help="Login name.", help_group="Authentication")
    @click.option("--token", help="Secret.", help_group="Authentication", hidden=True)
    @click.option("--secret-mode", help="Hidden group.", help_group="Hidden", hidden=True)
    def cli(host, verbose, port, user, token, secret_mode):
        pass

    return cli


def _sections(output):
    """Map section heading -> list of option lines below it."""
    sections = {}
    current = None
    for line in output.splitlines():
        if line and not line.startswith(" ") and line.endswith(":"):
            current = line[:-1]
            sections[current] = []
        elif current is not None and line.strip():
            sections[current].append(line.strip())
    return sections


def test_help_group_defaults_to_none():
    assert click.Option(["--x"]).help_group is None


def test_empty_help_group_rejected():
    with pytest.raises(ValueError):
        click.Option(["--x"], help_group="  ")


def test_grouped_options_get_their_own_sections():
    result = CliRunner().invoke(_make_cli(), ["--help"])
    assert result.exit_code == 0
    sections = _sections(result.output)
    assert "Connection" in sections
    assert "Authentication" in sections
    assert any(line.startswith("--host") for line in sections["Connection"])
    assert any(line.startswith("--port") for line in sections["Connection"])
    assert any(line.startswith("--user") for line in sections["Authentication"])


def test_ungrouped_options_stay_in_options_section():
    sections = _sections(CliRunner().invoke(_make_cli(), ["--help"]).output)
    options = sections["Options"]
    assert any(line.startswith("--verbose") for line in options)
    assert any(line.startswith("--help") for line in options)
    assert not any(line.startswith("--host") for line in options)
    assert not any(line.startswith("--user") for line in options)


def test_section_order_default_first_then_first_use():
    output = CliRunner().invoke(_make_cli(), ["--help"]).output
    headings = [h for h in _sections(output) if not h.startswith("Usage")]
    assert headings == ["Options", "Connection", "Authentication"]


def test_options_keep_declaration_order_within_group():
    sections = _sections(CliRunner().invoke(_make_cli(), ["--help"]).output)
    conn = sections["Connection"]
    assert conn[0].startswith("--host")
    assert conn[1].startswith("--port")


def test_hidden_options_excluded_and_empty_group_omitted():
    output = CliRunner().invoke(_make_cli(), ["--help"]).output
    assert "--token" not in output
    assert "Hidden:" not in output


def test_no_default_section_when_everything_grouped():
    @click.command(add_help_option=False)
    @click.option("--a", help_group="Alpha")
    def cli(a):
        pass

    output = CliRunner().invoke(cli, []).output
    ctx = click.Context(cli)
    text = cli.get_help(ctx)
    assert "Options:" not in text
    assert "Alpha:" in text
    assert output == ""


def test_parsing_unaffected():
    @click.command()
    @click.option("--host", help_group="Connection")
    def cli(host):
        click.echo(host)

    result = CliRunner().invoke(cli, ["--host", "example.org"])
    assert result.output == "example.org\n"


def test_groups_on_group_command_before_commands_section():
    @click.group()
    @click.option("--profile", help_group="Config")
    def cli(profile):
        pass

    @cli.command()
    def run():
        pass

    output = CliRunner().invoke(cli, ["--help"]).output
    headings = [h for h in _sections(output) if not h.startswith("Usage")]
    assert headings == ["Options", "Config", "Commands"]
