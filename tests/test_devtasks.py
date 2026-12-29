"""Tests use a temporary DEVTASKS_HOME and never call Claude."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

_TMP = tempfile.TemporaryDirectory()
os.environ['DEVTASKS_HOME'] = os.path.join(_TMP.name, 'home')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from devtasks import analyze, config, db, exporters, sources, sync, vault  # noqa: E402

DAY = '2026-01-05'


def task(name, **kw):
    return dict({'day': DAY, 'project': 'App', 'module': 'api', 'task': name, 'category': 'Feature',
                 'status': 'Done', 'details': '', 'refs': '', 'source': 'git'}, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.con = db.connect()
        for table in ('tasks', 'days', 'commits', 'chat_segments'):
            self.con.execute(f'DELETE FROM {table}')
        self.con.execute('INSERT INTO days(day) VALUES(?)', (DAY,))
        self.con.commit()
        self.addCleanup(self.con.close)

    def names(self):
        return sorted(t['task'] for t in exporters.query_tasks(self.con))


class ResyncTest(Base):
    def test_generated_tasks_are_replaced(self):
        sync._store_day(self.con, DAY, [task('Old')], 'h1')
        sync._store_day(self.con, DAY, [task('New')], 'h2')
        self.assertEqual(self.names(), ['New'])

    def test_edited_and_manual_tasks_survive(self):
        sync._store_day(self.con, DAY, [task('Generated')], 'h1')
        tid = exporters.query_tasks(self.con)[0]['id']
        db.update_task(self.con, tid, {'task': 'Edited by me'})
        db.add_task(self.con, task('Manual'))
        sync._store_day(self.con, DAY, [task('Fresh')], 'h2')
        self.assertEqual(self.names(), ['Edited by me', 'Fresh', 'Manual'])

    def test_deleted_task_does_not_come_back(self):
        sync._store_day(self.con, DAY, [task('Unwanted')], 'h1')
        db.delete_task(self.con, exporters.query_tasks(self.con)[0]['id'])
        sync._store_day(self.con, DAY, [task('Unwanted')], 'h2')
        self.assertEqual(self.names(), [])


class SourcesTest(unittest.TestCase):
    def test_only_my_commits_on_the_local_day(self):
        with tempfile.TemporaryDirectory() as repo:
            def git(*args, **env):
                subprocess.run(['git', '-C', repo, *args], check=True, capture_output=True, env=dict(os.environ, **env))
            git('init')
            for email, subject in (('me@example.com', 'Mine'), ('other@example.com', 'Theirs')):
                with open(os.path.join(repo, 'f.txt'), 'a') as f:
                    f.write(subject)
                git('add', '.')
                git('-c', 'user.name=T', '-c', f'user.email={email}', '-c', 'commit.gpgsign=false',
                    'commit', '--no-verify', '-m', subject,
                    GIT_AUTHOR_DATE='2026-01-05T20:00:00+00:00', GIT_COMMITTER_DATE='2026-01-05T20:00:00+00:00')
            cfg = config._merge(config.DEFAULTS, {
                'timezone': 'Asia/Tokyo', 'author_emails': ['me@example.com'],
                'repos': [{'path': repo, 'name': 'r', 'project': 'P', 'enabled': True}]})
            found = list(sources.git_commits(cfg, since='2026-01-01'))
        self.assertEqual([(c['subject'], c['day']) for c in found], [('Mine', '2026-01-06')])


class AnalyzeTest(unittest.TestCase):
    def test_answer_is_cleaned(self):
        cfg = config._merge(config.DEFAULTS, {'projects': [{'name': 'App'}]})
        answer = 'Here it is: ' + json.dumps([
            {'project': 'app', 'task': 'Do it', 'category': 'Nonsense', 'status': 'Maybe'}, {'task': ''}])
        with mock.patch.object(analyze, 'ask', return_value=answer):
            tasks = analyze.chat_tasks(cfg, 'text')
        self.assertEqual([(t['project'], t['category'], t['status']) for t in tasks], [('App', 'Other', 'Done')])

    def test_day_without_activity_does_not_call_claude(self):
        with mock.patch.object(analyze, 'ask', side_effect=AssertionError('called')):
            self.assertEqual(analyze.day_tasks(config.DEFAULTS, DAY, [], []), [])


class ExportTest(Base):
    def test_json_round_trip_skips_duplicates(self):
        db.add_task(self.con, task('One'))
        data = exporters.to_json(self.con, exporters.query_tasks(self.con))
        exporters.import_file(self.con, 'tasks.json', data)
        self.assertEqual(self.names(), ['One'])
        self.con.execute('DELETE FROM tasks')
        exporters.import_file(self.con, 'tasks.json', data)
        self.assertEqual(self.names(), ['One'])

    def test_filters(self):
        db.add_task(self.con, task('One'))
        db.add_task(self.con, task('Two', project='Web', status='Blocked'))
        self.assertEqual([t['task'] for t in exporters.query_tasks(self.con, project='Web,Other')], ['Two'])
        self.assertEqual([t['task'] for t in exporters.query_tasks(self.con, status='Done')], ['One'])


class VaultTest(Base):
    def test_daily_note_keeps_my_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path = vault._note_path(folder, DAY)
            os.makedirs(os.path.dirname(path))
            with open(path, 'w') as f:
                f.write('# Day\n\n## Meetings\nKeep this\n')
            db.add_task(self.con, task('One'))
            cfg = config._merge(config.DEFAULTS, {'vault': {'path': folder}})
            vault.write_day(cfg, self.con, DAY)
            vault.write_day(cfg, self.con, DAY)
            with open(path) as f:
                text = f.read()
        self.assertIn('Keep this', text)
        self.assertEqual(text.count('## Tasks'), 1)
        self.assertEqual(text.count('[x] One'), 1)


if __name__ == '__main__':
    unittest.main()
