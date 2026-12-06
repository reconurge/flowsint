from unittest.mock import MagicMock

import pytest

from flowsint_core.core.graph.connection import Neo4jConnection


def connection_to(version):
    connection = object.__new__(Neo4jConnection)
    connection._driver = MagicMock()
    session = connection._driver.session.return_value.__enter__.return_value
    session.run.return_value.single.return_value = {"version": version}
    session.run.return_value.data.return_value = []
    return connection


@pytest.mark.parametrize("version", ["5.12.0", "5.25.1", "4.4.30"])
def test_older_servers_are_refused_with_upgrade_hint(version):
    with pytest.raises(
        RuntimeError, match=f"5.26 or later, but the server runs {version}"
    ):
        connection_to(version).query("RETURN 1")


@pytest.mark.parametrize("version", ["5.26.0", "5.26.33", "2025.12.1"])
def test_supported_servers_are_checked_once(version):
    connection = connection_to(version)

    connection.query("RETURN 1")
    connection.execute_write("RETURN 1")

    queries = [
        c.args[0]
        for c in connection._driver.session.return_value.__enter__.return_value.run.call_args_list
    ]
    assert sum("dbms.components" in q for q in queries) == 1
