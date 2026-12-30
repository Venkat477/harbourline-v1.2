import subprocess
import sys
import time
from pathlib import Path

import pytest

from harbourline_search.ingest_lock import IngestLockBusy, ingest_lock


def test_lock_rejects_a_second_writer_and_releases_on_context_exit(tmp_path: Path) -> None:
    with ingest_lock(tmp_path):
        with pytest.raises(IngestLockBusy):
            with ingest_lock(tmp_path):
                pytest.fail("second writer acquired the lock")

    with ingest_lock(tmp_path):
        pass


def test_os_releases_lock_after_owner_process_is_terminated(tmp_path: Path) -> None:
    data_dir = tmp_path / "store"
    ready_file = tmp_path / "ready"
    source_root = Path(__file__).resolve().parents[1] / "src"
    script = (
        "import sys,time\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from harbourline_search.ingest_lock import ingest_lock\n"
        "with ingest_lock(Path(sys.argv[2])):\n"
        " Path(sys.argv[3]).write_text('ready', encoding='utf-8')\n"
        " time.sleep(60)\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", script, str(source_root), str(data_dir), str(ready_file)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 10
        while not ready_file.exists() and time.monotonic() < deadline and child.poll() is None:
            time.sleep(0.02)
        assert ready_file.is_file()
        with pytest.raises(IngestLockBusy):
            with ingest_lock(data_dir):
                pytest.fail("parent acquired the child's lock")
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=5)

    with ingest_lock(data_dir):
        pass
