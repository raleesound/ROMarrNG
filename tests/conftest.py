"""Unit tests never start unattended work or contact real account services."""
import network_guard  # installed for the entire process, including collection
import pytest


@pytest.fixture(autouse=True)
def no_popular_seed(monkeypatch, tmp_path):
    # An image may bake a popularity seed into the package; tests that want one
    # name it, so every other test sees the catalog's own Popular order.
    import romarr.popular_seed
    monkeypatch.delenv("ROMARR_POPULAR_SEED", raising=False)
    monkeypatch.setattr(romarr.popular_seed, "BUNDLED_SEED", tmp_path / "no-seed.json")


@pytest.fixture(autouse=True)
def isolated_runtime(monkeypatch):
    from romarr.app import ROMarr
    original_init = ROMarr.__init__
    services = []

    def initialise(self, *args, **kwargs):
        kwargs.setdefault("start_background", False)
        original_init(self, *args, **kwargs)
        services.append(self)

    monkeypatch.setattr(ROMarr, "__init__", initialise)
    yield
    for service in reversed(services):
        service.close()
