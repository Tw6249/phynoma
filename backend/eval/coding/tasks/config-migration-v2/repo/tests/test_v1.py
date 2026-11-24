from cfgkit import validate_v1


def test_v1_valid():
    cfg = {"schema_version": 1, "service_name": "demo", "db_url": "sqlite:///demo.db"}
    assert validate_v1(cfg)["service_name"] == "demo"
