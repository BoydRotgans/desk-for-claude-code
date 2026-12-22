# Desk for Claude Code

All your Claude Code threads on one desk: each thread is a soft blob, grouped and coloured by project, across every VS Code window.

![The desk in VS Code: switching chats, archiving a thread and opening a new window](https://raw.githubusercontent.com/BoydRotgans/desk-for-claude-code/main/desk-vscode/images/demo.gif)

## What it does

- **See every thread at once.** Threads from all your projects sit on the desk in the Explorer, or in a tab of their own.
- **Know what needs you.** A thread that asks for you, or is done, is marked on the desk and counted in the status bar. Click the count, or run **Go to the Next Thread That Needs You or Is Done**, to jump to it.
- **Click to go there.** Clicking a blob opens its project window and its Claude Code tab. A thread you started in the Claude app opens there instead.
- **Keep it tidy.** Archive a thread by closing its tab, and it comes back when you open the tab again. The archive lists your projects, the latest on top, with search.
- **Recent projects.** A window opened without a project shows your recent ones.
- **Make it yours.** Press **L** on the desk, or run **Tune the Look**, to make the blobs calmer or more organic and to change the sparks.

![Desk for Claude Code in a VS Code window](https://raw.githubusercontent.com/BoydRotgans/desk-for-claude-code/main/desk-vscode/images/vscode.png)

| The desk | The archive | Recent projects |
| --- | --- | --- |
| ![Threads grouped by project](https://raw.githubusercontent.com/BoydRotgans/desk-for-claude-code/main/desk-vscode/images/desk.png) | ![Archived threads per project](https://raw.githubusercontent.com/BoydRotgans/desk-for-claude-code/main/desk-vscode/images/archive.png) | ![Recent projects in a new window](https://raw.githubusercontent.com/BoydRotgans/desk-for-claude-code/main/desk-vscode/images/recent.png) |

## Requirements

- **macOS, Linux or Windows.**
- **Python 3.** macOS offers to install it the first time you run `python3` in Terminal, and most Linux systems have it already. On Windows, install it from [python.org](https://www.python.org/downloads/) or the Microsoft Store.
- **The Claude Code extension** for VS Code.

## Privacy

Everything stays on your computer.

- The desk reads the thread files in `~/.claude/projects` and never changes them. For threads from the Claude app it also reads the titles the app gave them, and never changes those either.
- It runs a small server on `127.0.0.1` (port 8124 by default). Only this computer can reach it, and it accepts only requests from itself.
- Where blobs sit and what is archived is kept in `~/.claude-desk/state.json`.
- Nothing is sent over the network.

## Project settings

Each project gets a `.claude-desk.json` in its folder the first time it's on the desk. Edit it to rename the project or change its colour, or run **Desk for Claude Code: Settings of This Project**:

```json
{ "name": "My project", "color": "auto" }
```

`color` is `auto` (a colour no other project on the desk has), one of `orange`, `red`, `blue`, `green`, `purple`, `pink`, `yellow` or `cyan` (these follow your theme), or your own, like `"#12a5b8"`.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `claudeDesk.port` | `8124` | Port of the local desk server. |
| `claudeDesk.look` | `{}` | How organic the blobs are and how thick the sparks are. Easiest to set with the Look panel. |
| `claudeDesk.statusBar` | `true` | Show how many threads need you or are done. |
| `claudeDesk.recentInEmptyWindow` | `true` | Show recent projects in a window without a project. |
| `claudeDesk.archiveOnTabClose` | `true` | Archive a thread when you close its Claude tab. |
| `claudeDesk.closeTabOnArchive` | `true` | Close a thread's tab when you archive it on the desk. |
| `claudeDesk.archiveOnClose` | `true` | Archive a project's threads when you close its window. |

## Good to know

The desk reads Claude Code's thread files and opens its tabs in ways Claude Code doesn't officially offer. An update of Claude Code can break part of the desk until this extension catches up.

## Building from source

```sh
python3 desk-vscode/build.py                 # packs desk-vscode/dist/*.vsix
code --install-extension desk-vscode/dist/desk-for-claude-code-darwin-arm64-<version>.vsix
python3 desk.py                              # or run the desk in a browser, at http://127.0.0.1:8124
```

The store icon and the screenshots are made with `desk-vscode/art/make_icon.py` and `desk-vscode/art/make_shots.py` (add `gif` for the animation). They show made-up projects only.

---

This is an independent project. It isn't made, endorsed or supported by Anthropic. Claude and Claude Code are trademarks of Anthropic, PBC.
