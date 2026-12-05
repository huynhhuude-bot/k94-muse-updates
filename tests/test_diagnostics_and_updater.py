import socket

import pytest

from hhd_core.diagnostics import collect_system_diagnostics
from hhd_core.updater import validate_public_download_url


def test_system_diagnostics_shape():
    result = collect_system_diagnostics()
    assert result["ok"] is True
    assert "checks" in result
    assert "storage" in result


def test_updater_rejects_unapproved_host(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [(socket.AF_INET, 0, 0, "", ("93.184.216.34", 443))])
    with pytest.raises(Exception):
        validate_public_download_url("https://example.com/update.k94patch")
