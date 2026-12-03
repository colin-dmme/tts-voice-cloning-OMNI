import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from types import SimpleNamespace

from colin_remote_compute import pc_pool
from colin_remote_compute.context import ManagedExecution
from colin_remote_compute.pc_lifecycle import PcWorkerUnavailable
from colin_remote_compute.pc_pool import CpuPoolLifecycle
from tests.test_cpu_execution import fake_groups, select, units_for

pytest_plugins = ("tests.test_cpu_execution",)


def test_policy_refresh_respects_cooldown_and_never_runs_two_units_on_one_cpu(
    setup, tmp_path, monkeypatch
):
    store, job_id, members, profiles = setup
    profiles.set_cpu_pool_local(True)
    pool = CpuPoolLifecycle(store, job_id, members[:1], 2, include_local=True)
    monkeypatch.setattr(pool, "_groups", lambda units: fake_groups(pool, units))
    monkeypatch.setattr(pc_pool.InstalledPiperPackage, "find", lambda _: None)
    clock = [0.0]
    monkeypatch.setattr(
        pc_pool,
        "time",
        SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda _: time.sleep(0.01)),
    )
    remote_started, failed, local_started, release = Event(), Event(), Event(), Event()
    guard = Lock()
    concurrent, maximum, attempts = 0, 0, 0

    def execute(_context, profile, unit, digest, rate):
        nonlocal concurrent, maximum, attempts
        if profile == members[0]:
            remote_started.set()
            assert release.wait(8)
        else:
            with guard:
                attempts += 1
                first = attempts == 1
            if first:
                failed.set()
                raise PcWorkerUnavailable("temporary local error")
            with guard:
                concurrent += 1
                maximum = max(maximum, concurrent)
            try:
                local_started.set()
                assert release.wait(8)
            finally:
                with guard:
                    concurrent -= 1
        unit.destination.write_bytes(b"done")
        return profile.worker_id

    monkeypatch.setattr(pool, "_run_unit", execute)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            pool.dispatch, ManagedExecution(store, job_id, pool), units_for(tmp_path, 5)
        )
        try:
            assert remote_started.wait(3) and failed.wait(3)
            deadline = time.monotonic() + 3
            while not any(
                "sẽ thử lại" in event["message"] for event in store.events(job_id)
            ):
                assert time.monotonic() < deadline
                time.sleep(0.01)
            select(
                store,
                job_id,
                worker_profile_ids=[members[0].profile_id],
                include_local=True,
                max_workers=3,
            )
            assert not local_started.wait(1.3), (
                "Policy change must not bypass the local CPU cooldown"
            )
            clock[0] = 20
            assert local_started.wait(3)
            time.sleep(1.2)
            assert maximum == 1
        finally:
            release.set()
        future.result(timeout=6)
    assert maximum == 1


def test_completed_sync_from_old_policy_cannot_drop_new_machine(
    setup, tmp_path, monkeypatch
):
    store, job_id, members, _ = setup
    pool = CpuPoolLifecycle(store, job_id, members[:1], 1)
    context = ManagedExecution(store, job_id, pool)
    entered, release = Event(), Event()
    received = []
    unit = units_for(tmp_path, 1)[0]
    unit = type(unit)(
        unit.request.model_copy(update={"model_revision": "same"}), unit.destination
    )
    store.set_state(f"{job_id}:cpu-group:{unit.request.model_id}", ["same", 22050])
    digest = context.cache_paths(unit.request, unit.destination, is_pc=True)[0]
    monkeypatch.setattr(pool, "_groups", lambda units: fake_groups(pool, units))

    def refresh(check):
        if not entered.is_set():
            entered.set()
            assert release.wait(5)
            return [members[0]], False
        return pool.profiles, False

    def execute(_context, profile, unit, digest, rate):
        received.append(profile.worker_id)
        unit.destination.write_bytes(b"done")
        return profile.worker_id

    monkeypatch.setattr(pool, "_run_unit", execute)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            pool._distribute,
            context,
            deque([(unit, digest)]),
            deque(),
            None,
            total=1,
            rate=22050,
            sync=SimpleNamespace(refresh=refresh),
        )
        try:
            assert entered.wait(3)
            select(
                store, job_id, worker_profile_ids=[members[1].profile_id], max_workers=1
            )
        finally:
            release.set()
        future.result(timeout=6)
    assert received == [members[1].worker_id]
