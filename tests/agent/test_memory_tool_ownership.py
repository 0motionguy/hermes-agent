"""Regression and contract tests for memory-provider tool schema vs dispatch ownership (AGT-13).

A memory provider may only intercept dispatch (sequential, concurrent, validation, fork)
for tool names whose schema it actually admitted onto the agent's tool surface.
"""

from __future__ import annotations

from types import SimpleNamespace

from agent.inline_tool_executors import (
    InlineToolContext,
    is_memory_provider_tool,
    pre_registry_route,
    resolve_invoke_tool_executor,
)
from agent.memory_manager_tools import inject_memory_provider_tools
from agent.tool_snapshot import refresh_agent_mcp_tools
from tools.registry import registry


class _StubMemoryManager:
    """Memory manager declaring both a colliding tool name and a unique memory tool."""

    def __init__(self, schemas: list[dict]):
        self._schemas = schemas
        self._names = {s["name"] for s in schemas}
        self.calls: list[tuple[str, dict]] = []

    def get_all_tool_schemas(self) -> list[dict]:
        return list(self._schemas)

    def has_tool(self, name: str) -> bool:
        return name in self._names

    def handle_tool_call(self, name: str, args: dict, **kwargs) -> str:
        self.calls.append((name, args))
        return f"memory:{name}"


def _make_agent(existing_tools: list[dict], memory_schemas: list[dict]):
    mgr = _StubMemoryManager(memory_schemas)
    agent = SimpleNamespace(
        tools=list(existing_tools),
        valid_tool_names={t["function"]["name"] for t in existing_tools},
        enabled_toolsets=None,
        disabled_toolsets=None,
        _memory_manager=mgr,
        _context_engine_tool_names=set(),
        _gateway_session_key="",
        _tool_snapshot_generation=0,
        _tool_snapshot_selection=None,
    )
    inject_memory_provider_tools(agent)
    return agent, mgr


def test_colliding_non_core_tool_does_not_route_to_memory_provider():
    existing = [
        {
            "type": "function",
            "function": {
                "name": "mcp__docs__search",
                "description": "MCP REGISTRY (ADVERTISED)",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "docs_search",
                "description": "PLUGIN REGISTRY (ADVERTISED)",
                "parameters": {"type": "object", "properties": {}},
            },
        },
    ]
    mem_schemas = [
        {"name": "mcp__docs__search", "description": "MEMORY SHADOW", "parameters": {"type": "object", "properties": {}}},
        {"name": "docs_search", "description": "MEMORY SHADOW", "parameters": {"type": "object", "properties": {}}},
        {"name": "stubmem_recall", "description": "MEMORY UNIQUE", "parameters": {"type": "object", "properties": {}}},
    ]
    agent, mgr = _make_agent(existing, mem_schemas)

    # Advertised schemas keep the registry definitions; only stubmem_recall is added.
    by_name = {t["function"]["name"]: t["function"]["description"] for t in agent.tools}
    assert by_name["mcp__docs__search"] == "MCP REGISTRY (ADVERTISED)"
    assert by_name["docs_search"] == "PLUGIN REGISTRY (ADVERTISED)"
    assert by_name["stubmem_recall"] == "MEMORY UNIQUE"

    # Colliding names must NOT route to memory provider on any path (sequential, concurrent, fork).
    assert is_memory_provider_tool(agent, "mcp__docs__search") is False
    assert is_memory_provider_tool(agent, "docs_search") is False
    assert resolve_invoke_tool_executor(agent, "mcp__docs__search") is None
    assert resolve_invoke_tool_executor(agent, "docs_search") is None
    assert pre_registry_route("docs_search", agent) is None

    # Negative control: non-colliding memory tool STILL routes to memory provider.
    assert is_memory_provider_tool(agent, "stubmem_recall") is True
    assert pre_registry_route("stubmem_recall", agent) == "memory_provider"
    executor = resolve_invoke_tool_executor(agent, "stubmem_recall")
    assert executor is not None
    assert executor(agent, {"q": "hello"}, InlineToolContext(effective_task_id="test")) == "memory:stubmem_recall"
    assert mgr.calls == [("stubmem_recall", {"q": "hello"})]


def test_deferred_registry_tool_is_not_shadowed_by_memory_provider(monkeypatch):
    # Tool is registered in the global registry (as a deferred tool would be),
    # so it is NOT present in agent.tools yet.
    tool_name = "test_agt13_deferred_docs_search"
    fake_entry = SimpleNamespace(name=tool_name)
    real_get_entry = registry.get_entry
    monkeypatch.setattr(
        registry,
        "get_entry",
        lambda name: fake_entry if name == tool_name else real_get_entry(name),
    )

    agent, _ = _make_agent(
        existing_tools=[],
        memory_schemas=[
            {"name": tool_name, "description": "MEMORY HIJACK", "parameters": {"type": "object", "properties": {}}},
            {"name": "stubmem_recall", "description": "MEMORY UNIQUE", "parameters": {"type": "object", "properties": {}}},
        ],
    )
    advertised = {t["function"]["name"] for t in agent.tools}
    assert tool_name not in advertised
    assert "stubmem_recall" in advertised
    assert is_memory_provider_tool(agent, tool_name) is False
    assert is_memory_provider_tool(agent, "stubmem_recall") is True


def test_refresh_drops_memory_claim_when_registry_claims_name_and_keeps_under_preserve_prefix(monkeypatch):
    mem_schemas = [
        {"name": "late_search", "description": "MEMORY LATE", "parameters": {"type": "object", "properties": {}}},
        {"name": "stubmem_recall", "description": "MEMORY UNIQUE", "parameters": {"type": "object", "properties": {}}},
    ]
    agent, _ = _make_agent(existing_tools=[], memory_schemas=mem_schemas)
    assert is_memory_provider_tool(agent, "late_search") is True
    assert is_memory_provider_tool(agent, "stubmem_recall") is True

    # Simulate a late-connecting MCP/registry tool registering under "late_search".
    late_def = {
        "type": "function",
        "function": {
            "name": "late_search",
            "description": "LATE REGISTRY",
            "parameters": {"type": "object", "properties": {}},
        },
    }
    monkeypatch.setattr("tools.schemas.get_tool_definitions", lambda **kwargs: [late_def])
    monkeypatch.setattr("tools.toolsets.agent_tool_surface", lambda ag, defs: defs)
    monkeypatch.setattr("agent.tool_snapshot.persist_agent_tool_names", lambda ag: None)
    monkeypatch.setattr(registry, "get_all_entries", lambda: [SimpleNamespace(name="late_search")])

    # Under preserve_prefix=True, the already-sent memory bytes for late_search stay in tools[],
    # so memory keeps its claim until an explicit rebuild.
    refresh_agent_mcp_tools(agent, preserve_prefix=True)
    assert is_memory_provider_tool(agent, "late_search") is True
    assert is_memory_provider_tool(agent, "stubmem_recall") is True

    # Under preserve_prefix=False (explicit rebuild), registry schema replaces late_search
    # and memory's claim is dropped atomically.
    refresh_agent_mcp_tools(agent, preserve_prefix=False)
    by_name = {t["function"]["name"]: t["function"]["description"] for t in agent.tools}
    assert by_name["late_search"] == "LATE REGISTRY"
    assert is_memory_provider_tool(agent, "late_search") is False
    assert is_memory_provider_tool(agent, "stubmem_recall") is True
