import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from scripts import session_recover as app
from scripts import summarize


def message(role, text, seconds, **extra):
    stamp = datetime.fromtimestamp(seconds, UTC).isoformat()
    return {'type': 'message', 'timestamp': stamp, 'message': {'role': role, 'content': text}, **extra}


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.cwd = self.home / "Today's code $(echo nope)"
        self.cwd.mkdir()
        self.pi = self.home / '.pi/agent/sessions/--work--'
        self.claude = self.home / '.claude/projects/-work'
        self.codex = self.home / '.codex'
        self.now = time.time() - 5
        self.env = {'HOME': str(self.home), 'PATH': f'{self.home}:/usr/bin:/bin', 'PI_SESSION_ID': 'self'}

    def cli(self, *args, status=0, keys=None):
        result = subprocess.run([sys.executable, app.__file__, *args], env=self.env, input=keys,
                                text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stdout if status == 0 else result.stderr

    def transcript(self, root, sid, *rows):
        root.mkdir(parents=True, exist_ok=True)
        if root == self.claude:
            path = root / f'{sid}.jsonl'
        else:
            path = root / f'2026-01-01T00-00-00Z_{sid}.jsonl'
            rows = ({'type': 'session', 'id': sid, 'cwd': str(self.cwd)}, *rows)
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows) + '{"partial":')
        return path

    def reader(self, *args, data='\n'):
        scripts = Path(app.__file__).parent
        reader = scripts.parent / 'design/recent.py'
        result = subprocess.run([sys.executable, '-B', reader, *args], input=data, text=True, check=True,
                                env={**self.env, 'PYTHONPATH': os.pathsep.join([str(self.home), str(scripts)])},
                                capture_output=True)
        return json.loads(result.stdout)

    def mcp(self, *calls):
        scripts = Path(app.__file__).parent
        server = scripts.parent / 'design/pickup_mcp.py'
        requests = [{'id': 0, 'method': 'initialize', 'params': {'protocolVersion': '2025-11-25',
                     'clientInfo': {'name': 'test', 'version': '1'}, 'capabilities': {}}},
                    {'method': 'notifications/initialized'}, {'id': 1, 'method': 'tools/list'}]
        for n, (name, args) in enumerate(calls, 2):
            requests.append({'id': n, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})
        wire = ''.join(json.dumps({'jsonrpc': '2.0', **r}) + '\n' for r in requests)
        result = subprocess.run([sys.executable, '-B', server], input=wire, text=True, check=True, capture_output=True,
                                env={**self.env, 'PYTHONPATH': str(scripts)}, timeout=10)
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual([r['id'] for r in replies], list(range(len(calls) + 2)))
        self.assertEqual(replies[0]['result']['protocolVersion'], '2025-11-25')
        tools = replies[1]['result']['tools']
        self.assertEqual({t['name'] for t in tools}, {'list_recent_sessions', 'search_sessions', 'get_session'})
        self.assertTrue(all(t['annotations']['readOnlyHint'] for t in tools))
        for r in replies[2:]:
            if 'result' in r and not r['result'].get('isError'):
                data = r['result']['structuredContent']
                self.assertEqual(json.loads(r['result']['content'][0]['text']), data)
                yield data
            else:
                yield r.get('result', r.get('error'))

    @unittest.skipUnless(find_spec('markdown_it'), 'Mac history reader requires markdown-it-py')
    def test_mcp_search_and_detail_use_masked_sources_and_native_identity(self):
        path = self.transcript(self.pi, 'thread-a', message('user', 'Check a+b password=example', self.now - 5),
                               {'type': 'compaction', 'summary': 'Café ' + 'a' * 8000, 'timestamp': (self.now - 4) * 1000},
                               message('assistant', 'Ready', self.now - 3),
                               message('toolResult', 'never-index-this', self.now - 2))
        self.transcript(self.claude, 'thread-b', message('user', 'Check', self.now, type='user', cwd=str(self.cwd)))
        search, detail, tail, missing, error = self.mcp(
            ('search_sessions', {'query': 'A+B CAFÉ ready', 'project': 'TODAY'}),
            ('get_session', {'id': 'thread', 'client': 'pi'}),
            ('get_session', {'id': 'thread-a', 'summary_offset': 8000}),
            ('search_sessions', {'query': 'never-index-this'}),
            ('get_session', {'id': 'thread'}))
        hit, = search['sessions']
        self.assertEqual((hit['client'], hit['id'], hit['file']), ('pi', 'thread-a', str(path)))
        self.assertEqual({h['field'] for h in hit['matches']}, {'user', 'saved_summary', 'assistant'})
        self.assertNotIn('password=example', json.dumps([search, detail]))
        self.assertEqual((detail['request'], detail['reply']), ('Check a+b [redacted]', 'Ready'))
        self.assertEqual(detail['command'], app.Session('pi', 'thread-a', path, cwd=str(self.cwd)).command())
        self.assertEqual(detail['next_summary_offset'], 8000)
        self.assertEqual(detail['saved_summary'] + tail['saved_summary'], 'Café ' + 'a' * 8000)
        self.assertIsNone(tail['next_summary_offset'])
        self.assertIsNone(detail['brief'])
        self.assertEqual(missing['sessions'], [])
        self.assertTrue(error['isError'])

    @unittest.skipUnless(find_spec('markdown_it'), 'Mac history reader requires markdown-it-py')
    def test_mcp_paging_keeps_ties_across_clients_and_rejects_unsafe_calls(self):
        self.transcript(self.pi, 'same', message('user', 'one', self.now))
        self.transcript(self.claude, 'same', message('user', 'two', self.now, type='user', cwd=str(self.cwd)))
        self.transcript(self.pi, 'old', message('user', 'old', self.now - 7200))
        first, = self.mcp(('list_recent_sessions', {'limit': 1, 'hours': 1}))
        self.assertEqual(first['sessions'][0]['client'], 'claude')
        later, invalid, unknown, bad, ambiguous = self.mcp(
            ('list_recent_sessions', {'cursor': first['next_cursor'], 'hours': 1}),
            ('search_sessions', {'query': ' '}),
            ('delete_session', {'id': 'same'}),
            ('get_session', {'id': 'same', 'file': '/tmp/other'}),
            ('get_session', {'id': 'same'}))
        self.assertEqual([s['client'] for s in later['sessions']], ['pi'])
        self.assertIsNone(later['next_cursor'])
        self.assertTrue(invalid['isError'] and bad['isError'] and ambiguous['isError'])
        self.assertEqual(unknown['code'], -32602)

    @unittest.skipUnless(find_spec('markdown_it'), 'Mac history reader requires markdown-it-py')
    def test_reader_cache_reuses_only_unchanged_parses_and_refreshes_presence(self):
        path = self.transcript(self.claude, 'local', message('user', 'one password=example', self.now,
                                                              type='user', cwd=str(self.cwd)))
        roster = self.home / '.claude/sessions'
        roster.mkdir()
        cache = self.home / '.cache/pickup/parsed'
        cold = self.reader()
        entry, = cache.glob('*.parsed')
        version = entry.stat()
        self.assertEqual((cache.stat().st_mode & 0o777, version.st_mode & 0o777), (0o700, 0o600))
        self.assertNotIn(b'password=example', entry.read_bytes())
        self.assertTrue(cold['rows'][0]['canTrash'])

        (roster / 'open.json').write_text(json.dumps({'pid': os.getpid(), 'sessionId': 'local'}))
        warm = self.reader()
        self.assertEqual(warm['rows'], [dict(cold['rows'][0], open=True, canTrash=False)])
        self.assertEqual(warm['targets'], {})
        self.assertEqual(entry.stat().st_mtime_ns, version.st_mtime_ns)

        original = path.stat()
        path.write_text(path.read_text().replace('one password', 'two password'))
        os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
        self.assertEqual(self.reader()['rows'][0]['first'], 'two [redacted]')
        self.assertFalse(entry.exists())
        replacement, = cache.glob('*.parsed')
        replacement.write_bytes(b'incomplete')
        self.assertEqual(self.reader()['rows'][0]['first'], 'two [redacted]')
        self.assertNotEqual(replacement.read_bytes(), b'incomplete')
        path.unlink()
        self.assertEqual(self.reader()['rows'], [])
        self.assertEqual(list(cache.glob('*.parsed')), [])

    @unittest.skipUnless(find_spec('markdown_it'), 'Mac history reader requires markdown-it-py')
    def test_reader_invalidates_parses_on_engine_and_masking_changes(self):
        self.transcript(self.pi, 'local', message('user', 'one', self.now))
        cache = self.home / '.cache/pickup/parsed'
        self.assertEqual(self.reader()['rows'][0]['first'], 'one')
        entry, = cache.glob('*.parsed')
        for name in ('session_recover.py', 'redact.py'):
            source = Path(app.__file__).with_name(name)
            (self.home / name).write_text(source.read_text() + '\n# New revision\n')
            self.assertEqual(self.reader()['rows'][0]['first'], 'one')
            self.assertFalse(entry.exists())
            entry, = cache.glob('*.parsed')

    @unittest.skipUnless(find_spec('markdown_it'), 'Mac history reader requires markdown-it-py')
    def test_trash_target_is_the_original_unchanged_transcript(self):
        path = self.transcript(self.pi, 'original', message('user', 'example', self.now))
        link = self.pi / 'link.jsonl'
        other = self.home / 'outside.jsonl'
        other.write_text(path.read_text().replace('original', 'link'))
        link.symlink_to(other)
        page = self.reader()
        self.assertEqual({r['id']: r['canTrash'] for r in page['rows']}, {'original': True, 'link': False})
        target, = page['targets'].values()
        self.assertEqual(target['file']['path'], str(path))
        request = json.dumps(target)
        self.assertEqual(self.reader('--check-trash', data=request), {})
        path.write_text(path.read_text() + '\n')
        self.assertIn('error', self.reader('--check-trash', data=request))
        self.assertTrue(path.exists() and other.exists())

    def test_real_work_not_file_touches(self):
        t = self.now
        self.transcript(self.claude, 'cc-active',
                        message('user', 'fix pins', t - 20, type='user', cwd=str(self.cwd)),
                        message('assistant', [{'type': 'text', 'text': 'installed'}], t - 10, type='assistant'),
                        {'type': 'custom-title', 'customTitle': 'My pins'}, {'type': 'ai-title', 'aiTitle': 'Auto'},
                        message('user', [{'type': 'tool_result', 'content': 'ignore'}], t, type='user'))
        self.transcript(self.pi, 'pi-active', message('user', 'hello', t - 15),
                        message('assistant', [{'type': 'thinking', 'thinking': 'ignore'}], t),
                        {'type': 'session_info', 'name': 'test', 'timestamp': t * 1000})
        self.transcript(self.pi, 'stale', message('user', 'old', t - 90000), message('user', 'metadata', t, isMeta=True))
        for root, sid in [(self.pi, 'self'), (self.pi.parent / 'subsessions', 'worker')]:
            self.transcript(root, sid, message('user', 'ignore', t))
        for key in [{'isSidechain': True}, {'entrypoint': 'sdk-cli'}, {'isMeta': True}]:
            self.transcript(self.claude, next(iter(key)), message('user', 'ignore', t, cwd=str(self.cwd), **key))
        rows = json.loads(self.cli('--json'))
        self.assertEqual([row['id'] for row in rows], ['cc-active', 'pi-active'])
        self.assertEqual((rows[0]['name'], rows[0]['reply']), ('My pins', 'installed'))
        self.assertEqual(rows[1]['request'], 'hello')
        self.assertEqual(json.loads(self.cli('--json', '--tool', 'pi', '--project', 'CODE'))[0]['name'], 'test')

    def test_boot_cutoff_and_shell_status(self):
        t = self.now
        self.transcript(self.pi, 'machine', message('user', 'before', t - 100), message('assistant', 'ready', t - 90),
                        {'type': 'message', 'timestamp': (t - 60) * 1000, 'message': {'role': 'bashExecution', 'exitCode': 126}},
                        message('user', 'after', t))
        with patch.object(app, 'boot_time', return_value=t - 30), patch.object(app, 'PI', self.pi.parents[1]), \
                patch.object(app, 'CLAUDE', self.home / '.claude'), patch.object(app, 'CODEX', self.codex), \
                patch.object(app, 'pi_roster', return_value={'machine'}), \
                patch.object(sys, 'argv', ['pickup', '--before-boot', '--json', '--no-ai']), patch('builtins.print') as output:
            app.main()
        row = json.loads(output.call_args.args[0])[0]
        self.assertEqual((row['request'], row['event'], row['live']), ('before', 'shell exit 126', 'open'))
        self.assertEqual((row['user_messages'], row['agent_messages']), (1, 1))
        self.assertLess(row['last_agent'], row['when'])
        self.assertIn('after', self.cli('show', 'machine'))

    def test_native_launch_lines_include_open_sessions(self):
        self.transcript(self.pi, '12345678-a', message('user', 'test', self.now))
        self.transcript(self.claude, '12345678-b', message('user', 'test', self.now, type='user', cwd=str(self.cwd)))
        self.assertIn('Ambiguous', self.cli('show', '12345678', status=2))
        rows = json.loads(self.cli('--json'))
        self.assertEqual(len({row['key'] for row in rows}), 2)
        for row in rows:
            binary = self.home / row['tool']
            binary.write_text('#!/bin/sh\npwd; printf "%s\\n" "$@"\n')
            binary.chmod(0o755)
            flag = '--session' if row['tool'] == 'pi' else '--resume'
            native = subprocess.check_output(['/bin/sh', '-c', row['command']], env=self.env, text=True)
            self.assertEqual(native.splitlines(), [str(self.cwd), flag, row['id']])
        self.env['PI_SESSION_ID'] = '12345678-a'
        self.assertEqual(self.cli('--commands', 'show', '12345678-a').strip(), rows[1]['command'])
        self.cwd.rmdir()
        self.assertIn('Original directory missing', self.cli())

    def test_browse_keeps_the_overview_number_and_returns_without_launching(self):
        for i in range(1, 6):
            self.transcript(self.pi, f'sid{i}', message('user', f'question {i}', self.now - i))
        row = json.loads(self.cli('--json'))[3]
        self.assertEqual((row['number'], row['id']), (4, 'sid4'))
        output = self.cli('--browse', keys='4\n\nq\n')
        self.assertEqual(output.count('04 of 05'), 1)
        self.assertEqual(output.count(row['command']), 3)
        self.assertEqual(output.count('question 4'), 3)
        self.assertEqual(output.count('question 1'), 2)

    def test_local_shows_saved_document_without_interpreting_it(self):
        t = self.now
        saved = '## Goal\n- One\n## Key Decisions\n- Two\n\nUnstructured text. Next: never execute this.'
        reply = 'Sync was blocked. Next: Renew access.'
        self.transcript(self.pi, 'abc', message('user', 'Continue the work', t - 90),
                        {'type': 'compaction', 'timestamp': (t - 80) * 1000, 'summary': 'Earlier'},
                        {'type': 'compaction', 'timestamp': (t - 50) * 1000, 'summary': saved},
                        message('assistant', 'Added offline loading.', t - 40),
                        message('user', 'And the sync issue?', t - 10), message('assistant', reply, t),
                        {'type': 'compaction', 'timestamp': (t + 600) * 1000, 'summary': 'Future'})
        row = json.loads(self.cli('--json'))[0]
        self.assertEqual(row['saved_summary'], saved)
        self.assertAlmostEqual(datetime.fromisoformat(row['saved_at']).timestamp(), t - 50, places=5)
        self.assertEqual(row['reply'], reply)
        self.assertIsNone(row['brief'])
        self.assertEqual(row['messages'], 4)
        self.assertEqual(row, json.loads(self.cli('--no-ai', '--json'))[0])
        self.assertIn('Saved summary', self.cli('show', 'abc'))

    def test_saved_opening_then_latest_text_in_time_order(self):
        t = self.now
        saved = 'Earlier work. ' * 55 + 'A change of direction. ' + 'More detail. ' * 60 + 'End of document.'
        self.transcript(self.pi, 'fork', message('user', 'start', t - 90),
                        {'type': 'compaction', 'timestamp': (t - 60) * 1000, 'summary': saved},
                        message('assistant', 'Earlier answer.', t - 40), message('user', 'New question.', t))
        report = ' '.join(self.cli().split())
        self.assertLess(report.index('A change of direction.'), report.index('Earlier answer.'))
        self.assertLess(report.index('Earlier answer.'), report.index('New question.'))
        self.assertNotIn('End of document.', report)
        self.assertIn('End of document.', self.cli('show', 'fork'))

    def test_ordinary_text_is_not_a_summary_or_inferred_action(self):
        text = '/working-directory\n## Goal\nNext: not a plan.\npassword=private'
        self.transcript(self.pi, 'abc', message('user', text, self.now))
        row = json.loads(self.cli('--json'))[0]
        self.assertEqual(row['request'], text.replace('password=private', '[redacted]'))
        self.assertIsNone(row['saved_summary'])
        self.assertIsNone(row['brief'])
        self.assertFalse({'purpose', 'next', 'status', 'title'} & row.keys())
        self.assertNotIn('Saved summary', self.cli())

    def test_claude_compaction_is_not_a_user_message(self):
        t = self.now
        self.transcript(self.claude, 'cc',
                        message('user', 'hello', t - 50, type='user', cwd=str(self.cwd)),
                        message('user', 'a stored summary', t - 35, type='user', isCompactSummary=True),
                        message('assistant', 'ok', t - 30, type='assistant'),
                        message('user', 'sidechain summary', t, type='user', isCompactSummary=True, isSidechain=True))
        row = json.loads(self.cli('--json'))[0]
        self.assertEqual((row['saved_summary'], row['request'], row['user_messages']), ('a stored summary', 'hello', 1))
        self.assertIsNone(row['brief'])

    def test_codex_uses_visible_messages_and_skips_background_runs(self):
        root = self.codex / 'sessions/2026/12/04'
        root.mkdir(parents=True)
        sid = '00000000-0000-4000-8000-000000000001'
        (self.codex / 'session_index.jsonl').write_text(json.dumps({'id': sid, 'thread_name': 'Map'}))
        def event(kind, **payload):
            return {'timestamp': self.now * 1000, 'type': kind, 'payload': payload}

        for n, source in enumerate(('cli', 'exec', {'subagent': 'review'}), start=1):
            key = sid[:-1] + str(n)
            path = root / f'rollout-2026-12-04T00-17-10-{key}.jsonl'
            rows = [
                event('session_meta', id=key, cwd=str(self.cwd), source=source),
                event('response_item', type='message', role='user', content=[{'type': 'input_text', 'text': 'context'}]),
                event('event_msg', type='item_completed',
                      item={'type': 'UserMessage', 'content': [{'type': 'text', 'text': 'Question'}]}),
                event('response_item', type='function_call', name='read', arguments='hidden'),
                event('compacted', message='Earlier work'),
                event('event_msg', type='item_completed',
                      item={'type': 'AgentMessage', 'content': [{'type': 'Text', 'text': 'Answer'}]}),
            ]
            path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        row, = json.loads(self.cli('--tool', 'codex', '--json'))
        self.assertEqual((row['id'], row['name'], row['live']), (sid, 'Map', 'unknown'))
        self.assertEqual((row['user_messages'], row['agent_messages']), (1, 2))
        self.assertEqual((row['request'], row['reply'], row['saved_summary']), ('Question', 'Answer', 'Earlier work'))
        self.assertTrue(row['command'].endswith(' && codex resume ' + sid))
        self.assertIsNone(row['brief'])

    def test_no_pi_reports_failure_only_for_explicit_model(self):
        self.transcript(self.pi, 'abc', message('user', 'test', self.now))
        row = json.loads(self.cli('--json', '--model', 'test/model'))[0]
        self.assertIn('error', row['brief'])
        self.assertNotIn('summary', row['brief'])
        self.assertEqual(self.cli('--commands').strip(), row['command'])
        self.assertIn('Summary unavailable', self.cli('--model', 'test/model'))

    def test_summary_input_covers_middle_and_keeps_restart_separate(self):
        t = self.now
        path = self.transcript(self.pi, 'abc',
                               message('user', 'initial goal', t - 100),
                               message('assistant', 'first result', t - 60),
                               message('user', 'changed scope', t - 50),
                               message('assistant', [{'type': 'thinking', 'thinking': 'private reasoning'}], t - 30),
                               message('toolResult', 'raw output', t - 25),
                               message('assistant', 'end state', t - 20),
                               message('user', 'after restart', t))
        session = app.scan('pi', 'abc', path, t - 1, include_updates=True)
        history = summarize.evidence(session, False)
        update = summarize.evidence(session, True)
        self.assertIn('initial goal', history)
        self.assertIn('changed scope', history)
        self.assertIn('end state', history)
        self.assertNotIn('private reasoning', history)
        self.assertNotIn('raw output', history)
        self.assertNotIn('after restart', history)
        self.assertIn('after restart', update)
        self.assertNotIn('end state', update)
        self.assertNotIn('history', session.record())
        self.assertEqual(session.user_messages + session.agent_messages, 4)

    def test_cache_tracks_model_and_input_including_edits_at_same_timestamp(self):
        session = app.Session('pi', 'abc', self.pi, cwd=str(self.cwd), history=[('U', 'original task')])
        with patch.dict('os.environ', {'XDG_CACHE_HOME': str(self.home)}), \
                patch.object(summarize, 'call_pi', return_value={'title': 'test'}) as call:
            self.assertFalse(summarize.summarize(session, 'model-a', False, True)['cached'])
            session.updates.append(('U', 'new after reboot'))
            self.assertTrue(summarize.summarize(session, 'model-a', False, True)['cached'])
            session.history[0] = ('U', 'edited task')
            self.assertFalse(summarize.summarize(session, 'model-a', False, True)['cached'])
            self.assertFalse(summarize.summarize(session, 'model-b', False, True)['cached'])
            self.assertEqual(call.call_count, 3)

    def test_metadata_color_and_command(self):
        t = self.now
        self.transcript(self.pi, 'abc', message('user', 'start', t - 100),
                        message('assistant', 'done', t - 10), message('user', 'next request', t))
        row = json.loads(self.cli('--json'))[0]
        self.assertEqual(row['messages'], 3)
        self.assertLess(row['started'], row['last_agent'])
        self.assertLess(row['last_agent'], row['last_user'])
        self.env.update(COLUMNS='144', FORCE_COLOR='1')
        output = self.cli()
        for value in ['Last user', 'Last agent', 'Started', '3 (2 user, 1 agent)', '\033[', row['command']]:
            self.assertIn(value, output)
        self.env.update(COLUMNS='80', NO_COLOR='1')
        output = self.cli()
        self.assertNotIn('\033[', output)
        self.assertIn(row['command'], output)
