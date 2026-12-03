import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from colin_remote_compute import pc_pool
from colin_remote_compute.broker.models import RemoteTtsRequest, WorkerProfile
from colin_remote_compute.broker.profiles import WorkerProfileStore
from colin_remote_compute.client import ColabClient, public_job
from colin_remote_compute.context import ManagedExecution
from colin_remote_compute.cpu_execution import (
    CpuExecutionSelection,
    applied_key,
    effective_target,
    policy_key,
    public_cpu_execution,
    save_cpu_execution,
)
from colin_remote_compute.inference_units import InferenceUnit
from colin_remote_compute.pc_pool import CpuPoolLifecycle
from colin_remote_compute.store import ColabStore
from omni_tts_core.ui_presenters.settings_state import GenerationSettings
from omni_tts_shared.errors import GenerationError


@pytest.fixture
def setup(tmp_path, monkeypatch):
    profiles = WorkerProfileStore(tmp_path / "profiles.json")
    members = [
        WorkerProfile(
            profile_id=f"pc-{i}",
            worker_id=f"pc-{i}",
            label=f"Máy {i}",
            broker_url="http://127.0.0.1:1",
        )
        for i in range(2)
    ]
    for p in members:
        profiles.upsert(p)
    monkeypatch.setattr(pc_pool, "profile_store", lambda: profiles)
    from colin_remote_compute import cpu_execution

    monkeypatch.setattr(cpu_execution, "profile_store", lambda: profiles)
    store = ColabStore(tmp_path / "queue")
    job = store.create(
        "files",
        {
            "settings": GenerationSettings(model_id="piper_ngoc_huyen").to_snapshot(),
            "tasks": [],
            "remote_target": {
                "kind": "cpu_pool",
                "profiles": [members[0].model_dump(mode="json")],
                "limit": 1,
                "include_local": False,
            },
        },
        "original-key",
    )
    store.update(job["job_id"], status="running")
    return store, job["job_id"], members, profiles


def select(store, job_id, **kw):
    return save_cpu_execution(store, job_id, CpuExecutionSelection(**kw))


def test_selection_is_idempotent_and_preserves_original_payload_and_cache(setup):
    store, job_id, members, _ = setup
    original = store.get(job_id)
    store.set_state(job_id + ":verified_units", 76)
    selected = select(
        store, job_id, include_local=True, max_workers=1, expected_revision=0
    )
    assert selected == select(
        store, job_id, include_local=True, max_workers=1, expected_revision=0
    )
    current = store.get(job_id)
    assert (
        current["payload"] == original["payload"]
        and current["fingerprint"] == original["fingerprint"]
    )
    assert (
        current["request_key"] == "original-key"
        and store.state(job_id + ":verified_units") == 76
    )
    assert (
        effective_target(store, current)["broker_profile"]["worker_id"]
        == members[0].worker_id
    )
    assert public_cpu_execution(store, current)["pending"]
    store.set_state(applied_key(job_id), 1)
    assert not public_cpu_execution(store, current)["pending"]
    public = public_job(current, store=store)
    assert public["request_summary"]["execution"]["machines"] == ["CPU máy này"]
    assert public["cpu_execution"]["revision"] == 1


def test_rejects_stale_selection_and_foreign_broker(setup):
    store, job_id, members, profiles = setup
    select(store, job_id, include_local=True)
    with pytest.raises(GenerationError, match="nơi khác"):
        select(
            store,
            job_id,
            worker_profile_ids=[members[1].profile_id],
            expected_revision=0,
        )
    foreign = members[1].model_copy(update={"broker_url": "https://different.example"})
    profiles.upsert(foreign)
    with pytest.raises(GenerationError, match="cùng broker"):
        select(store, job_id, worker_profile_ids=[foreign.profile_id])


@pytest.mark.parametrize("status", ["cancelled", "cancelling", "failed", "succeeded"])
def test_cannot_reconfigure_terminal_or_cancelling_job(setup, status):
    store, job_id, _, _ = setup
    store.update(job_id, status=status)
    with pytest.raises(GenerationError):
        select(store, job_id, include_local=True)
    assert store.state(policy_key(job_id)) is None


def test_explicit_selection_overrides_pool_defaults_but_honors_enabled(setup):
    store, job_id, members, profiles = setup
    profiles.set_cpu_pool_worker(members[1].profile_id, False)
    profiles.set_cpu_pool_local(False)
    select(
        store, job_id, worker_profile_ids=[members[1].profile_id], include_local=True
    )
    pool = CpuPoolLifecycle(store, job_id, [members[0]], 1)
    assert pool._allowed(pool.local_profile) and pool._allowed(members[1])
    assert not pool._allowed(members[0])
    profiles.upsert(members[1].model_copy(update={"enabled": False}))
    assert not pool._allowed(members[1])


def units_for(root, count):
    return [
        InferenceUnit(
            RemoteTtsRequest(
                client_job_id="source",
                inference_unit_id=str(i),
                idempotency_key=str(i),
                model_id="piper_ngoc_huyen",
                text=f"Đoạn {i}",
            ),
            root / f"{i}.wav",
        )
        for i in range(count)
    ]


def fake_groups(pool, _units):
    chosen = [p for p in pool.profiles if pool._allowed(p)]
    if pool.include_local:
        pool.local = SimpleNamespace(close=Mock())
        chosen.append(pool.local_profile)
    return {("same", 22050): chosen}


def test_remove_remote_add_local_preserves_completed_units_and_order(
    setup, tmp_path, monkeypatch
):
    store, job_id, members, _ = setup
    pool = CpuPoolLifecycle(store, job_id, members[:1], 1)
    monkeypatch.setattr(pool, "_groups", lambda units: fake_groups(pool, units))
    monkeypatch.setattr(pc_pool.InstalledPiperPackage, "find", lambda _: None)
    received = []

    def execute(context, profile, unit, digest, rate):
        received.append((profile.worker_id, unit.request.inference_unit_id))
        cache, proof = context.cache_paths(unit.request, unit.destination, is_pc=True)[
            1:
        ]
        cache.write_bytes(unit.request.text.encode())
        proof.write_text(hashlib.sha256(cache.read_bytes()).hexdigest())
        unit.destination.write_bytes(cache.read_bytes())
        if len(received) == 1:
            select(store, job_id, include_local=True, max_workers=1)
        return profile.worker_id

    monkeypatch.setattr(pool, "_run_unit", execute)
    context = ManagedExecution(store, job_id, pool)
    units = units_for(tmp_path, 5)
    pool.dispatch(context, units)
    assert received[0][0] == members[0].worker_id
    assert all(worker == pool.local_profile.worker_id for worker, _ in received[1:])
    assert [unit.destination.read_text(encoding="utf-8") for unit in units] == [
        f"Đoạn {i}" for i in range(5)
    ]
    assert public_cpu_execution(store, store.get(job_id))["applied_revision"] == 1
    pool.dispatch(context, units)
    assert len(received) == 5


def test_adding_machine_and_increasing_limit_actually_adds_concurrency(
    setup, tmp_path, monkeypatch
):
    store, job_id, members, _ = setup
    pool = CpuPoolLifecycle(store, job_id, members[:1], 1)
    monkeypatch.setattr(pool, "_groups", lambda units: fake_groups(pool, units))
    monkeypatch.setattr(pc_pool.InstalledPiperPackage, "find", lambda _: None)
    entered, second, release = Event(), Event(), Event()

    def execute(_context, profile, unit, digest, rate):
        if profile == members[0]:
            entered.set()
            assert release.wait(6)
        else:
            second.set()
        unit.destination.write_text("done")
        return profile.worker_id

    monkeypatch.setattr(pool, "_run_unit", execute)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            pool.dispatch, ManagedExecution(store, job_id, pool), units_for(tmp_path, 3)
        )
        try:
            assert entered.wait(4)
            select(
                store,
                job_id,
                worker_profile_ids=[p.profile_id for p in members],
                max_workers=2,
            )
            assert second.wait(4), (
                "Added CPU must receive work while original CPU is still busy"
            )
        finally:
            release.set()
        future.result(timeout=8)


def test_pending_remote_success_is_downloaded_before_local_execution(setup, tmp_path):
    store, job_id, members, _ = setup
    pool = CpuPoolLifecycle(store, job_id, members[:1], 1)
    context = ManagedExecution(store, job_id, pool)
    unit = units_for(tmp_path, 1)[0]
    digest = context.cache_paths(unit.request, unit.destination, is_pc=True)[0]
    pending_key = f"{job_id}:pc-pending:{digest}"
    store.set_state(pending_key, "old-idempotency")
    remote = SimpleNamespace(
        job_id="remote", status="succeeded", worker_id=members[0].worker_id
    )
    pool.broker = SimpleNamespace(
        get_job_by_idempotency=Mock(return_value=remote),
        download_result=Mock(
            side_effect=lambda job, destination: destination.write_bytes(
                b"verified audio"
            )
        ),
        cancel=Mock(),
    )
    pool.local = SimpleNamespace(execute=Mock())
    assert (
        pool._run_unit(context, pool.local_profile, unit, digest, 22050)
        == members[0].worker_id
    )
    assert unit.destination.read_bytes() == b"verified audio"
    pool.local.execute.assert_not_called()
    pool.broker.cancel.assert_not_called()
    assert store.state(pending_key) is None


def test_unknown_pending_remote_is_retained_without_duplicate_work(setup, tmp_path):
    store, job_id, members, _ = setup
    pool = CpuPoolLifecycle(store, job_id, members[:1], 1)
    context = ManagedExecution(store, job_id, pool)
    unit = units_for(tmp_path, 1)[0]
    digest = context.cache_paths(unit.request, unit.destination, is_pc=True)[0]
    key = f"{job_id}:pc-pending:{digest}"
    store.set_state(key, "unknown")
    pool.broker = SimpleNamespace(
        get_job_by_idempotency=Mock(side_effect=GenerationError("HTTP 503: offline"))
    )
    pool.local = SimpleNamespace(execute=Mock())
    with pytest.raises(GenerationError, match="503"):
        pool._run_unit(context, pool.local_profile, unit, digest, 22050)
    assert store.state(key) == "unknown"
    pool.local.execute.assert_not_called()


def test_old_supervisor_upgrade_does_not_resume_a_waiting_job(setup, monkeypatch):
    from colin_remote_compute import cpu_reload

    store, job_id, _, _ = setup
    store.update(job_id, status="waiting")
    client = ColabClient(store.directory)
    client.ensure_daemon = Mock()
    store.set_state("supervisor", {"pid": 123, "heartbeat": time.time()})
    stopped = Mock(
        side_effect=lambda *_: store.set_state(
            "supervisor",
            {"pid": 456, "heartbeat": time.time(), "cpu_execution_protocol": 1},
        )
    )
    monkeypatch.setattr(cpu_reload, "_stop_at_boundary", stopped)
    with cpu_reload.compatible_cpu_supervisor(client, job_id):
        assert store.get(job_id)["paused"]
    assert store.get(job_id)["status"] == "waiting" and not store.get(job_id)["paused"]
    stopped.assert_called_once()


def test_old_supervisor_timeout_never_stops_process_and_restores_pause(
    setup, monkeypatch
):
    from colin_remote_compute import cpu_reload

    store, job_id, _, _ = setup
    client = ColabClient(store.directory)
    client.ensure_daemon = Mock()
    store.set_state("supervisor", {"pid": 123, "heartbeat": time.time()})
    stopped = Mock()
    monkeypatch.setattr(cpu_reload, "_stop_at_boundary", stopped)
    with (
        pytest.raises(GenerationError, match="chưa xong"),
        cpu_reload.compatible_cpu_supervisor(client, job_id, timeout=0),
    ):
        pytest.fail("unsafe boundary")
    stopped.assert_not_called()
    assert store.get(job_id)["status"] == "running" and not store.get(job_id)["paused"]


def test_client_local_only_uses_saved_model_and_keeps_same_job(setup, monkeypatch):
    from colin_remote_compute import local_cpu

    store, job_id, _, profiles = setup
    store.set_state(
        "supervisor", {"cpu_execution_protocol": 1, "heartbeat": time.time()}
    )
    store.set_state(f"{job_id}:cpu-group:piper_ngoc_huyen", ["same", 22050])
    local = SimpleNamespace(
        capability=SimpleNamespace(revision="same", sample_rate=22050), close=Mock()
    )
    constructor = Mock(return_value=local)
    monkeypatch.setattr(local_cpu, "LocalCpuExecutor", constructor)
    client = ColabClient(store.directory)
    client.ensure_daemon = Mock()
    before, defaults = store.get(job_id), profiles.path.read_bytes()
    result = client.configure_cpu_execution(
        job_id, {"include_local": True, "max_workers": 1}
    )
    assert result["job_id"] == job_id and result["cpu_execution"]["include_local"]
    assert result["cpu_execution"]["worker_profile_ids"] == []
    constructor.assert_called_once_with("piper_ngoc_huyen")
    assert store.get(job_id)["payload"] == before["payload"]
    assert profiles.path.read_bytes() == defaults
    local.capability.revision = "different"
    with pytest.raises(GenerationError, match="không cùng"):
        client.configure_cpu_execution(
            job_id, {"include_local": True, "max_workers": 1}
        )
    assert client.cpu_execution(job_id)["revision"] == 1


def test_mcp_configure_protocol_returns_effective_execution_without_resubmission(
    setup, monkeypatch
):
    import asyncio

    from mcp import Client

    from colin_remote_compute import mcp_tools
    from colin_studio_tts_mcp import server

    store, job_id, members, _ = setup
    store.set_state(
        "supervisor", {"cpu_execution_protocol": 1, "heartbeat": time.time()}
    )
    client = ColabClient(store.directory)
    client.ensure_daemon = Mock()
    client.submit = Mock(side_effect=AssertionError("Do not submit another job"))
    monkeypatch.setattr(mcp_tools, "ColabClient", lambda: client)

    async def exercise():
        async with Client(server.mcp) as transport:
            result = await transport.call_tool(
                "cpu_job_configure",
                {
                    "job_id": job_id,
                    "worker_profile_ids": [members[1].profile_id],
                    "max_workers": 2,
                    "expected_revision": 0,
                },
            )
            data = result.structured_content
            assert (
                data["job_id"] == job_id and data["cpu_execution"]["max_workers"] == 2
            )
            assert data["cpu_execution"]["worker_profile_ids"] == [
                members[1].profile_id
            ]

    asyncio.run(exercise())
    assert len(store.list()) == 1


def test_pending_cpu_cancellation_is_reconciled_even_if_preset_changed(
    setup, monkeypatch
):
    from colin_remote_compute import daemon
    from omni_tts_core import file_runs

    store, job_id, _, _ = setup
    store.set_state(job_id + ":pc-pending:one", "old-broker-key")
    store.control(job_id, "cancel")
    lifecycle = SimpleNamespace(
        has_pending=lambda: bool(store.pending_pc_units(job_id)),
        cancel_pending=Mock(
            side_effect=lambda: store.set_state(job_id + ":pc-pending:one", None)
        ),
    )
    monkeypatch.setattr(daemon, "CpuPoolLifecycle", lambda *args, **kwargs: lifecycle)
    validation = Mock(side_effect=GenerationError("Preset changed"))
    monkeypatch.setattr(file_runs, "validate_pronunciation_identity", validation)
    supervisor = daemon.ColabSupervisor(store.directory)
    supervisor.run_job(store.get(job_id))
    lifecycle.cancel_pending.assert_called_once()
    validation.assert_not_called()
    assert store.get(job_id)["status"] == "cancelled" and not store.pending_pc_units(
        job_id
    )


def test_reload_does_not_override_a_new_explicit_pause_request(setup, monkeypatch):
    from colin_remote_compute import cpu_reload

    store, job_id, _, _ = setup
    store.update(job_id, status="waiting")
    client = ColabClient(store.directory)
    client.ensure_daemon = Mock()
    store.set_state("supervisor", {"pid": 123, "heartbeat": time.time()})
    monkeypatch.setattr(
        cpu_reload,
        "_stop_at_boundary",
        lambda *_: store.set_state(
            "supervisor",
            {"pid": 456, "heartbeat": time.time(), "cpu_execution_protocol": 1},
        ),
    )
    with cpu_reload.compatible_cpu_supervisor(client, job_id):
        store.control(job_id, "pause")
    assert store.get(job_id)["paused"]


def test_wait_notifies_policy_ack_even_when_paused_progress_is_unchanged(setup):
    store, job_id, members, _ = setup
    store.control(job_id, "pause")
    client = ColabClient(store.directory)
    events = []

    def observe(event):
        if event.log_only:
            return
        events.append(event)
        if len(events) == 1:
            select(store, job_id, worker_profile_ids=[members[1].profile_id])
        elif len(events) == 2:
            store.set_state(applied_key(job_id), 1)
        elif len(events) == 3:
            store.complete(job_id, {"files": []})

    assert client.wait(job_id, progress_callback=observe) == {"files": []}
    assert len(events) >= 3
