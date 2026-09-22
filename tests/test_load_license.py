import pytest
from nl5py import load_license


def test_load_license_requires_path_or_env(monkeypatch):
    monkeypatch.delenv("NL5_LICENSE_PATH", raising=False)
    with pytest.raises(ValueError):
        load_license()


def test_load_license_uses_env_var(monkeypatch):
    monkeypatch.setenv("NL5_LICENSE_PATH", "does_not_exist.nll")
    with pytest.raises(Exception):
        load_license()
