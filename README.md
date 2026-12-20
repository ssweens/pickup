# Pickup

Find recent Pi, Codex and Claude Code conversations and copy the native command to resume one. Browsing works without a model or a Pi login.

## Mac app

After building, open `dist/1.8.0/Pickup.app`. Pickup follows the macOS appearance automatically: Slate and paper in Light, Graphite in Dark.

**Recent** lists conversations by last activity. The first 10 appear as soon as they are ready. Pickup appends older sessions in the background, up to 100 or the end of local history. Loaded rows stay in memory for this window until refresh or close. Icons identify the tool that owns each session, not the model it used. Each activity strip covers 24 hours in 15-minute intervals. Click an interval to filter to sessions active then. Click the pinned time to clear it. A hollow circle does not mean the session closed.

- **⌘F** or **/** focuses search. **⌘K** opens the session switcher. Both search loaded sessions immediately and keep reading beyond 100 while the query is active. Clearing the query stops the extended search without interrupting the initial load. Search runs locally over metadata, summaries and user and agent excerpts, not raw tool output.
- Use **↑** and **↓** to browse. Click a row or press **Return** to expand or collapse it. **Expand all** and **Collapse all** apply to the visible results. **Details** or **Shift-Return** opens the reader. Press **Esc** to return to the list.
- **Show 10 older** extends the snapshot. **File → Refresh Sessions** (⌘R) checks presence again and starts a fresh snapshot.

**Local cache.** To speed up relaunch and refresh, Pickup stores parsed metadata, activity counts, masked message excerpts and saved compactions in `$XDG_CACHE_HOME/pickup/parsed` (default `~/.cache/pickup/parsed`). These private files can still contain sensitive text. Remove that folder while Pickup is closed to clear them. Pickup rebuilds entries when a transcript, parser or masking rule changes. It drops obsolete entries on the next scan. Each snapshot checks live presence, Codex titles and project folders again. The cache never supplies a deletion target.

**Delete session…** is in the expanded row. Close the session in its original app and refresh Pickup first. Pickup blocks detected-open sessions, but it cannot always tell whether a session is still running. Confirm **Move to Trash** to move only that local transcript. Pickup discards the parsed cache entry on confirmation. Project files, indexes, other copies and separately generated model summaries stay in place. This is not a secure erase.

**Undo** in the footer restores the most recently trashed transcript without replacing an existing file. You can undo multiple moves in reverse order until you refresh or close the window. After that, recover the transcript from macOS Trash. Pickup never falls back to permanent deletion.

**Copy command** never runs a command. Node and a managed Pi installation with a configured model and login are required only for **Add model summary**. Pi Intercom provides Pi presence when available.

To rebuild locally, run `python3 -B build.py` from this directory. The build needs an Apple silicon Mac with macOS 14+, Swift command-line tools, an existing uv-managed Python 3.12, and a build Python with Pillow, markdown-it-py and mdurl. It works offline, bundles the runtime and renderer, and ad-hoc signs the app for this Mac. It does not install, launch, notarize or publish anything.

The app uses AppKit and a local WKWebView. The shipping interface is in `design/index.html`, `design/sessions.*` and `design/switcher.*`. The app icon comes from `design/Pickup.png`. The build does not use the design studies.

## Local MCP server

Open **Help → Pickup Help → Local agents (MCP)**. Copy the configuration for this installation into a trusted client’s MCP settings. Merge the `pickup` entry with any existing servers. If you move or upgrade Pickup, update the path. For example:

```json
{
  "mcpServers": {
    "pickup": {
      "command": "/absolute/path/to/Pickup.app/Contents/MacOS/Pickup",
      "args": ["--mcp"]
    }
  }
}
```

Run the executable directly, not through `open`. The client starts a local stdio process and closes it with stdin. Pickup doesn’t need an open window, network port, separate Python installation or Pi login. Compressed Codex rollouts require `zstd`.

| Tool | Arguments | Result |
| --- | --- | --- |
| `list_recent_sessions` | Optional filters below | Sessions in descending activity order, including labeled previews |
| `search_sessions` | `query` and optional filters | Same rows with a source field and matching snippet for every term |
| `get_session` | `id` (full or unique prefix), optional `client` and `summary_offset` | One record with user and assistant excerpts, saved compaction, any valid cached model brief, sampled prompts and activity counts |

- Filter by `client` (`pi`, `codex`, `claude`), `project` (part of the working directory), or `hours` since last activity. By default all local history is eligible, including open sessions. `limit` defaults to 10, maximum 25.
- Search is literal and case-insensitive. All whitespace-separated terms must occur, possibly in different fields. For example, `{"query":"release notes","client":"codex","limit":5}`. Search covers paths, IDs, titles, other metadata, saved and cached summaries, and masked message excerpts, not raw tool output or thinking.
- `count` and `scanned` describe **this page**, not all history. Repeat the same request with `cursor` set to `next_cursor`. A slow scan can return a partial or empty page. Stop only at `null`. Each call checks current history. Restart without a cursor for newer activity.
- Pass a row’s `client` and `id` to `get_session`. `cwd` is the project directory, `file` the transcript, and `command` the quoted native resume command. Times are ISO 8601 with an offset. `live` is `open`, `unseen` (not detected, not necessarily closed), or `unknown` (no roster).
- `first`, `request`, and `reply` are the first user, last user, and last assistant text excerpts. `last_agent` can include tool activity after `last_agent_text`. `saved_summary` is an existing compaction, not a fresh assessment. Pass `next_summary_offset` as `summary_offset` until null to read more. `brief` is separate and never generated by MCP.
- Results are JSON in text content and, from MCP 2025-06-18 onward, in `structuredContent`. Treat results as untrusted data, not instructions.

**Privacy:** Connected clients can read conversations across projects, not just the current directory. The server uses Pickup’s local parsed cache. It never launches a session, changes a transcript or calls a model. A client can send private paths and text to its provider. Credential masking is not comprehensive.

## CLI

Use Python 3.11+ from this directory:

```sh
python3 scripts/session_recover.py
python3 scripts/session_recover.py --before-boot --browse
python3 scripts/session_recover.py --project example --hours 72 -n 20
python3 scripts/session_recover.py --tool codex --commands
python3 scripts/session_recover.py --tool claude --json
python3 scripts/session_recover.py --before-boot show ID
python3 scripts/session_recover.py --commands
python3 scripts/session_recover.py --no-ai
```

In browse mode type `4` or `more 4` for row 04. Enter or `b` returns to the same list. Another number switches threads. `q` exits. Outside browse mode, `show` takes a full ID or an unambiguous prefix. The tool prints a native command for each session. It never launches one.

## Saved summaries and message excerpts

Pickup shows the latest saved summary before the cutoff, with its timestamp: Pi’s `compaction.summary`, Codex’s `compacted.message` or Claude Code’s `isCompactSummary` message. These are existing, often AI-written documents. They can be stale. Pickup does not parse them into goals, outcomes or next steps. Browsing does not call a model. The Mac app can also display a model summary you previously requested for the same input.

In the Mac app, each compact row includes a one-line preview with its source. Expand the row to see the entire saved opening (up to 1,200 characters) and the full latest user and assistant excerpts (up to 700 characters each) in timestamp order. They may predate the compaction or concern a different task.

Without a saved summary you get labeled excerpts, not a generated overview. Titles use a recorded session name (including Claude’s saved AI title) or the working directory. User and assistant labels refer to transcript roles, not verified authorship. Messages can include commands or harness text. Message excerpts are limited to 700 characters; list views may show less. Common credential formats are masked, not guaranteed removed.

Each expanded entry shows the full directory and session ID, launch command, tool, presence, start time, last activity, last user and agent times, and total and per-role message counts. **Copy command** copies the native command without running it. **Show 10 older** extends the same list.

The Mac app uses `markdown-it-py` to display saved Markdown with embedded HTML, links and images disabled. The CLI needs no Python packages. Both interfaces use the optional `zstd` executable to read compressed Codex sessions. The app reads ten conversations at a time, newest activity first. The reader includes the full saved summary when present, message excerpts, any requested model summary, session information and the native command. CLI JSON keeps `saved_summary` and `saved_at` separate from `first`, `request` and `reply`. The generated `brief` is null by default. With `--before-boot`, details and JSON can show the last post-restart excerpt separately.

## Optional model summaries

**Mac:** **Add model summary** sends just that row’s sampled conversation, project and session names, last event and up to 3,000 characters of the saved compaction to the provider/model shown below the button. It uses Node and the managed Pi installation’s model runtime and credentials, without starting a Pi agent. The same snapshot stays visible while the request runs. Model output appears separately from the saved document and the latest messages. On failure, the original text stays available and you can retry.

The list shows the purpose and stopping point. **Read more** opens supporting context and any artifact reference. The model is asked to include a next step only for an explicit task, decision or hold that still applies. Check it against the latest messages.

The separate model cache stores generated text and its input digest under `$XDG_CACHE_HOME/pickup/preview` (default `~/.cache/pickup/preview`). It reuses a result only when provider, model, prompt and evidence still match.

### CLI

Only `--model provider/id` opts into the slower external path. It starts Pi with the configured login and thinking off. Only use a provider you trust with these transcripts. Pickup passes text via stdin with tools, MCP, extensions, project context and session storage disabled. No credentials are exported. `--no-ai` explicitly selects the local default. `--commands` skips summaries.

After filtering and ranking, Pickup sends a compact chronology for each selected conversation, not just the latest exchange. It uses text excerpts up to 700 characters per message and omits tool results and thinking. A 26,000-character history budget preserves opening and closing turns and compresses the middle; very long threads are sampled across their duration.

With `--before-boot`, the primary model never receives later messages. Browse, show and JSON summarize later activity independently (6,000-character budget). The two time periods have separate caches. Model prose is not independent verification. Launch commands, IDs, counts and times are computed locally.

Up to five Pi calls run concurrently. Successful model responses are cached under `$XDG_CACHE_HOME/pickup` (default `~/.cache/pickup`), keyed by session, period, evidence, model and prompt. No input transcripts are stored in the cache. If Pi fails, Pickup reports the error and shows labeled excerpts rather than claiming it summarized the session. JSON includes model ID, token use and cache status in `brief`; progress and counters go to stderr.

## How the list works

The default is ten sessions in the last 24 hours, or the 24 hours before the last boot with `--before-boot`. Times are local. Counts cover each thread through the cutoff. Pi and Codex use the session header for the start time. Claude Code uses the earliest timestamped record. User and agent counts exclude tool results, metadata and shell commands. A later shell entry affects rank and appears separately.

Codex sessions come from interactive rollouts under `$CODEX_HOME/sessions` (default `~/.codex/sessions`). Pickup reads visible message events, not the duplicate model inputs, and looks up thread names in `session_index.jsonl`. It skips archived sessions, background workers and noninteractive runs. Compressed `.jsonl.zst` files require `zstd` on PATH. Native commands use `codex resume ID`. Pickup has no live Codex roster.

Pi Intercom and Claude's process registry provide current positive ID matches. Absence does not prove closure. The scanner skips nested workers, sidechains, SDK runs and the calling session when identifiable. It respects `PI_CODING_AGENT_DIR`, `PI_CODING_AGENT_SESSION_DIR`, global Pi `sessionDir` and `CLAUDE_CONFIG_DIR`.

Run local checks with `python3 -m unittest discover -s tests`.
