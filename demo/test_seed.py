import seed_netbox
import seed_plan


def fake_devices(counts=None):
    counts = counts or {"CRITICAL": 40, "HIGH": 20, "MEDIUM": 3, "LOW": 15}
    out = []
    for imp, n in counts.items():
        for i in range(n):
            out.append(
                {
                    "serial": f"{imp[:2]}{i:04d}",
                    "model": "C9300-24UX" if i % 2 else "C9500-40X",
                    "criticality": {"importance": imp},
                    "hostname": None,
                }
            )
    return out


def test_plan_is_deterministic_and_respects_quotas():
    a = seed_plan.build_plan(fake_devices())
    b = seed_plan.build_plan(fake_devices())
    assert [p.serial for p in a["seeded"]] == [p.serial for p in b["seeded"]]
    by_imp: dict[str, int] = {}
    for p in a["seeded"]:
        by_imp[p.importance] = by_imp.get(p.importance, 0) + 1
    assert by_imp["CRITICAL"] == seed_plan.QUOTA["CRITICAL"] - seed_plan.UNKNOWN_TO_CMDB
    assert by_imp["HIGH"] == 12 and by_imp["LOW"] == 10


def test_unknown_devices_are_critical_and_not_seeded():
    plan = seed_plan.build_plan(fake_devices())
    seeded = {p.serial for p in plan["seeded"]}
    assert len(plan["unknown"]) == seed_plan.UNKNOWN_TO_CMDB
    assert all(u["serial"] not in seeded for u in plan["unknown"])


def test_names_and_serials_are_unique_and_freeze_count_fixed():
    plan = seed_plan.build_plan(fake_devices())
    names = [p.name for p in plan["seeded"]]
    assert len(names) == len(set(names))
    assert len({p.serial for p in plan["seeded"]}) == len(plan["seeded"])
    assert sum(p.freeze for p in plan["seeded"]) == seed_plan.FREEZE_COUNT


def test_plan_copes_with_few_devices():
    plan = seed_plan.build_plan(fake_devices({"CRITICAL": 3, "HIGH": 2}))
    assert plan["unknown"] == []
    assert len(plan["seeded"]) == 5


class FakeNetBox(seed_netbox.NetBox):
    """In-memory stand-in: stores posted objects per path and answers lookups by equality."""

    def __init__(self):
        self.store = {}

    def get(self, path, **params):
        rows = [r for r in self.store.get(path, []) if all(r.get(k) == v for k, v in params.items())]
        return {"results": rows}

    def post(self, path, payload):
        rows = self.store.setdefault(path, [])
        obj = {**payload, "id": len(rows) + 1}
        rows.append(obj)
        return obj


def test_ensure_creates_once():
    nb = FakeNetBox()
    first = nb.ensure("dcim/sites", {"slug": "fra"}, {"name": "Frankfurt"})
    second = nb.ensure("dcim/sites", {"slug": "fra"}, {"name": "Frankfurt"})
    assert first["id"] == second["id"] and len(nb.store["dcim/sites"]) == 1


def test_seeding_twice_creates_no_duplicates():
    nb = FakeNetBox()
    plan = seed_plan.build_plan(fake_devices())
    for _ in range(2):
        ids = seed_netbox.seed_schema(nb, "reviewer")
        assert seed_netbox.seed_devices(nb, plan, ids) == len(plan["seeded"])
    assert len(nb.store["dcim/devices"]) == len(plan["seeded"])
    frozen = [d for d in nb.store["dcim/devices"] if d["tags"]]
    assert len(frozen) == seed_plan.FREEZE_COUNT
    assert all(t["custom_fields"]["github_reviewer"] == "reviewer" for t in nb.store["tenancy/tenants"])


def test_token_scheme():
    def auth(token):
        return str(seed_netbox.NetBox("http://x", token).http.headers["Authorization"])

    assert auth("nbt_abc.def").startswith("Bearer ")
    assert auth("0123456789").startswith("Token ")
