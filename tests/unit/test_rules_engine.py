import pytest

from sensorhub.rules import RuleSyntaxError, compile_condition, evaluate, render_template
from sensorhub.rules.engine import And, Compare, Field, Literal, Not, Or

PAYLOAD = {
    "temperature": 31.5,
    "humidity": 20,
    "door": "open",
    "armed": False,
    "motion": True,
    "battery": {"level": 12, "charging": False},
    "note": None,
}


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ("temperature > 30", True),
        ("temperature > 31.5", False),
        ("temperature >= 31.5", True),
        ("humidity < 20", False),
        ("humidity <= 20", True),
        ("humidity == 20", True),
        ("humidity == 20.0", True),  # int and float compare as numbers
        ("humidity != 21", True),
        ('door == "open"', True),
        ("door == 'open'", True),
        ('door != "open"', False),
        ("temperature > 30 and humidity < 25", True),
        ("temperature > 30 AND humidity > 25", False),  # keywords are case-insensitive
        ("temperature > 40 or humidity < 25", True),
        ("not armed", True),
        ("motion and not armed", True),
        ("not (temperature > 30)", False),
        ('(temperature > 40 or door == "open") and motion', True),
        ("battery.level <= 15", True),
        ("battery.charging == false", True),
        ("motion", True),
        ("armed", False),
        ("temperature > -5", True),
        ("note == null", True),
        ("true", True),
        ("false or false or true", True),
    ],
)
def test_evaluate(condition: str, expected: bool) -> None:
    assert evaluate(condition, PAYLOAD) is expected


@pytest.mark.parametrize(
    "condition",
    [
        "missing > 1",
        "missing < 1",
        "missing == 1",
        "missing != 1",  # a missing field never satisfies a comparison
        "missing",
        "battery.missing > 0",
        "door.inner == 1",  # walking into a non-object
    ],
)
def test_missing_fields_are_false(condition: str) -> None:
    assert evaluate(condition, PAYLOAD) is False


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ('temperature > "30"', False),  # number vs string ordering: false, not an error
        ("door > 1", False),
        ("motion == 1", False),  # bool is not a number
        ("motion > 0", False),
        ('humidity != "20"', True),  # different types are never equal
        ('door < "z"', True),  # string ordering works
    ],
)
def test_type_mismatches_do_not_raise(condition: str, expected: bool) -> None:
    assert evaluate(condition, PAYLOAD) is expected


def test_precedence_and_binds_tighter_than_or() -> None:
    assert compile_condition("a or b and c") == Or(Field(("a",)), And(Field(("b",)), Field(("c",))))
    assert compile_condition("not a and b") == And(Not(Field(("a",))), Field(("b",)))


def test_literals_are_parsed() -> None:
    assert compile_condition("x == 1.5") == Compare("==", Field(("x",)), Literal(1.5))
    assert compile_condition('x == "a \\"b\\""') == Compare("==", Field(("x",)), Literal('a "b"'))


@pytest.mark.parametrize(
    ("condition", "fragment"),
    [
        ("", "empty"),
        ("temperature >", "unexpected end"),
        ("temperature > 30 and", "unexpected end"),
        ("(temperature > 30", "missing ')'"),
        ("temperature > 30)", "unexpected ')'"),
        ("temperature = 30", "unexpected character '='"),
        ("temperature > 30 humidity", "unexpected 'humidity'"),
        ("__import__('os')", "unexpected '('"),
        ("a > 1 > 2", "unexpected '>'"),
        ("x" * 501, "longer than"),
        ("(" * 25 + "a" + ")" * 25, "nested"),
    ],
)
def test_syntax_errors(condition: str, fragment: str) -> None:
    with pytest.raises(RuleSyntaxError) as exc:
        compile_condition(condition)
    assert fragment in str(exc.value)


def test_template_rendering() -> None:
    context = {**PAYLOAD, "device": {"name": "greenhouse-1"}}
    message = render_template(
        "{{device.name}}: {{ temperature }}°C, door {{door}}, armed={{ armed }}, "
        "battery {{ battery.level }}%, x={{ nope }}, note={{ note }}",
        context,
    )
    assert message == ("greenhouse-1: 31.5°C, door open, armed=false, battery 12%, x=n/a, note=n/a")


def test_template_without_placeholders_is_unchanged() -> None:
    assert render_template("plain {text} }}", {}) == "plain {text} }}"
