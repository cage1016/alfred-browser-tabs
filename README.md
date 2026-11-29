# Yab Tabs and Spaces (Alfred 6 Workflow)

A keyboard-first **Alfred 6** workflow using **Alfred UI** to search, filter, sort, and switch tabs across all **Yab** browser Spaces.

## Features

- **Instant Cross-Space Search**: Loads all active Yab Spaces once on launch and filters locally in real time as you type.
- **Visual Row Layout**: Displays tab status icons (`Pinned` pin, `Kept` bookmark, regular `Tab` globe), local Yab website favicons, title, URL, and aligned Space labels.
- **Type, Space & Sort Filters**: Narrow by tab type (`All Types`, `Pinned`, `Kept`, `Tabs`), switch Spaces (`All Spaces` or individual Spaces), and sort by recent time (`Time ↓` / `Time ↑`) or title (`A–Z` / `Z–A`).
- **Native Space Switching & Feedback**: Switches Spaces via `yab mcp` (`space.switch`), verifies the active Space, focuses the target tab via `yab exec`, and displays live progress or errors in the status bar.

## Requirements

- **macOS** with **Alfred 6** (Powerpack)
- **Yab** browser installed at `/Applications/Yab.app`
- **`yab` CLI** installed (e.g. `~/.local/bin/yab`, `/opt/homebrew/bin/yab`, or on `PATH`)
- Agent access enabled in Yab: **Yab › Settings › Developers › "Let agents use Yab"** (or run `yab setup command`)
- **Python 3**

## Installation

1. Download the latest `Yab-Tabs-and-Spaces-<version>.alfredworkflow` from [GitHub Releases](https://github.com/cage1016/alfred-yab/releases).
2. Double-click the `.alfredworkflow` file to import it into **Alfred 6**.
3. Optionally assign your own **Hotkey** in the workflow editor and choose **Default Sort** in **Configure Workflow**.

## Usage & Shortcuts

Trigger the workflow with the **`tabs`** keyword or your configured **Hotkey**.

| Shortcut | Action |
|---|---|
| Type | Filter tabs across Spaces in real time |
| `↑` / `↓` | Move selection |
| `↩` / `⌘↩` / Double-click | Switch Space and focus selected tab |
| `⌘C` / `⌃↩` | Copy selected tab URL |
| `⌃0` | Show All Spaces |
| `⌃1` – `⌃9` | Filter by Space 1–9 (matches Yab's Space order) |
| `⌘[` / `⌘]` | Previous / Next Space |
| `⌘1` – `⌘4` | Filter by Type (`All Types`, `Pinned`, `Kept`, `Tabs`) |
| `⌘⌥[` / `⌘⌥]` | Previous / Next Type |
| `⌘S` | Cycle Sort mode |
| `⌘⌥1` – `⌘⌥4` | Direct Sort (`Time ↓`, `Time ↑`, `A–Z`, `Z–A`) |
| `⌘R` | Reload Yab sessions |
| Right-click row | Context menu (`Focus Tab`, `Copy URL`) |

## Configuration

Open **Configure Workflow** in Alfred Preferences:

- **Default Sort**: Choose the default sort order used whenever the switcher opens (`Time ↓`, `Time ↑`, `A–Z`, or `Z–A`).

## Development

```bash
make lint             # Validate info.plist and Alfred UI bundle
make test             # Run unit tests
make link             # Link .workflow into Alfred
make reload           # Reload workflow in Alfred 6
make release TAG=0.2.0  # Tag & push to trigger GitHub Release workflow
```

## License

MIT
