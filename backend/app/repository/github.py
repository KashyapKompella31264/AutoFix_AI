"""GitHub API utilities."""

import re
from http import HTTPStatus
from typing import Any

import httpx
from fastapi import HTTPException


async def get_repo_info(owner: str, repo: str, token: str | None = None) -> dict[str, Any] | None:
    """Get repository info from GitHub API."""
    headers = {"Accept": "application/vnd.github.v3+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    async with httpx.AsyncClient() as client:
        try:
            resp = await client.get(
                f"https://api.github.com/repos/{owner}/{repo}",
                headers=headers,
                timeout=10,
            )
            if resp.status_code == HTTPStatus.OK:
                value = resp.json()
                if isinstance(value, dict):
                    return {str(key): item for key, item in value.items()}
        except Exception:
            pass
    return None


async def get_issue(
    owner: str, repo: str, issue_number: int, token: str | None = None
) -> dict[str, Any] | None:
    """Get issue from GitHub API."""
    headers = {"Accept": "application/vnd.github.v3+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    async with httpx.AsyncClient() as client:
        try:
            resp = await client.get(
                f"https://api.github.com/repos/{owner}/{repo}/issues/{issue_number}",
                headers=headers,
                timeout=10,
            )
            if resp.status_code == HTTPStatus.OK:
                value = resp.json()
                if isinstance(value, dict):
                    return {str(key): item for key, item in value.items()}
        except Exception:
            pass
    return None


def parse_github_url(url: str) -> tuple[str, str] | None:
    match = re.fullmatch(r"https://github\.com/([A-Za-z0-9_-]+)/([A-Za-z0-9_.-]+)/?", url)
    return (match.group(1), match.group(2).removesuffix(".git")) if match else None


def parse_issue_url(url: str) -> tuple[str, str, int] | None:
    match = re.fullmatch(
        r"https://github\.com/([A-Za-z0-9_-]+)/([A-Za-z0-9_.-]+)/issues/([1-9][0-9]*)", url
    )
    return (match.group(1), match.group(2), int(match.group(3))) if match else None


async def resolve_issue(repo_url: str, issue_url: str) -> str:
    """Fetch only a same-repository public issue through the fixed GitHub API."""
    repository = parse_github_url(repo_url)
    issue = parse_issue_url(issue_url)
    if (
        not repository
        or not issue
        or tuple(x.casefold() for x in repository) != tuple(x.casefold() for x in issue[:2])
    ):
        raise HTTPException(
            422, "Issue URL must identify an issue in the selected GitHub repository"
        )
    data = await get_issue(*issue)
    if data is None:
        raise HTTPException(
            502, "GitHub issue could not be retrieved; provide the issue text or retry"
        )
    return (str(data.get("title", "")) + "\n" + str(data.get("body") or ""))[:16000]
