import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.docker_watch import DockerWatch, parse, recover_tail


class Monitoring(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'run'
        self.monitor = DockerWatch(self.root / 'docker', 'run')
        self.cid = 'b'*64
        self.line = f'1710000000000000000 {self.cid} die 137||'

    def test_filter(self):
        self.assertIsNone(parse(self.line, ['c'*64]))
        self.assertIsNone(parse(self.line.replace('die', 'rename'), [self.cid]))
        with self.assertRaises(ValueError):
            parse(self.line.replace('137', 'do_not_store'), [self.cid])

    def test_exit_code_is_not_oom(self):
        with patch('scripts.docker_watch.poll', return_value=[self.line, self.line]):
            self.monitor.register('abc', self.cid, 'r', 'source')
            self.monitor.close()
        health = json.loads((self.root / 'docker/health.json').read_bytes())
        self.assertEqual(health['status'], 'partial')
        self.assertFalse(health['containers'][0]['oom_observed'])
        self.assertEqual(health['events'], 1)

    def test_unavailable(self):
        with patch('scripts.docker_watch.poll', side_effect=subprocess.TimeoutExpired('docker', 2)):
            self.monitor.register('abc', self.cid, 'r', 'source')
            self.monitor.close()
        health = json.loads((self.root / 'docker/health.json').read_bytes())
        self.assertGreater(health['errors'], 0)
        self.assertEqual(health['status'], 'partial')

    def test_interrupted_adapter(self):
        execution = self.root / 'execution'
        execution.mkdir(parents=True)
        row = dict(kind='docker_environment', event_id='source', run_id='r', container_id=self.cid)
        (execution / 'events.jsonl').write_text(json.dumps(row)+'\n')
        with patch('scripts.docker_watch.poll', return_value=[self.line]) as mock:
            self.assertIsNone(recover_tail(self.root, 'other'))
            mock.assert_not_called()
            tail = recover_tail(self.root, 'r')
        self.assertEqual(tail['destroy_unconfirmed'], [self.cid])
        self.assertEqual(tail['events'][0]['source_event_id'], 'source')
        (self.root / 'docker').mkdir()
        (self.root / 'docker/events.jsonl').write_text(json.dumps(tail['events'][0])+'\n')
        with patch('scripts.docker_watch.poll', return_value=[self.line, self.line.replace('die', 'destroy')]):
            tail = recover_tail(self.root, 'r')
        self.assertEqual(tail['destroy_unconfirmed'], [])
        self.assertEqual([e['action'] for e in tail['events']], ['destroy'])


if __name__ == '__main__':
    unittest.main()
