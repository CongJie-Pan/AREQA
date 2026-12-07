import logging

import pytest

from services import memory_diagnostics


def test_memory_snapshot_reports_process_and_container_counters(tmp_path, monkeypatch, caplog):
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "status").write_text("VmRSS:\t2048 kB\nVmHWM:\t4096 kB\n")
    (proc / "cgroup").write_text("0::/worker\n")
    cgroup = tmp_path / "cgroup"
    worker = cgroup / "worker"
    worker.mkdir(parents=True)
    (worker / "memory.current").write_text("67108864\n")
    (worker / "memory.peak").write_text("100663296\n")
    (worker / "memory.max").write_text("134217728\n")
    (worker / "memory.events").write_text("oom 3\noom_kill 2\n")
    monkeypatch.setattr(memory_diagnostics, "_PROC", proc)
    monkeypatch.setattr(memory_diagnostics, "_CGROUP", cgroup)
    caplog.set_level(logging.INFO, logger=memory_diagnostics.__name__)

    memory_diagnostics.log_memory_snapshot(
        "pdf_text_worker_failed", conversation_id="test-turn", attachment_bytes=1234, worker_returncode=-9,
    )

    assert "stage=pdf_text_worker_failed" in caplog.text
    assert "conversation_id=test-turn" in caplog.text
    assert "rss_bytes=2097152 rss_peak_bytes=4194304" in caplog.text
    assert "cgroup_memory_bytes=67108864 cgroup_peak_bytes=100663296 cgroup_limit_bytes=134217728" in caplog.text
    assert "cgroup_oom_total=3 cgroup_oom_kill_total=2 attachment_bytes=1234 worker_returncode=-9" in caplog.text


def test_missing_metrics_and_unsafe_ids_are_logged_without_failing(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(memory_diagnostics, "_PROC", tmp_path / "missing_proc")
    monkeypatch.setattr(memory_diagnostics, "_CGROUP", tmp_path / "missing_cgroup")
    caplog.set_level(logging.INFO, logger=memory_diagnostics.__name__)

    memory_diagnostics.log_memory_snapshot("startup", request_id="private\ncontent")

    assert "request_id=none" in caplog.text
    assert "rss_bytes=None" in caplog.text
    assert "cgroup_oom_kill_total=None" in caplog.text
    assert "private" not in caplog.text


def test_headroom_excludes_reclaimable_file_cache(tmp_path, monkeypatch):
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "cgroup").write_text("0::/\n")
    cgroup = tmp_path / "cgroup"
    cgroup.mkdir()
    mb = 1024 * 1024
    (cgroup / "memory.current").write_text(f"{400 * mb}\n")
    (cgroup / "memory.max").write_text(f"{512 * mb}\n")
    (cgroup / "memory.stat").write_text(f"anon {300 * mb}\nfile {100 * mb}\ninactive_file {60 * mb}\n")
    monkeypatch.setattr(memory_diagnostics, "_PROC", proc)
    monkeypatch.setattr(memory_diagnostics, "_CGROUP", cgroup)

    assert memory_diagnostics.memory_headroom_bytes() == (512 - 340) * mb

    (cgroup / "memory.max").write_text("max\n")
    assert memory_diagnostics.memory_headroom_bytes() is None


def test_headroom_is_unknown_without_cgroup_and_release_never_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_diagnostics, "_PROC", tmp_path / "missing_proc")
    monkeypatch.setattr(memory_diagnostics, "_CGROUP", tmp_path / "missing_cgroup")

    assert memory_diagnostics.memory_headroom_bytes() is None
    memory_diagnostics.release_memory()


def test_pdf_runtime_warm_up_returns_import_heap_and_logs_time(monkeypatch, caplog):
    import sys

    imported_before_release = []
    monkeypatch.setattr(memory_diagnostics, "release_memory",
                        lambda: imported_before_release.append("pymupdf" in sys.modules))
    caplog.set_level(logging.INFO, logger=memory_diagnostics.__name__)

    assert memory_diagnostics.warm_pdf_runtime() is True
    assert imported_before_release == [True]
    assert "startup.pdf_runtime_warmed elapsed_ms=" in caplog.text


def test_pdf_runtime_warm_up_fails_soft_without_pymupdf(monkeypatch, caplog):
    import sys

    monkeypatch.setitem(sys.modules, "pymupdf", None)  # makes `import pymupdf` raise ImportError
    released = []
    monkeypatch.setattr(memory_diagnostics, "release_memory", lambda: released.append(True))

    assert memory_diagnostics.warm_pdf_runtime() is False
    assert released == []
    assert "startup.pdf_runtime_warm_failed reason=ModuleNotFoundError" in caplog.text


@pytest.mark.asyncio
async def test_startup_loads_pymupdf_before_serving_requests(monkeypatch):
    """The first PDF turn on a fresh instance paid +140 MB for this import (2026-12-07 09:53)."""
    from unittest.mock import AsyncMock, MagicMock

    import job_store
    import main
    import redis_client
    from services.memory.gum import runtime as gum_runtime
    from services.memory.store import service as store_service
    from services.retrieval import cache as rag_cache_module

    calls = []
    monkeypatch.setattr(memory_diagnostics, "warm_pdf_runtime", lambda: calls.append("warm") or True)
    monkeypatch.setattr(store_service, "init_global_store", MagicMock())
    monkeypatch.setattr(redis_client, "log_redis_open_status", AsyncMock())
    monkeypatch.setattr(job_store, "init_agent_job_store", MagicMock())
    monkeypatch.setattr(job_store, "agent_job_worker", AsyncMock())
    monkeypatch.setattr(gum_runtime, "run_reflection_loop", AsyncMock())
    monkeypatch.setattr(rag_cache_module, "RagCacheService", MagicMock())
    # startup_event rebinds these globals; restore them so later tests see the real ones.
    monkeypatch.setattr(main, "rag_cache", main.rag_cache)
    for name in ("agent_job_worker", "reflection_task"):
        monkeypatch.setattr(main.app.state, name, getattr(main.app.state, name, None), raising=False)

    await main.startup_event()

    assert calls == ["warm"]


def test_snapshot_splits_container_memory_into_process_cache_and_shared(tmp_path, monkeypatch, caplog):
    """A fresh container started with cgroup 266 MB but RSS 161 MB (2026-12-07 10:07);
    the breakdown tells reclaimable file cache from charges that count toward an OOM kill."""
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "cgroup").write_text("0::/\n")
    cgroup = tmp_path / "cgroup"
    cgroup.mkdir()
    (cgroup / "memory.current").write_text("266000000\n")
    (cgroup / "memory.stat").write_text(
        "anon 150000000\nfile 105000000\nkernel 9000000\nshmem 4000000\n"
        "active_file 25000000\ninactive_file 80000000\nbroken line here\nsock 0\n"
    )
    monkeypatch.setattr(memory_diagnostics, "_PROC", proc)
    monkeypatch.setattr(memory_diagnostics, "_CGROUP", cgroup)
    caplog.set_level(logging.INFO, logger=memory_diagnostics.__name__)

    memory_diagnostics.log_memory_snapshot("startup")

    assert ("cgroup_anon_bytes=150000000 cgroup_file_bytes=105000000 cgroup_active_file_bytes=25000000 "
            "cgroup_inactive_file_bytes=80000000 cgroup_shmem_bytes=4000000 cgroup_kernel_bytes=9000000") in caplog.text

    (cgroup / "memory.stat").unlink()
    caplog.clear()
    memory_diagnostics.log_memory_snapshot("startup")

    assert "cgroup_anon_bytes=None" in caplog.text and "cgroup_kernel_bytes=None" in caplog.text
