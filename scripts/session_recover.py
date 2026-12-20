#!/usr/bin/env python3
"""Find recent interactive Pi, Codex and Claude Code sessions on this machine."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import textwrap
import time
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from pathlib import Path

if __package__:
    from .redact import SECRET
else:
    from redact import SECRET

PI = Path(os.getenv('PI_CODING_AGENT_DIR') or '~/.pi/agent').expanduser()
CLAUDE = Path(os.getenv('CLAUDE_CONFIG_DIR') or '~/.claude').expanduser()
CODEX = Path(os.getenv('CODEX_HOME') or '~/.codex').expanduser()
TOOLS = {'pi': ('Pi', '--session'), 'claude': ('Claude Code', '--resume'), 'codex': ('Codex', 'resume')}
SUMMARY_OPENING = 1200


def read_object(path):
    try:
        value = json.loads(path.read_bytes())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def transcripts():
    override = os.getenv('PI_CODING_AGENT_SESSION_DIR') or read_object(PI / 'settings.json').get('sessionDir')
    root = Path(override).expanduser() if override else PI / 'sessions'
    # A custom directory can contain files directly. Delegate children live
    # outside Pi's --cwd-- buckets, notably in sessions/subsessions.
    if root.name != 'subsessions':
        for pattern in ('*.jsonl', '--*--/*.jsonl'):
            for path in root.glob(pattern):
                yield 'pi', path.stem.partition('_')[2] or path.stem, path
    for path in (CLAUDE / 'projects').glob('*/*.jsonl'):
        if not path.stem.startswith('agent-'):
            yield 'claude', path.stem, path
    # Codex uses a fixed-width date/time prefix and a thread UUID. Prefer
    # the writable rollout if its compressed copy also exists.
    for path in (CODEX / 'sessions').glob('*/*/*/rollout-*.jsonl*'):
        if path.suffix == '.zst' and path.with_suffix('').exists():
            continue
        match = re.fullmatch(r'rollout-.+?-(\w{8}-\w{4}-\w{4}-\w{4}-\w{12})\.jsonl(?:\.zst)?', path.name)
        if match:
            yield 'codex', match[1], path


def boot_time():
    if sys.platform == 'darwin':
        value = subprocess.check_output(['sysctl', '-n', 'kern.boottime'], text=True)
        match = re.search(r'\bsec\s*=\s*(\d+)', value)
        if match:
            return int(match[1])
    elif sys.platform.startswith('linux'):
        with open('/proc/stat') as stats:
            for line in stats:
                if line.startswith('btime '):
                    return int(line.split()[1])
    raise ValueError('Cannot determine the last boot time. Omit --before-boot for recent activity.')


def pi_roster():
    cli = shutil.which('pi-intercom') or PI / 'npm/node_modules/.bin/pi-intercom'
    try:
        raw = subprocess.check_output([cli, 'list', '--json'], stderr=subprocess.DEVNULL, timeout=3)
        data = json.loads(raw)
        if isinstance(data, dict) and data.get('ok'):
            return {row['id'] for row in data['sessions']}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        pass
    return None


def claude_roster(current):
    directory = CLAUDE / 'sessions'
    if not directory.is_dir():
        return None
    # A shutdown can leave PID files behind. Match process start as well as PID.
    try:
        output = subprocess.check_output(['ps', '-axo', 'pid=,ppid=,lstart='], text=True,
                                         env={**os.environ, 'TZ': 'UTC', 'LC_ALL': 'C'})
    except (OSError, subprocess.SubprocessError):
        return None
    processes = {}
    for line in output.splitlines():
        pid, parent, started = line.split(None, 2)
        processes[pid] = (parent, ' '.join(started.split()))
    ancestors = set()
    pid = str(os.getppid())
    while pid in processes and pid not in ancestors:
        ancestors.add(pid)
        pid = processes[pid][0]
    live = set()
    for path in directory.glob('*.json'):
        row = read_object(path)
        pid, sid = str(row.get('pid')), row.get('sessionId')
        if pid not in processes or not isinstance(sid, str):
            continue
        start = row.get('procStart')
        if isinstance(start, str) and ' '.join(start.split()) != processes[pid][1]:
            continue
        live.add(sid)
        if pid in ancestors:
            current.add(sid)
    return live


def timestamp(value):
    try:
        if isinstance(value, (int, float)):
            return value / 1000
        if isinstance(value, str):
            return datetime.fromisoformat(value).timestamp()
    except (ValueError, OverflowError, OSError):
        pass
    return 0


def clean(text):
    return ' '.join(''.join(c for c in text if c.isprintable() or c.isspace()).split())


def clip(text, width):
    if len(text) <= width:
        return text
    prefix = text[:width - 1]
    return (prefix.rsplit(' ', 1)[0] or prefix) + '…'


def text_content(content):
    """Only transcript text blocks, never thinking, tool payloads or inferred fields."""
    if isinstance(content, list):
        content = '\n'.join(b['text'] for b in content if isinstance(b, dict)
                            and b.get('type') == 'text' and isinstance(b.get('text'), str))
    return content.strip() if isinstance(content, str) else ''


@dataclass
class Session:
    tool: str
    id: str
    file: Path
    cwd: str = ''
    name: str = ''
    first: str = ''
    request: str = ''
    reply: str = ''
    event: str = ''
    when: float = 0
    started: float = 0
    last_user: float = 0
    last_agent: float = 0
    last_agent_text: float = 0
    user_messages: int = 0
    agent_messages: int = 0
    live: str = 'unknown'
    key: str = ''
    history: list = field(default_factory=list)
    saved_summary: str | None = None
    saved_at: float = 0
    updates: list = field(default_factory=list)
    updated: float = 0

    def command(self):
        flag = TOOLS[self.tool][1]
        return f'cd {shlex.quote(self.cwd)} && {shlex.join([self.tool, flag, self.id])}'

    def latest_messages(self):
        messages = [(self.last_user, 'user', self.request), (self.last_agent_text, 'assistant', self.reply)]
        return [item for item in sorted(messages, key=lambda m: m[0]) if item[2]]

    def record(self):
        result = {k: v for k, v in vars(self).items() if k not in ('history', 'updates')}
        if self.updates:
            role, text = self.updates[-1]
            result['since_restart'] = {'role': 'user' if role == 'U' else 'assistant', 'text': text}
        result.update(file=str(self.file), command=self.command(), messages=self.user_messages + self.agent_messages,
                      cwd_exists=os.path.isdir(self.cwd))
        for key in ('when', 'started', 'last_user', 'last_agent', 'last_agent_text', 'saved_at', 'updated'):
            value = result[key]
            result[key] = datetime.fromtimestamp(value).astimezone().isoformat() if value else None
        return result


def lines(path):
    with path.open('rb', buffering=256 * 1024) as source:
        if path.suffix != '.zst':
            yield from source
            return
        # Pass the open file: zstd skips symlinks given as path arguments.
        with subprocess.Popen(['zstd', '-qdc'], stdin=source, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as process, process.stdout as stream:
            yield from stream
            if process.wait():
                raise OSError('Cannot decompress Codex rollout')


def events(path):
    # Skip the big, irrelevant payloads in the native compact JSONL encoding.
    # Other encodings take the normal JSON path; never depend on field order.
    for raw in lines(path):
        if raw.startswith((b'{"type":"custom"', b'{"type":"custom_message"',
                           b'{"type":"api-request', b'{"type":"data-flow-records"')):
            continue
        if b'"message":{"role":"toolResult"' in raw[:256]:
            continue
        try:
            row = json.loads(raw)
        except ValueError:
            continue  # Interrupted writes can leave a partial line.
        if isinstance(row, dict):
            yield row


@cache
def codex_names(home):
    # The index is append-only. Each reader owns one history snapshot.
    try:
        return {row['id']: row['thread_name'] for row in events(home / 'session_index.jsonl')
                if isinstance(row.get('id'), str) and isinstance(row.get('thread_name'), str)}
    except OSError:
        return {}


def codex_title(sid):
    return SECRET.sub('[redacted]', clean(codex_names(CODEX).get(sid, '')))


def codex_events(path):
    """Normalize visible Codex events, not their duplicate model-input records."""
    for row in events(path):
        kind, payload, stamp = row.get('type'), row.get('payload'), row.get('timestamp')
        if not isinstance(payload, dict):
            continue
        event = payload.get('type')
        if kind == 'session_meta':
            if payload.get('source') not in ('cli', 'vscode', 'atlas', 'chatgpt'):
                return
            yield {'type': 'session', 'id': payload.get('id'), 'cwd': payload.get('cwd'),
                   'timestamp': payload.get('timestamp') or stamp}
            continue
        if kind == 'compacted':
            yield {'type': 'compaction', 'timestamp': stamp, 'summary': payload.get('message')}
            continue
        if kind == 'event_msg' and event == 'item_completed':
            item = payload.get('item')
            if not isinstance(item, dict) or item.get('type') not in ('UserMessage', 'AgentMessage'):
                continue
            role = 'user' if item['type'] == 'UserMessage' else 'assistant'
            content = [{'type': 'text', 'text': block.get('text')} for block in item.get('content') or []
                       if isinstance(block, dict) and block.get('type') in ('text', 'Text')]
        elif kind == 'event_msg' and event in ('user_message', 'agent_message'):
            role = 'user' if event == 'user_message' else 'assistant'
            content = payload.get('message')
        elif kind == 'response_item' and event in ('function_call', 'custom_tool_call', 'local_shell_call'):
            role = 'assistant'
            content = [{'type': 'toolCall', 'name': payload.get('name', event)}]
        else:
            continue
        yield {'type': 'message', 'timestamp': stamp, 'message': {'role': role, 'content': content}}


def activity(msg, role):
    if role == 'bashExecution':
        status = 'shell cancelled' if msg.get('cancelled') else f"shell exit {msg.get('exitCode', '?')}"
        return status, ''
    if role not in ('user', 'assistant'):
        return '', ''
    content = msg.get('content')
    text = clip(SECRET.sub('[redacted]', text_content(content)), 700)
    if role == 'assistant' and isinstance(content, list):
        for block in reversed(content):
            if isinstance(block, dict) and block.get('type') in ('toolCall', 'tool_use'):
                return 'tool: ' + clean(str(block.get('name', '?'))), text
    if not text:
        return '', ''
    return ('request' if role == 'user' else 'reply'), text


def scan(tool, sid, path, until, *, include_updates=False, collect=True, on_activity=None):
    session = Session(tool, sid, path)
    ai_title = ''
    first = until
    for row in codex_events(path) if tool == 'codex' else events(path):
        kind = row.get('type')
        if row.get('isSidechain'):
            continue
        if tool == 'claude' and (row.get('sessionId', sid) != sid or
                                 row.get('entrypoint') in ('pi-agent', 'sdk-cli', 'sdk-ts', 'sdk-py')):
            continue
        if (tool != 'claude' and kind == 'compaction') or (tool == 'claude' and row.get('isCompactSummary') is True):
            stamp = timestamp(row.get('timestamp'))
            if collect and session.saved_at < stamp < until:
                msg = row.get('message')
                raw = row.get('summary') if tool != 'claude' else msg.get('content') if isinstance(msg, dict) else None
                summary = text_content(raw)
                if summary:
                    session.saved_summary, session.saved_at = summary, stamp
            continue
        if row.get('isMeta'):
            continue
        if tool != 'claude' and kind == 'session':
            if row.get('id') != sid:
                return None
            session.cwd = row.get('cwd')
            session.started = timestamp(row.get('timestamp'))
            continue
        if kind in ('session_info', 'custom-title', 'ai-title'):
            if kind == 'ai-title':
                ai_title = row.get('aiTitle')
            else:
                session.name = row.get('name') or row.get('customTitle')
            continue
        if tool == 'claude':
            # Claude has no Pi-style session header. Its first record can be an attachment.
            stamp = timestamp(row.get('timestamp'))
            if 0 < stamp < (session.started or until):
                session.started = stamp
        if kind not in ('message', 'user', 'assistant'):
            continue
        msg = row.get('message')
        if not isinstance(msg, dict):
            continue
        when = timestamp(row.get('timestamp') or msg.get('timestamp'))
        if not 0 < when or (when >= until and not include_updates):
            continue
        if tool == 'claude' and not session.cwd:
            session.cwd = row.get('cwd')
        event, text = activity(msg, msg.get('role') or kind)
        if not event:
            continue
        if collect and text:
            target = session.history if when < until else session.updates
            if when >= until:
                session.updated = when
            role = 'U' if event == 'request' else 'A' if event == 'reply' else 'P'
            target.append((role, text))
        if when >= until:
            continue
        if on_activity:
            on_activity(when, event, text)
        if not session.started:
            session.started = when
        if event == 'request':
            session.user_messages += 1
            if when < first:
                first, session.first = when, text
            if when >= session.last_user:
                session.last_user, session.request = when, text
        elif event == 'reply' or event.startswith('tool:'):
            session.agent_messages += 1
            session.last_agent = max(session.last_agent, when)
            if text and when >= session.last_agent_text:
                session.last_agent_text, session.reply = when, text
        if when >= session.when:
            session.when, session.event = when, event
    session.name = codex_title(sid) if tool == 'codex' else SECRET.sub('[redacted]', clean(str(session.name or ai_title or '')))
    if session.saved_summary:
        session.saved_summary = SECRET.sub('[redacted]', session.saved_summary)
    if not session.when or not isinstance(session.cwd, str) or not os.path.isabs(session.cwd):
        return None
    if not session.cwd.isprintable() or not re.fullmatch(r'[\w][\w.-]*', sid):
        return None
    return session


def report(rows, args, start, end, briefs, selected=None):
    if args.json:
        print(json.dumps([dict(s.record(), number=i, brief=briefs.get(s.id))
                          for i, s in enumerate(rows, 1)], ensure_ascii=False, indent=2))
        return
    if args.commands:
        for s in rows:
            print(s.command())
        return

    color = 'NO_COLOR' not in os.environ and (sys.stdout.isatty() or os.getenv('FORCE_COLOR'))
    width = shutil.get_terminal_size((120, 24)).columns

    def ink(style, text):
        return f'\033[{style}m{text}\033[0m' if color else text

    def pair(left, right):
        gap = width - len(re.sub(r'\x1b\[[\d;]+m', '', left + right))
        print(left + (' ' * gap if gap >= 2 else '\n    ') + right)

    def paragraph(text):
        print(textwrap.fill(text, width=max(width, 32), initial_indent='    ', subsequent_indent='    '))

    def section(label, text):
        if isinstance(text, str) and clean(text):
            print('\n    ' + ink(accent, label))
            for part in text.splitlines():
                paragraph(clean(part))

    def date(stamp):
        if not stamp:
            return '—'
        dt = datetime.fromtimestamp(stamp)
        return dt.strftime('%b %d %H:%M:%S' if dt.year == cutoff.year else '%Y-%m-%d %H:%M:%S')

    accent, quiet, rule = '1;38;5;81', '38;5;109', '38;5;239'
    cutoff = datetime.fromtimestamp(end).astimezone()
    detail = bool(args.action or selected)
    opened = sum(s.live == 'open' for s in rows)
    scope = 'Before restart' if args.before_boot else 'Recent work'
    count = '1 session' if len(rows) == 1 else f'{len(rows)} sessions'
    if detail:
        scope = 'Thread before restart' if args.before_boot else 'Thread details'
    if selected:
        scope += f'   {selected:02d} of {len(rows):02d}'
    period = f'{cutoff:%Y-%m-%d %H:%M %Z}'
    if not detail:
        period = f'{datetime.fromtimestamp(start):%Y-%m-%d %H:%M} → {period}'
    heading = ink(accent, 'PICKUP') + '   ' + ink('1', scope)
    if detail:
        pair(heading, period)
    else:
        pair(heading + '   ' + period, count + '   ' + ink('38;5;78', f'{opened} open now'))
    if not rows:
        print('No matching work. Try --hours 72 or --before-boot.')
        return

    for index, s in enumerate(rows, 1):
        if selected and index != selected:
            continue
        item = briefs.get(s.id, {})
        title = clean(str(item.get('title', '')))
        summary = clean(str(item.get('summary', '')))
        provider = ink({'pi': '1;38;5;183', 'claude': '1;38;5;215', 'codex': '1;38;5;75'}[s.tool], TOOLS[s.tool][0])
        presence = {'open': ink('1;38;5;78', '● OPEN'), 'unseen': ink(quiet, '○ NOT DETECTED'),
                    'unknown': ink('38;5;215', '? NO ROSTER')}[s.live]
        print(ink(rule, '─' * width))
        number = '' if args.action else ink(accent, f'{index:02d}') + '  '
        pair(number + ink('1;38;5;153', title or s.name or Path(s.cwd).name), provider + '   ' + presence)
        pair('    ' + ink(quiet, 'Directory  ') + s.cwd, ink(quiet, 'ID  ') + s.id)
        total = s.user_messages + s.agent_messages
        fields = [('Started', date(s.started)), ('Last user', date(s.last_user)), ('Last agent', date(s.last_agent)),
                  ('Messages', f'{total:,} ({s.user_messages:,} user, {s.agent_messages:,} agent)')]
        line, used = '    ', 4
        for label, value in fields:
            size = len(label) + 1 + len(value)
            if used > 4 and used + 3 + size > width:
                print(line)
                line, used = '    ', 4
            if used > 4:
                line += '   '
                used += 3
            line += ink(quiet, label) + ' ' + (ink('38;5;222', value) if label == 'Last agent' else value)
            used += size
        print(line)
        if item.get('error'):
            print('    ' + ink('38;5;215', 'Summary unavailable: ' + item['error']))
        if detail:
            if title and s.name and s.name != title:
                section('Session name', s.name)
            if summary:
                body = '\n\n'.join(filter(None, (summary, item.get('detail'))))
                section('Model summary · ' + item['model'], body)
            else:
                section('Saved summary · ' + date(s.saved_at), s.saved_summary)
                if s.user_messages > 1:
                    section('First user message · excerpt', s.first)
                for when, role, text in s.latest_messages():
                    section(f'Last {role} excerpt · ' + date(when), text)
            update = item.get('since_restart')
            if update:
                section('Since restart · ' + date(s.updated), update.get('update') or 'Unavailable: ' + update.get('error', ''))
            elif s.updates:
                role, text = s.updates[-1]
                label = 'user' if role == 'U' else 'assistant'
                section(f'Since restart · last {label} excerpt · ' + date(s.updated), text)
            section('Model next step', item.get('next'))
            section('Model reference', item.get('reference'))
            print()
        elif summary or s.saved_summary or s.request or s.reply:
            print()
            if summary:
                paragraph(f"Model summary · {item['model']}: {summary}")
            else:
                if s.saved_summary:
                    section('Saved summary · ' + date(s.saved_at), clip(s.saved_summary, SUMMARY_OPENING))
                    print()
                elif s.user_messages > 1:
                    paragraph('First user excerpt: ' + clip(clean(s.first), 240))
                for when, role, text in s.latest_messages():
                    paragraph(f'Last {role} excerpt · {date(when)}: ' + clip(clean(text), 320))
            print()
        if s.event.startswith('shell'):
            print('    ' + ink('38;5;215', f'Later shell entry: {date(s.when)} · {s.event}'))
        if not os.path.isdir(s.cwd):
            print('    ' + ink('38;5;215', 'Original directory missing; restore it before launching.'))
        if detail:
            print('    ' + ink(quiet, 'Native launch command'))
        print('    ' + ink('38;5;80', s.command()))
    print(ink(rule, '─' * width))
    if not detail:
        paragraph('Times and counts run through the cutoff. Agent messages include tool calls, not tool results. Open status is live.')


def browse(rows, args, start, end):
    # Capture one ordering. A busy agent must not change what “4” refers to.
    briefs = {}
    if not args.commands and args.model:
        if __package__:
            from . import summarize
        else:
            import summarize
        briefs = summarize.generate(rows, args.model, before_boot=args.before_boot,
                                    updates=args.before_boot and (args.json or args.browse or args.action))
    selected = None
    while True:
        report(rows, args, start, end, briefs, selected)
        if not args.browse or not rows:
            return
        prompt = f'1–{len(rows)}  Details'
        if selected:
            prompt += '    Enter  Back'
        try:
            choice = input(prompt + '    q  Quit   › ').strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if choice in ('q', 'quit'):
            return
        if choice in ('', 'b', 'back'):
            if not selected:
                return
            selected = None
        else:
            match = re.fullmatch(r'(?:more +)?#?([0-9]{1,9})', choice)
            if not match or not 1 <= int(match[1]) <= len(rows):
                print(f'Choose a session from 1 to {len(rows)}.')
                continue
            selected = int(match[1])


def main():
    parser = argparse.ArgumentParser(prog='pickup', description=__doc__)
    parser.add_argument('-n', '--limit', type=int, default=10, help='maximum results (default 10)')
    parser.add_argument('--hours', type=int, default=24, help='lookback in hours (default 24)')
    parser.add_argument('--before-boot', action='store_true', help='end the window at the last boot, not now')
    parser.add_argument('--tool', choices=list(TOOLS))
    parser.add_argument('--project', help='match part of the working directory, case insensitive')
    output = parser.add_mutually_exclusive_group()
    output.add_argument('--json', action='store_true', help='include evidence, paths and exact commands')
    output.add_argument('--commands', action='store_true', help='print all native launch commands, one per session')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--model', help='opt into generating new summaries with a Pi provider/model')
    mode.add_argument('--no-ai', action='store_true', help='show saved summaries and message excerpts only (default)')
    parser.add_argument('--browse', action='store_true', help='explore this list by number; Enter goes back, q quits')
    sub = parser.add_subparsers(dest='action')
    sub.add_parser('show', help='show details and native command by session ID or ID prefix').add_argument('id')

    args = parser.parse_args()
    if args.browse and (args.action or args.commands or args.json):
        parser.error('--browse is for the terminal overview')
    if args.limit < 1 or args.hours < 1:
        parser.error('--limit and --hours must be positive')

    try:
        end = boot_time() if args.before_boot else time.time()
        start = end - args.hours * 3600
        datetime.fromtimestamp(start)
    except (OSError, OverflowError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    catalog = sorted(transcripts())
    files = [f for f in catalog if not args.tool or f[0] == args.tool]
    if args.action:
        exact = [f for f in files if f[1] == args.id]
        files = exact or [f for f in files if args.id and f[1].startswith(args.id)]
        if len(files) != 1:
            parser.error('Ambiguous ID; use a longer prefix.' if files else 'No session with that ID.')
    current = {os.getenv(k) for k in ('PI_SESSION_ID', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_SESSION_ID', 'CODEX_THREAD_ID')}
    rosters = {'codex': None}
    tools = {item[0] for item in files}
    if 'pi' in tools:
        rosters['pi'] = pi_roster()
    if 'claude' in tools:
        rosters['claude'] = claude_roster(current)
    rows = {}
    for tool, sid, path in files:
        if sid in current and not args.action:
            continue
        try:
            if not args.action and path.stat().st_mtime < start:
                continue
            s = scan(tool, sid, path, end, include_updates=args.before_boot and (args.json or args.browse or args.action),
                     collect=not args.commands)
        except OSError as error:
            print(f'Skipped {path}: {error}', file=sys.stderr)
            continue
        if not s or (not args.action and s.when < start):
            continue
        if args.project and args.project.casefold() not in s.cwd.casefold():
            continue
        if rosters[tool] is not None:
            s.live = 'open' if sid in rosters[tool] else 'unseen'
        if sid in current:
            s.live = 'open'

        if (tool, sid) not in rows or s.when > rows[tool, sid].when:
            rows[tool, sid] = s
    if args.action and not rows:
        parser.error('No matching conversation found in the transcript.')
    top = sorted(rows.values(), key=lambda s: (-s.when, s.tool, s.id))[:args.limit]
    for s in top:
        size = 8
        while size < len(s.id) and any(other != s.id and other.startswith(s.id[:size]) for _, other, _ in catalog):
            size += 1
        s.key = s.id[:size]
    browse(top, args, start, end)


if __name__ == '__main__':
    main()
