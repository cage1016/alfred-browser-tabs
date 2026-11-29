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
    },
    "edge": {
        "space": "BROWSER:EDGE",
        "app_name": "Microsoft Edge",
        "app_path": "/Applications/Microsoft Edge.app",
        "label": "Edge",
        "shortcut": "⌘⌥E",
        "bookmarks_glob": "~/Library/Application Support/Microsoft Edge/*/Bookmarks",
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


def read_bookmarks(browser_key, bookmarks_glob=None):
    spec = BROWSERS.get(browser_key)
    if not spec:
        return [], []
    pattern = os.path.expanduser(bookmarks_glob or spec["bookmarks_glob"])
    warnings = []
    by_url = {}
    for filename in sorted(glob.glob(pattern)):
        try:
            data = json.loads(Path(filename).read_text(encoding="utf-8"))
            roots = data.get("roots")
            if not isinstance(roots, dict):
                continue
            found = []
            for root_node in roots.values():
                _walk_bookmark_node(root_node, found)
            for name, url, seen_ts in found:
                existing = by_url.get(url)
                if existing is None or seen_ts > existing["seen"]:
                    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
                    by_url[url] = {
                        "browser": browser_key,
                        "space": spec["space"],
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
    rows = list(by_url.values())
    for idx, row in enumerate(rows):
        row["order"] = idx
    return rows, warnings


def read_open_tabs(browser_key, timeout=5):
    spec = BROWSERS.get(browser_key)
    if not spec:
        return [], []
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
        rows = []
        for idx, item in enumerate(raw_tabs):
            url = item.get("url")
            tab_id = item.get("id")
            if not isinstance(url, str) or not url or not isinstance(tab_id, str) or not tab_id:
                continue
            title = item.get("title") if isinstance(item.get("title"), str) else ""
            rows.append({
                "browser": browser_key,
                "space": spec["space"],
                "id": tab_id,
                "window_id": str(item.get("window_id", "")),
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


def focus_tab(browser_key, window_id="", tab_id="", url="", timeout=10):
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
        subprocess.run(
            ["/usr/bin/open", "-a", spec["app_path"], url],
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return True
    detail = (result.stderr or result.stdout).strip() or f"Failed to focus tab in {spec['app_name']}"
    raise RuntimeError(detail)
