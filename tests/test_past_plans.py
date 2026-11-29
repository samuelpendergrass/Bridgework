from bridgework import planning_center as pc


class FakeClient:
    def __init__(self):
        self.calls = []

    def get(self, path, **params):
        self.calls.append((path, params))
        return {"data": [
            {"id": "1", "attributes": {"title": "", "dates": "November 2, 2026", "sort_date": "2026-11-02T09:00:00Z"}},
            {"id": "2", "attributes": {"title": "Easter", "dates": "November 16, 2026", "sort_date": "2026-11-16T09:00:00Z"},
             "relationships": {"series": {"data": {"type": "Series", "id": "9"}}}},
        ], "included": [{"type": "Series", "id": "9", "attributes": {"title": "Rooted"}}]}


def test_past_plans_newest_first_one_page():
    c = FakeClient()
    out = pc.past_plans(c, "77", limit=500)
    assert [p.id for p in out] == ["2", "1"]
    assert out[0].series == "Rooted" and out[0].title == "Easter"
    path, params = c.calls[0]
    assert path == "/service_types/77/plans"
    assert params["filter"] == "past" and params["order"] == "-sort_date" and params["per_page"] == 100
    assert len(c.calls) == 1
