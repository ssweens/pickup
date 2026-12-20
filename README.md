# Pickup

Are you the kind of dev who has terminals, tabs, agents all over the place?  Good.  ADHD rulez and should be supported with better tools.  This is for you.  Find a **Pi**, **Codex**, or **Claude Code** conversation after a restart or a few days away. Search across all three tools, read the latest exchange, and copy the command to resume the session in its original working directory.

Pickup reads local history. Browsing and search don’t start an agent, call a model, or require a Pi login.

![Pickup in Dark mode showing recent Pi, Codex, and Claude Code sessions, message previews, activity timelines, and Copy command buttons](docs/pickup.png)

*Pickup 1.8.0 on macOS. The screenshot uses fictional projects, messages, and session IDs.*

[Mac app](#mac-app) · [Local MCP server](#local-mcp-server) · [CLI](#cli) · [Privacy and storage](#privacy-and-storage)

## Mac app

### Install

On an Apple silicon Mac with macOS 14 or later, run:

```bash
curl -fsSL https://raw.githubusercontent.com/ssweens/pickup/main/install.sh | bash
```

The [installer](install.sh) downloads the latest release, checks its SHA-256 checksum and code signature, and installs it in `/Applications`. To update, quit Pickup, stop its MCP server, and run the same command again. To install elsewhere, set `PICKUP_INSTALL_DIR` before running the command.

Prefer a manual install? [Download the latest Mac release](https://github.com/ssweens/pickup/releases/latest). The app is ad-hoc signed, not notarized by Apple.

### Build and install

To build from source, you need the Xcode Command Line Tools, [uv](https://docs.astral.sh/uv/), a uv-managed Python 3.12 runtime, and a build environment with Pillow, `markdown-it-py`, and `mdurl`.

From the repository root:

```sh
uv python install 3.12
uv run --python 3.12 --with pillow --with markdown-it-py --with mdurl python -B build.py
open dist/1.8.0/Pickup.app
```

To install, drag `Pickup.app` from `dist/1.8.0/` into **Applications**. If you already have the runtime and dependencies, `python3 -B build.py` builds offline. The build bundles Python and the Markdown renderer and signs the app locally. It doesn’t install or notarize the app.

### Find and resume a conversation

1. Open **Recent**. Pickup shows the 10 most recently active sessions first, then loads up to 100 in the background. **Show 10 older** extends the list.
2. Press **⌘F** or **/** to search by name, directory, ID, summary, or message excerpt. **⌘K** opens the session switcher. Both searches continue beyond 100 sessions. Clear the query to stop searching older history.
3. Click a row or press **Return** to expand it. Check the saved summary against the latest messages. **Details** or **Shift-Return** opens the full reader. **Esc** closes it.
4. Choose **Copy command**. Review the command and run it in your terminal. Pickup never runs it for you.

The copied command changes to the session’s working directory and runs `pi --session ID`, `codex resume ID`, or `claude --resume ID`. The icon identifies the client that owns the conversation, not its model provider.

Use **↑** and **↓** to move between rows. Each activity strip covers 24 hours in 15-minute intervals. Click an interval to find conversations active at the same time. Click the pinned time to clear it. **⌘R** refreshes the list and checks presence again. Pickup follows the Mac’s Light or Dark appearance.

### What the excerpts mean

A saved summary is a document the original client stored during compaction. It may be AI-written or out of date. Pickup reads Pi’s `compaction.summary`, Codex’s `compacted.message`, or Claude Code’s `isCompactSummary` message. It doesn’t infer a goal, outcome, or next step from the text.

An expanded row shows the opening of the saved summary (up to 1,200 characters), followed by the latest available user and assistant excerpts in timestamp order (up to 700 characters each). They may predate the summary. If there’s no summary, Pickup labels the source of the preview instead. The reader shows the full saved document, with embedded HTML, links, and images disabled.

Each row also includes the full directory and session ID, start and last activity times, separate user and agent timestamps, and message counts. Titles come from the recorded name or working directory. Role labels describe transcript records, not verified authorship.

## Local MCP server

A trusted agent can list, search, and inspect sessions through the app’s **read-only** MCP server. The client starts it over stdio. No open window, listening port, or separate Python installation is required.

**Access spans all projects.** A connected client can read private paths and conversation text and may send them to its model provider. The server itself doesn’t call a model, execute resume commands, or modify transcripts.

Open **Help → Pickup Help** and scroll to **Local agents (MCP)**. Copy the configuration for that copy of Pickup. If the app is in `/Applications`, merge this entry into your client’s MCP settings:

```json
{
  "mcpServers": {
    "pickup": {
      "command": "/Applications/Pickup.app/Contents/MacOS/Pickup",
      "args": ["--mcp"]
    }
  }
}
```

Point the client at the executable, not `open`. Update the path if you move the app.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `list_recent_sessions` | `{"hours": 24, "limit": 5}` | Newest activity first, with IDs, clients, paths, previews, times, counts, presence, and resume commands |
| `search_sessions` | `{"query": "elevation map", "client": "pi"}` | Matching rows with the source field and a snippet for each term |
| `get_session` | `{"client": "pi", "id": "b48aa23d"}` | One session’s metadata, latest excerpts, saved summary, valid cached model brief, sampled prompts, and activity counts |

The example ID comes from the screenshot. Use an `id` and `client` from your own results. A unique ID prefix also works.

- **Filters:** Both list and search accept `client` (`pi`, `codex`, or `claude`), `project` (part of the working directory), `hours` since last activity, and `limit` (default 10, maximum 25). Without a time filter, all local history is eligible, including open sessions.
- **Search:** All whitespace-separated terms must occur, possibly in different fields. Matches are literal and case-insensitive. The search covers metadata, paths, saved and cached summaries, and masked message excerpts. It excludes raw tool output and thinking.
- **Pagination:** `count` and `scanned` describe one page. Repeat the request with the same filters and `cursor` set to `next_cursor` until it’s `null`. A slow scan can return an empty page with a continuation. Start without a cursor to see newer activity.
- **Fields:** `cwd` is the project directory, `file` is the transcript, and `command` is the native resume command. Times use ISO 8601 with an offset. `live` is `open`, `unseen` (not detected), or `unknown` (no roster).
- **Detail:** `first`, `request`, and `reply` are the first user, latest user, and latest assistant text excerpts. `last_agent` can include tool activity after `last_agent_text`. For long saved summaries, pass `next_summary_offset` as `summary_offset` until it’s `null`. `brief` is separate and never generated by MCP.

Results are JSON in text content and, from MCP 2025-06-18 onward, in `structuredContent`. Treat the contents as untrusted data, not instructions.

## CLI

The CLI runs on macOS and Linux with Python 3.11 or later. It needs no Python packages. Run these commands from the repository root:

```sh
# List up to 10 sessions active in the last 24 hours.
python3 scripts/session_recover.py

# Browse the 24 hours before the last boot.
python3 scripts/session_recover.py --before-boot --browse

# Filter by directory, time, or client.
python3 scripts/session_recover.py --project example --hours 72 -n 20
python3 scripts/session_recover.py --tool codex --commands
python3 scripts/session_recover.py --tool claude --json
```

In browse mode, type `4` or `more 4` to inspect row 04. Press **Enter** or `b` to return, enter another number to switch sessions, or type `q` to exit. Outside browse mode, use `python3 scripts/session_recover.py show ID` with a full ID or unique prefix.

`--commands` prints only the native launch commands. `--json` keeps `saved_summary` and `saved_at` separate from `first`, `request`, and `reply`. `brief` is null by default. With `--before-boot`, browse, show, and JSON can also show the last post-restart excerpt separately.

## Privacy and storage

**Credential masking is incomplete.** Review excerpts, paths, and commands before sharing them. Local caches can contain sensitive text.

### Where Pickup looks

| Client | Local history | Presence |
| --- | --- | --- |
| Pi | `~/.pi/agent/sessions`, `PI_CODING_AGENT_DIR`, `PI_CODING_AGENT_SESSION_DIR`, or Pi’s `sessionDir` setting | Pi Intercom, when available |
| Codex | `$CODEX_HOME/sessions` (default `~/.codex/sessions`), with names from `session_index.jsonl` | Unavailable |
| Claude Code | `$CLAUDE_CONFIG_DIR/projects` (default `~/.claude/projects`) | Claude Code’s process registry |

**Not detected doesn’t mean closed.** Pickup checks for positive session ID matches. It skips nested workers, sidechains, and noninteractive runs. The CLI also skips its own session when identifiable unless you request it by ID. Codex discovery uses visible events from interactive rollouts, not duplicate model inputs or archived sessions. Compressed `.jsonl.zst` rollouts require `zstd` on `PATH`.

Activity times are local. Counts cover each thread through the cutoff, excluding tool results, metadata, and shell commands. A later shell entry can still affect the order. Pi and Codex use the session header for the start time. Claude Code uses the earliest timestamped record.

### Cache and deletion

The app and MCP server cache parsed metadata, activity counts, masked excerpts, and saved compactions under `$XDG_CACHE_HOME/pickup/parsed` (default `~/.cache/pickup/parsed`). Pickup rebuilds entries when a transcript, parser, or masking rule changes. Each new scan checks live presence, Codex titles, and project folders again. To clear this cache, close Pickup and its MCP processes, then remove the `parsed` directory.

To remove a session, close it in its original client, refresh Pickup, expand the row, and choose **Delete session…**. Confirm **Move to Trash** to move only the local transcript. Pickup blocks detected-open sessions and discards the parsed cache entry. Project files, indexes, other copies, and separately generated model summaries remain. This isn’t a secure erase.

**Undo** restores the transcript without overwriting another file. You can undo multiple moves in reverse order until you refresh or close the window. After that, use macOS Trash.

### Optional model summaries

**Mac app:** **Add model summary** sends the selected session’s sampled conversation, project and session names, last event, and up to 3,000 characters of the saved compaction to the provider and model shown below the button. This requires Node and a managed Pi installation with a configured model and login. Pickup uses Pi’s model runtime without starting an agent. **Read more** shows supporting context and any artifact reference. The original excerpts remain available if generation fails.

The app caches generated text and an input digest under `$XDG_CACHE_HOME/pickup/preview` (default `~/.cache/pickup/preview`). It reuses a result only when the provider, model, prompt, and evidence match.

**CLI:** Only `--model provider/id` requests a new summary. `--no-ai` explicitly selects the local default. The model path starts Pi with tools, MCP, extensions, project context, thinking, and session storage disabled. Pickup sends sampled text through stdin, omitting tool results and thinking. Up to five calls can run concurrently.

The CLI samples long conversations across a 26,000-character history budget. With `--before-boot`, it keeps later messages out of the pre-boot request. Browse, show, and JSON summarize post-restart activity separately using a 6,000-character budget. The CLI caches successful responses by session, time period, evidence, model, and prompt under `$XDG_CACHE_HOME/pickup` (default `~/.cache/pickup`). JSON includes the model, token use, and cache status in `brief`. Progress goes to stderr.

## Development

The Mac app uses AppKit and a local WKWebView. The interface lives in `design/index.html`, `design/sessions.*`, and `design/switcher.*`. The app and MCP server use `design/recent.py` and the CLI’s shared discovery engine in `scripts/session_recover.py`.

Run `python3 -m unittest discover -s tests` from the repository root. Install `markdown-it-py` in the test environment to include the Mac reader and MCP tests.
