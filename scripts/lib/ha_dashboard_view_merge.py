"""Idempotently upsert a Lovelace view into an existing YAML dashboard."""

from __future__ import annotations

import argparse
from io import StringIO
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.default_flow_style = False
    y.width = 4096
    return y


def upsert_dashboard_view(dashboard_text: str, view_text: str) -> str:
    y = _yaml()
    dash = y.load(dashboard_text)
    view = y.load(view_text)
    if not isinstance(dash, CommentedMap):
        raise ValueError("dashboard root must be a mapping")
    if not isinstance(view, CommentedMap) or not view.get("path"):
        raise ValueError("view must be a mapping with a non-empty 'path'")

    views = dash.get("views")
    if views is None:
        views = CommentedSeq()
        dash["views"] = views
    if not isinstance(views, list):
        raise ValueError("dashboard 'views' must be a list")

    target_path = view["path"]
    new_views = CommentedSeq()
    inserted = False
    for existing in views:
        if isinstance(existing, dict) and existing.get("path") == target_path:
            if not inserted:
                new_views.append(view)
                inserted = True
        else:
            new_views.append(existing)
    if not inserted:
        new_views.append(view)
    dash["views"] = new_views

    buf = StringIO()
    y.dump(dash, buf)
    return buf.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", required=True, type=Path)
    parser.add_argument("--view", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    merged = upsert_dashboard_view(
        args.live.read_text(encoding="utf-8"),
        args.view.read_text(encoding="utf-8"),
    )
    args.out.write_text(merged, encoding="utf-8")


if __name__ == "__main__":
    main()
