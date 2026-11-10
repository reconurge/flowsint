from unittest.mock import MagicMock

import pytest

from flowsint_core.core.graph.repository import Neo4jGraphRepository

HOSTILE = "label with `backtick`, {brace} and (paren)"


def sent(connection):
    calls = [*connection.query.call_args_list, *connection.execute_write.call_args_list]
    pairs = [c.args for c in calls]
    for c in connection.execute_batch.call_args_list:
        pairs.extend(c.args[0])
    return pairs


WRITES = {
    "create_node": lambda r: r.create_node(
        {"nodeType": HOSTILE, "nodeLabel": "a"}, "s1"
    ),
    "create_relationship": lambda r: r.create_relationship(
        {
            "from_type": HOSTILE,
            "from_label": "a",
            "to_type": HOSTILE,
            "to_label": "b",
            "rel_label": HOSTILE,
        },
        "s1",
    ),
    "batch_create_edges": lambda r: r.batch_create_edges_by_element_id(
        [{"from_element_id": "1", "to_element_id": "2", "rel_label": HOSTILE}], "s1"
    ),
    "update_relationship": lambda r: r.update_relationship(
        "1", {"label": HOSTILE}, "s1"
    ),
    "create_relationship_by_element_id": lambda r: r.create_relationship_by_element_id(
        "1", "2", HOSTILE, "s1"
    ),
    "merge_nodes": lambda r: r.merge_nodes(["1", "2"], {"type": HOSTILE}, None, "s1"),
}


@pytest.mark.parametrize("write", WRITES.values(), ids=WRITES.keys())
def test_client_labels_travel_as_parameters_not_query_text(write):
    connection = MagicMock()
    connection.query.return_value = [{"id": "x", "newElementId": "x", "rel": {}}]

    write(Neo4jGraphRepository(neo4j_connection=connection))

    pairs = sent(connection)
    assert pairs
    assert all(HOSTILE not in query for query, _ in pairs)
    assert any(HOSTILE in params.values() for _, params in pairs)


def test_batch_edge_with_null_label_defaults_to_related_to():
    connection = MagicMock()

    Neo4jGraphRepository(neo4j_connection=connection).batch_create_edges_by_element_id(
        [{"from_element_id": "1", "to_element_id": "2", "rel_label": None}], "s1"
    )

    [(_, params)] = connection.execute_batch.call_args.args[0]
    assert params["rel_type_0"] == "RELATED_TO"
