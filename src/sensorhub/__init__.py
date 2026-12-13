"""SensorHub: IoT event broker with a rule engine and reliable webhook delivery."""

import os
from importlib.metadata import PackageNotFoundError, version

try:
    _pkg_version = version("sensorhub")
except PackageNotFoundError:  # pragma: no cover - running from a source checkout
    _pkg_version = "0.0.0"

# The container build injects the release tag / git SHA here.
__version__ = os.environ.get("SENSORHUB_VERSION") or _pkg_version
