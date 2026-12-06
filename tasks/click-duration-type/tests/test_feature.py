from datetime import timedelta

import pytest

import click
from click.testing import CliRunner


def _cli(**type_kwargs):
    @click.command()
    @click.option("--timeout", type=click.Duration(**type_kwargs))
    def cli(timeout):
        click.echo(repr(timeout.total_seconds()) if timeout is not None else "none")

    return cli


@pytest.mark.parametrize(
    ("raw", "seconds"),
    [
        ("90s", 90.0),
        ("15m", 900.0),
        ("2h", 7200.0),
        ("1d", 86400.0),
        ("1w", 604800.0),
        ("250ms", 0.25),
        ("1h30m", 5400.0),
        ("1h 30m 15s", 5415.0),
        ("1.5h", 5400.0),
        ("2D3H", 183600.0),
        ("45", 45.0),
        ("0s", 0.0),
        ("  10m  ", 600.0),
    ],
)
def test_valid_durations(raw, seconds):
    assert click.Duration().convert(raw, None, None) == timedelta(seconds=seconds)


@pytest.mark.parametrize(
    "raw",
    ["", "abc", "10x", "5min", "1h1h", "30m1h", "s", "-5s", "1.h", "h1"],
)
def test_invalid_durations_fail(raw):
    with pytest.raises(click.BadParameter) as exc:
        click.Duration().convert(raw, None, None)
    assert "is not a valid duration" in exc.value.message


def test_timedelta_passes_through():
    value = timedelta(minutes=3)
    assert click.Duration().convert(value, None, None) is value


def test_numeric_value_is_seconds():
    assert click.Duration().convert(12, None, None) == timedelta(seconds=12)


def test_command_line_conversion():
    result = CliRunner().invoke(_cli(), ["--timeout", "1h30m"])
    assert result.exit_code == 0, result.output
    assert result.output == "5400.0\n"


def test_command_line_error_message():
    result = CliRunner().invoke(_cli(), ["--timeout", "soon"])
    assert result.exit_code == 2
    assert "Invalid value for '--timeout'" in result.output
    assert "'soon' is not a valid duration." in result.output


def test_default_string_is_converted():
    @click.command()
    @click.option("--every", type=click.Duration(), default="5m")
    def cli(every):
        click.echo(repr(every))

    result = CliRunner().invoke(cli, [])
    assert result.output == repr(timedelta(minutes=5)) + "\n"


def test_min_bound():
    result = CliRunner().invoke(_cli(min=timedelta(seconds=10)), ["--timeout", "5s"])
    assert result.exit_code == 2
    assert "shorter than the minimum" in result.output

    result = CliRunner().invoke(_cli(min=timedelta(seconds=10)), ["--timeout", "10s"])
    assert result.exit_code == 0
    assert result.output == "10.0\n"


def test_max_bound():
    result = CliRunner().invoke(_cli(max=timedelta(hours=1)), ["--timeout", "2h"])
    assert result.exit_code == 2
    assert "longer than the maximum" in result.output

    result = CliRunner().invoke(_cli(max=timedelta(hours=1)), ["--timeout", "60m"])
    assert result.exit_code == 0


def test_metavar_in_help():
    result = CliRunner().invoke(_cli(), ["--help"])
    assert "--timeout DURATION" in result.output


def test_name_and_info_dict():
    dur = click.Duration(min=timedelta(seconds=1))
    assert dur.name == "duration"
    info = dur.to_info_dict()
    assert info["param_type"] == "Duration"
    assert info["name"] == "duration"
    assert info["min"] == timedelta(seconds=1)
    assert info["max"] is None


def test_envvar_value_is_converted(monkeypatch):
    @click.command()
    @click.option("--ttl", type=click.Duration(), envvar="APP_TTL")
    def cli(ttl):
        click.echo(ttl.total_seconds())

    result = CliRunner().invoke(cli, [], env={"APP_TTL": "2m"})
    assert result.output == "120.0\n"
