"""Third-party images of the public instance are pinned (Gemini review 2026-12-02, P2).

The CT 103 ran ``cloudflare/cloudflared:latest@sha256:...``: the digest held the
image, but the moving ``latest`` tag said nothing of the release. Every image pulled
from a registry carries a tag that is not ``latest`` and a digest; the two images
built from this repository (api, frontend) carry the release tag instead.
"""

import re
from pathlib import Path

COMPOSE_PUBLIC = Path(__file__).resolve().parents[2] / "docker-compose.public.yml"
IMAGE_LINE = re.compile(r"^\s+image:\s*(\S+)\s*$", re.MULTILINE)
PINNED = re.compile(r"^[a-z0-9./_-]+:(?P<tag>[A-Za-z0-9._-]+)@sha256:[0-9a-f]{64}$")


def _images() -> list[str]:
    return IMAGE_LINE.findall(COMPOSE_PUBLIC.read_text(encoding="utf-8"))


def test_registry_images_carry_a_tag_other_than_latest_and_a_digest():
    registry = [i for i in _images() if not i.startswith("datacommune-public-")]
    assert len(registry) >= 4, registry
    for image in registry:
        match = PINNED.match(image)
        assert match, f"not pinned by tag and digest: {image}"
        assert match["tag"] != "latest", f"moving tag: {image}"


def test_cloudflared_is_the_release_running_on_ct_103():
    (cloudflared,) = [i for i in _images() if i.startswith("cloudflare/cloudflared")]
    assert cloudflared == (
        "cloudflare/cloudflared:2026.6.1"
        "@sha256:6d91c121b803126f7a5344005d17a9324788fc09d305b6e2560ec6040a7ae283"
    )
