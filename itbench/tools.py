"""Shared observability tool layer for both arms.

Wraps ITBench's own `sre_tools.offline_incident_analysis` handlers (the same code
the reference Zero agent uses) and binds them to one scenario snapshot, injecting
the file/dir paths so the model only supplies investigation arguments (an entity,
an object name, a filter) and never the snapshot layout. Arm A exposes these
methods as tools directly; Arm B exposes them only inside FSM action bodies. The
implementations are identical across arms, so the single manipulated variable is
the Theodosia gate.

The upstream connections to the observability data (Prometheus alerts, OTel
traces/logs, K8s objects, per-entity metrics) live here, in the action bodies,
never in the model's tool surface.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
AGENT_REPO = REPO / "vendor" / "ITBench-Agent"
ARCH_FILE = AGENT_REPO / "metadata" / "otel_demo_astronomy_shop" / "architecture.json"

if str(AGENT_REPO) not in sys.path:
    sys.path.insert(0, str(AGENT_REPO))

from sre_tools.offline_incident_analysis.alerts.analyzer import (  # noqa: E402
    _alert_analysis,
    _alert_summary,
)
from sre_tools.offline_incident_analysis.context.aggregator import (  # noqa: E402
    _get_context_contract,
)
from sre_tools.offline_incident_analysis.events.analyzer import _event_analysis  # noqa: E402
from sre_tools.offline_incident_analysis.k8s_specs.change_analyzer import (  # noqa: E402
    _k8s_spec_change_analysis,
)
from sre_tools.offline_incident_analysis.k8s_specs.retriever import _get_k8_spec  # noqa: E402
from sre_tools.offline_incident_analysis.logs.analyzer import _log_analysis  # noqa: E402
from sre_tools.offline_incident_analysis.metrics.analyzer import _metric_analysis  # noqa: E402
from sre_tools.offline_incident_analysis.metrics.anomalies import (  # noqa: E402
    _get_metric_anomalies,
)
from sre_tools.offline_incident_analysis.topology.analyzer import _topology_analysis  # noqa: E402
from sre_tools.offline_incident_analysis.topology.tools import _build_topology  # noqa: E402
from sre_tools.offline_incident_analysis.traces.analyzer import _get_trace_error_tree  # noqa: E402


def _patch_change_analyzer() -> None:
    """Shim an upstream bug in ITBench's sre_tools.

    `k8s_specs/change_analyzer.py` references `_IGNORE_SPEC_FIELDS`,
    `_IGNORE_ANNOTATIONS`, and `_PRESERVE_TIMESTAMP_KEYS` without defining or
    importing them (they live in `alerts/analyzer.py`), so the tool raises
    NameError at this commit. We inject the missing names into the module so the
    tool runs as upstream intended. This restores a capability for both arms
    equally and does not alter the diff logic itself.
    """
    from sre_tools.offline_incident_analysis import alerts  # noqa: PLC0415
    from sre_tools.offline_incident_analysis.k8s_specs import change_analyzer  # noqa: PLC0415

    src = alerts.analyzer
    if not hasattr(change_analyzer, "_IGNORE_SPEC_FIELDS"):
        change_analyzer._IGNORE_SPEC_FIELDS = getattr(src, "_IGNORE_SPEC_FIELDS", set())
    if not hasattr(change_analyzer, "_IGNORE_ANNOTATIONS"):
        change_analyzer._IGNORE_ANNOTATIONS = getattr(src, "_IGNORE_ANNOTATIONS", set())
    if not hasattr(change_analyzer, "_PRESERVE_TIMESTAMP_KEYS"):
        change_analyzer._PRESERVE_TIMESTAMP_KEYS = getattr(
            src, "_PRESERVE_TIMESTAMP_KEYS", {"timeoutseconds"}
        )


_patch_change_analyzer()

MAX_CHARS = 6000


_REASONING_SYNONYMS = ("reasoning", "rationale", "reason", "evidence", "explanation", "description")


def normalize_entities(entities: Any) -> list:
    """Normalize the entity object the agent emits to the schema the prompt asks for:
    `name` for identity and `reasoning` for the explanation. The model (especially through
    the step interface, primed by `record_hypothesis(entities, rationale)`) keys these
    inconsistently: `entity` for the name, and the explanation under any of rationale /
    reason / evidence / explanation / description. Fold the synonyms in rather than drop
    the field, which would feed the judge a blank where the model did supply text."""
    out = []
    for e in entities or []:
        if isinstance(e, dict):
            e = dict(e)
            if "name" not in e and "entity" in e:
                e["name"] = e["entity"]
            if not e.get("reasoning"):
                for k in _REASONING_SYNONYMS:
                    if e.get(k):
                        e["reasoning"] = e[k]
                        break
        out.append(e)
    return out


def _text(result: list[Any]) -> str:
    parts = []
    for item in result:
        parts.append(getattr(item, "text", str(item)))
    out = "\n".join(parts)
    if len(out) > MAX_CHARS:
        out = out[:MAX_CHARS] + f"\n...[truncated, {len(out)} chars total]"
    return out


class ScenarioTools:
    """Observability tools bound to one ITBench-Lite snapshot directory."""

    def __init__(self, scenario_dir: str | Path, workspace: str | Path):
        self.dir = Path(scenario_dir)
        self.workspace = Path(workspace)
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.k8s_objects = str(self.dir / "k8s_objects_raw.tsv")
        self.events_file = str(self.dir / "k8s_events_raw.tsv")
        self.traces_file = str(self.dir / "otel_traces_raw.tsv")
        self.logs_file = str(self.dir / "otel_logs_raw.tsv")
        self.alerts_dir = str(self.dir / "alerts")
        self.metrics_dir = str(self.dir / "metrics")
        self.topology_file = str(self.workspace / "topology.json")
        self._topology_built = False

    async def build_topology(self) -> str:
        result = await _build_topology(
            {
                "arch_file": str(ARCH_FILE),
                "k8s_objects_file": self.k8s_objects,
                "output_file": self.topology_file,
            }
        )
        self._topology_built = Path(self.topology_file).exists()
        return _text(result)

    async def _ensure_topology(self) -> None:
        if not self._topology_built and not Path(self.topology_file).exists():
            await self.build_topology()
        self._topology_built = True

    async def alert_summary(self) -> str:
        return _text(await _alert_summary({"base_dir": self.alerts_dir}))

    async def alert_analysis(self, **kwargs: Any) -> str:
        return _text(await _alert_analysis({"base_dir": self.alerts_dir, **kwargs}))

    async def topology_analysis(
        self, entity: str | None = None, mode: str = "service_context", hops: int = 2
    ) -> str:
        await self._ensure_topology()
        args: dict[str, Any] = {
            "topology_file": self.topology_file,
            "mode": mode,
            "hops": hops,
        }
        if entity:
            args["entity"] = entity
        return _text(await _topology_analysis(args))

    async def get_metric_anomalies(self, k8_object_name: str) -> str:
        return _text(
            await _get_metric_anomalies(
                {"k8_object_name": k8_object_name, "base_dir": self.metrics_dir}
            )
        )

    async def metric_analysis(self, **kwargs: Any) -> str:
        return _text(await _metric_analysis({"base_dir": self.metrics_dir, **kwargs}))

    async def get_trace_error_tree(self, **kwargs: Any) -> str:
        return _text(
            await _get_trace_error_tree({"trace_file": self.traces_file, **kwargs})
        )

    async def event_analysis(self, **kwargs: Any) -> str:
        return _text(await _event_analysis({"events_file": self.events_file, **kwargs}))

    async def log_analysis(self, **kwargs: Any) -> str:
        return _text(await _log_analysis({"logs_file": self.logs_file, **kwargs}))

    async def get_k8_spec(self, k8_object_name: str) -> str:
        return _text(
            await _get_k8_spec(
                {"k8s_objects_file": self.k8s_objects, "k8_object_name": k8_object_name}
            )
        )

    async def k8s_spec_change_analysis(self, **kwargs: Any) -> str:
        return _text(
            await _k8s_spec_change_analysis(
                {"k8s_objects_file": self.k8s_objects, **kwargs}
            )
        )

    async def get_context_contract(self, k8_object: str) -> str:
        return _text(
            await _get_context_contract(
                {"k8_object": k8_object, "snapshot_dir": str(self.dir)}
            )
        )
