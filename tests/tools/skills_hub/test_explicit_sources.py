"""Registry discovery requires source selection even with a stale or missing index."""
from unittest.mock import Mock

import pytest

from hermes_cli.skills_hub import _resolve_short_name, _resolve_source_meta_and_bundle
from tools.skills_hub_clawhub import ClawHubSource
from tools.skills_hub_official import HermesIndexSource
from tools.skills_hub_skillssh import SkillsShSource
from tools.skills_hub_search import parallel_search_sources


def test_short_name_and_generic_fetch_do_not_probe_registries():
    adapters = [SkillsShSource(Mock()), ClawHubSource()]
    for adapter in adapters:
        adapter.search = Mock(return_value=[])
        adapter.inspect = Mock(return_value=None)
        adapter.fetch = Mock(return_value=None)
    assert not _resolve_short_name("demo", adapters, Mock())
    _resolve_source_meta_and_bundle("org/repo/demo", adapters)
    for adapter in adapters:
        adapter.search.assert_not_called()
        adapter.inspect.assert_not_called()
        adapter.fetch.assert_not_called()
    for adapter, identifier in zip(adapters, ("skills-sh/org/repo/demo", "clawhub/demo")):
        _resolve_source_meta_and_bundle(identifier, adapters)
        adapter.fetch.assert_called_once_with(identifier)


def source(name):
    adapter = Mock()
    adapter.source_id.return_value = name
    adapter.search.return_value = []
    return adapter


@pytest.mark.parametrize("query", ["", "demo"])
@pytest.mark.parametrize("available", [False, True])
def test_default_discovery_never_calls_explicit_sources(query, available):
    index = source("hermes-index")
    index.is_available = available
    registries = [source("skills-sh"), source("clawhub")]
    parallel_search_sources([index, *registries], query=query)
    for registry in registries:
        registry.search.assert_not_called()


@pytest.mark.parametrize("name", ["skills-sh", "clawhub"])
def test_named_source_is_still_searchable(name):
    registry = source(name)
    parallel_search_sources([registry], query="demo", source_filter=name)
    registry.search.assert_called_once()


@pytest.mark.parametrize("query", ["", "demo"])
def test_cached_index_filters_before_ranking_and_limit(query):
    index = HermesIndexSource(auth=Mock())
    index._loaded = True
    index._index = {"skills": [
        {"name": "demo", "identifier": "old", "source": "skills.sh"},
        {"name": "demo", "identifier": "clawhub/demo", "source": "github"},
        {"name": "demo", "identifier": "skills-sh/a/b/demo", "source": "github"},
        {"name": "demo", "identifier": "a/b/demo", "source": "github"},
    ]}
    assert [m.identifier for m in index.search(query, limit=1)] == ["a/b/demo"]
    assert index.inspect("demo") is None
    assert index.inspect("clawhub/demo").identifier == "clawhub/demo"
