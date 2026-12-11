import math
import threading
import time

from app import releases
from app.access import Actor
from app.errors import BusinessError, Conflict, Forbidden, Missing
from tests.support import CatalogCase, EDITOR, PUBLISHER, VIEWER

TRACKED = "demo-viewer"    # 跟踪席: SUB-01 正在跟踪 RATE-W1 第 4 版
UNTRACKED = "caller-b"     # 未跟踪席
STRONG = 1                 # 强跟踪档 preferences_points=120(种子策略 1)
WEAK = 2                   # 弱跟踪档 preferences_points=30(种子策略 2)

QUERY = {"text": "取暖季", "zone": "north", "meter": "smart", "usage": "home",
         "day": "2026-12-09"}


def ticket(peak, seat, kind, expected):
    return {"query": {**QUERY, "kwh": [peak, 0, 0]}, "expected": expected,
            "seat": seat, "kind": kind}


def batch():
    # 32 张续办单全部出自跟踪席,峰电 5 度和 80 度各半,期望首卡为原卡 RATE-W1;
    # 32 张比价单都用 5 度,跟踪席与未跟踪席各半,期望首卡为便宜卡 RATE-W2。
    tickets = []
    for _ in range(16):
        tickets.append(ticket(5, TRACKED, "renewal", "RATE-W1"))
        tickets.append(ticket(80, TRACKED, "renewal", "RATE-W1"))
    for _ in range(16):
        tickets.append(ticket(5, TRACKED, "compare", "RATE-W2"))
        tickets.append(ticket(5, UNTRACKED, "compare", "RATE-W2"))
    return tickets


def sheet(selected, tickets=None):
    return {"candidates": [STRONG, WEAK], "selected": selected,
            "tickets": tickets if tickets is not None else batch()}


def south_rate(index, charge=1000):
    return {"id": f"RATE-S{index:03d}", "kind": "rate", "title": f"南片全年商铺 {index}",
            "supplier": "south-power", "zone": "south", "meter": ["smart", "basic"],
            "usage": ["shop"], "season": "all", "months": [[1, 12]],
            "start": "2026-01-01", "end": "2028-01-01", "revision": 1,
            "status": "open", "charge": charge, "milli_cents": [90000, 78000, 66000],
            "notice": f"电价函 S{index}"}


class RehearsalTests(CatalogCase):
    def rehearse(self, selected=STRONG, actor=PUBLISHER, tickets=None):
        return self.catalog.preview(actor, sheet(selected, tickets))

    def test_strong_tier_receipt_matches_original_seats(self):
        self.seed()
        receipt = self.rehearse(STRONG)
        self.assertEqual(receipt["kind"], "rehearsal_receipt")
        self.assertEqual(receipt["selected_revision"], STRONG)
        self.assertEqual(receipt["ticket_count"], 64)
        self.assertEqual(receipt["renewal"], {"matched": 32, "total": 32, "rate": 1.0})
        self.assertEqual(receipt["compare"], {"matched": 16, "total": 32, "rate": 0.5})

    def test_weak_tier_receipt_matches_original_seats(self):
        self.seed()
        receipt = self.rehearse(WEAK)
        self.assertEqual(receipt["renewal"], {"matched": 16, "total": 32, "rate": 0.5})
        self.assertEqual(receipt["compare"], {"matched": 32, "total": 32, "rate": 1.0})

    def test_receipt_is_identical_whoever_signs(self):
        self.seed()
        payload = sheet(STRONG)
        # 没有跟踪的发布岗与有跟踪的签发人预演同一份单,回执必须一致。
        unsigned = self.catalog.preview(PUBLISHER, payload)
        tracked_signer = Actor(TRACKED, "publisher")
        signed = self.catalog.preview(tracked_signer, payload)
        self.assertEqual(unsigned, signed)
        self.assertEqual(unsigned["renewal"]["rate"], 1.0)
        self.assertEqual(unsigned["compare"]["rate"], 0.5)

    def test_receipt_tallies_match_live_seat_queries(self):
        self.seed()
        receipt = self.rehearse(STRONG)
        peak_five = {**QUERY, "kwh": [5, 0, 0]}
        tracked_top = self.catalog.search(Actor(TRACKED, "viewer"), peak_five)["items"][0]["id"]
        untracked_top = self.catalog.search(Actor(UNTRACKED, "viewer"), peak_five)["items"][0]["id"]
        self.assertEqual(tracked_top, "RATE-W1")
        self.assertEqual(untracked_top, "RATE-W2")
        # 续办单都在跟踪席,期望原卡:32/32;比价单只有未跟踪的一半命中便宜卡:16/32。
        self.assertEqual(receipt["renewal"]["rate"], 1.0)
        self.assertEqual(receipt["compare"]["rate"], 0.5)

    def test_receipt_release_switches_the_live_version(self):
        generation = self.seed()
        receipt = self.rehearse(WEAK)
        result = self.edit("publish", {"receipt": receipt}, "release-weak")
        self.assertEqual(result["revision"], WEAK)
        self.assertGreater(result["generation"], generation)
        self.assertEqual(self.catalog.status()["generation"], result["generation"])
        back = self.rehearse(STRONG)
        restored = self.edit("publish", {"receipt": back}, "release-strong")
        self.assertEqual(restored["revision"], STRONG)
        self.assertGreater(restored["generation"], result["generation"])

    def test_south_only_reprice_keeps_receipt_releasable(self):
        generation = self.seed()
        self.edit("ingest", {"events": [{"id": row["id"], "sequence": 1, "record": row}
                                        for row in (south_rate(i) for i in range(124))]},
                  "south-book")
        self.edit("publish", {"revision": STRONG, "expected_generation": generation}, "book-128")
        receipt = self.rehearse(STRONG)
        # 核价员预演后仅修订南片价目,北片这批单的首卡不变。
        changed = dict(south_rate(0, charge=1500), revision=2)
        self.edit("ingest", {"events": [{"id": changed["id"], "sequence": 2, "record": changed}]},
                  "south-reprice")
        result = self.edit("publish", {"receipt": receipt}, "release-north")
        self.assertEqual(result["revision"], STRONG)
        with self.catalog.store.transaction() as db:
            self.assertEqual(len(releases.materialized(db, result["generation"])), 128)

    def test_tracking_update_invalidates_receipt_and_keeps_old_version(self):
        generation = self.seed()
        receipt = self.rehearse(STRONG)
        # 未跟踪席 caller-b 新增对原卡的跟踪,所选版里比价单首卡由 RATE-W2 变为 RATE-W1。
        subscription = {"id": "SUB-02", "kind": "subscription", "owner": UNTRACKED,
                        "rate": "RATE-W1", "revision": 4, "status": "watching"}
        self.edit("ingest", {"events": [{"id": "SUB-02", "sequence": 1, "record": subscription}]},
                  "track")
        with self.assertRaises(Conflict):
            self.edit("publish", {"receipt": receipt}, "release-stale")
        # 放行失败后旧版仍可供柜台查询。
        self.assertEqual(self.catalog.status()["generation"], generation)
        result = self.catalog.search(VIEWER, {**QUERY, "kwh": [5, 0, 0]})
        self.assertEqual(result["generation"], generation)
        self.assertEqual(result["items"][0]["id"], "RATE-W1")

    def test_successful_release_retry_does_not_publish_twice(self):
        self.seed()
        receipt = self.rehearse(WEAK)
        first = self.edit("publish", {"receipt": receipt}, "release-weak")
        replay = self.edit("publish", {"receipt": receipt}, "release-weak")
        self.assertEqual(first, replay)
        retry = self.edit("publish", {"receipt": receipt}, "release-weak-again")
        self.assertEqual(retry["generation"], first["generation"])
        with self.catalog.store.transaction() as db:
            self.assertEqual(len(releases.all_releases(db)), 2)

    def test_rehearsal_rejects_malformed_sheets(self):
        self.seed()
        valid = batch()
        bad_sheets = [
            {"candidates": [STRONG], "selected": STRONG, "tickets": valid, "examples": []},
            {"candidates": [], "selected": STRONG, "tickets": valid},
            {"candidates": [STRONG, STRONG], "selected": STRONG, "tickets": valid},
            {"candidates": [STRONG, WEAK], "selected": 3, "tickets": valid},
            {"candidates": [STRONG, WEAK], "selected": STRONG, "tickets": []},
            {"candidates": [STRONG, WEAK], "selected": STRONG,
             "tickets": [dict(valid[0], kind="unknown")]},
            {"candidates": [STRONG, WEAK], "selected": STRONG,
             "tickets": [dict(valid[0], seat=" ")]},
            {"candidates": [STRONG, WEAK], "selected": STRONG,
             "tickets": [dict(valid[0], extra=True)]},
            {"candidates": [STRONG, WEAK], "selected": STRONG,
             "tickets": [{k: v for k, v in valid[0].items() if k != "seat"}]},
        ]
        for payload in bad_sheets:
            with self.subTest(payload=payload), self.assertRaises(BusinessError):
                self.catalog.preview(PUBLISHER, payload)
        with self.assertRaises(Missing):
            self.catalog.preview(PUBLISHER, {"candidates": [STRONG, 99], "selected": STRONG,
                                             "tickets": valid})

    def test_receipt_release_rejects_tampering(self):
        self.seed()
        receipt = self.rehearse(STRONG)
        for forged in (dict(receipt, renewal=dict(receipt["renewal"], matched=31)),
                       dict(receipt, signature="0" * 64),
                       dict(receipt, kind="other"),
                       dict(receipt, selected_revision=WEAK),
                       dict(receipt, tickets=receipt["tickets"][:-1])):
            with self.subTest(forged=forged), self.assertRaises(BusinessError):
                self.edit("publish", {"receipt": forged}, "forged")
        changed = dict(receipt)
        changed["tickets"] = [dict(t, expected="RATE-W2") if i == 0 else t
                              for i, t in enumerate(receipt["tickets"])]
        with self.assertRaises(Conflict):
            self.edit("publish", {"receipt": changed}, "forged-outcomes")
        self.assertEqual(self.catalog.status()["generation"], 1)

    def test_rehearsal_and_release_permissions(self):
        self.seed()
        with self.assertRaises(Forbidden):
            self.catalog.preview(VIEWER, sheet(STRONG))
        receipt = self.rehearse(WEAK)
        with self.assertRaises(Forbidden):
            self.edit("publish", {"receipt": receipt}, "forbidden", EDITOR)
        self.assertEqual(self.catalog.status()["generation"], 1)

    def test_concurrent_rehearsal_p95_within_budget(self):
        generation = self.seed()
        self.edit("ingest", {"events": [{"id": row["id"], "sequence": 1, "record": row}
                                        for row in (south_rate(i) for i in range(124))]},
                  "south-book")
        self.edit("publish", {"revision": STRONG, "expected_generation": generation}, "book-128")
        payload = sheet(STRONG)
        counters = [Actor(f"counter-{index}", "editor") for index in range(4)]
        latencies, failures = [], []

        def work(counter):
            local = []
            try:
                for _ in range(25):
                    started = time.perf_counter()
                    self.catalog.preview(counter, payload)
                    local.append(time.perf_counter() - started)
            except Exception as error:  # noqa: BLE001 - 记录后统一断言
                failures.append(error)
            latencies.extend(local)

        threads = [threading.Thread(target=work, args=(counter,)) for counter in counters]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failures, [])
        self.assertEqual(len(latencies), 100)
        latencies.sort()
        p95 = latencies[math.ceil(0.95 * len(latencies)) - 1]
        self.assertLessEqual(p95, 0.120, f"p95 {p95 * 1000:.1f}ms exceeds 120ms")
