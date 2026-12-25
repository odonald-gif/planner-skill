#!/usr/bin/env python3
"""Validate, approve, review, verify, and regenerate projections for planner state.json (schema v5)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


SCHEMA_VERSION = 5
PLANNER_VALIDATOR_ENV = "PLANNER_VALIDATOR"
SCHEMA_FILE = Path(__file__).resolve().parent.parent / "schema" / "state.schema.json"

# Deterministic CLI exit codes
EXIT_OK = 0
EXIT_STRUCTURE = 1
EXIT_USAGE = 2
EXIT_PROJECTION = 3
EXIT_EVIDENCE = 4
EXIT_APPROVAL = 5
EXIT_REVIEW = 6
EXIT_VERIFY_FAILED = 7
EXIT_AMENDMENT = 8
EXIT_TRACEABILITY = 9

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
PRIORITY_LEVELS = {"must", "should", "could"}
REVIEW_STATES = {"PENDING", "FAIL", "PASS", "PASS-WITH-WARNINGS", "WAIVED_DEGRADED"}
PASSING_REVIEW_STATES = {"PASS", "PASS-WITH-WARNINGS"}
REVIEW_CONTEXTS = {"fresh", "same_context_degraded"}
QUALITY_CHECKLIST_IDS = (
    "completeness",
    "correctness",
    "functional_gaps",
    "standards",
    "regression_risk",
    "robustness",
    "architectural_gaps",
    "verify_quality",
)
FINDING_SEVERITIES = {"blocker", "warning", "info"}
DEFAULT_REVIEW_MAX_ATTEMPTS = 3
HARNESS_ID = "planner-verify-harness/v5"
AMENDMENT_DECOMPOSITION_THRESHOLD = 5
AMENDMENT_HARD_STOP = 6
AMENDMENT_TIERS = {"additive", "breaking"}
MAX_OUTPUT_TAIL_CHARS = 2000

HOOK_BEGIN_MARKER = "# BEGIN planner-skill-pre-commit v5"
HOOK_END_MARKER = "# END planner-skill-pre-commit v5"

SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
GIT_HEAD_RE = re.compile(r"^[0-9a-f]{40}$")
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

HASH_TOP_LEVEL_KEYS = (
    "schema_version",
    "mode",
    "goal",
    "limits",
    "contract_version",
    "contract_sha256",
    "validator_path",
    "validator_sha256",
    "base_commit",
    "working_tree_dirty_at_plan",
    "git_execution_mode",
    "integration_node_id",
    "requirements",
    "decisions",
)
HASH_NODE_KEYS = (
    "id",
    "title",
    "depth",
    "parent",
    "children",
    "file",
    "symbol",
    "reads",
    "writes",
    "depends_on",
    "research",
    "spec",
    "verify",
    "requirement_ids",
    "decision",
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_valid_iso8601(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    candidate = value.strip()
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        datetime.fromisoformat(candidate)
        return True
    except ValueError:
        return False


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def contract_file_sha256(plan_dir: Path) -> str | None:
    contract_path = plan_dir / "contract.md"
    if not contract_path.is_file():
        return None
    normalized = contract_path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return sha256_bytes(normalized)


def canonical_json_bytes(obj: object) -> bytes:
    """Serialize obj deterministically as compact UTF-8 JSON without trailing newline."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def canonical_plan_payload(state: dict) -> dict:
    """Extract plan-content fields included in the approval and review content hash."""
    payload: dict = {}
    for key in HASH_TOP_LEVEL_KEYS:
        if key in state:
            payload[key] = state[key]
        elif key in ("requirements", "decisions"):
            payload[key] = []
        else:
            payload[key] = None
    nodes = state.get("nodes")
    canonical_nodes: dict = {}
    if isinstance(nodes, dict):
        for node_id in sorted(nodes):
            node = nodes[node_id]
            if not isinstance(node, dict):
                canonical_nodes[node_id] = node
                continue
            entry: dict = {}
            for key in HASH_NODE_KEYS:
                if key in node:
                    entry[key] = node[key]
                elif key == "requirement_ids":
                    entry[key] = []
                else:
                    entry[key] = None
            canonical_nodes[node_id] = entry
    payload["nodes"] = canonical_nodes
    return payload


def compute_content_hash(state: dict) -> str:
    """Return canonical lowercase SHA-256 hex digest over plan-content fields only."""
    return sha256_bytes(canonical_json_bytes(canonical_plan_payload(state)))


def atomic_write_json(path: Path, data: dict) -> None:
    """Write JSON atomically via temp file + fsync + os.replace in target directory."""
    content = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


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
    if version == 4:
        errors.append(
            "schema_version 4 is no longer current; migrate to schema_version 5 "
            "(see PROTOCOL.md 'Migration from schema version 4 to 5')"
        )
    elif version == 3:
        errors.append(
            "schema_version 3 is no longer current; migrate to schema_version 4 then 5 "
            "(see PROTOCOL.md 'Migration from schema version 4 to 5' and 'Migration from schema version 3 to 4')"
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

    contract_sha = state.get("contract_sha256")
    if contract_sha is not None and (not isinstance(contract_sha, str) or not SHA256_HEX_RE.match(contract_sha)):
        errors.append("contract_sha256 must be null or a 64-character lowercase hex digest")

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


def validate_traceability(state: dict) -> list[str]:
    errors: list[str] = []
    nodes = state.get("nodes")
    if not isinstance(nodes, dict):
        return []

    requirements = state.get("requirements")
    if not isinstance(requirements, list) or not requirements:
        return ["requirements must be a non-empty list"]

    req_to_nodes: dict[str, set[str]] = {}
    for idx, req in enumerate(requirements):
        if not isinstance(req, dict):
            errors.append(f"requirements[{idx}]: entry must be an object")
            continue
        req_id = req.get("id")
        if not is_safe_node_id(req_id):
            errors.append(f"requirements[{idx}]: invalid requirement id {req_id!r}")
            continue
        if req_id in req_to_nodes:
            errors.append(f"requirements[{idx}]: duplicate requirement id {req_id!r}")
            continue
        text_val = req.get("text")
        if not isinstance(text_val, str) or not text_val.strip():
            errors.append(f"{req_id}: requirement text must be non-empty")
        priority = req.get("priority")
        if priority not in PRIORITY_LEVELS:
            errors.append(f"{req_id}: priority must be one of {sorted(PRIORITY_LEVELS)}")
        node_ids = req.get("node_ids")
        if not isinstance(node_ids, list) or not node_ids:
            errors.append(f"{req_id}: requirement node_ids must be a non-empty list")
            req_to_nodes[req_id] = set()
            continue
        seen_nids: set[str] = set()
        has_leaf = False
        for nid in node_ids:
            if not isinstance(nid, str) or nid not in nodes:
                errors.append(f"{req_id}: node_ids references missing node {nid!r}")
                continue
            if nid in seen_nids:
                errors.append(f"{req_id}: duplicate node id {nid!r} in node_ids")
            seen_nids.add(nid)
            node = nodes[nid]
            if isinstance(node, dict) and node.get("status") in LEAF_STATUSES:
                has_leaf = True
        if not has_leaf and seen_nids:
            errors.append(f"{req_id}: requirement must map to at least one leaf node")
        req_to_nodes[req_id] = seen_nids

    node_to_reqs: dict[str, set[str]] = {}
    for node_id, node in nodes.items():
        if not isinstance(node, dict):
            continue
        req_ids = node.get("requirement_ids")
        if not isinstance(req_ids, list):
            errors.append(f"{node_id}: requirement_ids must be a list")
            node_to_reqs[node_id] = set()
            continue
        seen_rids: set[str] = set()
        for rid in req_ids:
            if not isinstance(rid, str) or rid not in req_to_nodes:
                errors.append(f"{node_id}: requirement_ids references unknown requirement {rid!r}")
                continue
            if rid in seen_rids:
                errors.append(f"{node_id}: duplicate requirement id {rid!r} in requirement_ids")
            seen_rids.add(rid)
        if node.get("status") in LEAF_STATUSES and not seen_rids:
            errors.append(f"{node_id}: orphan leaf node has no requirement_ids")
        node_to_reqs[node_id] = seen_rids

    # Exact bidirectional symmetry
    for req_id, mapped_nodes in req_to_nodes.items():
        for nid in mapped_nodes:
            if req_id not in node_to_reqs.get(nid, set()):
                errors.append(f"traceability mismatch: {req_id} lists {nid}, but {nid}.requirement_ids omits {req_id}")
    for nid, mapped_reqs in node_to_reqs.items():
        for rid in mapped_reqs:
            if nid not in req_to_nodes.get(rid, set()):
                errors.append(f"traceability mismatch: {nid} lists {rid}, but {rid}.node_ids omits {nid}")

    return sorted(set(errors))


def validate_amendments(state: dict) -> list[str]:
    errors: list[str] = []
    amendments = state.get("amendments")
    if not isinstance(amendments, dict):
        return ["amendments must be an object"]

    count = amendments.get("count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        errors.append("amendments.count must be a non-negative integer")
        count = 0
    threshold = amendments.get("decomposition_threshold")
    if not isinstance(threshold, int) or isinstance(threshold, bool) or not (1 <= threshold <= AMENDMENT_DECOMPOSITION_THRESHOLD):
        errors.append(f"amendments.decomposition_threshold must be an integer between 1 and {AMENDMENT_DECOMPOSITION_THRESHOLD}")
        threshold = AMENDMENT_DECOMPOSITION_THRESHOLD
    hard_stop = amendments.get("hard_stop")
    if not isinstance(hard_stop, int) or isinstance(hard_stop, bool) or not (2 <= hard_stop <= AMENDMENT_HARD_STOP):
        errors.append(f"amendments.hard_stop must be an integer between 2 and {AMENDMENT_HARD_STOP}")
        hard_stop = AMENDMENT_HARD_STOP
    if threshold >= hard_stop:
        errors.append("amendments.decomposition_threshold must be strictly less than amendments.hard_stop")

    decomp_recorded = amendments.get("decomposition_recorded")
    if not isinstance(decomp_recorded, bool):
        errors.append("amendments.decomposition_recorded must be a boolean")
        decomp_recorded = False
    decomp_note = amendments.get("decomposition_note", "")
    if not isinstance(decomp_note, str):
        errors.append("amendments.decomposition_note must be a string")
        decomp_note = ""

    history = amendments.get("history")
    if not isinstance(history, list):
        errors.append("amendments.history must be a list")
    else:
        if len(history) != count:
            errors.append(f"amendments.history length ({len(history)}) must equal amendments.count ({count})")
        seen_ids: set[str] = set()
        for idx, entry in enumerate(history):
            if not isinstance(entry, dict):
                errors.append(f"amendments.history[{idx}] must be an object")
                continue
            eid = entry.get("id")
            if not isinstance(eid, str) or not eid.strip():
                errors.append(f"amendments.history[{idx}].id must be non-empty")
            elif eid in seen_ids:
                errors.append(f"amendments.history[{idx}]: duplicate amendment id {eid!r}")
            else:
                seen_ids.add(eid)
            if not is_valid_iso8601(entry.get("recorded_at")):
                errors.append(f"amendments.history[{idx}].recorded_at must be valid ISO-8601")
            if entry.get("tier") not in AMENDMENT_TIERS:
                errors.append(f"amendments.history[{idx}].tier must be one of {sorted(AMENDMENT_TIERS)}")
            if not _is_non_empty_value(entry.get("summary")):
                errors.append(f"amendments.history[{idx}].summary must be non-empty")
            sha = entry.get("content_sha256")
            if not isinstance(sha, str) or not SHA256_HEX_RE.match(sha):
                errors.append(f"amendments.history[{idx}].content_sha256 must be a 64-character lowercase hex digest")

    if count >= hard_stop:
        errors.append(
            f"amendment hard stop reached at iteration {count} (limit {hard_stop}): "
            "stop amending and decompose into a new plan or subplan"
        )
    elif count >= threshold and (not decomp_recorded or not decomp_note.strip()):
        errors.append(
            f"amendment iteration {count} reached decomposition threshold ({threshold}): "
            "record decomposition_recorded=true with non-empty decomposition_note"
        )

    return sorted(set(errors))


def cmd_amend(
    plan_dir: Path,
    repo_root: Path,
    amend_id: str,
    tier: str,
    summary: str,
    decomposition_note: str,
) -> int:
    if not amend_id or not amend_id.strip():
        print("ERROR: amend requires non-empty --id", file=sys.stderr)
        return EXIT_USAGE
    if tier not in AMENDMENT_TIERS:
        print(f"ERROR: --tier must be one of {sorted(AMENDMENT_TIERS)}", file=sys.stderr)
        return EXIT_USAGE
    if not summary or not summary.strip():
        print("ERROR: amend requires non-empty --summary", file=sys.stderr)
        return EXIT_USAGE
    state = load_state(plan_dir)
    struct_errors = validate_structure(state)
    validator_file, path_errors = resolve_validator_path(state, repo_root)
    digest_errors = [] if path_errors else check_validator_digest(state, validator_file)
    struct_errors = sorted(set(struct_errors + path_errors + digest_errors))
    if struct_errors:
        print_tagged("STRUCTURE", struct_errors)
        return EXIT_STRUCTURE

    amendments = state.get("amendments")
    if not isinstance(amendments, dict):
        print_tagged("AMENDMENT", ["amendments must be an object"])
        return EXIT_AMENDMENT
    current_count = int(amendments.get("count", 0))
    hard_stop = int(amendments.get("hard_stop", AMENDMENT_HARD_STOP))
    threshold = int(amendments.get("decomposition_threshold", AMENDMENT_DECOMPOSITION_THRESHOLD))
    if current_count >= hard_stop or current_count + 1 >= hard_stop:
        print_tagged(
            "AMENDMENT",
            [
                f"amendment hard stop reached at iteration {current_count + 1} (limit {hard_stop}): "
                "stop amending and decompose into a new plan or subplan"
            ],
        )
        return EXIT_AMENDMENT

    history = list(amendments.get("history", []))
    if any(isinstance(item, dict) and item.get("id") == amend_id.strip() for item in history):
        print_tagged("AMENDMENT", [f"duplicate amendment id {amend_id.strip()!r}"])
        return EXIT_AMENDMENT

    new_count = current_count + 1
    note = decomposition_note.strip() if decomposition_note else amendments.get("decomposition_note", "")
    recorded = bool(amendments.get("decomposition_recorded", False)) or bool(decomposition_note and decomposition_note.strip())
    if new_count >= threshold and (not recorded or not note.strip()):
        print_tagged(
            "AMENDMENT",
            [
                f"amendment iteration {new_count} reached decomposition threshold ({threshold}): "
                "pass --decomposition-note describing how scope will be decomposed"
            ],
        )
        return EXIT_AMENDMENT

    content_hash = compute_content_hash(state)
    history.append(
        {
            "id": amend_id.strip(),
            "recorded_at": utc_now_iso(),
            "tier": tier,
            "summary": summary.strip(),
            "content_sha256": content_hash,
        }
    )
    state["amendments"] = {
        "count": new_count,
        "decomposition_threshold": threshold,
        "hard_stop": hard_stop,
        "decomposition_recorded": recorded,
        "decomposition_note": note,
        "history": history,
    }
    atomic_write_json(plan_dir / "state.json", state)
    print(f"Amendment recorded: {amend_id.strip()} (count {new_count}/{hard_stop}, content_sha256={content_hash})")
    return EXIT_OK


def validate_approval(
    state: dict,
    plan_dir: Path | None = None,
    require_approved: bool = False,
) -> list[str]:
    errors: list[str] = []
    if plan_dir is not None:
        declared_contract_sha = state.get("contract_sha256")
        actual_contract_sha = contract_file_sha256(plan_dir)
        if declared_contract_sha is not None and actual_contract_sha is not None and actual_contract_sha != declared_contract_sha:
            errors.append(
                f"contract.md digest mismatch: state has {declared_contract_sha}, file has {actual_contract_sha}"
            )

    approval = state.get("approval")
    must_be_approved = require_approved or state.get("status") in {"executing", "done"}
    if approval is None:
        if must_be_approved:
            errors.append("plan approval is missing; run --approve --approved-by <name>")
        return sorted(set(errors))
    if not isinstance(approval, dict):
        return sorted(set(errors + ["approval must be an object or null"]))

    approved = approval.get("approved")
    if not isinstance(approved, bool):
        errors.append("approval.approved must be a boolean")
    content_sha = approval.get("content_sha256")
    if not isinstance(content_sha, str) or not SHA256_HEX_RE.match(content_sha):
        errors.append("approval.content_sha256 must be a 64-character lowercase hex digest")
    approved_by = approval.get("approved_by")
    if not isinstance(approved_by, str) or not approved_by.strip():
        errors.append("approval.approved_by must be a non-empty string")
    if not is_valid_iso8601(approval.get("approved_at")):
        errors.append("approval.approved_at must be a valid ISO-8601 timestamp")
    approval_contract_sha = approval.get("contract_sha256")
    if approval_contract_sha is not None and (
        not isinstance(approval_contract_sha, str) or not SHA256_HEX_RE.match(approval_contract_sha)
    ):
        errors.append("approval.contract_sha256 must be null or a 64-character lowercase hex digest")

    if approved is True:
        current_hash = compute_content_hash(state)
        if isinstance(content_sha, str) and SHA256_HEX_RE.match(content_sha) and content_sha != current_hash:
            errors.append(
                f"approval invalidated: plan content changed since approval "
                f"(approved {content_sha}, current {current_hash})"
            )
        if (
            approval_contract_sha is not None
            and state.get("contract_sha256") is not None
            and approval_contract_sha != state.get("contract_sha256")
        ):
            errors.append("approval invalidated: contract_sha256 changed since approval")
    elif must_be_approved:
        errors.append("plan approval.approved must be true before execution or verification")

    return sorted(set(errors))


def get_git_state(repo_root: Path) -> tuple[str | None, bool | None]:
    """Return (40-hex HEAD, is_dirty) for repo_root, or (None, None) outside git."""
    try:
        head_proc = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if head_proc.returncode != 0:
            return None, None
        head = head_proc.stdout.strip()
        if not GIT_HEAD_RE.match(head):
            return None, None
        dirty_proc = subprocess.run(
            ["git", "-C", str(repo_root), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        dirty = bool(dirty_proc.stdout.strip()) if dirty_proc.returncode == 0 else None
        return head, dirty
    except (OSError, subprocess.SubprocessError):
        return None, None


def verification_record_body(record: dict) -> dict:
    keys = (
        "recorded_by",
        "node_id",
        "command",
        "cmd_sha256",
        "exit_status",
        "outcome",
        "git_head",
        "git_dirty",
        "checked_at",
        "stdout_sha256",
        "stderr_sha256",
    )
    return {key: record.get(key) for key in keys}


def compute_verification_record_hash(record: dict) -> str:
    return sha256_bytes(canonical_json_bytes(verification_record_body(record)))


def validate_verification_record(node_id: str, verify: dict, evidence: dict) -> list[str]:
    errors: list[str] = []
    rec = evidence.get("verification_record")
    if not isinstance(rec, dict):
        return [f"{node_id}: missing harness evidence.verification_record"]
    if rec.get("recorded_by") != HARNESS_ID:
        errors.append(f"{node_id}: verification_record.recorded_by must be {HARNESS_ID!r}")
    if rec.get("node_id") != node_id:
        errors.append(f"{node_id}: verification_record.node_id does not match {node_id!r}")
    expected_cmd = verify.get("cmd", "")
    if rec.get("command") != expected_cmd:
        errors.append(f"{node_id}: verification_record.command does not match verify.cmd")
    expected_cmd_sha = sha256_text(expected_cmd) if isinstance(expected_cmd, str) else ""
    if rec.get("cmd_sha256") != expected_cmd_sha:
        errors.append(f"{node_id}: verification_record.cmd_sha256 does not match verify.cmd")
    exit_status = rec.get("exit_status")
    if exit_status is not None and (not isinstance(exit_status, int) or isinstance(exit_status, bool)):
        errors.append(f"{node_id}: verification_record.exit_status must be an integer or null")
    if rec.get("exit_status") != evidence.get("exit_status"):
        errors.append(f"{node_id}: verification_record.exit_status does not match evidence.exit_status")
    outcome = rec.get("outcome")
    if outcome not in {"PASS", "FAIL"}:
        errors.append(f"{node_id}: verification_record.outcome must be 'PASS' or 'FAIL'")
    elif outcome == "PASS" and exit_status != 0:
        errors.append(f"{node_id}: verification_record.outcome 'PASS' requires exit_status 0")
    if outcome != evidence.get("outcome"):
        errors.append(f"{node_id}: verification_record.outcome does not match evidence.outcome")
    git_head = rec.get("git_head")
    if git_head is not None and (not isinstance(git_head, str) or not GIT_HEAD_RE.match(git_head)):
        errors.append(f"{node_id}: verification_record.git_head must be null or 40-char lowercase hex")
    git_dirty = rec.get("git_dirty")
    if git_dirty is not None and not isinstance(git_dirty, bool):
        errors.append(f"{node_id}: verification_record.git_dirty must be boolean or null")
    if not is_valid_iso8601(rec.get("checked_at")):
        errors.append(f"{node_id}: verification_record.checked_at must be a valid ISO-8601 timestamp")
    for digest_key in ("stdout_sha256", "stderr_sha256"):
        digest = rec.get(digest_key)
        if not isinstance(digest, str) or not SHA256_HEX_RE.match(digest):
            errors.append(f"{node_id}: verification_record.{digest_key} must be a 64-character lowercase hex digest")
    rec_sha = rec.get("record_sha256")
    if not isinstance(rec_sha, str) or not SHA256_HEX_RE.match(rec_sha):
        errors.append(f"{node_id}: verification_record.record_sha256 must be a 64-character lowercase hex digest")
    else:
        computed = compute_verification_record_hash(rec)
        if rec_sha != computed:
            errors.append(f"{node_id}: verification_record.record_sha256 mismatch (tampered or stale record)")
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
            has_record = evidence.get("verification_record") is not None
            if has_record:
                errors.extend(validate_verification_record(node_id, verify, evidence))
            elif status == "done" and evidence_mode == "executable" and not is_waived:
                errors.append(
                    f"{node_id}: executable leaf cannot be 'done' without harness verification_record "
                    "(run validate_plan.py verify <node-id>)"
                )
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
                    errors.append(f"decisions[{idx}]: state must be one of {sorted(REGISTER_DECISION_STATES)}")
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
    actual = sha256_bytes(validator_file.read_bytes())
    if actual != expected:
        return [f"validator_sha256 mismatch: state has {expected}, file has {actual}"]
    return []


def validate(state: dict) -> list[str]:
    return sorted(
        set(
            validate_structure(state)
            + validate_amendments(state)
            + validate_traceability(state)
            + validate_evidence(state)
            + validate_decisions(state)
            + validate_approval(state)
            + validate_review(state)
        )
    )


def _render_gate_summary(state: dict) -> str:
    approval = state.get("approval")
    app_s = "APPROVED" if isinstance(approval, dict) and approval.get("approved") is True else "UNAPPROVED"
    review = state.get("review")
    rev_s = review.get("state", "PENDING") if isinstance(review, dict) else "NONE"
    amend = state.get("amendments")
    if isinstance(amend, dict):
        amend_s = f"{amend.get('count', 0)}/{amend.get('hard_stop', AMENDMENT_HARD_STOP)}"
    else:
        amend_s = "0/6"
    return f"> Schema v{state.get('schema_version', SCHEMA_VERSION)} | Approval: `{app_s}` | Review: `{rev_s}` | Amendments: `{amend_s}`"


def render_tree(state: dict) -> str:
    nodes = state["nodes"]
    child_map = children_map(nodes)
    lines = [
        f"# Plan Tree: {state.get('goal', '')}",
        "",
        _render_gate_summary(state),
        "",
    ]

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
    lines = [
        f"# Tasks: {state.get('goal', '')}",
        "",
        _render_gate_summary(state),
        "",
    ]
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
    reqs_s = ", ".join(f"`{r}`" for r in node.get("requirement_ids", [])) or "(none)"
    research = node.get("research", "") or "(none)"
    spec = node.get("spec")
    spec_s = f"```json\n{json.dumps(spec, indent=2)}\n```" if spec is not None else "(none — non-leaf node)"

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
        rec = evidence.get("verification_record")
        if isinstance(rec, dict):
            head = rec.get("git_head") or "no-git"
            sha_prefix = str(rec.get("record_sha256", ""))[:12]
            de_lines.append(
                f"- **Verification record:** `{rec.get('recorded_by', '')}` "
                f"(exit `{rec.get('exit_status')}`, head `{head[:12]}`, sha `{sha_prefix}`)"
            )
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
        f"- **Requirements:** {reqs_s}",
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
    """Inspect plan_dir/nodes/ for unexpected entries."""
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


def collect_evidence_warnings(state: dict) -> list[str]:
    warnings: list[str] = []
    nodes = state.get("nodes")
    if not isinstance(nodes, dict):
        return warnings
    for node_id in sorted(nodes):
        node = nodes[node_id]
        if not isinstance(node, dict) or node.get("status") != "done":
            continue
        evidence = node.get("evidence")
        if not isinstance(evidence, dict):
            continue
        rec = evidence.get("verification_record")
        if isinstance(rec, dict) and rec.get("git_dirty") is True:
            warnings.append(
                f"{node_id}: completed with verification_record.git_dirty=true "
                "(verification ran on a dirty working tree; record_sha256 remains enforced)"
            )
    return warnings


def print_tagged(tag: str, messages: list[str]) -> None:
    for msg in messages:
        print(f"ERROR: [{tag}] {msg}", file=sys.stderr)


def print_warnings(tag: str, messages: list[str]) -> None:
    for msg in messages:
        print(f"WARNING: [{tag}] {msg}", file=sys.stderr)


def check_projections(plan_dir: Path, state: dict, write: bool) -> int:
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
            return EXIT_PROJECTION
        unexpected_names = sorted([p.name for p in deletable_orphans] + refused_entries)

    for rel_name, content in projections.items():
        projection = plan_dir / rel_name
        if projection.is_symlink() or not projection.exists() or projection.read_text(encoding="utf-8") != content:
            mismatches.append(rel_name)

    if not write:
        proj_errors = [f"{name} is out of date; run --write" for name in mismatches]
        if unexpected_names:
            prefix = "unexpected entry in minimal plan" if minimal else "unexpected entry in nodes/"
            proj_errors.extend(f"{prefix}: {name}" for name in unexpected_names)
        if proj_errors:
            print_tagged("PROJECTION", proj_errors)
            return EXIT_PROJECTION
        return EXIT_OK

    if not minimal and refused_entries:
        print_tagged(
            "PROJECTION",
            [f"refusing to delete unexpected entries in nodes/: {', '.join(refused_entries)}"],
        )
        return EXIT_PROJECTION
    if not minimal:
        nodes_dir = plan_dir / "nodes"
        nodes_dir.mkdir(exist_ok=True)
        for orphan in deletable_orphans:
            orphan.unlink()
    for rel_name, content in projections.items():
        target = plan_dir / rel_name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return EXIT_OK


def cmd_schema() -> int:
    if not SCHEMA_FILE.is_file():
        print(f"ERROR: schema file not found: {SCHEMA_FILE}", file=sys.stderr)
        return EXIT_USAGE
    sys.stdout.write(SCHEMA_FILE.read_text(encoding="utf-8"))
    return EXIT_OK


def cmd_approve(plan_dir: Path, repo_root: Path, approved_by: str, notes: str) -> int:
    if not approved_by or not approved_by.strip():
        print("ERROR: --approve requires non-empty --approved-by <name>", file=sys.stderr)
        return EXIT_USAGE
    state = load_state(plan_dir)
    code = run_all_gates(state, plan_dir, repo_root, skip_approval=True, skip_review=True)
    if code != EXIT_OK:
        return code
    proj_code = check_projections(plan_dir, state, write=False)
    if proj_code != EXIT_OK:
        return proj_code
    declared_sha = state.get("contract_sha256")
    actual_sha = contract_file_sha256(plan_dir)
    if declared_sha is not None and actual_sha is not None and actual_sha != declared_sha:
        print_tagged(
            "APPROVAL",
            [f"contract.md digest mismatch: state has {declared_sha}, file has {actual_sha}"],
        )
        return EXIT_APPROVAL

    content_hash = compute_content_hash(state)
    state["approval"] = {
        "approved": True,
        "content_sha256": content_hash,
        "approved_by": approved_by.strip(),
        "approved_at": utc_now_iso(),
        "contract_sha256": declared_sha,
        "notes": notes,
    }
    atomic_write_json(plan_dir / "state.json", state)
    print(f"Plan approved: content_sha256={content_hash} by {approved_by.strip()}")
    return EXIT_OK


def run_all_gates(
    state: dict,
    plan_dir: Path,
    repo_root: Path,
    skip_approval: bool = False,
    skip_review: bool = False,
    require_approval: bool = False,
    require_review: bool = False,
) -> int:
    struct_errors = validate_structure(state)
    validator_file, path_errors = resolve_validator_path(state, repo_root)
    digest_errors = [] if path_errors else check_validator_digest(state, validator_file)
    struct_errors = sorted(set(struct_errors + path_errors + digest_errors))
    if struct_errors:
        print_tagged("STRUCTURE", struct_errors)
        return EXIT_STRUCTURE

    amend_errors = validate_amendments(state)
    if amend_errors:
        print_tagged("AMENDMENT", amend_errors)
        return EXIT_AMENDMENT

    trace_errors = validate_traceability(state)
    if trace_errors:
        print_tagged("TRACEABILITY", trace_errors)
        return EXIT_TRACEABILITY

    evidence_errors = validate_evidence(state)
    decision_errors = validate_decisions(state)
    if evidence_errors or decision_errors:
        print_tagged("EVIDENCE", evidence_errors)
        print_tagged("DECISION", decision_errors)
        return EXIT_EVIDENCE

    if not skip_approval:
        approval_errors = validate_approval(state, plan_dir=plan_dir, require_approved=require_approval)
        if approval_errors:
            print_tagged("APPROVAL", approval_errors)
            return EXIT_APPROVAL

    if not skip_review:
        review_errors = validate_review(state, require_passed=require_review)
        if review_errors:
            print_tagged("REVIEW", review_errors)
            return EXIT_REVIEW

    return EXIT_OK


def validate_review(state: dict, require_passed: bool = False) -> list[str]:
    errors: list[str] = []
    review = state.get("review")
    must_pass = require_passed or state.get("status") in {"executing", "done"}
    if review is None:
        if must_pass:
            errors.append("review gate is missing; run review --start and review --record")
        return errors
    if not isinstance(review, dict):
        return ["review must be an object or null"]

    if not isinstance(review.get("required"), bool):
        errors.append("review.required must be a boolean")
    r_state = review.get("state")
    if r_state not in REVIEW_STATES:
        errors.append(f"review.state must be one of {sorted(REVIEW_STATES)}")
    in_progress = review.get("in_progress")
    if not isinstance(in_progress, bool):
        errors.append("review.in_progress must be a boolean")
    attempts = review.get("attempts")
    max_attempts = review.get("max_attempts")
    if not isinstance(attempts, int) or isinstance(attempts, bool) or attempts < 0:
        errors.append("review.attempts must be a non-negative integer")
        attempts = 0
    if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or not (1 <= max_attempts <= 10):
        errors.append("review.max_attempts must be an integer between 1 and 10")
        max_attempts = DEFAULT_REVIEW_MAX_ATTEMPTS
    if attempts > max_attempts:
        errors.append(f"review.attempts ({attempts}) exceeds review.max_attempts ({max_attempts})")

    checklist = review.get("checklist")
    expected_keys = set(QUALITY_CHECKLIST_IDS)
    if not isinstance(checklist, dict):
        errors.append("review.checklist must be an object with the 8 canonical checklist IDs")
        checklist = {}
    else:
        missing_keys = sorted(expected_keys - set(checklist.keys()))
        extra_keys = sorted(set(checklist.keys()) - expected_keys)
        if missing_keys:
            errors.append(f"review.checklist missing keys: {', '.join(missing_keys)}")
        if extra_keys:
            errors.append(f"review.checklist has unknown keys: {', '.join(extra_keys)}")
        for key, val in checklist.items():
            if key in expected_keys and val not in EVIDENCE_OUTCOMES:
                errors.append(f"review.checklist.{key} must be one of {sorted(EVIDENCE_OUTCOMES)}")

    findings = review.get("findings")
    has_blocker = False
    has_warning = False
    if not isinstance(findings, list):
        errors.append("review.findings must be a list")
    else:
        for idx, item in enumerate(findings):
            if not isinstance(item, dict):
                errors.append(f"review.findings[{idx}] must be an object")
                continue
            if not _is_non_empty_value(item.get("id")):
                errors.append(f"review.findings[{idx}].id must be non-empty")
            sev = item.get("severity")
            if sev not in FINDING_SEVERITIES:
                errors.append(f"review.findings[{idx}].severity must be one of {sorted(FINDING_SEVERITIES)}")
            elif sev == "blocker":
                has_blocker = True
            elif sev == "warning":
                has_warning = True
            if not _is_non_empty_value(item.get("message")):
                errors.append(f"review.findings[{idx}].message must be non-empty")

    ctx = review.get("reviewer_context")
    if ctx is not None and ctx not in REVIEW_CONTEXTS:
        errors.append(f"review.reviewer_context must be one of {sorted(REVIEW_CONTEXTS)} or null")

    if r_state in (PASSING_REVIEW_STATES | {"WAIVED_DEGRADED"}):
        if in_progress is True:
            errors.append(f"review.state {r_state!r} cannot have in_progress=true")
        content_sha = review.get("content_sha256")
        if not isinstance(content_sha, str) or not SHA256_HEX_RE.match(content_sha):
            errors.append("review.content_sha256 must be a 64-character lowercase hex digest")
        else:
            current_hash = compute_content_hash(state)
            if content_sha != current_hash:
                errors.append(
                    f"review invalidated: plan content changed since review "
                    f"(reviewed {content_sha}, current {current_hash})"
                )
        if not _is_non_empty_value(review.get("reviewer_id")):
            errors.append(f"review.state {r_state!r} requires non-empty reviewer_id")
        if not is_valid_iso8601(review.get("completed_at")):
            errors.append(f"review.state {r_state!r} requires valid ISO-8601 completed_at")
        non_pass = [k for k in QUALITY_CHECKLIST_IDS if checklist.get(k) != "PASS"]
        if non_pass:
            errors.append(f"review.state {r_state!r} requires all 8 checklist items PASS (not PASS: {', '.join(non_pass)})")
        if has_blocker:
            errors.append(f"review.state {r_state!r} cannot have blocker findings")
        if r_state == "PASS-WITH-WARNINGS" and not has_warning:
            errors.append("review.state 'PASS-WITH-WARNINGS' requires at least one warning finding")
        if r_state in PASSING_REVIEW_STATES and ctx != "fresh":
            errors.append(
                f"review.state {r_state!r} requires reviewer_context='fresh' "
                "(use WAIVED_DEGRADED with explicit approval for same_context_degraded)"
            )
        if r_state == "WAIVED_DEGRADED":
            if ctx != "same_context_degraded":
                errors.append("review.state 'WAIVED_DEGRADED' requires reviewer_context='same_context_degraded'")
            if review.get("degraded_mode_approved") is not True:
                errors.append("review.state 'WAIVED_DEGRADED' requires degraded_mode_approved=true")
            if not _is_non_empty_value(review.get("degraded_reason")):
                errors.append("review.state 'WAIVED_DEGRADED' requires non-empty degraded_reason")
            if not _is_non_empty_value(review.get("degraded_approved_by")):
                errors.append("review.state 'WAIVED_DEGRADED' requires non-empty degraded_approved_by")
    elif must_pass:
        errors.append(
            f"review gate has not passed (state={r_state!r}); require PASS, PASS-WITH-WARNINGS, or approved WAIVED_DEGRADED"
        )

    return sorted(set(errors))


def _load_json_arg(path_str: str, label: str) -> object:
    try:
        return json.loads(Path(path_str).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"missing {label} file: {path_str}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {label} file: {exc}") from exc


def cmd_review_start(
    plan_dir: Path,
    repo_root: Path,
    reviewer_id: str,
    context: str,
    max_attempts: int | None,
) -> int:
    if not reviewer_id or not reviewer_id.strip():
        print("ERROR: review --start requires non-empty --reviewer-id", file=sys.stderr)
        return EXIT_USAGE
    if context not in REVIEW_CONTEXTS:
        print(f"ERROR: --context must be one of {sorted(REVIEW_CONTEXTS)}", file=sys.stderr)
        return EXIT_USAGE
    state = load_state(plan_dir)
    code = run_all_gates(state, plan_dir, repo_root, skip_approval=True, skip_review=True)
    if code != EXIT_OK:
        return code

    existing = state.get("review") if isinstance(state.get("review"), dict) else {}
    prev_attempts = int(existing.get("attempts", 0)) if isinstance(existing.get("attempts"), int) and not isinstance(existing.get("attempts"), bool) else 0
    cap = max_attempts if max_attempts is not None else int(existing.get("max_attempts", DEFAULT_REVIEW_MAX_ATTEMPTS))
    if not (1 <= cap <= 10):
        print("ERROR: --max-attempts must be between 1 and 10", file=sys.stderr)
        return EXIT_USAGE
    if prev_attempts >= cap:
        print_tagged(
            "REVIEW",
            [f"bounded review retries exhausted ({prev_attempts}/{cap}); amend or escalate before retrying"],
        )
        return EXIT_REVIEW

    # Fail-closed crash-safe write: destroy any prior PASS verdict immediately before review runs
    content_hash = compute_content_hash(state)
    state["review"] = {
        "required": True,
        "state": "FAIL",
        "in_progress": True,
        "content_sha256": content_hash,
        "reviewer_id": reviewer_id.strip(),
        "reviewer_context": context,
        "degraded_mode_approved": False,
        "degraded_reason": "",
        "degraded_approved_by": "",
        "attempts": prev_attempts + 1,
        "max_attempts": cap,
        "started_at": utc_now_iso(),
        "completed_at": None,
        "verdict_summary": "REVIEW_IN_PROGRESS_FAIL_CLOSED",
        "findings": [
            {
                "id": "review-in-progress",
                "severity": "blocker",
                "message": "Review started; awaiting final verdict (fail-closed default).",
            }
        ],
        "checklist": {key: "UNVERIFIED" for key in QUALITY_CHECKLIST_IDS},
    }
    atomic_write_json(plan_dir / "state.json", state)
    print(f"Review started (fail-closed FAIL recorded): attempt {prev_attempts + 1}/{cap}, content_sha256={content_hash}")
    return EXIT_OK


def cmd_review_record(
    plan_dir: Path,
    repo_root: Path,
    verdict: str,
    reviewer_id: str,
    context: str,
    checklist_path: str,
    findings_path: str | None,
    summary: str,
    degraded_reason: str,
    degraded_approved_by: str,
) -> int:
    if verdict not in {"PASS", "PASS-WITH-WARNINGS", "FAIL", "WAIVED_DEGRADED"}:
        print("ERROR: --verdict must be PASS, PASS-WITH-WARNINGS, FAIL, or WAIVED_DEGRADED", file=sys.stderr)
        return EXIT_USAGE
    if not reviewer_id or not reviewer_id.strip():
        print("ERROR: review --record requires non-empty --reviewer-id", file=sys.stderr)
        return EXIT_USAGE
    if context not in REVIEW_CONTEXTS:
        print(f"ERROR: --context must be one of {sorted(REVIEW_CONTEXTS)}", file=sys.stderr)
        return EXIT_USAGE
    state = load_state(plan_dir)
    code = run_all_gates(state, plan_dir, repo_root, skip_approval=True, skip_review=True)
    if code != EXIT_OK:
        return code

    checklist = _load_json_arg(checklist_path, "checklist")
    if not isinstance(checklist, dict):
        print("ERROR: checklist JSON must be an object", file=sys.stderr)
        return EXIT_REVIEW
    expected_keys = set(QUALITY_CHECKLIST_IDS)
    if set(checklist.keys()) != expected_keys:
        missing = sorted(expected_keys - set(checklist.keys()))
        extra = sorted(set(checklist.keys()) - expected_keys)
        msgs = []
        if missing:
            msgs.append(f"missing checklist keys: {', '.join(missing)}")
        if extra:
            msgs.append(f"unknown checklist keys: {', '.join(extra)}")
        print_tagged("REVIEW", msgs)
        return EXIT_REVIEW
    for key, val in checklist.items():
        if val not in EVIDENCE_OUTCOMES:
            print_tagged("REVIEW", [f"checklist.{key} must be one of {sorted(EVIDENCE_OUTCOMES)}"])
            return EXIT_REVIEW

    findings: list = []
    if findings_path:
        loaded = _load_json_arg(findings_path, "findings")
        if not isinstance(loaded, list):
            print("ERROR: findings JSON must be a list", file=sys.stderr)
            return EXIT_REVIEW
        findings = loaded

    existing = state.get("review") if isinstance(state.get("review"), dict) else {}
    current_hash = compute_content_hash(state)
    if existing.get("in_progress") is True and existing.get("content_sha256") not in (None, current_hash):
        print_tagged("REVIEW", ["plan content changed while review was in progress; restart review --start"])
        return EXIT_REVIEW
    if existing.get("in_progress") is True and existing.get("reviewer_id") not in (None, reviewer_id.strip()):
        print_tagged("REVIEW", [f"reviewer_id {reviewer_id.strip()!r} does not match in-progress review {existing.get('reviewer_id')!r}"])
        return EXIT_REVIEW

    attempts = int(existing.get("attempts", 0)) if isinstance(existing.get("attempts"), int) and not isinstance(existing.get("attempts"), bool) else 0
    max_attempts = int(existing.get("max_attempts", DEFAULT_REVIEW_MAX_ATTEMPTS)) if isinstance(existing.get("max_attempts"), int) and not isinstance(existing.get("max_attempts"), bool) else DEFAULT_REVIEW_MAX_ATTEMPTS
    if attempts == 0:
        attempts = 1

    candidate = {
        "required": True,
        "state": verdict,
        "in_progress": False,
        "content_sha256": current_hash,
        "reviewer_id": reviewer_id.strip(),
        "reviewer_context": context,
        "degraded_mode_approved": verdict == "WAIVED_DEGRADED" and bool(degraded_approved_by.strip()) and bool(degraded_reason.strip()),
        "degraded_reason": degraded_reason.strip(),
        "degraded_approved_by": degraded_approved_by.strip(),
        "attempts": attempts,
        "max_attempts": max_attempts,
        "started_at": existing.get("started_at") or utc_now_iso(),
        "completed_at": utc_now_iso(),
        "verdict_summary": summary,
        "findings": findings,
        "checklist": checklist,
    }
    probe = dict(state)
    probe["review"] = candidate
    r_errors = validate_review(probe, require_passed=False)
    if r_errors:
        print_tagged("REVIEW", r_errors)
        return EXIT_REVIEW

    state["review"] = candidate
    atomic_write_json(plan_dir / "state.json", state)
    print(f"Review recorded: state={verdict}, reviewer={reviewer_id.strip()}, content_sha256={current_hash}")
    return EXIT_OK


def _truncate_tail(text: str, limit: int = MAX_OUTPUT_TAIL_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[-limit:]


def cmd_verify(
    plan_dir: Path,
    repo_root: Path,
    node_id: str,
    timeout: int = 120,
    mark_done: bool = False,
) -> int:
    state = load_state(plan_dir)
    # 1. Structure + amendments + traceability + approval + review gates BEFORE executing anything
    code = run_all_gates(state, plan_dir, repo_root, require_approval=True, require_review=True)
    if code != EXIT_OK:
        return code

    nodes = state["nodes"]
    if node_id not in nodes:
        print(f"ERROR: unknown node id: {node_id}", file=sys.stderr)
        return EXIT_USAGE
    node = nodes[node_id]
    if node.get("status") not in LEAF_STATUSES:
        print(f"ERROR: node {node_id} is not a leaf node (status={node.get('status')!r})", file=sys.stderr)
        return EXIT_USAGE
    verify = node.get("verify", {})
    if verify.get("evidence_mode") != "executable":
        print(
            f"ERROR: node {node_id} has evidence_mode={verify.get('evidence_mode')!r}; "
            "verify only executes 'executable' leaves",
            file=sys.stderr,
        )
        return EXIT_USAGE
    cmd = verify.get("cmd", "")
    if not isinstance(cmd, str) or not cmd.strip():
        print(f"ERROR: node {node_id} has empty verify.cmd", file=sys.stderr)
        return EXIT_USAGE
    for dep in node.get("depends_on", []):
        dep_node = nodes[dep]
        dep_waived = isinstance(dep_node.get("decision"), dict) and dep_node["decision"].get("state") == "WAIVED"
        if dep_node.get("status") != "done" and not dep_waived:
            print(f"ERROR: cannot verify {node_id}: dependency {dep} is not done (status={dep_node.get('status')!r})", file=sys.stderr)
            return EXIT_USAGE

    git_head, git_dirty = get_git_state(repo_root)
    stdout_text = ""
    stderr_text = ""
    exit_status: int | None = None
    notes = ""
    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        exit_status = proc.returncode
        stdout_text = proc.stdout or ""
        stderr_text = proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        stdout_text = (exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""))
        stderr_text = (exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or ""))
        notes = f"command timed out after {timeout}s"
    except OSError as exc:
        notes = f"command failed to spawn: {exc}"

    checked_at = utc_now_iso()
    outcome = "PASS" if exit_status == 0 else "FAIL"
    rec: dict = {
        "recorded_by": HARNESS_ID,
        "node_id": node_id,
        "command": cmd,
        "cmd_sha256": sha256_text(cmd),
        "exit_status": exit_status,
        "outcome": outcome,
        "git_head": git_head,
        "git_dirty": git_dirty,
        "checked_at": checked_at,
        "stdout_sha256": sha256_text(stdout_text),
        "stderr_sha256": sha256_text(stderr_text),
        "stdout_tail": _truncate_tail(stdout_text),
        "stderr_tail": _truncate_tail(stderr_text),
    }
    rec["record_sha256"] = compute_verification_record_hash(rec)

    short_head = git_head[:12] if git_head else "no-git"
    summary = (
        f"HARNESS PASS (exit 0, head {short_head})"
        if outcome == "PASS"
        else f"HARNESS FAIL (exit {exit_status}, head {short_head})" + (f": {notes}" if notes else "")
    )
    node["attempts"] = int(node.get("attempts", 0)) + 1
    node["evidence"] = {
        "outcome": outcome,
        "exit_status": exit_status,
        "checked_at": checked_at,
        "command": cmd,
        "fields": {
            "command": cmd,
            "exit_code": exit_status if exit_status is not None else "error",
            "summary": summary,
            "git_head": git_head or "no-git",
            "checked_at": checked_at,
            "stdout_sha256": rec["stdout_sha256"],
            "stderr_sha256": rec["stderr_sha256"],
        },
        "notes": notes,
        "verification_record": rec,
    }
    node["result"] = summary

    if outcome != "PASS":
        node["status"] = "failed"
        atomic_write_json(plan_dir / "state.json", state)
        print(f"Verification FAILED for {node_id}: {summary}", file=sys.stderr)
        return EXIT_VERIFY_FAILED

    if mark_done:
        if isinstance(node.get("decision"), dict) and node["decision"].get("state") == "AWAITING_USER_DECISION":
            atomic_write_json(plan_dir / "state.json", state)
            print_tagged("DECISION", [f"{node_id}: cannot mark done while AWAITING_USER_DECISION"])
            return EXIT_EVIDENCE
        required_fields = verify.get("required_fields", [])
        missing = [f for f in required_fields if not _is_non_empty_value(node["evidence"]["fields"].get(f))]
        rec_errs = validate_verification_record(node_id, verify, node["evidence"])
        if missing or rec_errs:
            atomic_write_json(plan_dir / "state.json", state)
            msgs = [f"{node_id}: evidence.fields missing required field {f!r} for --mark-done" for f in missing] + rec_errs
            print_tagged("EVIDENCE", msgs)
            return EXIT_EVIDENCE
        node["status"] = "done"

    atomic_write_json(plan_dir / "state.json", state)
    print(f"Verification PASS for {node_id}: {summary}" + (" [marked done]" if mark_done else ""))
    return EXIT_OK


def _node_rw_sets(node: dict) -> tuple[set[str], set[str]]:
    writes = set(node.get("writes", [])) | ({node["file"]} if node.get("file") else set())
    reads = set(node.get("reads", []))
    return reads, writes


def _active_decision_blocks(state: dict) -> dict[str, list[str]]:
    blocked_by: dict[str, list[str]] = {}
    for nid, node in state.get("nodes", {}).items():
        if not isinstance(node, dict):
            continue
        dec = node.get("decision")
        if isinstance(dec, dict) and dec.get("state") == "AWAITING_USER_DECISION":
            blocked_by.setdefault(nid, []).append(f"{nid}:AWAITING_USER_DECISION")
            for target in dec.get("blocks", []):
                if isinstance(target, str):
                    blocked_by.setdefault(target, []).append(f"{nid}:AWAITING_USER_DECISION")
    for entry in state.get("decisions", []) or []:
        if isinstance(entry, dict) and entry.get("state") == "AWAITING_USER_DECISION":
            label = f"{entry.get('id', 'decision')}:AWAITING_USER_DECISION"
            for target in entry.get("blocks", []):
                if isinstance(target, str):
                    blocked_by.setdefault(target, []).append(label)
    return {k: sorted(set(v)) for k, v in blocked_by.items()}


def compute_frontier(state: dict, plan_dir: Path | None = None) -> dict:
    nodes = state["nodes"]
    leaves = sorted(nid for nid, n in nodes.items() if isinstance(n, dict) and n.get("status") in LEAF_STATUSES)
    dec_blocks = _active_decision_blocks(state)

    ready: list[str] = []
    waiting: list[dict] = []
    blocked: list[dict] = []
    failed: list[str] = []
    completed: list[str] = []

    for nid in leaves:
        node = nodes[nid]
        status = node.get("status")
        if status == "done":
            completed.append(nid)
            continue
        if status == "failed":
            failed.append(nid)
            continue
        if status in {"blocked", "stale"} or nid in dec_blocks:
            reasons = list(dec_blocks.get(nid, []))
            if status in {"blocked", "stale"}:
                reasons.insert(0, f"status:{status}")
            blocked.append({"id": nid, "reasons": sorted(set(reasons))})
            continue
        unmet = []
        for dep in sorted(set(node.get("depends_on", []))):
            dep_node = nodes.get(dep, {})
            dep_waived = isinstance(dep_node.get("decision"), dict) and dep_node["decision"].get("state") == "WAIVED"
            if dep_node.get("status") != "done" and not dep_waived:
                unmet.append(dep)
        if unmet:
            waiting.append({"id": nid, "unmet_deps": unmet})
        else:
            ready.append(nid)

    # Deterministic greedy parallel batching with zero read/write overlap inside each batch
    batches: list[list[str]] = []
    for nid in ready:
        n_reads, n_writes = _node_rw_sets(nodes[nid])
        placed = False
        for batch in batches:
            conflict = False
            for other_id in batch:
                o_reads, o_writes = _node_rw_sets(nodes[other_id])
                if (n_writes & (o_writes | o_reads)) or (o_writes & (n_reads | n_writes)):
                    conflict = True
                    break
            if not conflict:
                batch.append(nid)
                placed = True
                break
        if not placed:
            batches.append([nid])

    approval_errors = validate_approval(state, plan_dir=plan_dir, require_approved=True)
    review_errors = validate_review(state, require_passed=True)
    gate_reasons = sorted(set(approval_errors + review_errors))

    return {
        "approval_valid": not approval_errors,
        "blocked": blocked,
        "completed": completed,
        "failed": failed,
        "gate_reasons": gate_reasons,
        "parallel_batches": batches,
        "ready": ready,
        "review_valid": not review_errors,
        "schema_version": state.get("schema_version"),
        "status": state.get("status"),
        "waiting": waiting,
    }


def cmd_next(plan_dir: Path, repo_root: Path, as_json: bool) -> int:
    state = load_state(plan_dir)
    # Validate core integrity without requiring approval/review unless status == executing
    code = run_all_gates(state, plan_dir, repo_root, skip_approval=True, skip_review=True)
    if code != EXIT_OK:
        return code

    frontier = compute_frontier(state, plan_dir=plan_dir)
    if as_json:
        print(json.dumps(frontier, sort_keys=True, indent=2))
    else:
        print(f"Schema v{frontier['schema_version']} | status={frontier['status']} | approval_valid={frontier['approval_valid']} | review_valid={frontier['review_valid']}")
        print(f"Ready ({len(frontier['ready'])}): {', '.join(frontier['ready']) or '(none)'}")
        if frontier["parallel_batches"]:
            batch_s = " | ".join("[" + ", ".join(b) + "]" for b in frontier["parallel_batches"])
            print(f"Parallel batches: {batch_s}")
        if frontier["waiting"]:
            w_s = "; ".join(f"{item['id']} (waiting on {', '.join(item['unmet_deps'])})" for item in frontier["waiting"])
            print(f"Waiting ({len(frontier['waiting'])}): {w_s}")
        if frontier["blocked"]:
            b_s = "; ".join(f"{item['id']} ({', '.join(item['reasons'])})" for item in frontier["blocked"])
            print(f"Blocked ({len(frontier['blocked'])}): {b_s}")
        if frontier["failed"]:
            print(f"Failed ({len(frontier['failed'])}): {', '.join(frontier['failed'])}")
        print(f"Completed ({len(frontier['completed'])}): {', '.join(frontier['completed']) or '(none)'}")
        if frontier["gate_reasons"]:
            print(f"Gate reasons: {'; '.join(frontier['gate_reasons'])}")

    if state.get("status") == "executing":
        if not frontier["approval_valid"]:
            return EXIT_APPROVAL
        if not frontier["review_valid"]:
            return EXIT_REVIEW
    return EXIT_OK


def render_pre_commit_hook() -> str:
    return f"""#!/bin/sh
{HOOK_BEGIN_MARKER}
set -eu

REPO_ROOT=$(git rev-parse --show-toplevel)
STAGED=$(git diff --cached --name-only --diff-filter=ACMR)
if [ -z "$STAGED" ]; then
  exit 0
fi

VALIDATOR="${{PLANNER_VALIDATOR:-}}"
if [ -z "$VALIDATOR" ] && [ -f "$REPO_ROOT/scripts/validate_plan.py" ]; then
  VALIDATOR="$REPO_ROOT/scripts/validate_plan.py"
fi
if [ -z "$VALIDATOR" ] || [ ! -f "$VALIDATOR" ]; then
  echo "WARNING: planner validator not found (set PLANNER_VALIDATOR); skipping staged plan check" >&2
  exit 0
fi

PLAN_DIRS=$(printf '%s\n' "$STAGED" | python3 -c '
import json, sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
artifact_names = {{"state.json", "contract.md", "tree.md", "tasks.md", "amendments.md"}}
dirs = set()
for line in sys.stdin:
    rel = line.strip()
    if not rel:
        continue
    p = Path(rel)
    candidate = None
    if p.name in artifact_names and len(p.parts) >= 2:
        candidate = p.parent
    elif len(p.parts) >= 3 and p.parent.name == "nodes" and p.suffix == ".md":
        candidate = p.parent.parent
    if candidate is None:
        continue
    state_file = root / candidate / "state.json"
    if not state_file.is_file():
        continue
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        dirs.add(str(candidate))
        continue
    if isinstance(data, dict) and "schema_version" in data and "nodes" in data:
        dirs.add(str(candidate))
for d in sorted(dirs):
    print(d)
' "$REPO_ROOT")

if [ -z "$PLAN_DIRS" ]; then
  exit 0
fi

STATUS=0
OLD_IFS=$IFS
IFS='
'
for plan_dir in $PLAN_DIRS; do
  [ -z "$plan_dir" ] && continue
  UNSTAGED=$(git diff --name-only -- "$plan_dir" || true)
  if [ -n "$UNSTAGED" ]; then
    echo "WARNING: partial staging detected in $plan_dir (validating on-disk directory; unstaged edits present)" >&2
  fi
  if ! python3 "$VALIDATOR" --check --repo-root "$REPO_ROOT" "$REPO_ROOT/$plan_dir"; then
    STATUS=1
  fi
done
IFS=$OLD_IFS
exit $STATUS
{HOOK_END_MARKER}
"""


def cmd_install_hook(repo_root: Path, hook_path_arg: str | None, force: bool) -> int:
    if hook_path_arg:
        hook_path = Path(hook_path_arg).resolve()
    else:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--git-path", "hooks"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            print(f"ERROR: failed to resolve git hooks path under {repo_root}: {proc.stderr.strip()}", file=sys.stderr)
            return EXIT_USAGE
        raw_hooks = Path(proc.stdout.strip())
        hooks_dir = raw_hooks if raw_hooks.is_absolute() else (repo_root / raw_hooks).resolve()
        hook_path = hooks_dir / "pre-commit"

    if hook_path.exists():
        existing = hook_path.read_text(encoding="utf-8", errors="replace")
        is_managed = HOOK_BEGIN_MARKER in existing and HOOK_END_MARKER in existing
        if not is_managed and not force:
            print(
                f"ERROR: refusing to overwrite existing non-managed hook at {hook_path} (pass --force to replace)",
                file=sys.stderr,
            )
            return EXIT_STRUCTURE

    hook_path.parent.mkdir(parents=True, exist_ok=True)
    hook_path.write_text(render_pre_commit_hook(), encoding="utf-8")
    os.chmod(hook_path, 0o755)
    print(f"Installed planner pre-commit hook: {hook_path}")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args_list = sys.argv[1:] if argv is None else argv
    if args_list and args_list[0] == "verify":
        v_parser = argparse.ArgumentParser(prog="validate_plan.py verify", description="Execute verify.cmd and record harness verification_record.")
        v_parser.add_argument("node_id")
        v_parser.add_argument("--repo-root", default=None)
        v_parser.add_argument("--timeout", type=int, default=120)
        v_parser.add_argument("--mark-done", action="store_true", help="mark node done iff passing verification_record and required_fields succeed")
        v_parser.add_argument("plan_dir", nargs="?", default=".")
        v_args = v_parser.parse_intermixed_args(args_list[1:])
        plan_dir = Path(v_args.plan_dir).resolve()
        repo_root = detect_repo_root(plan_dir, v_args.repo_root)
        try:
            return cmd_verify(plan_dir, repo_root, v_args.node_id, timeout=v_args.timeout, mark_done=v_args.mark_done)
        except ValueError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return EXIT_USAGE

    if args_list and args_list[0] == "review":
        r_parser = argparse.ArgumentParser(prog="validate_plan.py review", description="Manage crash-safe independent review gate.")
        mode_grp = r_parser.add_mutually_exclusive_group(required=True)
        mode_grp.add_argument("--start", action="store_true", help="start review and record fail-closed FAIL before reviewer runs")
        mode_grp.add_argument("--record", action="store_true", help="record final review verdict against 8-point quality checklist")
        r_parser.add_argument("--reviewer-id", required=True)
        r_parser.add_argument("--context", default="fresh", choices=sorted(REVIEW_CONTEXTS))
        r_parser.add_argument("--max-attempts", type=int, default=None)
        r_parser.add_argument("--verdict", default="")
        r_parser.add_argument("--checklist", default="")
        r_parser.add_argument("--findings", default=None)
        r_parser.add_argument("--summary", default="")
        r_parser.add_argument("--degraded-reason", default="")
        r_parser.add_argument("--degraded-approved-by", default="")
        r_parser.add_argument("--repo-root", default=None)
        r_parser.add_argument("plan_dir", nargs="?", default=".")
        r_args = r_parser.parse_intermixed_args(args_list[1:])
        plan_dir = Path(r_args.plan_dir).resolve()
        repo_root = detect_repo_root(plan_dir, r_args.repo_root)
        try:
            if r_args.start:
                return cmd_review_start(plan_dir, repo_root, r_args.reviewer_id, r_args.context, r_args.max_attempts)
            if not r_args.verdict or not r_args.checklist:
                r_parser.error("--record requires --verdict and --checklist")
            return cmd_review_record(
                plan_dir,
                repo_root,
                r_args.verdict,
                r_args.reviewer_id,
                r_args.context,
                r_args.checklist,
                r_args.findings,
                r_args.summary,
                r_args.degraded_reason,
                r_args.degraded_approved_by,
            )
        except ValueError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return EXIT_USAGE

    if args_list and args_list[0] == "next":
        n_parser = argparse.ArgumentParser(prog="validate_plan.py next", description="Report deterministic runnable dependency frontier.")
        n_parser.add_argument("--json", action="store_true", dest="as_json")
        n_parser.add_argument("--repo-root", default=None)
        n_parser.add_argument("plan_dir", nargs="?", default=".")
        n_args = n_parser.parse_intermixed_args(args_list[1:])
        plan_dir = Path(n_args.plan_dir).resolve()
        repo_root = detect_repo_root(plan_dir, n_args.repo_root)
        try:
            return cmd_next(plan_dir, repo_root, n_args.as_json)
        except ValueError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return EXIT_USAGE

    if args_list and args_list[0] == "amend":
        a_parser = argparse.ArgumentParser(prog="validate_plan.py amend", description="Record an amendment and enforce iteration limits (5=decompose, 6=hard stop).")
        a_parser.add_argument("--id", required=True, dest="amend_id")
        a_parser.add_argument("--tier", required=True, choices=sorted(AMENDMENT_TIERS))
        a_parser.add_argument("--summary", required=True)
        a_parser.add_argument("--decomposition-note", default="")
        a_parser.add_argument("--repo-root", default=None)
        a_parser.add_argument("plan_dir", nargs="?", default=".")
        a_args = a_parser.parse_intermixed_args(args_list[1:])
        plan_dir = Path(a_args.plan_dir).resolve()
        repo_root = detect_repo_root(plan_dir, a_args.repo_root)
        try:
            return cmd_amend(plan_dir, repo_root, a_args.amend_id, a_args.tier, a_args.summary, a_args.decomposition_note)
        except ValueError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return EXIT_USAGE

    if args_list and args_list[0] == "install-hook":
        h_parser = argparse.ArgumentParser(prog="validate_plan.py install-hook", description="Install staged-planner-artifact-only POSIX pre-commit hook.")
        h_parser.add_argument("--repo-root", default=None)
        h_parser.add_argument("--hook-path", default=None)
        h_parser.add_argument("--force", action="store_true")
        h_args = h_parser.parse_args(args_list[1:])
        repo_root = detect_repo_root(Path.cwd(), h_args.repo_root) if h_args.repo_root else detect_repo_root(Path.cwd() / "placeholder")
        return cmd_install_hook(repo_root, h_args.hook_path, h_args.force)
    parser = argparse.ArgumentParser(
        description="Validate, approve, review, verify, and regenerate planner projections (schema v5).",
        epilog=(
            "Subcommands: verify | review | next | amend | install-hook. Exit codes: 0=OK, 1=STRUCTURE, 2=USAGE, 3=PROJECTION, 4=EVIDENCE/DECISION, "
            "5=APPROVAL, 6=REVIEW, 7=VERIFY_FAILED, 8=AMENDMENT, 9=TRACEABILITY"
        ),
    )
    parser.add_argument("--schema", action="store_true", help="print canonical v5 JSON Schema and exit 0")
    parser.add_argument("--check", action="store_true", help="validate state and check generated projections")
    parser.add_argument("--write", action="store_true", help="validate state and write generated projections only (never mutates state.json)")
    parser.add_argument("--approve", action="store_true", help="record user approval bound to canonical plan content hash")
    parser.add_argument("--approved-by", default="", help="approver identity for --approve")
    parser.add_argument("--approval-notes", default="", help="optional notes for --approve")
    parser.add_argument("--repo-root", default=None, help="repository root used to resolve relative validator_path")
    parser.add_argument("plan_dir", nargs="?", default=".")
    args = parser.parse_intermixed_args(args_list)

    selected = sum(bool(flag) for flag in (args.schema, args.check, args.write, args.approve))
    if selected != 1:
        parser.error("choose exactly one of --schema, --check, --write, or --approve")

    if args.schema:
        return cmd_schema()

    plan_dir = Path(args.plan_dir).resolve()
    repo_root = detect_repo_root(plan_dir, args.repo_root)
    try:
        if args.approve:
            return cmd_approve(plan_dir, repo_root, args.approved_by, args.approval_notes)
        state = load_state(plan_dir)
        code = run_all_gates(state, plan_dir, repo_root)
        if code != EXIT_OK:
            return code
        proj_code = check_projections(plan_dir, state, write=args.write)
        if proj_code != EXIT_OK:
            return proj_code
        print_warnings("EVIDENCE", collect_evidence_warnings(state))
        print(f"Plan valid: {len(state['nodes'])} nodes")
        return EXIT_OK
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
