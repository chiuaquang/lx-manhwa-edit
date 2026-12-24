"""Bounded, single-session headless model reuse for consecutive comic pages.

The worker owns no shared image directory. A request only passes server-created
paths; the browser supplies an opaque random session ID, never a path. The
caller still performs the full normal rendering/output validation.
"""
import atexit
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MAX_PAGES = 8

class WarmEngine:
    def __init__(self):
        self.proc = None
        self.config_dir = None
        self.key = None
        self.count = 0

    def stop(self):
        proc, self.proc = self.proc, None
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
            finally:
                if proc.stdin:
                    try:proc.stdin.close()
                    except OSError:pass
        if self.config_dir:
            shutil.rmtree(self.config_dir, ignore_errors=True)
        self.config_dir = self.key = None
        self.count = 0

    def run(self, session, folder, config, root, env, dictionary):
        # No shared warm worker across unrelated chapter runs or configs.
        key = hashlib.sha256(json.dumps([session, str(root),
            json.loads(config.read_text(encoding='utf-8')), dictionary,
            env.get('BT_LX_MOBILE_SOURCE')], sort_keys=True,
            ensure_ascii=False).encode()).hexdigest()
        reusable = (self.proc is not None and self.proc.poll() is None
                    and self.key == key and self.count < MAX_PAGES)
        marker = folder / '.lx-warm-complete'
        try:
            if reusable:
                command = {'folder': str(folder),
                           'progress': env.get('BT_LX_JOB_PROGRESS',''),
                           'dictionary': env.get('BT_LX_SERIES_DICTIONARY','')}
                self.proc.stdin.write((json.dumps(command)+'\n').encode())
                self.proc.stdin.flush()
            else:
                self.stop()
                self.config_dir = tempfile.mkdtemp(prefix='lx-warm-')
                local = Path(self.config_dir)/'config.json'
                shutil.copyfile(config,local)
                run_env = {**env, 'BT_LX_WARM_WORKER': '1'}
                self.proc = subprocess.Popen([os.getenv('BT_PYTHON',sys.executable),
                    '-m','ballontranslator','--headless','--exec_dirs',str(folder),
                    '--config',str(local)],cwd=root,env=run_env,stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                self.key = key
            deadline = time.monotonic()+600
            while not marker.is_file():
                if self.proc.poll() is not None:
                    raise subprocess.CalledProcessError(self.proc.returncode, 'warm engine')
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired('warm engine',600)
                time.sleep(.10)
            marker.unlink()
            self.count += 1
            if self.count >= MAX_PAGES:
                self.stop()
            return reusable
        except BaseException:
            self.stop()
            raise

    @staticmethod
    def eligible(session, provider):
        return (os.getenv('LX_WARM_ENGINE')=='1'
                and re.fullmatch(r'[0-9a-f]{32}',session or '') is not None
                and provider in ('google','index-2b','index-9b','index-35b','ocr-only'))

engine = WarmEngine()
atexit.register(engine.stop)
