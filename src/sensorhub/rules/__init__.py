"""Rule engine: a tiny, safe condition language and message templates.

Condition examples::

    temperature > 30
    temperature > 30 and humidity < 20
    door == "open" or (motion and not armed)
    battery.level <= 15

Semantics:
* field names refer to keys of the event payload; dots walk nested objects;
* a comparison that involves a missing field is always false;
* ordering comparisons (<, >, ...) only work between two numbers or two strings,
  any other combination is false; ``==`` / ``!=`` compare type and value;
* a bare field is true if it exists and is truthy.

No ``eval`` is used anywhere: the input is tokenised and parsed into an AST.
"""

from sensorhub.rules.engine import (
    RuleSyntaxError,
    compile_condition,
    evaluate,
    render_template,
)

__all__ = ["RuleSyntaxError", "compile_condition", "evaluate", "render_template"]
