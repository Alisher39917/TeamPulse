import time
import requests
from concurrent.futures import ThreadPoolExecutor

CLICKUP_BASE = "https://api.clickup.com/api/v2"
CU_MAX_TASKS = 2000

class ClickUpError(Exception):
    """A ClickUp API call could not be completed."""


def _clickup_get(token: str, path: str, params: dict = None, base: str = None) -> dict:
    """GET one ClickUp endpoint (v2 by default), backing off on the 100 requests/min limit."""
    headers = {"Authorization": token}
    backoff = 2.0
    for _ in range(4):
        try:
            res = requests.get(f"{base or CLICKUP_BASE}/{path}", headers=headers,
                               params=params or {}, timeout=30)
        except requests.exceptions.RequestException as e:
            raise ClickUpError(f"Network error contacting ClickUp: {e}")
        if res.status_code == 429:
            time.sleep(backoff)
            backoff *= 2
            continue
        if res.status_code == 401:
            raise ClickUpError("ClickUp auth failed (401). Check your Personal API token.")
        if res.status_code == 403:
            raise ClickUpError(f"ClickUp forbidden (403) on {path}. This token cannot see that object.")
        if res.status_code != 200:
            raise ClickUpError(f"ClickUp returned {res.status_code}: {res.text[:200]}")
        try:
            return res.json()
        except ValueError:
            raise ClickUpError(f"ClickUp returned a non-JSON body for {path}")
    raise ClickUpError("ClickUp rate limit (100 requests/min) is saturated. Wait a minute and retry.")


def _clickup_teams(token: str) -> list:
    """Workspaces are called "teams" in ClickUp API v2."""
    body = _clickup_get(token, "team")
    return [{"id": str(t.get("id")), "name": t.get("name") or "Untitled workspace"}
            for t in body.get("teams", [])]


def _clickup_spaces(token: str, workspace_id: str) -> list:
    body = _clickup_get(token, f"team/{workspace_id}/space", {"archived": "false"})
    return [{"id": str(s.get("id")), "name": s.get("name") or "Untitled space"}
            for s in body.get("spaces", [])]


def _clickup_space_lists(token: str, space_id: str) -> list:
    """Every live list in a space: lists inside folders, plus folderless lists."""
    folders = _clickup_get(token, f"space/{space_id}/folder", {"archived": "false"}).get("folders", [])
    folder_ids = [str(f.get("id")) for f in folders if f.get("id")]

    def lists_in_folder(folder_id):
        body = _clickup_get(token, f"folder/{folder_id}/list", {"archived": "false"})
        return folder_id, body.get("lists", [])

    collected = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for folder_id, sub in pool.map(lists_in_folder, folder_ids):
            for lst in sub:
                collected.append({"id": str(lst.get("id")),
                                  "name": lst.get("name") or "Untitled list",
                                  "folder": lst.get("folder", {}).get("name", "")})

    folderless = _clickup_get(token, f"space/{space_id}/list", {"archived": "false"}).get("lists", [])
    for lst in folderless:
        collected.append({"id": str(lst.get("id")),
                          "name": lst.get("name") or "Untitled list",
                          "folder": ""})
    return collected


def _clickup_list_tasks(token: str, list_id: str, include_closed: bool = True,
                        include_subtasks: bool = True) -> list:
    tasks, page = [], 0
    while len(tasks) < CU_MAX_TASKS:
        body = _clickup_get(token, f"list/{list_id}/task", {
            "page": page,
            "include_closed": "true" if include_closed else "false",
            "subtasks": "true" if include_subtasks else "false",
        })
        batch = body.get("tasks", [])
        tasks.extend(batch)
        if body.get("last_page") or not batch:
            break
        page += 1
    return tasks