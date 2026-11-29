import threading

import pytest

from slime_automation.engine.device_lock import DeviceBusyError, DeviceLocks


def test_one_owner_per_device_and_release_after_error():
    locks = DeviceLocks()
    with pytest.raises(RuntimeError), locks.acquire("device"):
        with pytest.raises(DeviceBusyError), locks.acquire("device"):
            pass
        with locks.acquire("other"):
            pass
        raise RuntimeError("failed")
    with locks.acquire("device"):
        pass


def test_multiple_lock_registries_share_device_ownership():
    first = DeviceLocks()
    second = DeviceLocks()
    with (
        first.acquire("serial"),
        pytest.raises(DeviceBusyError),
        second.acquire("serial"),
    ):
        pass


def test_two_threads_cannot_acquire_same_device():
    locks = DeviceLocks()
    failures = []
    with locks.acquire("device"):

        def acquire():
            try:
                with locks.acquire("device"):
                    pass
            except DeviceBusyError:
                failures.append(True)

        thread = threading.Thread(target=acquire)
        thread.start()
        thread.join(timeout=2)
        assert not thread.is_alive()
    assert failures == [True]
