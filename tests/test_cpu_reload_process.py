"""Exercise legacy-supervisor replacement using only owned temporary processes."""

import os
import subprocess
import sys
import time

import psutil

from colin_remote_compute.client import ColabClient
from colin_remote_compute.cpu_execution import save_cpu_execution
from colin_remote_compute.cpu_reload import compatible_cpu_supervisor
from omni_tts_core.ui_presenters.settings_state import GenerationSettings


def test_legacy_idle_process_reloads_real_daemon_without_resuming_waiting_job(tmp_path):
    client = ColabClient(tmp_path / "queue")
    job = client.store.create(
        "files",
        {
            "settings": GenerationSettings().to_snapshot(),
            "tasks": [],
            "remote_target": {
                "kind": "cpu_pool",
                "profiles": [],
                "include_local": True,
                "limit": 1,
            },
        },
    )
    job_id = job["job_id"]
    client.store.update(job_id, status="waiting")
    script = """
import os,sys,time
from pathlib import Path
from filelock import FileLock
from colin_remote_compute.store import ColabStore
root=Path(sys.argv[sys.argv.index('--data-dir')+1])
store=ColabStore(root)
with FileLock(str(root/'supervisor.lock')):
 while True:
  store.set_state('supervisor', {'pid':os.getpid(),'heartbeat':time.time()})
  time.sleep(.1)
"""
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    legacy = subprocess.Popen(
        [
            sys.executable,
            "-c",
            script,
            "colin_remote_compute.daemon",
            "--data-dir",
            str(client.directory),
        ],
        **flags,
    )
    started = legacy.pid
    try:
        deadline = time.monotonic() + 10
        while not client.store.state("supervisor", {}).get("pid"):
            assert legacy.poll() is None and time.monotonic() < deadline
            time.sleep(0.05)
        with compatible_cpu_supervisor(client, job_id):
            save_cpu_execution(
                client.store, job_id, {"include_local": True, "max_workers": 1}
            )
        beat = client.store.state("supervisor", {})
        assert beat["cpu_execution_protocol"] == 1
        assert beat["pid"] != started
        assert client.store.get(job_id)["status"] == "waiting"
        assert not client.store.get(job_id)["paused"]
        assert client.store.get(job_id)["payload"] == job["payload"]
    finally:
        # Both PID and --data-dir must identify this isolated test process.
        pid = client.store.state("supervisor", {}).get("pid")
        if pid and psutil.pid_exists(pid):
            proc = psutil.Process(pid)
            args = proc.cmdline()
            if str(client.directory) in args and "colin_remote_compute.daemon" in args:
                children = proc.children(recursive=True)
                proc.terminate()
                proc.wait(timeout=5)
                for child in children:
                    try:
                        child.terminate()
                    except psutil.NoSuchProcess:
                        pass
                psutil.wait_procs(children, timeout=3)
        if legacy.poll() is None:
            legacy.terminate()
        legacy.wait(timeout=5)
