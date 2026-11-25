"""No second OneDrive client on the same account or on overlapping folders."""

import os
from pathlib import Path

import pytest

from cloudsync_gui.application.accounts import AuthorizationResult
from cloudsync_gui.domain.models import SyncState
from cloudsync_gui.infrastructure.locks import try_lock
from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult
from cloudsync_gui.infrastructure.processes.inspection import (
    RunningProcess,
    list_processes,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    OneDriveAuthorization,
    OneDriveInstance,
    running_instances,
    sync_dir_of,
)
from cloudsync_gui.infrastructure.providers.onedrive.instances import (
    config_dir_of,
    default_config_dir,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    LOCK_FILE_NAME,
    OneDriveProvider,
)
from tests.fakes import FakeProcessRunner
from tests.unit.infrastructure.onedrive.test_provider import INSTALLED, Harness

# --- reading /proc ----------------------------------------------------------------


def fake_process(root: Path, pid: int, argv: list[str], exe: str | None) -> None:
    entry = root / str(pid)
    entry.mkdir()
    (entry / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
    if exe is not None:
        (entry / "exe").symlink_to(exe)


def test_processes_are_read_from_proc(tmp_path: Path) -> None:
    fake_process(
        tmp_path,
        41,
        ["onedrive", "--confdir", "/c/a", "--monitor"],
        "/usr/bin/onedrive",
    )
    fake_process(tmp_path, 42, ["/opt/onedrive", "--monitor"], None)
    (tmp_path / "43").mkdir()
    (tmp_path / "43" / "cmdline").write_bytes(b"")  # a kernel thread
    (tmp_path / "self").mkdir()
    found = {p.pid: p for p in list_processes(tmp_path)}
    assert sorted(found) == [41, 42]
    assert found[41].arguments == ("onedrive", "--confdir", "/c/a", "--monitor")
    assert found[41].name == "onedrive"
    assert found[42].executable is None
    assert found[42].name == "onedrive"


def test_other_users_processes_are_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_process(tmp_path, 41, ["onedrive"], None)
    uid = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: uid + 1)
    assert list_processes(tmp_path) == []


def test_the_real_proc_lists_this_process() -> None:
    assert os.getpid() in {p.pid for p in list_processes()}


# --- recognising OneDrive clients ---------------------------------------------------


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (
            ("onedrive", "--confdir", "/home/u/.config/acc", "--monitor"),
            "/home/u/.config/acc",
        ),
        (("onedrive", "--confdir=/x/y", "--sync"), "/x/y"),
        (("onedrive", "--monitor"), None),
    ],
)
def test_config_dir_of(arguments: tuple[str, ...], expected: str | None) -> None:
    result = config_dir_of(arguments)
    assert result == (Path(expected) if expected else default_config_dir())


def test_running_instances_only_counts_onedrive() -> None:
    processes = [
        RunningProcess(1, Path("/usr/bin/onedrive"), ("onedrive", "--confdir", "/a")),
        RunningProcess(2, Path("/usr/bin/python3.14"), ("python3", "onedrive")),
        RunningProcess(3, None, ("/usr/local/bin/onedrive", "--monitor")),
    ]
    assert running_instances(lambda: processes) == [
        OneDriveInstance(1, Path("/a")),
        OneDriveInstance(3, default_config_dir()),
    ]


def test_sync_dir_of(tmp_path: Path) -> None:
    assert sync_dir_of(tmp_path / "missing") == Path.home() / "OneDrive"
    (tmp_path / "config").write_text('sync_dir = "~/Work Files"\n')
    assert sync_dir_of(tmp_path) == Path.home() / "Work Files"
    (tmp_path / "config").write_text('# sync_dir = "/nope"\nsync_dir = "/data/od"\n')
    assert sync_dir_of(tmp_path) == Path("/data/od")


# --- the provider -------------------------------------------------------------------


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    harness.sign_in()
    return harness


def test_client_left_on_the_same_account_blocks_the_start(harness: Harness) -> None:
    confdir = harness.store.config_dir(harness.account.id)
    harness.instances = [OneDriveInstance(4242, confdir)]
    harness.provider.start_sync(harness.account)
    assert harness.state() is SyncState.ERROR
    assert "process 4242" in (harness.status().error_message or "")
    assert harness.runner.runs == []


def test_client_on_an_overlapping_folder_blocks_the_start(
    harness: Harness, tmp_path: Path
) -> None:
    personal = tmp_path / "personal-onedrive"
    personal.mkdir()
    (personal / "config").write_text(f'sync_dir = "{tmp_path}"\n')
    harness.instances = [OneDriveInstance(77, personal)]
    harness.provider.sync_now(harness.account)
    message = harness.status().error_message or ""
    assert "process 77" in message and "overlaps" in message
    assert harness.runner.runs == []


def test_unrelated_client_does_not_block(harness: Harness, tmp_path: Path) -> None:
    other = tmp_path / "other-conf"
    other.mkdir()
    (other / "config").write_text(f'sync_dir = "{tmp_path / "Elsewhere"}"\n')
    harness.instances = [OneDriveInstance(78, other)]
    harness.provider.start_sync(harness.account)
    assert harness.state() is SyncState.STARTING
    assert len(harness.runner.runs) == 1


def test_unreadable_process_list_does_not_block(tmp_path: Path) -> None:
    def broken() -> list[OneDriveInstance]:
        raise PermissionError("no /proc")

    harness = Harness(tmp_path)
    harness.sign_in()
    harness.provider._find_instances = broken
    harness.provider.start_sync(harness.account)
    assert len(harness.runner.runs) == 1


def test_a_second_window_cannot_run_the_same_account(
    harness: Harness, tmp_path: Path
) -> None:
    harness.provider.start_sync(harness.account)
    second_window = OneDriveProvider(
        FakeProcessRunner(),
        harness.store,
        detect=lambda: INSTALLED,
        protected_folders=(),
        find_instances=list,
    )
    second_window.start_sync(harness.account)
    status = second_window.get_status(harness.account)
    assert "another CloudSync GUI window" in (status.error_message or "")

    # Once the first one has ended, the account is free again.
    harness.runner.last.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    second_window.start_sync(harness.account)
    assert second_window.get_status(harness.account).state is SyncState.STARTING


def test_lock_is_released_when_the_client_ends(harness: Harness) -> None:
    harness.provider.sync_now(harness.account)
    lock_path = harness.store.config_dir(harness.account.id) / LOCK_FILE_NAME
    assert try_lock(lock_path) is None
    harness.runner.last.finish(
        ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)
    )
    lock = try_lock(lock_path)
    assert lock is not None
    lock.release()


def test_lock_is_not_inherited_by_the_client(tmp_path: Path) -> None:
    lock = try_lock(tmp_path / "x.lock")
    assert lock is not None
    assert lock._descriptor is not None
    assert not os.get_inheritable(lock._descriptor)
    lock.release()


# --- signing in -------------------------------------------------------------------


def test_no_sign_in_while_a_client_uses_the_account(harness: Harness) -> None:
    confdir = harness.store.config_dir(harness.account.id)
    session = OneDriveAuthorization(
        harness.account,
        runner=harness.runner,
        config_store=harness.store,
        executable=Path("/usr/bin/onedrive"),
        renew=True,
        find_instances=lambda: [OneDriveInstance(9, confdir)],
    )
    results: list[AuthorizationResult] = []
    session.start(on_url=lambda _: None, on_finished=results.append)
    assert not results[0].signed_in
    assert "Stop synchronizing" in (results[0].message or "")
    assert (confdir / TOKEN_FILE_NAME).read_text() == "token"
    assert harness.runner.runs == []
