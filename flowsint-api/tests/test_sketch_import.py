"""Importing writes to the graph, so it needs the same right as any other edit."""

import json
from unittest.mock import MagicMock

import pytest

from app.api.routes import sketches as sketches_route
from flowsint_core.core.types import Role
from tests.test_enrichers import _seed_user


@pytest.fixture
def import_service(monkeypatch):
    """Stub out Neo4j; the returned mock records whether an import ran."""
    service = MagicMock()
    service.execute_import.return_value = MagicMock(
        status="completed", nodes_created=0, nodes_skipped=0, errors=[]
    )
    monkeypatch.setattr(sketches_route, "create_graph_service", lambda **kw: None)
    monkeypatch.setattr(
        sketches_route, "create_type_registry_service", lambda db: MagicMock()
    )
    monkeypatch.setattr(sketches_route, "create_import_service", lambda g: service)
    return service


def _import(client, db_session, roles):
    headers, sketch_id = _seed_user(db_session, roles)
    return client.post(
        f"/api/sketches/{sketch_id}/import/execute",
        data={"entity_mappings_json": json.dumps({"nodes": [], "edges": []})},
        headers=headers,
    )


def test_viewer_cannot_import(client, db_session, import_service):
    res = _import(client, db_session, (Role.VIEWER,))

    assert res.status_code == 403
    import_service.execute_import.assert_not_called()


def test_editor_can_import(client, db_session, import_service):
    res = _import(client, db_session, (Role.EDITOR,))

    assert res.status_code == 200
    import_service.execute_import.assert_called_once()
