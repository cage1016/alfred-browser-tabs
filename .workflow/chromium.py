#!/usr/bin/env python3
"""Chromium-based browser provider (Google Chrome, Microsoft Edge) via JXA and Bookmarks JSON."""
import glob
import hashlib
import json
import os
from pathlib import Path
import subprocess

BROWSERS = {
    "chrome": {
        "space": "BROWSER:CHROME",
        "app_name": "Google Chrome",
        "app_path": "/Applications/Google Chrome.app",
        "label": "Chrome",
        "shortcut": "⌘⌥C",
        "bookmarks_glob": "~/Library/Application Support/Google/Chrome/*/Bookmarks",
        "local_state": "~/Library/Application Support/Google/Chrome/Local State",
    },
    "edge": {
        "space": "BROWSER:EDGE",
        "app_name": "Microsoft Edge",
        "app_path": "/Applications/Microsoft Edge.app",
        "label": "Edge",
        "shortcut": "⌘⌥E",
        "bookmarks_glob": "~/Library/Application Support/Microsoft Edge/*/Bookmarks",
        "local_state": "~/Library/Application Support/Microsoft Edge/Local State",
    },
}

_WEBKIT_EPOCH_OFFSET = 11644473600.0

_LIST_TABS_JXA = r"""
function run(argv) {
  var appName = argv[0];
  var app = Application(appName);
  if (!app.running()) {
    return "[]";
  }
  var out = [];
  var wins = app.windows();
  for (var wi = 0; wi < wins.length; wi++) {
    var win = wins[wi];
    var winId = "";
    try { winId = String(win.id()); } catch (e) { winId = String(wi); }
    var tabs = [];
    try { tabs = win.tabs(); } catch (e) { continue; }
    for (var ti = 0; ti < tabs.length; ti++) {
      var tab = tabs[ti];
      var url = "";
      var title = "";
      var tabId = "";
      try { url = String(tab.url() || ""); } catch (e) {}
      if (!url) continue;
      try { title = String(tab.title() || ""); } catch (e) {}
      try { tabId = String(tab.id()); } catch (e) { tabId = winId + ":" + ti; }
      out.push({
        window_id: winId,
        window_index: wi + 1,
        tab_index: ti + 1,
        id: tabId,
        url: url,
        title: title
      });
    }
  }
  return JSON.stringify(out);
}
"""

_FOCUS_TAB_JXA = r"""
function run(argv) {
  var appName = argv[0];
  var targetWinId = argv[1] || "";
  var targetTabId = argv[2] || "";
  var targetUrl = argv[3] || "";
  var app = Application(appName);
  if (!app.running()) {
    throw new Error(appName + " is not running");
  }
  var wins = app.windows();
  var fallback = null;
  for (var wi = 0; wi < wins.length; wi++) {
    var win = wins[wi];
    var winId = "";
    try { winId = String(win.id()); } catch (e) {}
    var tabs = [];
    try { tabs = win.tabs(); } catch (e) { continue; }
    for (var ti = 0; ti < tabs.length; ti++) {
      var tab = tabs[ti];
      var tabId = "";
      var url = "";
      try { tabId = String(tab.id()); } catch (e) {}
      try { url = String(tab.url() || ""); } catch (e) {}
      var idMatch = targetTabId && tabId === targetTabId;
      var winMatch = !targetWinId || winId === targetWinId;
      if (idMatch && winMatch) {
        win.activeTabIndex = ti + 1;
        win.index = 1;
        app.activate();
        return "ok";
      }
      if (!fallback && (idMatch || (targetUrl && url === targetUrl))) {
        fallback = { win: win, tabIndex: ti + 1 };
      }
    }
  }
  if (fallback) {
    fallback.win.activeTabIndex = fallback.tabIndex;
    fallback.win.index = 1;
    app.activate();
    return "ok";
  }
  throw new Error("Tab not found in " + appName + "; please reload");
}
"""


def webkit_to_unix(raw_ts):
    if raw_ts is None:
        return 0.0
    try:
        micros = int(str(raw_ts).strip())
    except (ValueError, TypeError):
        return 0.0
    if micros <= 0:
        return 0.0
    unix_ts = (micros / 1_000_000.0) - _WEBKIT_EPOCH_OFFSET
    return unix_ts if unix_ts > 0.0 else 0.0


def _walk_bookmark_node(node, out):
    if not isinstance(node, dict):
        return
    node_type = node.get("type")
    if node_type == "url":
        url = node.get("url")
        if isinstance(url, str) and url.strip():
            name = node.get("name") if isinstance(node.get("name"), str) else ""
            last_used = webkit_to_unix(node.get("date_last_used"))
            added = webkit_to_unix(node.get("date_added"))
            out.append((name.strip(), url.strip(), last_used or added))
        return
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            _walk_bookmark_node(child, out)


def _profile_display_name(dir_name, meta):
    name = meta.get("name").strip() if isinstance(meta.get("name"), str) else ""
    given = meta.get("gaia_given_name").strip() if isinstance(meta.get("gaia_given_name"), str) else ""
    full = meta.get("gaia_name").strip() if isinstance(meta.get("gaia_name"), str) else ""
    shortcut = meta.get("shortcut_name").strip() if isinstance(meta.get("shortcut_name"), str) else ""
    if meta.get("is_using_default_name"):
        return given or full or shortcut or name or dir_name
    return name or shortcut or given or full or dir_name


def read_profiles(browser_key, local_state_path=None):
    spec = BROWSERS.get(browser_key)
    if not spec:
        return {}, ""
    path = Path(os.path.expanduser(local_state_path or spec["local_state"]))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        profile_section = data.get("profile") if isinstance(data, dict) else None
        if not isinstance(profile_section, dict):
            return {}, ""
        info_cache = profile_section.get("info_cache")
        names = {}
        if isinstance(info_cache, dict):
            for dir_name, meta in info_cache.items():
                if not isinstance(dir_name, str) or not isinstance(meta, dict):
                    continue
                display = _profile_display_name(dir_name, meta)
                if display:
                    names[dir_name] = display
        active_list = profile_section.get("last_active_profiles")
        active_order = [p for p in active_list if isinstance(p, str)] if isinstance(active_list, list) else []
        if len(active_order) == 1:
            single_active = active_order[0]
        elif len(names) == 1:
            single_active = next(iter(names))
        else:
            single_active = ""
        return names, single_active, active_order
    except (OSError, ValueError, TypeError):
        return {}, "", []


def _load_profile_session_blobs(base_dir, profile_dirs):
    blobs = {}
    for profile_dir in profile_dirs:
        sessions_dir = base_dir / profile_dir / "Sessions"
        if not sessions_dir.is_dir():
            continue
        candidates = [p for p in sessions_dir.glob("Session_*") if p.is_file()]
        if not candidates:
            continue
        newest = max(candidates, key=lambda p: p.stat().st_mtime)
        try:
            blobs[profile_dir] = newest.read_bytes()
        except OSError:
            continue
    return blobs


def _infer_window_profiles(raw_tabs, base_dir, profile_names, single_active, active_order):
    if single_active:
        return {str(item.get("window_id", "")): single_active for item in raw_tabs}
    if not profile_names:
        return {}
    blobs = _load_profile_session_blobs(base_dir, list(profile_names.keys()))
    if not blobs:
        return {}

    windows = {}
    for item in raw_tabs:
        win_id = str(item.get("window_id", ""))
        url = item.get("url")
        if isinstance(url, str) and url:
            windows.setdefault(win_id, []).append(url)

    active_rank = {p: idx for idx, p in enumerate(active_order)}
    result = {}
    for win_id, urls in windows.items():
        web_urls = [u for u in urls if u.startswith(("http://", "https://"))]
        best_profile = ""
        best_key = (0, -999999)
        for profile_dir, blob in blobs.items():
            score = sum(1 for u in web_urls if u.encode("utf-8") in blob)
            if score > 0:
                rank_key = (score, -active_rank.get(profile_dir, len(active_order) + 1))
                if rank_key > best_key:
                    best_key = rank_key
                    best_profile = profile_dir
        if best_profile:
            result[win_id] = best_profile
    return result


def read_bookmarks(browser_key, bookmarks_glob=None, local_state_path=None):
    spec = BROWSERS.get(browser_key)
    if not spec:
        return [], []
    pattern = os.path.expanduser(bookmarks_glob or spec["bookmarks_glob"])
    profile_names, _, _ = read_profiles(browser_key, local_state_path=local_state_path)
    warnings = []
    by_key = {}
    for filename in sorted(glob.glob(pattern)):
        try:
            profile_dir = Path(filename).parent.name
            profile_label = profile_names.get(profile_dir, profile_dir)
            data = json.loads(Path(filename).read_text(encoding="utf-8"))
            roots = data.get("roots")
            if not isinstance(roots, dict):
                continue
            found = []
            for root_node in roots.values():
                _walk_bookmark_node(root_node, found)
            for name, url, seen_ts in found:
                dedup_key = (profile_dir, url)
                existing = by_key.get(dedup_key)
                if existing is None or seen_ts > existing["seen"]:
                    digest = hashlib.sha1(f"{profile_dir}\0{url}".encode("utf-8")).hexdigest()[:12]
                    by_key[dedup_key] = {
                        "browser": browser_key,
                        "space": spec["space"],
                        "profile": profile_label,
                        "profile_dir": profile_dir,
                        "id": f"bm:{digest}",
                        "window_id": "",
                        "url": url,
                        "name": name,
                        "title": name,
                        "homeTitle": "",
                        "seen": seen_ts,
                        "order": 0,
                        "status": "kept",
                    }
        except (OSError, ValueError, TypeError) as exc:
            warnings.append(f"{spec['app_name']} bookmarks: {exc}")
    rows = list(by_key.values())
    for idx, row in enumerate(rows):
        row["order"] = idx
    return rows, warnings


def read_open_tabs(browser_key, timeout=5, local_state_path=None):
    spec = BROWSERS.get(browser_key)
    if not spec:
        return [], []
    state_path = Path(os.path.expanduser(local_state_path or spec["local_state"]))
    profile_names, single_active, active_order = read_profiles(browser_key, local_state_path=str(state_path))
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", _LIST_TABS_JXA, spec["app_name"]],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if result.returncode != 0:
            err = (result.stderr or result.stdout).strip()
            return [], [f"{spec['app_name']}: {err}"]
        raw_tabs = json.loads(result.stdout.strip() or "[]")
        if not isinstance(raw_tabs, list):
            return [], []
        win_profiles = _infer_window_profiles(raw_tabs, state_path.parent, profile_names, single_active, active_order)
        rows = []
        for idx, item in enumerate(raw_tabs):
            url = item.get("url")
            tab_id = item.get("id")
            if not isinstance(url, str) or not url or not isinstance(tab_id, str) or not tab_id:
                continue
            title = item.get("title") if isinstance(item.get("title"), str) else ""
            win_id = str(item.get("window_id", ""))
            prof_dir = win_profiles.get(win_id, "")
            prof_label = profile_names.get(prof_dir, prof_dir) if prof_dir else ""
            rows.append({
                "browser": browser_key,
                "space": spec["space"],
                "profile": prof_label,
                "profile_dir": prof_dir,
                "id": tab_id,
                "window_id": win_id,
                "url": url,
                "name": "",
                "title": title,
                "homeTitle": "",
                "seen": 0.0,
                "order": idx,
                "status": "tab",
            })
        return rows, []
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return [], [f"{spec['app_name']}: {exc}"]


def read_tabs(browser_key, timeout=5):
    open_rows, open_warnings = read_open_tabs(browser_key, timeout=timeout)
    bm_rows, bm_warnings = read_bookmarks(browser_key)
    return open_rows + bm_rows, open_warnings + bm_warnings


def focus_tab(browser_key, window_id="", tab_id="", url="", profile_dir="", timeout=10):
    spec = BROWSERS.get(browser_key)
    if not spec:
        raise ValueError(f"Unsupported browser: {browser_key}")
    is_bookmark = str(tab_id or "").startswith("bm:")
    result = subprocess.run(
        [
            "/usr/bin/osascript",
            "-l",
            "JavaScript",
            "-e",
            _FOCUS_TAB_JXA,
            spec["app_name"],
            "" if is_bookmark else str(window_id or ""),
            "" if is_bookmark else str(tab_id or ""),
            str(url or ""),
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if result.returncode == 0:
        return True
    if is_bookmark and url:
        open_cmd = ["/usr/bin/open", "-a", spec["app_path"]]
        if profile_dir:
            open_cmd.extend(["--args", f"--profile-directory={profile_dir}", url])
        else:
            open_cmd.append(url)
        subprocess.run(
            open_cmd,
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return True
    detail = (result.stderr or result.stdout).strip() or f"Failed to focus tab in {spec['app_name']}"
    raise RuntimeError(detail)
