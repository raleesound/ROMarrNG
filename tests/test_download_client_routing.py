"""Download clients can be scoped to platforms so two of one protocol differ."""

from __future__ import annotations

from romarr.downloaders import pick_client


class Client:
    def __init__(self, name, *, protocol="torrent", configured=True, platforms=()):
        self.name = name
        self.protocol = protocol
        self.configured = configured
        self.platforms = platforms


def test_a_platform_scoped_client_is_preferred_over_a_generic_one():
    generic = Client("generic")
    switch = Client("switch", platforms=("switch",))

    assert pick_client("torrent", [generic, switch],
                       platform_slug="switch") is switch
    assert pick_client("torrent", [generic, switch],
                       platform_slug="ps2") is generic


def test_no_platform_context_keeps_first_configured_behaviour():
    first = Client("first", platforms=("switch",))
    second = Client("second")

    assert pick_client("torrent", [first, second]) is first


def test_platform_scoping_respects_protocol_and_enabled_state():
    disabled = Client("off", platforms=("switch",), configured=False)
    usenet = Client("usenet", protocol="usenet", platforms=("switch",))

    assert pick_client("torrent", [disabled, usenet],
                       platform_slug="switch") is None
