from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True, scope="session")
def tags_caches_out_of_the_real_home(tmp_path_factory):
    """The repo map keeps its tags caches in ~/.loom/caches; keep the tests' out of it"""
    with patch("loom.repomap.TAGS_CACHES", tmp_path_factory.mktemp("tags-caches")):
        yield
