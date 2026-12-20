import pytest

from relmon.config import Config, load_config


def test_default_config_is_valid_and_polite():
    cfg = load_config("config/default.yaml")
    assert 1 <= len(cfg.endpoints) <= 8 and cfg.samples_per_run == 1
    assert all(e.url.startswith("https://") for e in cfg.endpoints)
    assert {f.kind for f in cfg.feeds} <= {"statuspage", "rss"}


def test_simulation_config_matches_simulator():
    from relmon.simulate import TARGETS

    assert {e.name for e in load_config("config/simulation.yaml").endpoints} == set(TARGETS)


@pytest.mark.parametrize("bad", [
    {"endpoints": [{"name": "a", "url": "x", "upstream": "missing"}]},
    {"endpoints": [{"name": "a", "url": "x"}, {"name": "a", "url": "y"}]},
    {"endpoints": [{"name": "a", "url": "x", "assertions": [{"bogus": 1}]}]},
    {"endpoints": [], "feeds": [{"name": "f", "url": "x", "kind": "atom"}]},
])
def test_invalid_configs_rejected(bad):
    with pytest.raises((ValueError, TypeError)):
        Config.from_dict(bad)
