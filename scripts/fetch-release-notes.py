#!/usr/bin/env python3
"""Fetch full GitHub release notes for every release between the current Compose pin and a target tag.

Usage:
  python3 scripts/fetch-release-notes.py emhass v0.20.0
  python3 scripts/fetch-release-notes.py sigenergy2mqtt 2026.12.15
  python3 scripts/fetch-release-notes.py homeassistant 2026.12.0
  python3 scripts/fetch-release-notes.py --repo owner/repo --from v1.0.0 v1.2.0
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]

SERVICE_MAP: dict[str, tuple[Path, str, str]] = {
    # service_name: (compose_file, compose_service_key, github_repo)
    "emhass": (REPO_ROOT / "docker-compose.yml", "emhass", "davidusb-geek/emhass"),
    "sigenergy2mqtt": (
        REPO_ROOT / "docker-compose.yml",
        "sigenergy2mqtt",
        "seud0nym/sigenergy2mqtt",
    ),
    "mqtt4dsmr": (REPO_ROOT / "docker-compose.yml", "mqtt4dsmr", "antonijn/mqtt4dsmr"),
    "homeassistant": (
        REPO_ROOT / "home-assistant" / "docker-compose.yml",
        "homeassistant",
        "home-assistant/core",
    ),
}


def read_pinned_tag(compose_path: Path, service_key: str) -> str:
    """Extract the image tag for `service_key` from a docker-compose YAML without external deps."""
    lines = compose_path.read_text(encoding="utf-8").splitlines()
    in_service = False
    service_indent = -1
    for line in lines:
        stripped = line.lstrip(" ")
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(stripped)
        if not in_service:
            if re.match(rf"^{re.escape(service_key)}:\s*$", stripped):
                in_service = True
                service_indent = indent
            continue
        if indent <= service_indent:
            break
        m = re.match(r"^image:\s*['\"]?([^'\"\s#]+)['\"]?", stripped)
        if m:
            image = m.group(1)
            # Strip @sha256:... if present, then take the tag after the last ':'
            without_digest = image.split("@", 1)[0]
            if ":" not in without_digest:
                raise ValueError(f"Image has no tag for {service_key}: {image}")
            return without_digest.rsplit(":", 1)[1]
    raise ValueError(f"Could not find image for service {service_key!r} in {compose_path}")


def normalize_tag(tag: str) -> str:
    return tag.strip().lstrip("vV")


def fetch_github_releases(repo: str, *, max_pages: int = 5) -> list[dict[str, Any]]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "energy-stack-fetch-release-notes",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    releases: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        url = f"https://api.github.com/repos/{repo}/releases?per_page=100&page={page}"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                batch = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"GitHub API HTTP {exc.code} for {url}: {exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"GitHub API request failed for {url}: {exc.reason}") from exc
        if not batch:
            break
        releases.extend(batch)
        if len(batch) < 100:
            break
    return releases


def select_release_range(
    releases: list[dict[str, Any]],
    from_tag: str,
    target_tag: str,
    *,
    include_prereleases: bool = False,
) -> list[dict[str, Any]]:
    """Return releases in (from_tag, target_tag] ordered oldest -> newest.

    GitHub returns releases newest-first. We locate target_tag and from_tag in that list
    and return all matching releases strictly newer than from_tag up to and including target_tag.
    """
    filtered = [
        r
        for r in releases
        if not r.get("draft")
        and (include_prereleases or not r.get("prerelease"))
        and r.get("tag_name")
    ]
    from_norm = normalize_tag(from_tag)
    target_norm = normalize_tag(target_tag)

    target_idx = next(
        (i for i, r in enumerate(filtered) if normalize_tag(r["tag_name"]) == target_norm),
        None,
    )
    if target_idx is None:
        raise ValueError(f"Target release tag {target_tag!r} not found in GitHub releases")

    from_idx = next(
        (i for i, r in enumerate(filtered) if normalize_tag(r["tag_name"]) == from_norm),
        None,
    )
    if from_idx is None:
        raise ValueError(f"Current release tag {from_tag!r} not found in GitHub releases")

    if target_idx > from_idx:
        raise ValueError(
            f"Target tag {target_tag!r} is older than current tag {from_tag!r}"
        )

    # Slice [target_idx : from_idx] (newest -> oldest), then reverse to oldest -> newest.
    selected = filtered[target_idx:from_idx]
    selected.reverse()
    return selected


SIGNAL_RE = re.compile(
    r"\b(breaking|migration|action needed|requires?\s+a\s+token|api_token|emhass_api_token|"
    r"authorization|bearer|api_auth|deprecated|removed|non-root|allowed_hosts|"
    r"frame_ancestors|data_path|401|403)\b",
    re.IGNORECASE,
)


def trim_pr_spam(body: str) -> str:
    """Drop GitHub's auto-generated '## What's Changed' PR list so tool output isn't truncated."""
    marker = re.search(r"^##\s+What's Changed\b", body, re.MULTILINE)
    if marker:
        return body[: marker.start()].rstrip()
    return body.strip()


def format_release_notes(
    repo: str,
    from_tag: str,
    target_tag: str,
    releases: list[dict[str, Any]],
    *,
    full: bool = False,
) -> str:
    tags = [r["tag_name"] for r in releases]
    signal_lines: list[str] = []
    rendered_bodies: list[tuple[dict[str, Any], str]] = []
    for r in releases:
        raw_body = (r.get("body") or "(empty release body)").replace("\r\n", "\n").strip()
        body = raw_body if full else trim_pr_spam(raw_body)
        rendered_bodies.append((r, body))
        for line in body.splitlines():
            clean = line.strip()
            if clean and SIGNAL_RE.search(clean):
                signal_lines.append(f"- [{r['tag_name']}] {clean}")

    lines = [
        f"# Release Notes: {repo} ({from_tag} -> {target_tag})",
        f"Releases included ({len(releases)}): {', '.join(tags) if tags else '(none)'}",
        "",
    ]
    if signal_lines:
        lines.append("## High-Signal Breaking / Auth / Migration Lines")
        lines.extend(signal_lines)
        lines.append("")

    for r, body in rendered_bodies:
        tag = r["tag_name"]
        published = (r.get("published_at") or "")[:10]
        url = r.get("html_url") or ""
        lines.extend(
            [
                "=" * 72,
                f"## {tag} ({published}) — {url}",
                "=" * 72,
                body,
                "",
            ]
        )
    return "\n".join(lines)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch full GitHub release notes for all releases in (current, target]."
    )
    parser.add_argument(
        "service",
        nargs="?",
        choices=sorted(SERVICE_MAP.keys()),
        help="Pinned service name (reads current tag from docker-compose.yml).",
    )
    parser.add_argument("target_tag", help="Target release tag (e.g. v0.20.0).")
    parser.add_argument("--repo", help="GitHub owner/repo (overrides service map).")
    parser.add_argument(
        "--from",
        dest="from_tag",
        help="Current release tag (overrides reading from docker-compose.yml).",
    )
    parser.add_argument(
        "--include-prereleases",
        action="store_true",
        help="Include GitHub prerelease tags.",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Keep GitHub's auto-generated 'What's Changed' PR list.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)

    if args.service:
        compose_path, service_key, default_repo = SERVICE_MAP[args.service]
        repo = args.repo or default_repo
        from_tag = args.from_tag or read_pinned_tag(compose_path, service_key)
    else:
        if not args.repo or not args.from_tag:
            print(
                "Error: specify a service name or both --repo and --from.",
                file=sys.stderr,
            )
            return 2
        repo = args.repo
        from_tag = args.from_tag

    releases = fetch_github_releases(repo)
    selected = select_release_range(
        releases,
        from_tag,
        args.target_tag,
        include_prereleases=args.include_prereleases,
    )
    print(format_release_notes(repo, from_tag, args.target_tag, selected, full=args.full))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
