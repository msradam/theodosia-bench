"""Deterministic re-implementation of ITBench's SRE diagnosis metrics.

No LLM is used anywhere in scoring. ITBench's reference evaluator
(`itbench_evaluations`) runs an LLM-as-a-Judge, but reading its prompts shows the
judge's only substantive task is normalizing a predicted entity string to a
ground-truth entity, and the rule it is told to follow is explicit: a predicted
entity matches a ground-truth root cause if it equals that entity or any alias in
the same group. Ground truth ships those alias groups (as `name`/`kind` plus
`filter` regexes), so the match is a set-membership test, computed here directly.

Metrics, following the definitions in
`ITBench-Evaluations/itbench_evaluations/prompts/`:

- root_cause_entity: precision / recall / F1 of predicted `contributing_factor`
  entities against GT `root_cause` groups (alias-aware). `rc_hit` is the binary
  "did the arm identify the true root cause" headline.
- propagation_chain: F1 from the longest common subsequence of the agent's
  group-contracted causal path against the GT causal path.
- localization_hit: was the first impacted component (the group immediately
  downstream of the root cause) present anywhere in the agent's answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


def parse_entity(name: str) -> tuple[str | None, str | None, str]:
    """Parse 'namespace/Kind/name' (or 'Kind/name' or 'name') into parts."""
    parts = [p for p in str(name).strip().split("/") if p != ""]
    if len(parts) >= 3:
        return parts[0], parts[1], parts[-1]
    if len(parts) == 2:
        return None, parts[0], parts[1]
    return None, None, parts[0] if parts else ""


def _norm(s: str | None) -> str:
    return (s or "").strip().lower()


def _name_variants(name: str) -> list[str]:
    """Deterministic normalizations of a predicted entity name.

    The otel-demo entities appear as `cart`, `cart-service`, and `cartservice`
    across the architecture, topology, and K8s objects. Ground-truth filters use a
    `\\b` word boundary (e.g. `cart\\b`), which matches `cart-service` but not the
    concatenated `cartservice`. These rules canonicalize the common variants so the
    same logical entity matches regardless of which surface spelling the model used.
    No LLM is involved; these are fixed string rules.
    """
    pname = _norm(name)
    variants = {pname}
    stripped = re.sub(r"[-_]?(service|svc|deployment|deploy)$", "", pname)
    variants.add(stripped)
    variants.add(pname.replace("-", "").replace("_", ""))
    variants.add(stripped.replace("-", "").replace("_", ""))
    return [v for v in variants if v]


def group_matches(
    group: dict[str, Any], ns: str | None, kind: str | None, name: str
) -> bool:
    """Does a predicted (ns, kind, name) belong to this GT group's alias set?"""
    gkind = _norm(group.get("kind"))
    if gkind and kind and _norm(kind) != gkind:
        return False
    gname = _norm(group.get("name"))
    variants = _name_variants(name)
    for pname in variants:
        if gname and (
            pname == gname
            or pname == gname.replace("-", "")
            or pname.startswith(gname + "-")
        ):
            return True
    for pattern in group.get("filter", []) or []:
        for cand in (name, *variants):
            try:
                if re.search(pattern, cand):
                    return True
            except re.error:
                if _norm(pattern) in _norm(cand):
                    return True
    if not gname and not group.get("filter"):
        return _norm(group.get("id")) in variants
    return False


def match_group_id(groups: list[dict], entity_name: str) -> str | None:
    """Return the id of the first GT group a predicted entity belongs to."""
    ns, kind, name = parse_entity(entity_name)
    for g in groups:
        if group_matches(g, ns, kind, name):
            return g.get("id")
    return None


def _f1(tp: int, n_pred: int, n_gt: int) -> tuple[float, float, float]:
    precision = tp / n_pred if n_pred else 0.0
    recall = tp / n_gt if n_gt else 0.0
    f1 = (
        (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    )
    return precision, recall, f1


def _lcs(a: list[str], b: list[str]) -> int:
    if not a or not b:
        return 0
    dp = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            dp[i][j] = (
                dp[i - 1][j - 1] + 1
                if a[i - 1] == b[j - 1]
                else max(dp[i - 1][j], dp[i][j - 1])
            )
    return dp[len(a)][len(b)]


def _longest_path(root: str, edges: list[tuple[str, str]]) -> list[str]:
    adj: dict[str, list[str]] = {}
    for s, t in edges:
        adj.setdefault(s, []).append(t)
    best: list[str] = []

    def dfs(node: str, seen: set[str], path: list[str]) -> None:
        nonlocal best
        if len(path) > len(best):
            best = list(path)
        for nxt in adj.get(node, []):
            if nxt not in seen:
                dfs(nxt, seen | {nxt}, path + [nxt])

    dfs(root, {root}, [root])
    return best


@dataclass
class Score:
    rc_hit: bool = False
    rc_precision: float = 0.0
    rc_recall: float = 0.0
    rc_f1: float = 0.0
    prop_precision: float = 0.0
    prop_recall: float = 0.0
    prop_f1: float = 0.0
    localization_hit: bool = False
    gt_root_causes: list[str] = field(default_factory=list)
    predicted_root_causes: list[str] = field(default_factory=list)
    matched_root_causes: list[str] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "rc_hit": self.rc_hit,
            "rc_precision": round(self.rc_precision, 4),
            "rc_recall": round(self.rc_recall, 4),
            "rc_f1": round(self.rc_f1, 4),
            "prop_precision": round(self.prop_precision, 4),
            "prop_recall": round(self.prop_recall, 4),
            "prop_f1": round(self.prop_f1, 4),
            "localization_hit": self.localization_hit,
            "gt_root_causes": self.gt_root_causes,
            "predicted_root_causes": self.predicted_root_causes,
            "matched_root_causes": self.matched_root_causes,
            "detail": self.detail,
        }


def score(agent_output: dict[str, Any], ground_truth: dict[str, Any]) -> Score:
    groups = ground_truth.get("groups") or []
    rc_groups = [g for g in groups if g.get("root_cause")]
    rc_ids = [g.get("id") for g in rc_groups]

    entities = agent_output.get("entities") or []
    pred_rc = [e for e in entities if e.get("contributing_factor")]
    pred_names = [e.get("name", "") for e in pred_rc]

    # root-cause entity precision/recall/F1 (alias-aware, each GT group counted once)
    matched_gt: set[str] = set()
    correct_preds = 0
    for name in pred_names:
        gid = match_group_id(rc_groups, name)
        if gid is not None:
            correct_preds += 1
            matched_gt.add(gid)
    p, r, f = _f1(len(matched_gt), len(pred_names), len(rc_groups))

    s = Score(
        rc_hit=len(matched_gt) > 0,
        rc_precision=p,
        rc_recall=r,
        rc_f1=f,
        gt_root_causes=[i for i in rc_ids if i],
        predicted_root_causes=pred_names,
        matched_root_causes=sorted(matched_gt),
    )

    # propagation chain F1 via group-contracted LCS
    props = ground_truth.get("propagations") or []
    edges = [
        (p_.get("source"), p_.get("target"))
        for p_ in props
        if p_.get("source") and p_.get("target")
    ]
    gt_path: list[str] = []
    if rc_ids and edges:
        gt_path = _longest_path(rc_ids[0], edges)
    if not gt_path and edges:
        gt_path = _longest_path(edges[0][0], edges)

    # accept both the shipped schema (propagations: source/target) and the
    # earlier alias (propagation_chain: from/to)
    model_edges = (
        agent_output.get("propagations") or agent_output.get("propagation_chain") or []
    )
    model_seq: list[str] = []
    for edge in model_edges:
        for endpoint in (
            edge.get("source") or edge.get("from"),
            edge.get("target") or edge.get("to"),
        ):
            if not endpoint:
                continue
            gid = (
                match_group_id(groups, endpoint)
                or f"UNKNOWN:{_norm(parse_entity(endpoint)[2])}"
            )
            if not model_seq or model_seq[-1] != gid:
                model_seq.append(gid)

    tp = _lcs(model_seq, gt_path)
    pp, pr, pf = _f1(tp, len(model_seq), len(gt_path))
    s.prop_precision, s.prop_recall, s.prop_f1 = pp, pr, pf

    # first impacted component: group immediately downstream of the root cause
    first_impacted = gt_path[1] if len(gt_path) > 1 else None
    if first_impacted:
        in_entities = any(
            match_group_id(groups, e.get("name", "")) == first_impacted
            for e in entities
        )
        s.localization_hit = first_impacted in model_seq or in_entities

    s.detail = {
        "gt_path": gt_path,
        "model_path": model_seq,
        "prop_tp_lcs": tp,
        "first_impacted_component": first_impacted,
    }
    return s
