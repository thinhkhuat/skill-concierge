"""What the engine's store client says when the store refuses a request.

The store explains every refusal in its response body. The client raised the bare HTTP
status instead, so the commonest refusal (a query vector of the wrong size, which is what a
search hits after an embedder swap and before the rebuild) read as "HTTP Error 400: Bad
Request". These run against the suite's real ephemeral owner.
"""
import os
import urllib.error

import pytest

from skill_search import server

DIM = 4


@pytest.fixture
def collection():
    name = f"store_error_test_{os.getpid()}"
    server._qdrant.create_collection(name, DIM)
    yield name
    server._qdrant.delete_collection(name)


def test_a_wrong_size_query_vector_says_so(collection):
    with pytest.raises(urllib.error.HTTPError) as refused:
        server._qdrant.query_groups(collection, [0.1] * (DIM - 1), group_by="name", limit=3)

    assert refused.value.code == 400
    assert f"expected dim: {DIM}, got {DIM - 1}" in str(refused.value)


def test_a_missing_collection_is_still_a_plain_absence():
    """The reason is added to the message only; callers that branch on the status keep working."""
    assert server._qdrant.collection_info(f"no_such_collection_{os.getpid()}") is None
