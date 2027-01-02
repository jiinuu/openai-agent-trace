"""Optional Linux Docker file evidence for synchronous workspaces. No tool/worker or task changes."""
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

# Runs as the existing workspace UID. Hashing is outside the inotify window.
# Never send file contents, trace credentials or host paths into this process.
WATCH = r"""
import ctypes, hashlib, json, os, stat, struct, sys
from pathlib import Path

lib = ctypes.CDLL(None, use_errno=True)
roots = (Path("/input"), Path("/work"))
issues = set()
def inventory():
    files, dirs, left = {}, [], 64*1024*1024
    for root in roots:
        for path, subdirs, names in os.walk(root, onerror=lambda _: issues.add("walk")):
            if len(dirs) + len(files) >= 1024:
                issues.add("inventory_limit")
                return files, dirs
            dirs.append(path)
            for name in sorted(names):
                if len(files) >= 1024:
                    issues.add("inventory_limit")
                    break
                p = os.path.join(path,name)
                try:
                    info = os.lstat(p)
                    if not stat.S_ISREG(info.st_mode):
                        issues.add("non_regular")
                        continue
                    files[p] = None
                    if info.st_size > left:
                        issues.add("hash_limit")
                        continue
                    with open(os.open(p, os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
                        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                            issues.add("non_regular")
                            continue
                        digest=hashlib.sha256()
                        while True:
                            block=f.read(min(131072,left+1))
                            if not block:
                                files[p]=digest.hexdigest()
                                break
                            if len(block)>left:
                                issues.add("hash_limit")
                                break
                            left-=len(block)
                            digest.update(block)
                except OSError:
                    issues.add("hash_error")
    return files,dirs

before,dirs=inventory()
fd=lib.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
if fd < 0: raise OSError("inotify")
watches={}
for d in dirs:
    # IN_ACCESS, MODIFY, CLOSE_WRITE, MOVED_FROM/TO, CREATE, DELETE, ONLYDIR, DONT_FOLLOW
    wd=lib.inotify_add_watch(fd,os.fsencode(d),0x030003CB)
    if wd<0: issues.add("watch_failed")
    else: watches[wd]=d
print("ready",flush=True)
if not sys.stdin.readline(): sys.exit(1)
seen={}
while True:
    try:
        data=os.read(fd,65536)
    except BlockingIOError:
        break
    offset=0
    while offset<len(data):
        wd,mask,cookie,n=struct.unpack_from("iIII",data,offset)
        name=os.fsdecode(data[offset+16:offset+16+n].split(b"\0")[0])
        offset+=16+n
        if wd not in watches or mask & (0x4000|0x8000):
            issues.add("watch_gap")
            continue
        if mask & 0x40000000:
            if mask & 0x3C0: issues.add("directory_changed")
            continue
        if not name: continue
        path=os.path.join(watches[wd],name)
        if len(seen)>=1024 and path not in seen:
            issues.add("event_limit")
            continue
        seen[path]=seen.get(path,0)|mask
os.close(fd)
after,_=inventory()
out=[]
for p in sorted(set(seen)|set(before)|set(after)):
    mask=seen.get(p,0)
    changed=(p in before)!=(p in after) or before.get(p)!=after.get(p)
    if not mask and not changed: continue
    if changed and not mask: issues.add("change_without_event")
    change=("created" if p not in before and p in after else
            "deleted" if p in before and p not in after else
            "transient" if p not in before else
            "modified" if changed else "unchanged")
    out.append(dict(path=p,access=bool(mask&1),write=bool(mask&0x3CA),
                    change=change,before=before.get(p),after=after.get(p)))
print(json.dumps(dict(files=out,issues=sorted(issues))))
"""


def digest(obj):
    raw=json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


class FileRecorder:
    """One per synchronous episode. Sidecar records never enter model context."""
    def __init__(self, episode):
        self.episode=Path(episode)
        self.path=self.episode/"file_access.jsonl"
        self.request=None

    def bind(self, transport):
        def send(payload, timeout, *, request_id):
            self.request=request_id
            return transport(payload,timeout,request_id=request_id)
        send.records_request_id=True
        return send

    def append(self, row):
        try:
            row["run_id"]=json.loads((self.episode/"run_manifest.json").read_bytes())["run_id"]
            with open(self.path,"a",encoding="utf8",opener=lambda p,f:os.open(p,f,0o600)) as stream:
                stream.write(json.dumps(row,allow_nan=False)+"\n")
        except Exception:
            print("Trace: file access row unavailable",file=sys.stderr)

    @contextmanager
    def capture(self, workspace, name, args):
        if name=="snapshot":
            yield
            return
        row=dict(schema="file-access/1",request_id=self.request,tool=name,
                 workspace_id=getattr(workspace,"container",None),args_sha256=digest(args),files=[],issues=[])
        proc=None
        ready=[]
        started=time.monotonic_ns()
        try:
            if not row["workspace_id"]:
                raise RuntimeError("workspace unavailable")
            proc=subprocess.Popen(["docker","exec","-i",workspace.container,"python","-I","-S","-c",WATCH],
                                  stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            thread=threading.Thread(target=lambda:ready.append(proc.stdout.readline()),daemon=True)
            thread.start()
            thread.join(5)
            if ready!=[b"ready\n"]:
                raise RuntimeError("watcher not ready")
        except Exception:
            row["issues"].append("watcher_unavailable")
        row["start_ns"]=time.time_ns()
        tick=time.monotonic_ns()
        try:
            yield
        finally:
            ended=time.monotonic_ns()
            row["end_ns"]=time.time_ns()
            try:
                if not row["issues"]:
                    output,_=proc.communicate(b"stop\n",timeout=5)
                    if proc.returncode: raise RuntimeError("watcher lost")
                    record=json.loads(output)
                    row.update(files=record["files"],issues=record["issues"])
            except Exception:
                row["issues"].append("watcher_interrupted")
            finally:
                if proc is not None and proc.poll() is None:
                    try:
                        proc.kill()
                        proc.wait(timeout=2)
                    except (OSError,subprocess.TimeoutExpired):
                        row["issues"].append("watcher_cleanup")
                row["observer_ns"]=tick-started+time.monotonic_ns()-ended
                self.append(row)

    @contextmanager
    def hooks(self, cls):
        original=cls.tool
        def traced(workspace,name,args,*,timeout):
            with self.capture(workspace,name,args):
                return original(workspace,name,args,timeout=timeout)
        cls.tool=traced
        try:
            yield
        finally:
            cls.tool=original


def attach_episode(engine, cls):
    """Attach below the prompt builder so setup writes have no model request ID."""
    def run(**kw):
        recorder=FileRecorder(kw["output"])
        with recorder.hooks(cls):
            return engine(**dict(kw,transport=recorder.bind(kw["transport"])))
    return run