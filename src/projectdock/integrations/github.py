"""GitHub REST API integration, repository registration helper, and HMAC webhook verification."""

from __future__ import annotations

import fnmatch
import hashlib
import hmac
import re
from typing import Any

import httpx

from projectdock.core.config import get_settings
from projectdock.db.models import DeploymentPolicy

_GITHUB_URL_RE = re.compile(r"^(?:https?://github\.com/|git@github\.com:)?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")


def parse_github_repo(repo_input: str) -> tuple[str, str]:
    """Parse a GitHub URL or 'owner/repo' string into (owner, repo)."""
    match = _GITHUB_URL_RE.match(repo_input.strip())
    if not match:
        raise ValueError(f"Invalid GitHub repository reference: {repo_input}")
    return match.group(1), match.group(2)


def fetch_github_repo_metadata(repo_input: str, token: str | None = None) -> dict[str, Any]:
    """Fetch repository metadata from the GitHub REST API."""
    owner, repo = parse_github_repo(repo_input)
    settings = get_settings()
    auth_token = token or settings.github_token
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "ProjectDock/0.1",
    }
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"

    url = f"https://api.github.com/repos/{owner}/{repo}"
    with httpx.Client(timeout=10.0) as client:
        resp = client.get(url, headers=headers)
    if resp.status_code == 404:
        raise FileNotFoundError(f"GitHub repository '{owner}/{repo}' not found or private without token")
    if resp.status_code >= 400:
        raise RuntimeError(f"GitHub API error ({resp.status_code}): {resp.text[:200]}")
    data = resp.json()
    return {
        "full_name": data["full_name"],
        "name": data["name"],
        "description": data.get("description") or "",
        "html_url": data["html_url"],
        "clone_url": data["clone_url"],
        "default_branch": data.get("default_branch") or "main",
        "language": data.get("language"),
        "private": bool(data.get("private", False)),
        "topics": data.get("topics") or [],
    }


def verify_github_webhook_signature(secret: str, raw_body: bytes, signature_header: str | None) -> bool:
    """Verify GitHub X-Hub-Signature-256 HMAC-SHA256 header."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


def evaluate_push_policy(policy: DeploymentPolicy | None, branch: str) -> tuple[bool, str]:
    """Determine whether a push to `branch` may auto-deploy under `policy`."""
    if policy is None:
        return False, "no_policy_configured"
    if not fnmatch.fnmatch(branch, policy.branch_pattern):
        return False, f"branch_mismatch:{branch}!={policy.branch_pattern}"
    if policy.require_approval:
        return False, "approval_required"
    if not policy.auto_deploy:
        return False, "auto_deploy_disabled"
    return True, "auto_deploy_permitted"
