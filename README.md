# Browser Tabs (Alfred 6 Workflow)

A keyboard-first **Alfred 6** workflow using **Alfred UI** to search, filter, sort, and switch tabs and bookmarks across **Yab**, **Google Chrome**, and **Microsoft Edge**.

![Browser Tabs Screenshot](./Screenshot.png)

## Features

- **Unified Cross-Browser Search**: Search open tabs, pinned/kept tabs, and bookmarks across all enabled browsers in real time from a single keyboard-driven window.
- **Toggleable Browsers**: Independently enable or disable **Yab**, **Google Chrome**, and **Microsoft Edge** in Configure Workflow. Closed Chromium browsers are never launched when querying open tabs.
- **Visual Row Layout**: Displays status SF Symbols (`Pinned` orange pin, `Kept`/Bookmarks blue bookmark, regular `Tab` globe), website favicons, title, URL, and aligned browser app icons (plus Space labels for Yab).
- **Space, Browser, Type & Sort Filters**: Filter by Yab Space (`⌃1`–`⌃9`), browser (`⌘⌥Y` / `⌘⌥C` / `⌘⌥E`), tab type (`⌘1`–`⌘4`), and sort by time (`Time ↓` / `Time ↑`) or title (`A–Z` / `Z–A`).
- **Smart Focusing**: Switches Yab Spaces via `yab mcp` (`space.switch`) + `yab exec`, focuses open Chrome/Edge tabs via JXA, or opens Chrome/Edge bookmarks directly if not already open.

## Requirements

- **macOS** with **Alfred 6** (Powerpack)
- **Python 3**
- **Yab** *(if enabled)*: `yab` CLI installed and **Yab › Settings › Developers › "Let agents use Yab"** turned on
- **Google Chrome / Microsoft Edge** *(if enabled)*: macOS Automation permission granted to Alfred when first prompted

## Installation

1. Download the latest `Browser-Tabs-<version>.alfredworkflow` from [GitHub Releases](https://github.com/cage1016/alfred-browser-tabs/releases).
2. Double-click the `.alfredworkflow` file to import it into **Alfred 6**.
3. Optionally assign your own **Hotkey** in the workflow editor and choose **Default Sort** and enabled browsers in **Configure Workflow**.

## Usage & Shortcuts

Trigger the workflow with the **`tabs`** keyword or your configured **Hotkey**.

| Shortcut | Action |
|---|---|
| Type | Filter tabs and bookmarks in real time |
| `↑` / `↓` | Move selection |
| `↩` / `⌘↩` / Double-click | Focus selected tab (or open bookmark) |
| `⌘C` / `⌃↩` | Copy selected URL |
| `⌃0` | Show All browsers and Spaces |
| `⌃1` – `⌃9` | Filter by Yab Space 1–9 (matches Yab's Space order) |
| `⌘⌥Y` / `⌘⌥C` / `⌘⌥E` | Filter by Yab / Chrome / Edge |
| `⌘[` / `⌘]` | Previous / Next Space or Browser |
| `⌘1` – `⌘4` | Filter by Type (`All Types`, `Pinned`, `Kept`, `Tabs`) |
| `⌘⌥[` / `⌘⌥]` | Previous / Next Type |
| `⌘S` | Cycle Sort mode |
| `⌘⌥1` – `⌘⌥4` | Direct Sort (`Time ↓`, `Time ↑`, `A–Z`, `Z–A`) |
| `⌘R` | Reload tabs and bookmarks |
| Right-click row | Context menu (`Focus Tab`, `Copy URL`) |

## Configuration

Open **Configure Workflow** in Alfred Preferences:

- **Default Sort**: Choose the initial sort order every time Browser Tabs opens (`Time ↓`, `Time ↑`, `A–Z`, or `Z–A`).
- **Yab**: Include Yab Spaces, pinned/kept tabs, and open tabs.
- **Google Chrome**: Include Chrome bookmarks and open tabs.
- **Microsoft Edge**: Include Edge bookmarks and open tabs.

## Development

```bash
make lint               # Validate info.plist and Alfred UI bundle
make test               # Run unit tests
make link               # Link .workflow into Alfred
make reload             # Reload workflow in Alfred 6
make release TAG=0.2.0  # Tag & push to trigger GitHub Release workflow
```

## License

MIT
