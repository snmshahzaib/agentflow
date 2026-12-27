"""The production overlay must publish nothing but Caddy.

Compose *concatenates* `ports` lists across files rather than replacing them, so
the base file's development mappings survive into production unless the overlay
resets them with `!override`. That reset is a security property, not a tidiness
one: without it Postgres and Redis are published, and a Docker published port is
a DNAT rule that a host firewall filtering INPUT does not close. The reset was
added in `b21a0d9` and nothing guarded it until this test, so removing it would
have been silent.

Asserted against the compose files themselves rather than against
`docker compose config`, so the test runs wherever pytest does and does not
depend on a Docker daemon being available to CI.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "docker-compose.yml"
OVERLAY = ROOT / "deploy" / "docker-compose.prod.yml"

#: What Caddy is expected to publish, and the only thing anything may publish.
CADDY_PORTS = {"80:80", "443:443", "443:443/udp"}


#: Matches a service header at the top level of `services:` — two spaces, a
#: name, a colon. Used to attribute a tagged `ports:` line to its service.
_SERVICE = re.compile(r"^  ([A-Za-z0-9_.-]+):\s*$")

#: Compose's merge tags. `ports: !override []` and `ports: []` both parse to an
#: empty list, so the tag has to be read from the text to tell "deliberately
#: reset" from "empty".
_RESET_PORTS = re.compile(r"^    ports:\s*!(?:override|reset)\b")

#: The same tags, stripped before parsing. yaml.safe_load rejects unknown tags,
#: and a custom loader would mean yaml.load, which is the thing not to reach for
#: in a repository that lints for it.
_TAG = re.compile(r"!(?:override|reset)\s*")


def _services(path: Path) -> dict[str, dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(_TAG.sub("", text))
    services = (data or {}).get("services") or {}
    assert services, f"no services parsed from {path.name} -- refusing to pass vacuously"
    return services


def _ports_reset(path: Path) -> set[str]:
    """Services whose `ports:` carries a reset tag, read from the raw text."""
    reset: set[str] = set()
    current: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        header = _SERVICE.match(line)
        if header:
            current = header.group(1)
        elif current and _RESET_PORTS.match(line):
            reset.add(current)
    return reset


@pytest.fixture(scope="module")
def base() -> dict[str, dict[str, Any]]:
    return _services(BASE)


@pytest.fixture(scope="module")
def overlay() -> dict[str, dict[str, Any]]:
    return _services(OVERLAY)


@pytest.fixture(scope="module")
def reset_in_overlay() -> set[str]:
    return _ports_reset(OVERLAY)


class TestProductionPublishesOnlyCaddy:
    def test_every_service_the_base_file_publishes_is_reset_in_the_overlay(
        self,
        base: dict[str, dict[str, Any]],
        overlay: dict[str, dict[str, Any]],
        reset_in_overlay: set[str],
    ) -> None:
        """The check that catches a *new* publisher added to the base file.

        Listing the services here instead would pass while a freshly published
        service went unreset, which is the regression that actually matters.
        """
        publishes = {name for name, spec in base.items() if spec.get("ports")}
        assert publishes, "the base file publishes nothing -- this test would prove nothing"

        unreset = [
            name
            for name in sorted(publishes)
            if name not in reset_in_overlay or overlay.get(name, {}).get("ports")
        ]

        assert not unreset, (
            f"{unreset} publish host ports in docker-compose.yml and are not reset in "
            "the production overlay. Compose concatenates ports lists, so these would "
            "be published in production. Add `ports: !override []` for each."
        )

    def test_caddy_publishes_exactly_the_public_listener_ports(
        self, overlay: dict[str, dict[str, Any]]
    ) -> None:
        caddy = overlay.get("caddy")
        assert caddy is not None, "the production overlay no longer defines caddy"
        declared = {str(p) for p in (caddy.get("ports") or [])}
        assert declared == CADDY_PORTS, (
            f"caddy publishes {sorted(declared)}, expected {sorted(CADDY_PORTS)}"
        )

    def test_no_service_other_than_caddy_declares_published_ports(
        self, overlay: dict[str, dict[str, Any]], reset_in_overlay: set[str]
    ) -> None:
        offenders = {
            name: spec["ports"]
            for name, spec in overlay.items()
            if name != "caddy" and spec.get("ports") and name not in reset_in_overlay
        }
        assert not offenders, f"these publish host ports in production: {offenders}"
