from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services import location_search


@pytest.mark.parametrize("status,expected", [(200, 200), (302, 502), (503, 502)])
def test_location_lookup(monkeypatch, status, expected):
    connection = Mock()
    monkeypatch.setattr(location_search, "HTTPSConnection", lambda host, timeout: connection)
    response = connection.getresponse.return_value
    response.status = status
    response.read.return_value = b'{"LocationResult":[{"Location":{"Lat_WGS84":51.1,"Lon_WGS84":4.9},"FormattedAddress":"Geel"},{"Location":{}}]}'
    route = f"/api/v1/projects/{uuid4()}/areas/locations"
    client = TestClient(create_app())
    assert client.post(route, json={"query":"x"}).status_code == 422
    connection.request.assert_not_called()
    result = client.post(route, json={"query":"Geel"})
    assert result.status_code == expected
    connection.close.assert_called_once()
    if expected == 200:
        assert result.json()["data"] == [{"center":[4.9,51.1],"label":"Geel","zoom":12}]


def test_walloon_lookup_uses_only_icar_and_skips_bad_extents(monkeypatch):
    connection = Mock()
    factory = Mock(return_value=connection)
    monkeypatch.setattr(location_search, "HTTPSConnection", factory)
    response = connection.getresponse.return_value
    response.status = 200
    response.read.return_value = b'{"candidates":[{"geotag":{"name":"bad","bbox":[5,50,4,50]}},{"geotag":{"name":"Namur","level":1,"bbox":[4.8,50.4,5,50.6]}}]}'
    route = f"/api/v1/projects/{uuid4()}/areas/locations"
    client = TestClient(create_app())
    assert client.post(route, json={"query":"Namur","region":"other"}).status_code == 422
    result = client.post(route, json={"query":"Namur","region":"wallonia"})
    factory.assert_called_once_with("geoservices.wallonie.be", timeout=6)
    assert "scopes=WAL" in connection.request.call_args.args[1]
    assert result.json()["data"] == [{"center":[4.9,50.5],"label":"Namur","zoom":12}]
