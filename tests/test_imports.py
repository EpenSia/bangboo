"""큰 패키지 동시 import 막기."""

import threading
import time

from logic_core.imports import heavy_import, preload


def test_preload_skips_missing_and_reports_broken():
    msgs = []
    loaded = preload(("json", "no_such_package_bangboo"), log=msgs.append)
    assert loaded == ["json"] and msgs == []


def test_heavy_import_runs_one_at_a_time():
    inside, peak = [0], [0]

    def worker():
        with heavy_import():
            inside[0] += 1
            peak[0] = max(peak[0], inside[0])
            time.sleep(0.02)
            inside[0] -= 1

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 1


def test_heavy_import_is_reentrant():
    with heavy_import():
        with heavy_import():
            pass
