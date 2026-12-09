#!/usr/bin/env python3
"""讀取 Yab session，搜尋 Sidebar 名稱並聚焦既有分頁。"""
import argparse
import glob
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from urllib.parse import urlparse
import uuid
import queue
import threading

import chromium

ROOT = Path(__file__).resolve().parent

DEFAULT_CONFIG = {
    "session_glob": "~/Library/Application Support/Yab/session-*.json",
    "yab_path": "~/.local/bin/yab",
    "max_results": 5000,
    "app_path": "/Applications/Yab.app",
    "include_yab": True,
    "include_chrome": True,
    "include_edge": False,
}

STATUS_ORDER = {"pinned": 0, "kept": 1, "tab": 2}
STATUS_LABELS = {"pinned": "Pinned", "kept": "Kept", "tab": ""}
STATUS_FILTER_LABELS = {"ALL": "All Types", "pinned": "Pinned", "kept": "Kept", "tab": "Tabs"}
SORT_MODES = ("recent_desc", "recent_asc", "title_asc", "title_desc")
DEFAULT_SORT_MODE = "recent_desc"
SORT_LABELS = {
    "recent_desc": "Time ↓",
    "recent_asc": "Time ↑",
    "title_asc": "A–Z",
    "title_desc": "Z–A",
}
STATUS_ICONS = {
    "pinned": ({"type": "symbol", "src": "pin.fill"}, "systemOrangeColor"),
    "kept": ({"type": "symbol", "src": "bookmark.fill"}, "systemBlueColor"),
    "tab": ({"type": "symbol", "src": "globe"}, "secondaryLabelColor"),
}
SPECIAL_SPACE_LABELS = {
    "00000000-0000-0000-0000-000000000A11": "★ Global",
}


def read_icon_index(config):
    icons_dir = Path(os.path.expanduser(config["session_glob"])).parent / "icons"
    if not icons_dir.is_dir():
        return {}
    index = {}
    try:
        for entry in icons_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() == ".png":
                index[entry.name.lower()] = str(entry)
    except OSError:
        return {}
    return index


def resolve_favicon(url, icon_index):
    if not icon_index or not isinstance(url, str):
        return None
    host = (urlparse(url).hostname or "").strip().lower()
    if not host:
        return None
    candidates = [f"{host}.png"]
    if host.startswith("www."):
        candidates.append(f"{host[4:]}.png")
    else:
        candidates.append(f"www.{host}.png")
    for name in candidates:
        path = icon_index.get(name)
        if path:
            return path
    return None


def ui_space_label(space_id, space_names):
    if space_id in space_names:
        return space_names[space_id]
    if space_id == "BROWSER:YAB":
        return "Yab"
    for spec in chromium.BROWSERS.values():
        if space_id == spec["space"]:
            return spec["label"]
    if space_id in SPECIAL_SPACE_LABELS:
        return SPECIAL_SPACE_LABELS[space_id]
    return f"Space {space_id[:6]}"


def _parse_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    return default


def load_config(path=ROOT / "config.json", env=None):
    config = dict(DEFAULT_CONFIG)
    if path and Path(path).is_file():
        with open(path, encoding="utf-8") as stream:
            config.update(json.load(stream))
    source_env = os.environ if env is None else env
    for key in ("session_glob", "yab_path", "app_path"):
        val = source_env.get(key)
        if isinstance(val, str) and val.strip():
            config[key] = val.strip()
    raw_max = source_env.get("max_results")
    if isinstance(raw_max, str) and raw_max.strip():
        try:
            config["max_results"] = max(1, int(raw_max.strip()))
        except ValueError:
            pass
    for bool_key in ("include_yab", "include_chrome", "include_edge"):
        if bool_key in source_env and str(source_env[bool_key]).strip() != "":
            config[bool_key] = _parse_bool(source_env[bool_key], default=config[bool_key])
    return config


def read_space_labels(config):
    path = Path(os.path.expanduser(config["session_glob"])).parent / "spaces.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("spaces.json must be a JSON array")
        names = {}
        for row in data:
            if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not row["name"].strip():
                continue
            try:
                icon = row.get("icon")
                prefix = icon.strip() + " " if isinstance(icon, str) and icon.strip() else ""
                names[str(uuid.UUID(row["id"])).upper()] = prefix + row["name"]
            except (KeyError, ValueError, TypeError, AttributeError):
                continue
        return names
    except (OSError, ValueError) as exc:
        print(f"Failed to read Space names, falling back to UUIDs: {exc}", file=sys.stderr)
        return {}


def read_tabs(config):
    tabs, warnings, seen = [], [], set()
    for filename in sorted(glob.glob(os.path.expanduser(config["session_glob"]))):
        try:
            space = str(uuid.UUID(Path(filename).stem.removeprefix("session-"))).upper()
            data = json.loads(Path(filename).read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("tabs"), list):
                raise ValueError("tabs must be a JSON array")
            for idx, row in enumerate(data["tabs"]):
                # folder 字串是所屬資料夾 UUID，不能據此排除分頁。
                if not isinstance(row, dict) or row.get("folder") is True:
                    continue
                url = row.get("url") or row.get("home")
                tab_id = row.get("id")
                if not isinstance(url, str) or not url or not isinstance(tab_id, str) or not tab_id:
                    continue
                key = (space, tab_id)
                if key in seen:
                    continue
                seen.add(key)
                text = lambda field: row.get(field) if isinstance(row.get(field), str) else ""
                raw_seen = row.get("seen")
                seen_ts = float(raw_seen) if isinstance(raw_seen, (int, float)) else 0.0
                tabs.append(dict(space=space, id=tab_id, url=url, name=text("name"),
                                 title=text("title"), homeTitle=text("homeTitle"),
                                 seen=seen_ts, order=idx,
                                 status="pinned" if row.get("pin") else "kept" if row.get("kept") else "tab"))
        except (OSError, ValueError, TypeError) as exc:
            warnings.append(f"{Path(filename).name}: {exc}")
    return tabs, warnings


def display_title(row):
    return row["name"] or row["title"] or row["homeTitle"] or "Untitled Tab"


def rank(row, query):
    words = query.casefold().split()
    title = display_title(row).casefold()
    if not words:
        return 0
    if not all(word in title for word in words):
        return None
    phrase = " ".join(words)
    return 0 if title == phrase else 1 if title.startswith(phrase) else 2


def search(config, query):
    rows, warnings = read_tabs(config)
    space_names = read_space_labels(config)
    matches = [(rank(row, query), row) for row in rows]
    matches = sorted((entry for entry in matches if entry[0] is not None),
                     key=lambda entry: (entry[0], (entry[1]["name"] or entry[1]["title"]).casefold(), entry[1]["space"], entry[1]["id"]))
    items = []
    for _, row in matches[:config.get("max_results", 200)]:
        payload = json.dumps(dict(action="focus", **row), ensure_ascii=False)
        items.append({"uid": row["space"] + ":" + row["id"],
                      "title": display_title(row),
                      "subtitle": f"{space_names.get(row['space'], row['space'])}-{row['status']}: {row['url']}",
                      "icon": {"type": "fileicon", "path": config.get("app_path", "/Applications/Yab.app")},
                      "arg": payload, "valid": True,
                      "text": {"copy": row["url"], "largetype": row["url"]},
                      "mods": {"ctrl": {"valid": True, "subtitle": "Copy URL", "arg": json.dumps({"action": "copy", "url": row["url"]}, ensure_ascii=False)}}})
    if not items:
        items.append({"title": "No matching Yab tabs" if rows else "No Yab tabs found", "subtitle": "Check your query or session_glob setting", "valid": False})
    if warnings:
        items.append({"title": f"Skipped {len(warnings)} unreadable session(s)", "subtitle": "See Alfred Debugger for details", "valid": False})
        print("\n".join(warnings), file=sys.stderr)
    return {"items": items}


def executable(config):
    requested = os.path.expanduser(config.get("yab_path", ""))
    candidates = [requested, shutil.which("yab"), str(Path.home()/".local/bin/yab"), "/opt/homebrew/bin/yab", "/usr/local/bin/yab"]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise ValueError("yab executable not found; configure yab_path in Workflow Configuration")


class YabMCP:
    """具逾時與程序清理的本機 MCP 連線。"""

    def __init__(self, yab):
        self.yab = yab

    def __enter__(self):
        self.process = subprocess.Popen(
            [self.yab, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, bufsize=1,
        )
        self.messages = queue.Queue()
        self.request_id = 0

        def read():
            try:
                for line in self.process.stdout:
                    self.messages.put(line)
            finally:
                self.messages.put(None)

        threading.Thread(target=read, daemon=True).start()
        try:
            self.rpc("initialize", {
                "protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "alfred-yab", "version": "1.0"},
            })
            self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *args):
        self.process.terminate()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def rpc(self, method, params, timeout=30):
        self.request_id += 1
        self.send({"jsonrpc": "2.0", "id": self.request_id,
                   "method": method, "params": params})
        deadline = time.monotonic() + timeout
        while True:
            try:
                line = self.messages.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                raise RuntimeError("Yab MCP timed out; check if Yab is waiting for approval") from None
            if line is None:
                raise RuntimeError("Yab MCP connection closed")
            response = json.loads(line)
            if response.get("id") != self.request_id:
                continue
            if "error" in response:
                raise RuntimeError(str(response["error"]))
            return response.get("result", {})

    def call(self, name, arguments):
        result = self.rpc("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise RuntimeError(json.dumps(result, ensure_ascii=False))
        if isinstance(result.get("structuredContent"), dict):
            return result["structuredContent"]
        for item in result.get("content", []):
            if item.get("type") == "text":
                try:
                    return json.loads(item["text"])
                except json.JSONDecodeError:
                    continue
        raise RuntimeError("Unrecognized JSON response from Yab: " + str(result))


def switch_space(yab, space_id):
    """原生切換 Space，回讀 activeSpaceId 確認後才允許聚焦分頁。"""
    space_id = str(uuid.UUID(space_id)).upper()
    with YabMCP(yab) as client:
        context = client.call("native_context", {"section": "summary", "limit": 1})
        if context.get("activeSpaceId", "").upper() == space_id:
            return
        if not any(s.get("id", "").upper() == space_id for s in context.get("spaces", [])):
            raise RuntimeError("Space not found in Yab: " + space_id)
        result = client.call("native_apply", {
            "action": "space.switch",
            "arguments": {},
            "requestId": str(uuid.uuid4()),
            "target": {"kind": "space", "id": space_id},
        })
        for attempt in range(12):
            context = client.call("native_context", {"section": "summary", "limit": 1})
            if context.get("activeSpaceId", "").upper() == space_id:
                return
            time.sleep(0.15)
        raise RuntimeError("Space switch was not confirmed; aborted tab focus. Response: " +
                           json.dumps(result, ensure_ascii=False))


def focus_tab(yab, tab_id, retries=12):
    """等待目標 Tab 在切換後可被 CLI 找到"""
    command = f"return tab({json.dumps(tab_id)}).show()"

    for attempt in range(retries):
        result = subprocess.run(
            [yab, "exec", command],
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode == 0:
            return True

        # 若 CLI 暫時找不到 Tab，稍後再試
        if "no tab" not in result.stderr.lower():
            raise RuntimeError(
                result.stderr.strip() or result.stdout.strip()
            )

        time.sleep(0.15)

    return False


def act(config, payload, dry_run=False):
    if payload.get("action") == "copy":
        url = payload.get("url")
        if not isinstance(url, str) or not url:
            raise ValueError("Missing URL")
        if dry_run:
            return {"command": ["/usr/bin/pbcopy"], "input": url}
        subprocess.run(["/usr/bin/pbcopy"], input=url, text=True, check=True, timeout=10)
        return None
    if payload.get("action") != "focus":
        raise ValueError("Unknown action")
    rows, _ = read_tabs(config)
    if not any(row["space"] == payload.get("space") and row["id"] == payload.get("id") for row in rows):
        raise ValueError("Tab no longer exists; please reload")
    yab = executable(config)
    space = str(uuid.UUID(payload["space"])).upper()
    activate_command = ["/usr/bin/open", "-a", os.path.expanduser(config.get("app_path", "/Applications/Yab.app"))]
    if dry_run:
        return {
            "mcp_command": [yab, "mcp"],
            "switch": {"action": "space.switch", "arguments": {},
                       "target": {"kind": "space", "id": space}},
            "verify": {"activeSpaceId": space},
            "focus_command": [yab, "exec", "return tab(" + json.dumps(payload["id"]) + ").show()"],
            "activate_command": activate_command,
        }
    switch_space(yab, space)
    if not focus_tab(yab, payload["id"]):
        raise RuntimeError("Tab not found after switching Space; please reload")
    subprocess.run(activate_command, check=True, capture_output=True, text=True, timeout=10)


_CJK_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]+")


def build_search_text(title, space_label):
    base = f"{title} {space_label}".strip()
    extras = []
    seen = set()
    for match in _CJK_RUN_RE.finditer(base):
        run = match.group(0)
        variants = [run]
        if "臺" in run:
            variants.append(run.replace("臺", "台"))
        for variant in variants:
            start = 1 if variant == run else 0
            for idx in range(start, len(variant)):
                token = variant[idx : idx + 16]
                if token not in seen:
                    seen.add(token)
                    extras.append(token)
    return f"{base} {' '.join(extras)}" if extras else base


def _clean_arg(value):
    if not isinstance(value, str):
        return ""
    stripped = value.strip()
    return "" if stripped == "<null>" else stripped


def resolve_sort_mode(sort_mode, current_mode=DEFAULT_SORT_MODE):
    cleaned = _clean_arg(sort_mode).lower()
    if cleaned == "next":
        base = _clean_arg(current_mode).lower()
        idx = SORT_MODES.index(base) if base in SORT_MODES else 0
        return SORT_MODES[(idx + 1) % len(SORT_MODES)]
    return cleaned if cleaned in SORT_MODES else DEFAULT_SORT_MODE


def read_browser_tabs(config):
    extra_rows, extra_warnings, active_browser_keys = [], [], []
    enabled = [
        ("chrome", config.get("include_chrome", False)),
        ("edge", config.get("include_edge", False)),
    ]
    for browser_key, is_enabled in enabled:
        if not is_enabled:
            continue
        rows, warns = chromium.read_tabs(browser_key)
        extra_warnings.extend(warns)
        if rows:
            extra_rows.extend(rows)
            active_browser_keys.append(browser_key)
    return extra_rows, extra_warnings, active_browser_keys


def build_ui_rows(config, space_filter="ALL", status_filter="ALL", sort_mode=DEFAULT_SORT_MODE):
    include_yab = config.get("include_yab", True)
    icon_index = read_icon_index(config)
    rows, warnings, space_names = [], [], {}
    if include_yab:
        rows, warnings = read_tabs(config)
        space_names = read_space_labels(config)
        # When spaces.json is available, exclude orphaned session files whose Space no longer exists in Yab
        if space_names:
            rows = [row for row in rows if row["space"] in space_names]
        for row in rows:
            row.setdefault("browser", "yab")

    # Preserve spaces.json order, then append any space IDs only present in sessions
    seen_spaces = []
    seen_set = set()
    for space_id in space_names:
        if space_id not in seen_set:
            seen_spaces.append(space_id)
            seen_set.add(space_id)
    for row in rows:
        if row["space"] not in seen_set:
            seen_spaces.append(row["space"])
            seen_set.add(row["space"])

    browser_rows, browser_warnings, active_browser_keys = read_browser_tabs(config)
    rows.extend(browser_rows)
    warnings.extend(browser_warnings)

    valid_scopes = set(seen_set)
    picker_items = [{"text": "All  ⌃0", "value": "ALL"}]
    for idx, space_id in enumerate(seen_spaces, start=1):
        label = ui_space_label(space_id, space_names)
        suffix = f"  ⌃{idx}" if idx <= 9 else ""
        picker_items.append({"text": f"{label}{suffix}", "value": space_id})

    if active_browser_keys:
        if seen_spaces:
            picker_items.append({"type": "separator"})
        if include_yab and seen_spaces:
            picker_items.append({"text": "Yab  ⌘⌥Y", "value": "BROWSER:YAB"})
            valid_scopes.add("BROWSER:YAB")
        for browser_key in active_browser_keys:
            spec = chromium.BROWSERS[browser_key]
            picker_items.append({"text": f"{spec['label']}  {spec['shortcut']}", "value": spec["space"]})
            valid_scopes.add(spec["space"])

    requested = _clean_arg(space_filter).upper()
    if requested.startswith("INDEX:"):
        try:
            pos = int(requested.split(":", 1)[1]) - 1
            effective_space = seen_spaces[pos] if 0 <= pos < len(seen_spaces) else "ALL"
        except ValueError:
            effective_space = "ALL"
    else:
        effective_space = requested if requested in valid_scopes else "ALL"

    requested_status = _clean_arg(status_filter).lower()
    effective_status = requested_status if requested_status in STATUS_ORDER else "ALL"

    effective_sort = resolve_sort_mode(sort_mode)

    if effective_sort == "recent_asc":
        sorted_rows = sorted(
            rows,
            key=lambda row: (
                row.get("seen", 0.0),
                display_title(row).casefold(),
                row["space"],
                row["id"],
            ),
        )
    elif effective_sort == "title_asc":
        sorted_rows = sorted(
            rows,
            key=lambda row: (
                display_title(row).casefold(),
                row["space"],
                row["id"],
            ),
        )
    elif effective_sort == "title_desc":
        sorted_rows = sorted(
            rows,
            key=lambda row: (
                display_title(row).casefold(),
                row["space"],
                row["id"],
            ),
            reverse=True,
        )
    else:
        sorted_rows = sorted(
            rows,
            key=lambda row: (
                -row.get("seen", 0.0),
                display_title(row).casefold(),
                row["space"],
                row["id"],
            ),
        )

    ui_rows = []
    max_results = config.get("max_results", 5000)
    show_space_badge = effective_space in ("ALL", "BROWSER:YAB")
    for row in sorted_rows:
        if effective_space == "BROWSER:YAB":
            if row.get("browser", "yab") != "yab":
                continue
        elif effective_space != "ALL" and row["space"] != effective_space:
            continue
        if effective_status != "ALL" and row["status"] != effective_status:
            continue
        title = display_title(row)
        browser_key = row.get("browser", "yab")
        space_label = ui_space_label(row["space"], space_names)
        status_image, status_tint = STATUS_ICONS.get(row["status"], STATUS_ICONS["tab"])
        favicon_path = resolve_favicon(row["url"], icon_index)
        if favicon_path:
            favicon_image = {"type": "file", "src": favicon_path}
        elif browser_key in chromium.BROWSERS:
            favicon_image = {"type": "fileicon", "src": chromium.BROWSERS[browser_key]["app_path"]}
        else:
            favicon_image = {"type": "symbol", "src": "safari"}
        if browser_key in chromium.BROWSERS:
            browser_app_path = chromium.BROWSERS[browser_key]["app_path"]
            profile_label = row.get("profile", "")
            badge_text = profile_label
            search_context = f"{space_label} {profile_label}".strip()
        else:
            browser_app_path = os.path.expanduser(config.get("app_path", "/Applications/Yab.app"))
            badge_text = space_label if show_space_badge else ""
            search_context = space_label
        browser_icon_image = {"type": "fileicon", "src": browser_app_path} if show_space_badge else None
        ui_rows.append({
            "uid": f"{row['space']}:{row['id']}",
            "status_icon.image": status_image,
            "status_icon.contenttintcolour": status_tint,
            "row_icon.image": favicon_image,
            "row_icon.contenttintcolour": "secondaryLabelColor",
            "browser_icon.image": browser_icon_image,
            "title.text": title,
            "url_label.text": row["url"],
            "space_badge.text": badge_text,
            "search_text": build_search_text(title, search_context),
            "browser": browser_key,
            "window_id": str(row.get("window_id", "")),
            "profile_dir": str(row.get("profile_dir", "")),
            "space": row["space"],
            "tab_id": row["id"],
            "url": row["url"],
            "space_label": space_label,
            "title": title,
        })
        if len(ui_rows) >= max_results:
            break

    return ui_rows, picker_items, effective_space, effective_status, effective_sort, warnings, len(rows)


def ui_load_action(config, space_filter="ALL", status_filter="ALL", sort_mode=DEFAULT_SORT_MODE, current_sort=DEFAULT_SORT_MODE):
    try:
        resolved_sort = resolve_sort_mode(sort_mode, current_mode=current_sort)
        ui_rows, picker_items, effective_space, effective_status, effective_sort, warnings, total_count = build_ui_rows(
            config, space_filter=space_filter, status_filter=status_filter, sort_mode=resolved_sort
        )
        if effective_space == "ALL":
            scope_parts = ["All Spaces"]
        else:
            space_names = read_space_labels(config)
            scope_parts = [ui_space_label(effective_space, space_names)]
        if effective_status != "ALL":
            scope_parts.append(STATUS_FILTER_LABELS.get(effective_status, effective_status))
        status_text = f"{' · '.join(scope_parts)} · {len(ui_rows)} / {total_count} tabs"
        if warnings:
            status_text += f" (skipped {len(warnings)} invalid session{'s' if len(warnings) != 1 else ''})"
            print("\n".join(warnings), file=sys.stderr)
        placeholder = "No matching tabs" if total_count else "No tabs found — enable a browser in Configure Workflow"
        return {
            "variables": {
                "sort_mode": effective_sort,
            },
            "update": {
                "ids": {
                    "tabs": {"data": {"src": ui_rows}, "placeholder": placeholder},
                    "space_picker": {"items": picker_items, "selected": effective_space},
                    "type_picker": {"selected": effective_status},
                    "sort_picker": {"selected": effective_sort},
                    "status_label": {"text": status_text, "colour": "secondaryLabelColor"},
                }
            },
            "functions": {
                "ids": {
                    "tabs": ["filterdata", "selectfirst"],
                }
            },
        }
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return {
            "update": {
                "ids": {
                    "tabs": {"data": {"src": []}, "placeholder": "Failed to load tabs"},
                    "status_label": {"text": f"⚠ Load failed: {exc}", "colour": "systemRedColor"},
                }
            },
            "sound": {"src": "Basso"},
        }


def ui_focus_action(config, space, tab_id, title="", space_label="", browser="yab", window_id="", url="", profile_dir=""):
    space = _clean_arg(space)
    tab_id = _clean_arg(tab_id)
    browser = _clean_arg(browser).lower() or "yab"
    window_id = _clean_arg(window_id)
    url = _clean_arg(url)
    profile_dir = _clean_arg(profile_dir)
    if not space or not tab_id:
        return {
            "update": {
                "ids": {
                    "status_label": {"text": "Select a tab first", "colour": "secondaryLabelColor"},
                }
            }
        }
    try:
        if browser in chromium.BROWSERS:
            chromium.focus_tab(browser, window_id=window_id, tab_id=tab_id, url=url, profile_dir=profile_dir)
        else:
            act(config, {"action": "focus", "space": space, "id": tab_id})
        return {"finish": {}}
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
        detail = getattr(exc, "stderr", None) or str(exc)
        print(detail, file=sys.stderr)
        return {
            "update": {
                "ids": {
                    "status_label": {"text": f"⚠ Switch failed: {detail} (press ⌘R to reload)", "colour": "systemRedColor"},
                }
            },
            "sound": {"src": "Basso"},
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["search", "action"])
    parser.add_argument("value", nargs="?", default="")
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        result = search(config, args.value) if args.mode == "search" else act(config, json.loads(args.value), args.dry_run)
        if result is not None:
            print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
        detail = getattr(exc, "stderr", None) or str(exc)
        print(detail, file=sys.stderr)
        if args.mode == "search":
            print(json.dumps({"items": [{"title": "Yab Workflow configuration or read error", "subtitle": str(detail), "valid": False}]}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
