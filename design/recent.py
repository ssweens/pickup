"""Local history for Pickup. One iterator per window, ten conversations per request."""
import hashlib
import heapq
import json
import math
import os
import stat
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import suppress
from datetime import datetime
from itertools import islice
from pathlib import Path

import redact
import session_recover as engine
import summarize
from markdown_it import MarkdownIt

CACHE = Path(os.getenv('XDG_CACHE_HOME') or Path.home() / '.cache') / 'pickup'
# Fingerprint the actual bundled reader, parser and masking rules, not the app version.
PARSER = hashlib.sha256(b'\0'.join(Path(p).read_bytes() for p in
                                 (__file__, engine.__file__, redact.__file__))).hexdigest()

# Display formatting only. Transcript HTML remains text; no active links or remote images.
markdown = MarkdownIt('commonmark', {'html': False}).disable(['link', 'image', 'autolink'])


def stamp(value, *, seconds=False):
    if not value:
        return '—'
    dt = datetime.fromtimestamp(value)
    date = '%b %d' if dt.year == datetime.now().year else '%b %d, %Y'
    return dt.strftime(date + (' %H:%M:%S' if seconds else ' %H:%M'))


class Activity:
    """Collect the timeline while the shared engine reads each transcript."""

    def __init__(self):
        self.counts = Counter()
        self.prompts = []

    def note(self, when, kind, text):
        if kind == 'request':
            self.prompts.append((when, text))
        if kind in ('request', 'reply') or kind.startswith('tool:'):
            self.counts[int(when // 900)] += 1

    def sample(self):
        if not self.prompts:
            return []
        indices = sorted({round(i * (len(self.prompts) - 1) / 5) for i in range(6)})
        return [(self.prompts[i][0], engine.clip(self.prompts[i][1], 380)) for i in indices]


def parsed_folder():
    folder = CACHE / 'parsed'
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = folder.lstat()
        if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077:
            return folder
    except OSError:
        pass
    return None


def parsed_path(folder, tool, sid, path, info):
    if not folder or not stat.S_ISREG(info.st_mode):
        return None
    # ctime also catches a same-size edit followed by restoration of mtime.
    source = (PARSER, tool, sid, str(path.absolute()), info.st_dev, info.st_ino,
              info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return folder / (hashlib.sha256(json.dumps(source).encode()).hexdigest() + '.parsed')


def read_parsed(entry, tool, sid, path):
    try:
        # Bind the checksum to this revision. Damaged or misplaced entries are misses.
        with entry.open('rb') as saved:
            checksum, data = saved.read(32), saved.read()
        if checksum != hashlib.sha256(entry.name.encode() + data).digest():
            return None
        fields, counts, prompts = json.loads(data)
        session = engine.Session(tool, sid, path, **fields)
        if tool == 'codex':
            session.name = engine.codex_title(sid)
        trace = Activity()
        trace.counts.update({int(k): v for k, v in counts.items()})
        trace.prompts = prompts
        return session, trace
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def write_parsed(entry, session, trace):
    # Never persist discovery authority, live state, commands or model jobs.
    fields = {k: v for k, v in vars(session).items() if k not in
              ('tool', 'id', 'file', 'key', 'live', 'updates', 'updated')}
    if session.tool == 'codex':
        del fields['name']  # The name belongs to session_index.jsonl, not the rollout.
    data = json.dumps([fields, trace.counts, trace.sample()], ensure_ascii=False).encode()
    with suppress(OSError), tempfile.NamedTemporaryFile(dir=entry.parent, delete=False) as tmp:
        try:
            tmp.write(hashlib.sha256(entry.name.encode() + data).digest())
            tmp.write(data)
            tmp.flush()
            os.replace(tmp.name, entry)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def parsed_session(tool, sid, path, cutoff, entry):
    if entry and os.access(path, os.R_OK):
        hit = read_parsed(entry, tool, sid, path)
        if hit:
            session, trace = hit
        else:
            # Only complete parses are reusable. A future-dated event needs
            # the ordinary cutoff scan instead, even if the mtime is older.
            trace = Activity()
            session = engine.scan(tool, sid, path, math.inf, on_activity=trace.note)
            if not session:
                return None, trace
        if (max(session.when, session.started, session.saved_at) < cutoff and
                parsed_path(entry.parent, tool, sid, path, path.stat()) == entry):
            if not hit:
                write_parsed(entry, session, trace)
            return session, trace
    trace = Activity()
    return engine.scan(tool, sid, path, cutoff, on_activity=trace.note), trace


def transcript_target(path, cutoff):
    """Keep the identity from before the scan, never a path from transcript content."""
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_mtime > cutoff:
            return None
        return {'path': str(path.resolve(strict=True)),
                'version': f'{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}'}
    except OSError:
        return None


def check_trash(request):
    """Recheck discovery and presence after the native confirmation."""
    tool, sid = request['tool'], request['id']
    live = engine.pi_roster() if tool == 'pi' else engine.claude_roster(set()) if tool == 'claude' else None
    if live and sid in live:
        return {'error': 'This session is open. Close it and refresh Pickup first.'}
    paths = [p for kind, key, p in engine.transcripts() if kind == tool and key == sid]
    if len(paths) != 1:
        return {'error': 'Expected one local transcript for this session. Refresh and check the session files.'}
    path = paths[0]
    if tool == 'codex' and path.suffix == '.jsonl' and path.with_suffix('.jsonl.zst').exists():
        return {'error': 'Both a plain and a compressed rollout exist. Neither was moved.'}
    if transcript_target(path, time.time()) != request['file']:
        return {'error': 'This transcript changed. Refresh and review it before deleting.'}
    # This check runs only after confirmation. Drop our derived copy, never a model summary.
    with suppress(OSError):
        entry = parsed_path(parsed_folder(), tool, sid, path, path.stat())
        if entry:
            entry.unlink(missing_ok=True)
    return {}


def ordered(cutoff, *, client=None, since=0, session_id=None):
    # A write time can be newer than the last message (e.g. a rename). Rank by
    # message time, reading only until all remaining files predate the next result.
    folder = parsed_folder()
    files = []
    for tool, sid, path in engine.transcripts():
        try:
            info = path.stat()
            entry = parsed_path(folder, tool, sid, path, info)
            files.append((info.st_mtime, tool, sid, path, entry))
        except OSError:
            continue
    # Discovery, not the cache, owns the list. Forget superseded and missing files.
    if folder:
        current = {item[-1] for item in files}
        for old in folder.glob('*.parsed'):
            if old not in current and len(old.stem) == 64 and not old.stem.strip('0123456789abcdef'):
                with suppress(OSError):
                    old.unlink()
    # Filter only after cache maintenance: an unrequested client hasn't disappeared.
    if client:
        files = [f for f in files if f[1] == client]
    if session_id:
        exact = [f for f in files if f[2] == session_id]
        files = exact or [f for f in files if f[2].startswith(session_id)]
    pending = []
    emitted = set()
    for modified, tool, sid, path, entry in sorted(files, reverse=True):
        if modified < since:
            break
        while pending and -pending[0][0] > modified:
            _, kind, key, _, session, trace, target = heapq.heappop(pending)
            if (kind, key) not in emitted:
                emitted.add((kind, key))
                yield session, trace, target
        if (tool, sid) in emitted:
            continue
        try:
            target = transcript_target(path, cutoff)
            session, trace = parsed_session(tool, sid, path, cutoff, entry if modified <= cutoff else None)
        except OSError:
            continue
        if session and session.when >= since:
            heapq.heappush(pending, (-session.when, tool, sid, path, session, trace, target))
    for _, kind, key, _, session, trace, target in sorted(pending):
        if (kind, key) not in emitted:
            emitted.add((kind, key))
            yield session, trace, target


def activity_bins(trace, when, cutoff):
    anchor = (int(cutoff // 3600) + 1) * 3600
    end = anchor - max(0, math.ceil((anchor - when) / 86400) - 1) * 86400
    return end, [trace.counts[t] for t in range(end // 900 - 96, end // 900)]


def row(session, trace, number, cutoff, live):
    when = session.when
    end, bins = activity_bins(trace, when, cutoff)
    project = Path(session.cwd).name or session.cwd
    result = {
        'n': number, 'id': session.id, 'title': session.name or project, 'revision': when, 'cwd': session.cwd,
        'project': project, 'open': session.id in (live or ()), 'roster': live is not None,
        'tool': engine.TOOLS[session.tool][0], 'exists': os.path.isdir(session.cwd),
        'command': session.command(), 'last': stamp(when)[-5:], 'day': stamp(when)[:-6],
        'started': stamp(session.started, seconds=True), 'activityAt': stamp(when, seconds=True),
        'user': stamp(session.last_user, seconds=True), 'agent': stamp(session.last_agent, seconds=True),
        'users': session.user_messages,
        'agents': session.agent_messages, 'count': session.user_messages + session.agent_messages,
        'first': session.first, 'event': session.event,
        'excerpts': session.history,
        'latest': [{'at': stamp(at), 'role': 'User' if role == 'user' else 'Agent', 'text': text}
                   for at, role, text in session.latest_messages()],
        'savedHtml': markdown.render(session.saved_summary) if session.saved_summary else None,
        'openingHtml': markdown.render(engine.clip(session.saved_summary, engine.SUMMARY_OPENING))
        if session.saved_summary else None,
        'savedAt': stamp(session.saved_at),
        'activity': bins, 'prompts': [[stamp(t), text] for t, text in trace.sample()], 'end': end,
    }
    return result


def brief_path(session):
    return CACHE / 'preview' / f'{session.tool}-{session.id}.json'


def summary_job(session, model):
    # Freeze evidence at the same cutoff as the visible row, not at click time.
    data = json.loads(summarize.evidence(session, False))
    if session.saved_summary:
        data['saved_compaction_opening'] = engine.clip(session.saved_summary, 3000)
        data['saved_at'] = stamp(session.saved_at, seconds=True)
    payload = json.dumps(data, ensure_ascii=False)
    digest = hashlib.sha256(f'{model}\0{summarize.SYSTEM}\0{payload}'.encode()).hexdigest()
    return {'model': model, 'payload': payload, 'digest': digest, 'path': str(brief_path(session))}


def generate(job):
    if not job['model']:
        raise ValueError('Set a default provider and model in Pi, then reopen Pickup.')
    install = engine.PI / 'install'
    version = (install / 'current-version').read_text().strip()
    sdk = install / 'releases' / version / 'node_modules/@earendil-works/pi-coding-agent/dist/index.js'
    if not sdk.is_file():
        raise ValueError('Pi’s model runtime is not available. Check your Pi installation.')
    request = {'model': job['model'], 'payload': job['payload'], 'prompt': summarize.SYSTEM}
    result = subprocess.run(['node', str(Path(__file__).with_name('model.mjs')), str(sdk)],
                            check=False, input=json.dumps(request), text=True, capture_output=True, timeout=90)
    if not result.stdout:
        raise ValueError('The model runtime failed to start. Check Node and Pi.')
    response = json.loads(result.stdout)
    if result.returncode or response.get('error'):
        raise ValueError(response.get('error') or 'Model request failed.')
    brief = summarize.parse_reply(response['text'], False)
    brief.update(model=response['model'], tokens=response['tokens'], generated=stamp(time.time()))
    return summarize.save_brief(job['path'], job['digest'], brief)


def default_model():
    settings = engine.read_object(engine.PI / 'settings.json')
    provider, name = settings.get('defaultProvider'), settings.get('defaultModel')
    return f'{provider}/{name}' if provider and name else ''


def live_rosters(client=None):
    return {'pi': engine.pi_roster() if client in (None, 'pi') else None,
            'claude': engine.claude_roster(set()) if client in (None, 'claude') else None,
            'codex': None}


def pages():
    cutoff = time.time()
    engine.codex_names.cache_clear()
    model = default_model()
    rosters = live_rosters()
    sessions = iter(enumerate(ordered(cutoff), 1))
    upcoming = next(sessions, None)
    while upcoming:
        batch = [upcoming, *islice(sessions, 9)]
        upcoming = next(sessions, None)
        rows, jobs, targets = [], {}, {}
        for n, (session, trace, target) in batch:
            record = row(session, trace, n, cutoff, rosters[session.tool])
            rows.append(record)
            if target and not record['open']:
                targets[str(n)] = {'tool': session.tool, 'id': session.id, 'file': target}
            record['canTrash'] = str(n) in targets
            job = summary_job(session, model)
            record['brief'] = summarize.cached_brief(job['path'], job['digest'])
            if not record['brief']:
                jobs[str(n)] = job
        page = {'rows': rows, 'jobs': jobs, 'targets': targets, 'model': model,
                'more': bool(upcoming), 'captured': stamp(cutoff)}
        yield json.dumps(page, ensure_ascii=False)


if __name__ == '__main__':
    if sys.argv[1:] in (['--summary'], ['--check-trash']):
        try:
            request = json.load(sys.stdin)
            result = generate(request) if sys.argv[1] == '--summary' else check_trash(request)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
            result = {'error': engine.SECRET.sub('[redacted]', str(error))[:240]}
        print(json.dumps(result, ensure_ascii=False))
    else:
        history = pages()
        for _ in sys.stdin:
            print(next(history, '{"rows":[],"more":false}'), flush=True)
