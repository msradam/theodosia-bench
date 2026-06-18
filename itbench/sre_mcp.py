"""The observability layer as an in-process MCP server.

Theodosia's FSM action bodies reach this server through `call_upstream("sre", ...)`.
The model never connects to it; only the FSM does. Keeping the tools behind an MCP
boundary (rather than direct calls) matches how ITBench's own `offline_incident_analysis`
is structured and matches what Theodosia's `upstream` expects: a server it can open an
in-memory client against.

Each tool binds to one snapshot via the enclosing `ScenarioTools` instance.
"""

from __future__ import annotations

from pathlib import Path

from fastmcp import FastMCP

from .tools import ScenarioTools


def make_sre_server(scenario_dir: str | Path, workspace: str | Path) -> FastMCP:
    tools = ScenarioTools(scenario_dir, workspace)
    server = FastMCP("sre")

    @server.tool
    async def alert_summary() -> str:
        """High-level summary of firing alerts: type, entity, duration, frequency."""
        return await tools.alert_summary()

    @server.tool
    async def alert_analysis(
        filters: dict | None = None, group_by: str = "", limit: int = 50
    ) -> str:
        """Filter/group firing alerts with duration tracking."""
        kw: dict = {}
        if filters:
            kw["filters"] = filters
        if group_by:
            kw["group_by"] = group_by
        if limit:
            kw["limit"] = limit
        return await tools.alert_analysis(**kw)

    @server.tool
    async def build_topology() -> str:
        """Build the operational topology graph from app architecture and K8s objects."""
        return await tools.build_topology()

    @server.tool
    async def topology_analysis(
        entity: str = "", mode: str = "service_context", hops: int = 2
    ) -> str:
        """Analyze topology. mode: dependencies | service_context | infra_context."""
        return await tools.topology_analysis(entity=entity, mode=mode, hops=hops)

    @server.tool
    async def get_metric_anomalies(k8_object_name: str) -> str:
        """Focused metric anomaly detection for one entity (namespace/Kind/name)."""
        return await tools.get_metric_anomalies(k8_object_name=k8_object_name)

    @server.tool
    async def get_trace_error_tree(service: str = "") -> str:
        """Trace error tree with latency percentiles and pre/post comparison."""
        kw = {"service": service} if service else {}
        return await tools.get_trace_error_tree(**kw)

    @server.tool
    async def event_analysis(filters: dict | None = None, limit: int = 50) -> str:
        """Analyze K8s events with filtering and grouping."""
        kw: dict = {"limit": limit}
        if filters:
            kw["filters"] = filters
        return await tools.event_analysis(**kw)

    @server.tool
    async def get_k8_spec(k8_object_name: str) -> str:
        """Retrieve the K8s spec for one resource (namespace/Kind/name)."""
        return await tools.get_k8_spec(k8_object_name=k8_object_name)

    @server.tool
    async def k8s_spec_change_analysis() -> str:
        """Track K8s object spec changes over time (config drift, rollouts)."""
        return await tools.k8s_spec_change_analysis()

    @server.tool
    async def get_context_contract(k8_object: str) -> str:
        """Full aggregated context for one entity: events, alerts, traces, metrics, spec, deps."""
        return await tools.get_context_contract(k8_object=k8_object)

    return server
