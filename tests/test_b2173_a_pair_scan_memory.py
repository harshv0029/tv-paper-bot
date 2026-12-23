"""B-1621: compact pair-scan store = same counts, same windows, byte-identical Upstash blob, far less memory."""
import array
import bisect
import json
import random
import threading
import tracemalloc

import main


class Old:
    """The previous storage: {(tag, sym): [count, array]}."""
    def __init__(self):
        self.d = {}

    def record(self, tag, sym, now, cutoff, cap):
        rec = self.d.get((tag, sym))
        if rec is None:
            rec = self.d[(tag, sym)] = [0, ()]
        rec[0] += 1
        dq = rec[1]
        if not isinstance(dq, array.array):
            dq = rec[1] = array.array("d", dq or ())
        dq.append(now)
        if dq[0] < cutoff:
            del dq[:bisect.bisect_left(dq, cutoff)]
        if len(dq) > cap:
            del dq[:len(dq) - cap]

    def drop_idle(self, cutoff):
        n = 0
        for rec in self.d.values():
            if len(rec[1]) and rec[1][-1] < cutoff:
                rec[1] = ()
                n += 1
        return n


def test_same_counts_windows_and_blob_as_the_old_store():
    rnd, old, new, now = random.Random(7), Old(), main._PairScanStats(), 1e9
    for i in range(30_000):
        now += rnd.random() * 2
        k = (f"t{int(rnd.random() ** 3 * 40)}", f"S{int(rnd.random() ** 2 * 60)}")
        old.record(*k, now, now - 3600, 50)
        new.record(*k, now, now - 3600, 50)
        if i % 900 == 0:
            assert old.drop_idle(now - 600) == new.drop_idle(now - 600)
    assert len(new) == len(old.d) and {k: r[0] for k, r in new.items()} == {k: r[0] for k, r in old.d.items()}
    assert {k: list(r[1]) for k, r in new.items()} == {k: list(r[1]) for k, r in old.d.items()}
    for w in (30, 600, 3600):
        assert sorted(new.recent_since(now - w)) == sorted((ts, *k) for k, r in old.d.items() for ts in r[1] if ts >= now - w)
    assert main._pair_scans_encode("d", new) == main._pair_scans_encode("d", old.d)  # Upstash traffic unchanged


def test_400k_pairs_memory():
    tags, syms = [f"family__variant_{i}__long__1h__atr1d5__v1" for i in range(1780)], [f"SYM{i}.NS" for i in range(225)]

    def fill(store):
        for i, t in enumerate(tags):
            for s in syms:
                store.record(t, s, 1e9 + i, 1e9, 400)
        return store

    def size(make):
        tracemalloc.start()
        st = fill(make())
        hot = tracemalloc.get_traced_memory()[0]
        st.drop_idle(2e9)
        idle = tracemalloc.get_traced_memory()[0]
        tracemalloc.stop()
        return hot, idle
    (old_hot, old_idle), (new_hot, new_idle) = size(Old), size(main._PairScanStats)
    print(json.dumps({"pairs": len(tags) * len(syms), "old_hot": old_hot, "old_idle": old_idle,
                      "new_hot": new_hot, "new_idle": new_idle}))
    assert new_hot < old_hot / 2 and new_idle < old_idle / 4


def test_no_scan_lost_across_threads_and_sweeps():
    st = main._PairScanStats()

    def work():
        for i in range(4000):
            st.record("t", f"S{i % 7}", 1e9 + i, 0, 10 ** 6)
            if i % 50 == 0:
                st.drop_idle(0)
    ts = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sum(r[0] for r in st.values()) == 16000 == len(st.recent_since(0))
