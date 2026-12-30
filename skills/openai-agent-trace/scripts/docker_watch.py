"""Read-only Docker host observations for the trusted host workspace adapter."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import re
import subprocess
import threading
import time


# Docker's exec action can contain the full command. Select only the verb and
# fixed metadata in the CLI. Never retain raw messages, attributes or stderr.
FORMAT = ('{{.TimeNano}} {{.Actor.ID}} {{index (split (printf "%s" .Action) " ") 0}} '
          '{{index .Actor.Attributes "exitCode"}}|{{index .Actor.Attributes "signal"}}|'
          '{{index .Actor.Attributes "execID"}}')
ID = re.compile(r'[0-9a-f]{64}')
ACTIONS = {'create', 'start', 'stop', 'kill', 'oom', 'die', 'destroy', 'restart',
           'pause', 'unpause', 'exec_create', 'exec_start', 'exec_die'}


def poll(ids):
    command = ['docker', 'events', '--since', '0', '--until', f'{time.time():.6f}',
               '--format', FORMAT, '--filter', 'type=container']
    for cid in ids:
        if not ID.fullmatch(cid):
            raise ValueError('Invalid container ID')
        command.extend(['--filter', 'container=' + cid])
    if not ids:
        return []
    return subprocess.run(command, timeout=2, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL).stdout.decode().splitlines()


def parse(line, ids):
    stamp, cid, action, attrs = line.split(' ', 3)
    action = action.rstrip(':')
    if cid not in ids or action not in ACTIONS:
        return None
    code, sig, execution = attrs.split('|')
    ns = int(stamp)
    row = dict(container_id=cid, action=action, docker_time_ns=ns,
               ts=datetime.fromtimestamp(ns // 10**9, timezone.utc).replace(
                   microsecond=(ns % 10**9) // 1000).isoformat())
    for key, value in [('exit_code', code), ('signal', sig)]:
        if value:
            if not re.fullmatch(r'-?\d{1,10}', value):
                raise ValueError('Invalid numeric field')
            row[key] = int(value)
    if execution:
        if not ID.fullmatch(execution):
            raise ValueError('Invalid exec ID')
        row['exec_id'] = execution
    return row


def event(data, phase, ref, source='docker'):
    key = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    return dict(schema='trace.docker.v1', kind='docker_event', event_id=key, source=source,
                phase=phase, **ref, **data)


def recover_tail(directory, run_id):
    """Query retained daemon evidence once after a host adapter crash.

    Only validated files in a private recovery copy are read. Do not append to
    the original stream or infer a container death from the death of its client.
    """
    execution = directory / 'execution/events.jsonl'
    journal = directory / 'docker/events.jsonl'
    if not run_id or not execution.is_file() or (directory / 'docker/health.json').exists():
        return
    refs = {}
    with execution.open('rb') as stream:
        for raw in stream:
            row = json.loads(raw)
            cid = row.get('container_id')
            if (row.get('kind') == 'docker_environment' and row.get('run_id') == run_id
                    and isinstance(cid, str) and ID.fullmatch(cid)):
                refs[cid] = dict(run_id=run_id, source_event_id=row['event_id'])
    if not refs:
        return
    seen = set()
    destroyed = set()
    if journal.is_file():
        with journal.open('rb') as stream:
            for raw in stream:
                row = json.loads(raw)
                seen.add(row['event_id'])
                if row.get('action') == 'destroy' and isinstance(row.get('container_id'), str):
                    destroyed.add(row['container_id'])
    active = sorted(set(refs) - destroyed)
    events = []
    errors = 0
    try:
        for line in poll(active):
            data = parse(line, active)
            if data:
                row = event(data, directory.name, refs[data['container_id']])
                if row['event_id'] not in seen:
                    events.append(row)
                    seen.add(row['event_id'])
                if row['action'] == 'destroy':
                    destroyed.add(row['container_id'])
    except (OSError, OverflowError, ValueError, subprocess.SubprocessError):
        errors += 1
    return dict(schema='trace.docker.recovery.v1', run_id=run_id, status='partial',
                errors=errors, destroy_unconfirmed=sorted(set(refs) - destroyed), events=events)


class DockerWatch:
    """One host thread per traced phase. No change to the workspace command."""
    def __init__(self, directory, phase):
        self.directory, self.phase = directory, phase
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.done = threading.Event()
        self.thread = None
        self.refs = {}
        self.names = {}
        self.observed = {}
        self.seen = set()
        self.errors = 0

    def register(self, name, cid, run_id, source_event_id):
        if not ID.fullmatch(cid) or not run_id or not source_event_id:
            self.errors += 1
            return
        with self.lock:
            self.names[name] = cid
            self.refs[cid] = dict(run_id=run_id, source_event_id=source_event_id)
            self.observed.setdefault(cid, set())
        if self.thread is None:
            self.thread = threading.Thread(target=self._watch, daemon=True, name='trace-docker')
            self.thread.start()
        self.wake.set()

    def closing(self, name):
        # A normal workspace close can also generate kill=9 and die=137.
        with self.lock:
            cid = self.names.get(name)
            if cid:
                self._append(dict(container_id=cid, action='close_requested',
                                  ts=datetime.now(timezone.utc).isoformat()), 'workspace')

    def _append(self, data, source):
        cid = data['container_id']
        row = event(data, self.phase, self.refs[cid], source)
        key = row['event_id']
        if key in self.seen:
            return
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.directory / 'events.jsonl').open('ab') as stream:
            stream.write(json.dumps(row, separators=(',', ':')).encode() + b'\n')
        self.seen.add(key)
        self.observed[cid].add(data['action'])

    def sample(self):
        with self.lock:
            active = {cid for cid, actions in self.observed.items() if 'destroy' not in actions}
        if not active:
            return
        try:
            lines = poll(sorted(active))
        except (OSError, subprocess.SubprocessError, ValueError):
            self.errors += 1
            return
        for line in lines:
            try:
                data = parse(line, active)
                if data:
                    with self.lock:
                        self._append(data, 'docker')
            except (OSError, OverflowError, ValueError):
                self.errors += 1

    def _watch(self):
        while True:
            self.wake.wait(.5)
            self.wake.clear()
            finishing = self.done.is_set()
            self.sample()
            if finishing:
                return

    def close(self):
        if self.thread is not None:
            self.done.set()
            self.wake.set()
            self.thread.join()
        if not self.refs and not self.errors:
            return
        containers = []
        for cid, actions in self.observed.items():
            containers.append(dict(container_id=cid, **self.refs[cid],
                oom_observed='oom' in actions, close_requested='close_requested' in actions,
                missing=sorted({'create', 'start', 'die', 'destroy'} - actions)))
        degraded = self.errors or any(c['missing'] for c in containers)
        report = dict(schema='trace.docker.health.v1', phase=self.phase, closed=True,
                      status='partial' if degraded else 'observed', errors=self.errors,
                      events=len(self.seen), containers=containers)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.directory / 'health.tmp'
        tmp.write_text(json.dumps(report) + '\n', encoding='utf-8')
        tmp.replace(self.directory / 'health.json')
