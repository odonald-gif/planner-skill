#!/usr/bin/env python3
"""Validate and regenerate projections for a planner state.json (schema v4)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path


SCHEMA_VERSION = 4
PLANNER_VALIDATOR_ENV = "PLANNER_VALIDATOR"
PLAN_MODES = {"full", "minimal", "quick", "deep"}
PLAN_STATUSES = {"planning", "review_gate", "executing", "blocked", "done"}
NON_LEAF_STATUSES = {"open", "split"}
LEAF_STATUSES = {"atomic", "ready", "done", "failed", "blocked", "stale"}
NODE_STATUSES = NON_LEAF_STATUSES | LEAF_STATUSES
GIT_MODES = {"none", "checkpoint", "branch", "worktree"}
VERIFY_KINDS = {"command", "lint", "typecheck", "test", "file-exists", "manual"}
EXECUTABLE_VERIFY_KINDS = {"command", "lint", "typecheck", "test"}
EVIDENCE_MODES = {"executable", "manual", "external", "deferred"}
EVIDENCE_CLASSES = {
    "execution_result",
    "content_check",
    "file_existence",
    "manual_review",
    "external_attestation",
}
EVIDENCE_OUTCOMES = {"PASS", "FAIL", "UNVERIFIED"}
DECISION_STATES = {"NONE", "WAIVED", "AWAITING_USER_DECISION"}
REGISTER_DECISION_STATES = {"AWAITING_USER_DECISION", "WAIVED", "RESOLVED"}
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

SAFE_NODE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
# Matches generated node files beginning n<digit> or n- (e.g. n1.md, n-integration.md); excludes words like notes.md.
ORPHAN_NODE_FILE_RE = re.compile(r"^n(?:[0-9]|-)[A-Za-z0-9._-]*\.md$")
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
PARENT_ESCAPE_RE = re.compile(r"(^|[/\\])\.\.([/\\]|$)")
SPEC_LIST_KEYS = ("inputs", "outputs", "interfaces", "steps", "edge_cases", "definition_of_done")

TRIVIAL_SEGMENT_RE = re.compile(r"^\s*(?:true|:|echo(?:\s+.*)?)\s*$")
EXISTENCE_TEST_RE = re.compile(r"^\s*test\s+-[efdsrwxL]\s+\S+\s*$")
EXISTENCE_BRACKET_RE = re.compile(r"^\s*\[\s+-[efdsrwxL]\s+[^]]+\]\s*$")
EXISTENCE_DOUBLE_BRACKET_RE = re.compile(r"^\s*\[\[\s+-[efdsrwxL]\s+[^]]+\]\]\s*$")
EXISTENCE_STAT_LS_RE = re.compile(r"^\s*(?:ls|stat)(?:\s+\S+)*\s*$")


def load_state(plan_dir: Path) -> dict:
    try:
        return json.loads((plan_dir / "state.json").read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError("missing state.json") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid state.json: {exc}") from exc


def is_safe_node_id(node_id: object) -> bool:
    return isinstance(node_id, str) and bool(SAFE_NODE_ID_RE.match(node_id)) and ".." not in node_id


def is_valid_relative_validator_path(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, str) or not value.strip():
        return False
    if value.startswith("/") or value.startswith("\\"):
        return False
    if WINDOWS_DRIVE_RE.match(value):
        return False
    if PARENT_ESCAPE_RE.search(value):
        return False
    return True


def detect_repo_root(plan_dir: Path, explicit: str | None = None) -> Path:
    if explicit is not None:
        return Path(explicit).resolve()
    resolved = plan_dir.resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / ".git").exists():
            return candidate
    return resolved.parent


def _split_shell_unquoted(cmd: str, separators: tuple[str, ...]) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(cmd):
        ch = cmd[i]
        if quote == "'":
            buf.append(ch)
            if ch == "'":
                quote = None
            i += 1
            continue
        if ch == "\\" and i + 1 < len(cmd):
            buf.append(ch)
            buf.append(cmd[i + 1])
            i += 2
            continue
        if quote == '"':
            buf.append(ch)
            if ch == '"':
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        matched = None
        for sep in separators:
            if cmd.startswith(sep, i):
                matched = sep
                break
        if matched is not None:
            parts.append("".join(buf))
            buf = []
            i += len(matched)
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return [part.strip() for part in parts if part.strip()]


def _is_existence_segment(segment: str) -> bool:
    pipe_stages = _split_shell_unquoted(segment, ("|",))
    if len(pipe_stages) > 1:
        # Pipeline is substantive unless downstream stages are pure no-ops/cat/echo.
        if all(TRIVIAL_SEGMENT_RE.match(stage) or stage == "cat" for stage in pipe_stages[1:]):
            segment = pipe_stages[0]
        else:
            return False
    return bool(
        EXISTENCE_TEST_RE.match(segment)
        or EXISTENCE_BRACKET_RE.match(segment)
        or EXISTENCE_DOUBLE_BRACKET_RE.match(segment)
        or EXISTENCE_STAT_LS_RE.match(segment)
    )


def is_existence_only_command(cmd: str) -> bool:
    """Return True if cmd only checks file/path existence (optionally with trivial tails)."""
    if not isinstance(cmd, str) or not cmd.strip():
        return False
    segments = _split_shell_unquoted(cmd, ("&&", "||", ";"))
    if not segments:
        return False
    saw_existence = False
    for segment in segments:
        if _is_existence_segment(segment):
            saw_existence = True
        elif TRIVIAL_SEGMENT_RE.match(segment):
            continue
        else:
            return False
    return saw_existence


def _is_non_empty_value(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) > 0
    return True


def children_map(nodes: dict) -> dict[str, list[str]]:
    result = {node_id: [] for node_id in nodes}
    for node_id, node in nodes.items():
        if not isinstance(node, dict):
            continue
        parent = node.get("parent")
        if parent is not None and parent in result:
            result[parent].append(node_id)
    for values in result.values():
        values.sort(key=lambda item: (nodes[item].get("depth", 0), item))
    return result


def dependency_ancestors(
    nodes: dict,
    node_id: str,
    memo: dict[str, set[str]] | None = None,
    visiting: set[str] | None = None,
) -> set[str]:
    """Return all direct and transitive dependencies for a node."""
    memo = memo if memo is not None else {}
    if node_id in memo:
        return memo[node_id]
    visiting = visiting if visiting is not None else set()
    if node_id in visiting:
        return set()
    visiting.add(node_id)
    ancestors: set[str] = set()
    for dependency in nodes[node_id].get("depends_on", []):
        if dependency in nodes:
            ancestors.add(dependency)
            ancestors.update(dependency_ancestors(nodes, dependency, memo, visiting))
    visiting.remove(node_id)
    memo[node_id] = ancestors
    return ancestors


def validate_structure(state: dict) -> list[str]:
    errors: list[str] = []
    version = state.get("schema_version")
    if version == 3:
        errors.append(
            "schema_version 3 is no longer current; migrate to schema_version 4 "
            "(see PROTOCOL.md 'Migration from schema version 3 to 4')"
        )
    elif version != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")

    mode = state.get("mode")
    if mode not in PLAN_MODES:
        errors.append(f"mode must be one of {sorted(PLAN_MODES)}")

    plan_status = state.get("status")
    if plan_status not in PLAN_STATUSES:
        errors.append(f"status must be one of {sorted(PLAN_STATUSES)}")

    git_mode = state.get("git_execution_mode")
    if git_mode is not None and git_mode not in GIT_MODES:
        errors.append(f"git_execution_mode must be one of {sorted(GIT_MODES)}")

    validator_path = state.get("validator_path")
    if not is_valid_relative_validator_path(validator_path):
        errors.append(
            "validator_path must be null or a relative path inside the repo root "
            "(absolute paths and '..' are banned in state.json)"
        )

    validator_sha = state.get("validator_sha256")
    if validator_sha is not None and (not isinstance(validator_sha, str) or not SHA256_HEX_RE.match(validator_sha)):
        errors.append("validator_sha256 must be null or a 64-character lowercase hex digest")

    nodes = state.get("nodes")
    if not isinstance(nodes, dict) or not nodes:
        return sorted(set(errors + ["nodes must be a non-empty object"]))
    if "n0" not in nodes:
        errors.append("nodes must contain n0")

    limits = state.get("limits", {})
    if not isinstance(limits, dict):
        errors.append("limits must be an object")
        limits = {}
    for key in ("max_depth", "max_nodes", "max_leaves", "max_tokens"):
        if key in limits and (not isinstance(limits[key], int) or isinstance(limits[key], bool) or limits[key] < 1):
            errors.append(f"limits.{key} must be a positive integer")
    if isinstance(limits.get("max_nodes"), int) and len(nodes) > limits["max_nodes"]:
        errors.append("node count exceeds limits.max_nodes")

    leaves = [
        node_id
        for node_id, node in nodes.items()
        if isinstance(node, dict) and node.get("status") in LEAF_STATUSES
    ]
    if isinstance(limits.get("max_leaves"), int) and len(leaves) > limits["max_leaves"]:
        errors.append("leaf count exceeds limits.max_leaves")
    if state.get("leaf_ids") is not None and sorted(state.get("leaf_ids", [])) != sorted(leaves):
        errors.append("leaf_ids does not match node leaf statuses")

    child_map = children_map(nodes)
    for node_id, node in nodes.items():
        if not is_safe_node_id(node_id):
            errors.append(f"{node_id}: unsafe node id (must match {SAFE_NODE_ID_RE.pattern} without '..')")
        if not isinstance(node, dict):
            errors.append(f"{node_id}: node entry must be an object")
            continue
        status = node.get("status")
        if status not in NODE_STATUSES:
            errors.append(f"{node_id}: invalid node status {status!r}; allowed: {sorted(NODE_STATUSES)}")
        if isinstance(limits.get("max_depth"), int) and node.get("depth", 0) > limits["max_depth"]:
            errors.append(f"{node_id}: depth exceeds limits.max_depth")
        if node.get("id") != node_id:
            errors.append(f"{node_id}: id does not match map key")
        parent = node.get("parent")
        if parent is not None and parent not in nodes:
            errors.append(f"{node_id}: missing parent {parent}")
        declared_children = sorted(node.get("children", []))
        if declared_children != sorted(child_map[node_id]):
            errors.append(f"{node_id}: children do not match parent links")
        if status in LEAF_STATUSES and child_map[node_id]:
            errors.append(f"{node_id}: leaf status {status!r} cannot have children")
        if status == "split" and not child_map[node_id]:
            errors.append(f"{node_id}: split node must have children")
        for dependency in node.get("depends_on", []):
            if dependency not in nodes:
                errors.append(f"{node_id}: missing dependency {dependency}")
        verify = node.get("verify", {})
        if not isinstance(verify, dict) or verify.get("kind") not in VERIFY_KINDS:
            errors.append(f"{node_id}: invalid verify.kind")
        elif verify.get("deferred_to") is not None and verify.get("deferred_to") not in nodes:
            errors.append(f"{node_id}: verify.deferred_to references a missing node")
        if status in LEAF_STATUSES:
            spec = node.get("spec")
            if not isinstance(spec, dict):
                errors.append(f"{node_id}: atomic node needs a structured spec")
            else:
                for key in SPEC_LIST_KEYS:
                    if not isinstance(spec.get(key), list):
                        errors.append(f"{node_id}: spec.{key} must be a list")
            if not isinstance(node.get("reads", []), list) or not isinstance(node.get("writes", []), list):
                errors.append(f"{node_id}: reads and writes must be lists")

    integration_id = state.get("integration_node_id")
    if mode != "minimal":
        if integration_id not in nodes:
            errors.append("integration_node_id must reference an existing node")
        elif child_map.get(integration_id):
            errors.append("integration_node_id must reference a terminal node")
    elif integration_id is not None and integration_id not in nodes:
        errors.append("integration_node_id must reference an existing node")

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node_id: str) -> None:
        if node_id in visiting:
            errors.append(f"dependency cycle detected at {node_id}")
            return
        if node_id in visited:
            return
        node = nodes.get(node_id)
        if not isinstance(node, dict):
            return
        visiting.add(node_id)
        for dependency in node.get("depends_on", []):
            if dependency in nodes:
                visit(dependency)
        visiting.remove(node_id)
        visited.add(node_id)

    for node_id in nodes:
        visit(node_id)

    if mode != "minimal":
        leaf_nodes = [nodes[node_id] for node_id in leaves]
        ancestors = {node_id: dependency_ancestors(nodes, node_id) for node_id in nodes if isinstance(nodes[node_id], dict)}
        for index, left in enumerate(leaf_nodes):
            left_writes = set(left.get("writes", [])) | ({left["file"]} if left.get("file") else set())
            left_reads = set(left.get("reads", []))
            for right in leaf_nodes[index + 1 :]:
                right_writes = set(right.get("writes", [])) | ({right["file"]} if right.get("file") else set())
                right_reads = set(right.get("reads", []))
                conflict = bool(
                    left_writes & (right_writes | right_reads)
                    or right_writes & (left_reads | left_writes)
                )
                ordered = right["id"] in ancestors[left["id"]] or left["id"] in ancestors[right["id"]]
                if conflict and not ordered:
                    errors.append(f"write/read conflict without dependency: {left['id']} and {right['id']}")

    return sorted(set(errors))


def validate_evidence(state: dict) -> list[str]:
    errors: list[str] = []
    nodes = state.get("nodes")
    if not isinstance(nodes, dict):
        return []
    ancestors = {
        node_id: dependency_ancestors(nodes, node_id)
        for node_id in nodes
        if isinstance(nodes[node_id], dict)
    }

    for node_id, node in nodes.items():
        if not isinstance(node, dict):
            continue
        status = node.get("status")
        if status not in LEAF_STATUSES:
            continue
        verify = node.get("verify")
        if not isinstance(verify, dict):
            errors.append(f"{node_id}: leaf verify must be an object")
            continue

        kind = verify.get("kind")
        cmd = verify.get("cmd", "")
        deferred_to = verify.get("deferred_to")
        evidence_mode = verify.get("evidence_mode")
        evidence_class = verify.get("evidence_class")
        required_fields = verify.get("required_fields")

        if evidence_mode not in EVIDENCE_MODES:
            errors.append(f"{node_id}: verify.evidence_mode must be one of {sorted(EVIDENCE_MODES)}")
        if evidence_class not in EVIDENCE_CLASSES:
            errors.append(f"{node_id}: verify.evidence_class must be one of {sorted(EVIDENCE_CLASSES)}")
        if (
            not isinstance(required_fields, list)
            or not required_fields
            or not all(isinstance(field, str) and field.strip() for field in required_fields)
        ):
            errors.append(f"{node_id}: verify.required_fields must be a non-empty list of non-empty strings")

        if deferred_to is not None:
            if deferred_to == node_id:
                errors.append(f"{node_id}: verify.deferred_to cannot reference self")
            elif deferred_to in ancestors.get(node_id, set()):
                errors.append(f"{node_id}: verify.deferred_to cannot reference an ancestor ({deferred_to})")

        if evidence_mode == "executable":
            if not isinstance(cmd, str) or not cmd.strip():
                errors.append(f"{node_id}: executable leaf requires non-empty verify.cmd")
            if kind == "manual":
                errors.append(f"{node_id}: verify.kind 'manual' cannot use evidence_mode 'executable'")
        elif evidence_mode == "deferred":
            if not deferred_to or deferred_to not in nodes:
                errors.append(f"{node_id}: deferred leaf requires verify.deferred_to pointing to an existing node")

        exist_cmd = isinstance(cmd, str) and is_existence_only_command(cmd)
        is_existence_check = (kind == "file-exists") or exist_cmd
        if kind in EXECUTABLE_VERIFY_KINDS and exist_cmd:
            errors.append(f"{node_id}: existence-only command is invalid for verify.kind {kind!r}")
        if is_existence_check and evidence_class in {"execution_result", "content_check"}:
            errors.append(
                f"{node_id}: existence-only check cannot satisfy verify.evidence_class {evidence_class!r}"
            )
        if evidence_class == "file_existence":
            deferred_target = nodes.get(deferred_to) if isinstance(deferred_to, str) else None
            deferred_verify = deferred_target.get("verify", {}) if isinstance(deferred_target, dict) else {}
            deferred_cmd = deferred_verify.get("cmd", "")
            has_substantive_deferred = (
                isinstance(deferred_target, dict)
                and deferred_to != node_id
                and deferred_to not in ancestors.get(node_id, set())
                and deferred_verify.get("evidence_class") != "file_existence"
                and deferred_verify.get("kind") != "file-exists"
                and not is_existence_only_command(deferred_cmd)
            )
            has_explicit_override = (
                verify.get("existence_only_ok") is True
                and isinstance(verify.get("rationale"), str)
                and bool(verify["rationale"].strip())
            )
            if not has_substantive_deferred and not has_explicit_override:
                errors.append(
                    f"{node_id}: file_existence check requires a substantive verify.deferred_to checkpoint "
                    "or existence_only_ok=true with non-empty rationale"
                )

        evidence = node.get("evidence")
        decision = node.get("decision")
        is_waived = isinstance(decision, dict) and decision.get("state") == "WAIVED"
        if evidence is not None:
            if not isinstance(evidence, dict):
                errors.append(f"{node_id}: evidence must be an object or null")
                continue
            outcome = evidence.get("outcome")
            if outcome not in EVIDENCE_OUTCOMES:
                errors.append(f"{node_id}: evidence.outcome must be one of {sorted(EVIDENCE_OUTCOMES)}")
            fields = evidence.get("fields")
            if not isinstance(fields, dict):
                errors.append(f"{node_id}: evidence.fields must be an object")
                fields = {}
            exit_status = evidence.get("exit_status")
            if exit_status is not None and (not isinstance(exit_status, int) or isinstance(exit_status, bool)):
                errors.append(f"{node_id}: evidence.exit_status must be an integer or null")
                exit_status = None
            if evidence_mode == "executable":
                if outcome in {"PASS", "FAIL"} and exit_status is None:
                    errors.append(f"{node_id}: executable evidence outcome {outcome!r} requires integer exit_status")
                elif outcome == "PASS" and exit_status != 0:
                    errors.append(f"{node_id}: evidence.outcome 'PASS' requires exit_status 0 (got {exit_status})")
            if outcome == "PASS" and isinstance(required_fields, list):
                for field in required_fields:
                    if isinstance(field, str) and not _is_non_empty_value(fields.get(field)):
                        errors.append(f"{node_id}: evidence.fields missing required field {field!r} for PASS")
            if status == "done":
                if outcome == "FAIL":
                    errors.append(f"{node_id}: done leaf cannot have evidence.outcome 'FAIL'")
                elif outcome == "UNVERIFIED" and not (evidence_mode == "deferred" and deferred_to) and not is_waived:
                    errors.append(
                        f"{node_id}: done leaf cannot have evidence.outcome 'UNVERIFIED' "
                        "(unless deferred to a checkpoint or decision.state is WAIVED)"
                    )
        elif status == "done" and not is_waived:
            errors.append(f"{node_id}: done leaf requires recorded evidence")

    return sorted(set(errors))


def validate_decisions(state: dict) -> list[str]:
    errors: list[str] = []
    nodes = state.get("nodes")
    if not isinstance(nodes, dict):
        return []

    for node_id, node in nodes.items():
        if not isinstance(node, dict):
            continue
        decision = node.get("decision")
        if decision is None:
            continue
        if not isinstance(decision, dict):
            errors.append(f"{node_id}: decision must be an object or null")
            continue
        d_state = decision.get("state")
        if d_state not in DECISION_STATES:
            errors.append(f"{node_id}: decision.state must be one of {sorted(DECISION_STATES)}")
        reason = decision.get("reason", "")
        if d_state in {"WAIVED", "AWAITING_USER_DECISION"} and (not isinstance(reason, str) or not reason.strip()):
            errors.append(f"{node_id}: decision.reason must be non-empty for state {d_state!r}")
        blocks = decision.get("blocks")
        if not isinstance(blocks, list):
            errors.append(f"{node_id}: decision.blocks must be a list")
        else:
            for target in blocks:
                if target not in nodes:
                    errors.append(f"{node_id}: decision.blocks references missing node {target!r}")
        if d_state == "AWAITING_USER_DECISION" and node.get("status") == "done":
            errors.append(f"{node_id}: node cannot have status 'done' while decision.state is 'AWAITING_USER_DECISION'")

    register = state.get("decisions")
    if register is not None:
        if not isinstance(register, list):
            errors.append("decisions must be a list when present")
        else:
            seen_ids: set[str] = set()
            for idx, entry in enumerate(register):
                if not isinstance(entry, dict):
                    errors.append(f"decisions[{idx}]: entry must be an object")
                    continue
                entry_id = entry.get("id")
                if not isinstance(entry_id, str) or not entry_id.strip():
                    errors.append(f"decisions[{idx}]: id must be a non-empty string")
                elif entry_id in seen_ids:
                    errors.append(f"decisions[{idx}]: duplicate decision id {entry_id!r}")
                else:
                    seen_ids.add(entry_id)
                e_state = entry.get("state")
                if e_state not in REGISTER_DECISION_STATES:
                    errors.append(
                        f"decisions[{idx}]: state must be one of {sorted(REGISTER_DECISION_STATES)}"
                    )
                summary = entry.get("summary")
                if not isinstance(summary, str) or not summary.strip():
                    errors.append(f"decisions[{idx}]: summary must be a non-empty string")
                blocks = entry.get("blocks")
                if not isinstance(blocks, list):
                    errors.append(f"decisions[{idx}]: blocks must be a list")
                else:
                    for target in blocks:
                        if target not in nodes:
                            errors.append(f"decisions[{idx}]: blocks references missing node {target!r}")

    return sorted(set(errors))


def discover_validator(env: dict[str, str] | None = None) -> tuple[Path, list[str]]:
    """Resolve validator from PLANNER_VALIDATOR (step 1) or current script path (step 2)."""
    source = os.environ if env is None else env
    raw_env = source.get(PLANNER_VALIDATOR_ENV, "")
    if isinstance(raw_env, str) and raw_env.strip():
        candidate = Path(raw_env.strip()).expanduser().resolve()
        if not candidate.is_file():
            return candidate, [f"{PLANNER_VALIDATOR_ENV} points to a missing file: {raw_env.strip()!r}"]
        return candidate, []
    return Path(__file__).resolve(), []


def resolve_validator_path(
    state: dict,
    repo_root: Path,
    env: dict[str, str] | None = None,
) -> tuple[Path, list[str]]:
    raw = state.get("validator_path")
    if raw is None:
        return discover_validator(env)
    if not is_valid_relative_validator_path(raw):
        return Path(__file__).resolve(), [
            "validator_path must be null or a relative path inside the repo root"
        ]
    root_resolved = repo_root.resolve()
    candidate = (root_resolved / raw).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return candidate, [f"validator_path escapes repo root: {raw!r}"]
    return candidate, []


def check_validator_digest(state: dict, validator_file: Path) -> list[str]:
    expected = state.get("validator_sha256")
    if expected is None:
        return []
    if not isinstance(expected, str) or not SHA256_HEX_RE.match(expected):
        return ["validator_sha256 must be null or a 64-character lowercase hex digest"]
    if not validator_file.is_file():
        return [f"resolved validator file not found: {validator_file}"]
    actual = hashlib.sha256(validator_file.read_bytes()).hexdigest()
    if actual != expected:
        return [f"validator_sha256 mismatch: state has {expected}, file has {actual}"]
    return []


def validate(state: dict) -> list[str]:
    return sorted(set(validate_structure(state) + validate_evidence(state) + validate_decisions(state)))


def render_tree(state: dict) -> str:
    nodes = state["nodes"]
    child_map = children_map(nodes)
    lines = [f"# Plan Tree: {state.get('goal', '')}", ""]

    def walk(node_id: str, depth: int) -> None:
        node = nodes[node_id]
        status = str(node.get("status", "open")).upper()
        deps = node.get("depends_on", [])
        suffix = f" (deps: {', '.join(deps)})" if deps else ""
        lines.append(f"{'  ' * depth}- [{status}] [{node_id}: {node.get('title', '')}](nodes/{node_id}.md){suffix}")
        for child in child_map[node_id]:
            walk(child, depth + 1)

    if "n0" in nodes:
        walk("n0", 0)
    return "\n".join(lines) + "\n"


def render_tasks(state: dict) -> str:
    nodes = state["nodes"]
    minimal = state.get("mode") == "minimal"
    leaves = [node for node in nodes.values() if node.get("status") in LEAF_STATUSES]
    leaves.sort(key=lambda node: (node.get("depth", 0), node["id"]))
    lines = [f"# Tasks: {state.get('goal', '')}", ""]
    for node in leaves:
        marker = "x" if node.get("status") == "done" else " "
        label = f"{node['id']}: {node.get('title', '')}"
        ref = label if minimal else f"[{label}](nodes/{node['id']}.md)"
        tags: list[str] = []
        decision = node.get("decision")
        if isinstance(decision, dict) and decision.get("state") in {"WAIVED", "AWAITING_USER_DECISION"}:
            tags.append(decision["state"])
        evidence = node.get("evidence")
        if isinstance(evidence, dict) and evidence.get("outcome") in EVIDENCE_OUTCOMES:
            tags.append(evidence["outcome"])
        tag_s = f" [{', '.join(tags)}]" if tags else ""
        deps = node.get("depends_on", [])
        suffix = f" — deps: {', '.join(deps)}" if deps else ""
        lines.append(f"- [{marker}] {ref}{tag_s}{suffix}")
    return "\n".join(lines) + "\n"


def render_node(state: dict, node_id: str) -> str:
    nodes = state["nodes"]
    child_map = children_map(nodes)
    node = nodes[node_id]
    parent = node.get("parent")
    parent_s = f"[{parent}]({parent}.md)" if parent else "(root)"
    file_val = node.get("file")
    file_s = f"`{file_val}`" if file_val else "(planning-only / integration)"
    symbol = node.get("symbol", "")
    symbol_s = f"`{symbol}`" if symbol else "(none)"
    reads_s = ", ".join(f"`{path}`" for path in node.get("reads", [])) or "(none)"
    writes_s = ", ".join(f"`{path}`" for path in node.get("writes", [])) or "(none)"
    deps_s = ", ".join(node.get("depends_on", [])) or "(none)"
    research = node.get("research", "") or "(none)"
    spec = node.get("spec")
    spec_s = (
        f"```json\n{json.dumps(spec, indent=2)}\n```"
        if spec is not None
        else "(none — non-leaf node)"
    )

    verify = node.get("verify", {})
    v_cmd = f"`{verify.get('cmd')}`" if verify.get("cmd") else "(none)"
    v_def = f"`{verify.get('deferred_to')}`" if verify.get("deferred_to") else "(none)"
    verify_lines = [
        f"- **Kind:** `{verify.get('kind', '')}`",
        f"- **Command:** {v_cmd}",
        f"- **Deferred to:** {v_def}",
    ]
    if "evidence_mode" in verify:
        verify_lines.append(f"- **Evidence mode:** `{verify['evidence_mode']}`")
    if "evidence_class" in verify:
        verify_lines.append(f"- **Evidence class:** `{verify['evidence_class']}`")
    if "required_fields" in verify:
        req = ", ".join(f"`{field}`" for field in verify["required_fields"]) or "(none)"
        verify_lines.append(f"- **Required fields:** {req}")
    if verify.get("existence_only_ok"):
        verify_lines.append("- **Existence-only OK:** `true`")
    if verify.get("rationale"):
        verify_lines.append(f"- **Rationale:** {verify['rationale']}")

    decision = node.get("decision")
    evidence = node.get("evidence")
    de_lines: list[str] = []
    if decision is not None:
        blocks = ", ".join(f"`{item}`" for item in decision.get("blocks", [])) or "(none)"
        de_lines.append(f"- **Decision state:** `{decision.get('state', 'NONE')}`")
        if decision.get("reason"):
            de_lines.append(f"- **Decision reason:** {decision['reason']}")
        de_lines.append(f"- **Decision blocks:** {blocks}")
    else:
        de_lines.append("- **Decision state:** `NONE`")
    if evidence is not None:
        de_lines.append(f"- **Evidence outcome:** `{evidence.get('outcome', 'UNVERIFIED')}`")
        exit_status = evidence.get("exit_status")
        de_lines.append(f"- **Exit status:** `{exit_status}`" if exit_status is not None else "- **Exit status:** (none)")
        de_lines.append(f"- **Evidence fields:** `{json.dumps(evidence.get('fields', {}), sort_keys=True)}`")
        if evidence.get("notes"):
            de_lines.append(f"- **Evidence notes:** {evidence['notes']}")
    else:
        de_lines.append("- **Evidence outcome:** (none recorded)")
    de_lines.append(f"- **Result:** {node.get('result') or '(none)'}")
    de_lines.append(f"- **Attempts:** {node.get('attempts', 0)}")

    children = child_map[node_id]
    children_s = "\n".join(f"- [{child}]({child}.md)" for child in children) if children else "- (none — leaf node)"

    lines = [
        f"# {node_id}: {node.get('title', '')}",
        "",
        f"- **Status:** {node.get('status', '')}",
        f"- **Depth:** {node.get('depth', 0)}",
        f"- **Parent:** {parent_s}",
        f"- **File:** {file_s}",
        f"- **Symbol:** {symbol_s}",
        f"- **Reads:** {reads_s}",
        f"- **Writes:** {writes_s}",
        f"- **Depends on:** {deps_s}",
        "",
        "## Research Notes",
        "",
        research,
        "",
        "## Structured Atomic Spec",
        "",
        spec_s,
        "",
        "## Verification",
        "",
        *verify_lines,
        "",
        "## Decision and Evidence",
        "",
        *de_lines,
        "",
        "## Children",
        "",
        children_s,
        "",
    ]
    return "\n".join(lines)


def expected_projections(state: dict) -> dict[str, str]:
    if state.get("mode") == "minimal":
        return {"tasks.md": render_tasks(state)}
    projections = {
        "tree.md": render_tree(state),
        "tasks.md": render_tasks(state),
    }
    for node_id in sorted(state["nodes"]):
        projections[f"nodes/{node_id}.md"] = render_node(state, node_id)
    return projections


def inspect_nodes_dir(plan_dir: Path, state: dict) -> tuple[list[Path], list[str], list[str]]:
    """Inspect plan_dir/nodes/ for unexpected entries.

    Returns (deletable_orphan_paths, refused_entry_names, errors).
    """
    nodes_dir = plan_dir / "nodes"
    if not nodes_dir.exists() and not nodes_dir.is_symlink():
        return [], [], []
    if nodes_dir.is_symlink() or not nodes_dir.is_dir():
        return [], ["nodes"], ["nodes must be a regular directory (not a symlink or file)"]

    expected_names = {f"{node_id}.md" for node_id in state["nodes"]}
    deletable: list[Path] = []
    refused: list[str] = []
    resolved_nodes_dir = nodes_dir.resolve()

    for entry in sorted(nodes_dir.iterdir(), key=lambda p: p.name):
        if entry.name in expected_names:
            if entry.is_symlink() or not entry.is_file():
                refused.append(entry.name)
            continue
        if (
            not entry.is_symlink()
            and entry.is_file()
            and ORPHAN_NODE_FILE_RE.match(entry.name)
            and entry.resolve().parent == resolved_nodes_dir
        ):
            deletable.append(entry)
        else:
            refused.append(entry.name)
    return deletable, refused, []


def print_tagged(tag: str, messages: list[str]) -> None:
    for msg in messages:
        print(f"ERROR: [{tag}] {msg}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and regenerate planner projections (schema v4).")
    parser.add_argument("--check", action="store_true", help="validate and check generated projections")
    parser.add_argument("--write", action="store_true", help="validate and write generated projections")
    parser.add_argument("--repo-root", default=None, help="repository root used to resolve relative validator_path")
    parser.add_argument("plan_dir", nargs="?", default=".")
    args = parser.parse_args()
    if not args.check and not args.write:
        parser.error("choose --check or --write")

    plan_dir = Path(args.plan_dir).resolve()
    try:
        state = load_state(plan_dir)
        struct_errors = validate_structure(state)
        evidence_errors = validate_evidence(state)
        decision_errors = validate_decisions(state)
        repo_root = detect_repo_root(plan_dir, args.repo_root)
        validator_file, path_errors = resolve_validator_path(state, repo_root)
        digest_errors = [] if path_errors else check_validator_digest(state, validator_file)
        struct_errors = sorted(set(struct_errors + path_errors + digest_errors))
        if struct_errors or evidence_errors or decision_errors:
            print_tagged("STRUCTURE", struct_errors)
            print_tagged("EVIDENCE", evidence_errors)
            print_tagged("DECISION", decision_errors)
            return 1

        minimal = state.get("mode") == "minimal"
        projections = expected_projections(state)
        mismatches: list[str] = []
        unexpected_names: list[str] = []
        deletable_orphans: list[Path] = []
        refused_entries: list[str] = []

        if minimal:
            if (plan_dir / "tree.md").exists() or (plan_dir / "tree.md").is_symlink():
                unexpected_names.append("tree.md (not allowed in minimal mode)")
            if (plan_dir / "nodes").exists() or (plan_dir / "nodes").is_symlink():
                unexpected_names.append("nodes/ (not allowed in minimal mode)")
        else:
            deletable_orphans, refused_entries, dir_errors = inspect_nodes_dir(plan_dir, state)
            if dir_errors:
                print_tagged("PROJECTION", dir_errors)
                return 1
            unexpected_names = sorted([p.name for p in deletable_orphans] + refused_entries)

        for rel_name, content in projections.items():
            projection = plan_dir / rel_name
            if projection.is_symlink() or not projection.exists() or projection.read_text(encoding="utf-8") != content:
                mismatches.append(rel_name)

        if args.check:
            proj_errors = [f"{name} is out of date; run --write" for name in mismatches]
            if unexpected_names:
                prefix = "unexpected entry in minimal plan" if minimal else "unexpected entry in nodes/"
                proj_errors.extend(f"{prefix}: {name}" for name in unexpected_names)
            if proj_errors:
                print_tagged("PROJECTION", proj_errors)
                return 1

        if args.write:
            if not minimal and refused_entries:
                print_tagged(
                    "PROJECTION",
                    [f"refusing to delete unexpected entries in nodes/: {', '.join(refused_entries)}"],
                )
                return 1
            if not minimal:
                nodes_dir = plan_dir / "nodes"
                nodes_dir.mkdir(exist_ok=True)
                for orphan in deletable_orphans:
                    orphan.unlink()
            for rel_name, content in projections.items():
                target = plan_dir / rel_name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")

        print(f"Plan valid: {len(state['nodes'])} nodes")
        return 0
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
