"""Regression tests for the EMHASS Compose pin, persistent data volume, and auth wiring."""

from __future__ import annotations

import unittest
from pathlib import Path

from ruamel.yaml import YAML


REPO_ROOT = Path(__file__).resolve().parents[2]


class EmhassComposeTests(unittest.TestCase):
    def setUp(self) -> None:
        with (REPO_ROOT / "docker-compose.yml").open(encoding="utf-8") as stream:
            self.compose = YAML(typ="safe").load(stream)
        self.emhass = self.compose["services"]["emhass"]

    def test_emhass_image_is_pinned_release_version_without_digest(self) -> None:
        image = self.emhass["image"]
        self.assertEqual(image, "ghcr.io/davidusb-geek/emhass:v0.21.0")
        self.assertNotIn(":latest", image)
        self.assertNotIn("@sha256:", image)

    def test_emhass_persists_private_data_volume_and_keeps_csv_mounts(self) -> None:
        volumes = self.emhass.get("volumes", [])
        self.assertIn("emhass-data:/data", volumes)
        self.assertIn(
            "./emhass/share/data_load_cost_forecast.csv:/data/data_load_cost_forecast.csv",
            volumes,
        )
        self.assertIn(
            "./emhass/share/data_prod_price_forecast.csv:/data/data_prod_price_forecast.csv",
            volumes,
        )
        self.assertIn(
            "./emhass/secrets_emhass.yaml:/app/secrets_emhass.yaml:ro",
            volumes,
        )
        self.assertIn("emhass-data", self.compose.get("volumes", {}))

    def test_emhass_healthcheck_uses_unauthenticated_login_endpoint(self) -> None:
        hc = self.emhass["healthcheck"]["test"]
        self.assertIsInstance(hc, list)
        self.assertIn("http://127.0.0.1:5000/login", " ".join(hc))

    def test_ha_emhass_publish_rest_command_sends_authorization_secret(self) -> None:
        text = (REPO_ROOT / "home-assistant" / "ha_emhass.yaml").read_text(encoding="utf-8")
        self.assertIn("authorization: !secret emhass_api_auth_header", text)


if __name__ == "__main__":
    unittest.main()
