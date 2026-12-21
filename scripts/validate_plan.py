#!/usr/bin/env python3
"""Validate and optionally regenerate projections for a planner state.json."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


VERIFY_KINDS = {"command", "lint", "typecheck", "test", "file-exists", "manual"}
LEAF_STATUSES = {"atomic", "ready", "done", "failed", "blocked", "stale"}


def load_state(plan_dir: Path) -> dict:
    try:
        return json.loads((plan_dir / "state.json").read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError("missing state.json") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid state.json: {exc}") from exc


def children_map(nodes: dict) -> dict[str, list[str]]:
    result = {node_id: [] for node_id in nodes}
    for node_id, node in nodes.items():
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


def validate(state: dict) -> list[str]:
    errors: list[str] = []
    if state.get("schema_version") != 3:
        errors.append("schema_version must be 3")

    nodes = state.get("nodes")
    if not isinstance(nodes, dict) or not nodes:
        return ["nodes must be a non-empty object"]
    if "n0" not in nodes:
        errors.append("nodes must contain n0")

    limits = state.get("limits", {})
    for key in ("max_depth", "max_nodes", "max_leaves", "max_tokens"):
        if key in limits and (not isinstance(limits[key], int) or limits[key] < 1):
            errors.append(f"limits.{key} must be a positive integer")
    if isinstance(limits.get("max_nodes"), int) and len(nodes) > limits["max_nodes"]:
        errors.append("node count exceeds limits.max_nodes")

    leaves = [node_id for node_id, node in nodes.items() if node.get("status") in LEAF_STATUSES]
    if isinstance(limits.get("max_leaves"), int) and len(leaves) > limits["max_leaves"]:
        errors.append("leaf count exceeds limits.max_leaves")
    if state.get("leaf_ids") is not None and sorted(state.get("leaf_ids", [])) != sorted(leaves):
        errors.append("leaf_ids does not match node leaf statuses")

    child_map = children_map(nodes)
    for node_id, node in nodes.items():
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
        for dependency in node.get("depends_on", []):
            if dependency not in nodes:
                errors.append(f"{node_id}: missing dependency {dependency}")
        verify = node.get("verify", {})
        if verify.get("kind") not in VERIFY_KINDS:
            errors.append(f"{node_id}: invalid verify.kind")
        if verify.get("deferred_to") is not None and verify.get("deferred_to") not in nodes:
            errors.append(f"{node_id}: verify.deferred_to references a missing node")
        if node.get("status") in LEAF_STATUSES:
            spec = node.get("spec")
            if not isinstance(spec, dict):
                errors.append(f"{node_id}: atomic node needs a structured spec")
            else:
                for key in ("inputs", "outputs", "interfaces", "steps", "edge_cases", "definition_of_done"):
                    if not isinstance(spec.get(key), list):
                        errors.append(f"{node_id}: spec.{key} must be a list")
            if not isinstance(node.get("reads", []), list) or not isinstance(node.get("writes", []), list):
                errors.append(f"{node_id}: reads and writes must be lists")

    integration_id = state.get("integration_node_id")
    if integration_id not in nodes:
        errors.append("integration_node_id must reference an existing node")
    elif child_map[integration_id]:
        errors.append("integration_node_id must reference a terminal node")

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node_id: str) -> None:
        if node_id in visiting:
            errors.append(f"dependency cycle detected at {node_id}")
            return
        if node_id in visited:
            return
        visiting.add(node_id)
        for dependency in nodes[node_id].get("depends_on", []):
            if dependency in nodes:
                visit(dependency)
        visiting.remove(node_id)
        visited.add(node_id)

    for node_id in nodes:
        visit(node_id)

    leaf_nodes = [nodes[node_id] for node_id in leaves]
    ancestors = {node_id: dependency_ancestors(nodes, node_id) for node_id in nodes}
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
    leaves = [node for node in nodes.values() if node.get("status") in LEAF_STATUSES]
    leaves.sort(key=lambda node: (node.get("depth", 0), node["id"]))
    lines = [f"# Tasks: {state.get('goal', '')}", ""]
    for node in leaves:
        marker = "x" if node.get("status") == "done" else " "
        deps = node.get("depends_on", [])
        suffix = f" — deps: {', '.join(deps)}" if deps else ""
        lines.append(f"- [{marker}] [{node['id']}: {node.get('title', '')}](nodes/{node['id']}.md){suffix}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="validate and check generated projections")
    parser.add_argument("--write", action="store_true", help="validate and write generated projections")
    parser.add_argument("plan_dir", nargs="?", default=".")
    args = parser.parse_args()
    if not args.check and not args.write:
        parser.error("choose --check or --write")

    plan_dir = Path(args.plan_dir).resolve()
    try:
        state = load_state(plan_dir)
        errors = validate(state)
        if errors:
            for error in errors:
                print(f"ERROR: {error}", file=sys.stderr)
            return 1
        projections = {"tree.md": render_tree(state), "tasks.md": render_tasks(state)}
        mismatches = []
        for name, content in projections.items():
            projection = plan_dir / name
            if not projection.exists() or projection.read_text(encoding="utf-8") != content:
                mismatches.append(name)
        if args.check and mismatches:
            for name in mismatches:
                print(f"ERROR: {name} is out of date; run --write", file=sys.stderr)
            return 1
        if args.write:
            for name, content in projections.items():
                (plan_dir / name).write_text(content, encoding="utf-8")
        print(f"Plan valid: {len(state['nodes'])} nodes")
        return 0
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
