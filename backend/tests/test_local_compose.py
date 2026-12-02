"""Local infrastructure must not expose development credentials to the LAN."""

from pathlib import Path

import yaml


def test_local_services_are_loopback_only_and_project_scoped():
    root = Path(__file__).resolve().parents[2]
    config = yaml.safe_load((root / "docker-compose.dev.yml").read_text())
    for service in config["services"].values():
        assert "container_name" not in service
        assert all(port.startswith("127.0.0.1:") for port in service["ports"])
        assert "healthcheck" in service
    assert config["services"]["redis"]["profiles"] == ["cache"]
    assert "profiles" not in config["services"]["postgres"]
    assert "-d p_insight" in config["services"]["postgres"]["healthcheck"]["test"][1]
