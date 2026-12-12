import json

from scraper import actions_run as ar


def _state(tmp_path, finished):
    st = tmp_path / "state"
    (st / "out").mkdir(parents=True)
    (st / "docs.jsonl").write_text('{"id": "1"}\n', encoding="utf-8")
    (st / "docs_site.jsonl").write_text('{"id": "1"}\n', encoding="utf-8")
    (st / "out" / "jobs.jsonl").write_text('{"u": 1}\n', encoding="utf-8")
    (st / "firms_active.jsonl.gz").write_bytes(b"x")
    (st / "run_summary.json").write_text(json.dumps({"finished": finished}), encoding="utf-8")
    (st / "run_log.json").write_text(json.dumps({"runs": 22}), encoding="utf-8")
    return st


def test_new_cycle_moves_results_and_resets_counter(tmp_path):
    st = _state(tmp_path, True)
    assert ar.new_cycle(st, refresh_every=1) == {"started": True, "cycle": 2, "carried": 0, "refresh": 0}
    assert not (st / "docs.jsonl").exists() and not (st / "out").exists()
    assert (st / "prev" / "docs.jsonl").exists() and (st / "prev" / "out" / "jobs.jsonl").exists()
    assert (st / "firms_active.jsonl.gz").exists()
    log = json.loads((st / "run_log.json").read_text(encoding="utf-8"))
    assert log["runs"] == 0 and log["cycle"] == 2


def test_new_cycle_only_keeps_the_last_previous_pass(tmp_path):
    st = _state(tmp_path, True)
    ar.new_cycle(st, refresh_every=1)
    (st / "docs.jsonl").write_text('{"id": "2"}\n', encoding="utf-8")
    (st / "run_summary.json").write_text(json.dumps({"finished": True}), encoding="utf-8")
    assert ar.new_cycle(st)["cycle"] == 3
    assert (st / "prev" / "docs.jsonl").read_text(encoding="utf-8") == '{"id": "2"}\n'


def test_new_cycle_does_nothing_while_a_pass_is_running(tmp_path):
    st = _state(tmp_path, False)
    assert ar.new_cycle(st)["started"] is False
    assert (st / "docs.jsonl").exists() and not (st / "prev").exists()


def _docs(st, ids):
    (st / "docs.jsonl").write_text("".join(json.dumps({"id": i, "website": ["https://x%s.ro" % i] if int(i) % 2 else []}) + "\n"
                                           for i in ids), encoding="utf-8")


def _ids(path):
    return [json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines()]


def test_new_cycle_carries_over_website_answers_except_the_bucket_due_this_pass(tmp_path):
    st = _state(tmp_path, True)
    _docs(st, [str(i).zfill(8) for i in range(1, 9)])
    res = ar.new_cycle(st, refresh_every=4)                 # cycle 2: CIFs with value % 4 == 2 are searched again
    assert res["cycle"] == 2 and res["carried"] == 6 and res["refresh"] == 2
    kept = _ids(st / "docs.jsonl")
    assert kept == ["00000001", "00000003", "00000004", "00000005", "00000007", "00000008"]
    first = json.loads((st / "docs.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert first["website"] == ["https://x00000001.ro"]               # the answer itself is kept, not only the id
    assert len(_ids(st / "prev" / "docs.jsonl")) == 8           # the finished pass is still whole in prev/
    assert json.loads((st / "run_log.json").read_text(encoding="utf-8"))["carried"] == {"carried": 6, "refresh": 2}


def test_every_firm_is_searched_again_within_refresh_every_passes(tmp_path):
    ids = [str(i).zfill(8) for i in range(100, 140)]
    searched = set()
    for cycle in range(2, 6):
        prev, docs = tmp_path / f"p{cycle}.jsonl", tmp_path / f"d{cycle}.jsonl"
        prev.write_text("".join(json.dumps({"id": i}) + "\n" for i in ids), encoding="utf-8")
        ar.carry_over_sites(prev, docs, cycle, every=4)
        searched |= set(ids) - set(_ids(docs))
    assert searched == set(ids)


def test_carry_over_skips_broken_lines_and_duplicates(tmp_path):
    prev, docs = tmp_path / "prev.jsonl", tmp_path / "docs.jsonl"
    prev.write_text('{"id": "00000001"}\n{"id": "0000\n{"id": "00000001"}\n{"no_id": 1}\n', encoding="utf-8")
    assert ar.carry_over_sites(prev, docs, cycle=2, every=4) == {"carried": 1, "refresh": 0}
    assert _ids(docs) == ["00000001"]


def test_refresh_bucket_is_stable_and_handles_non_numeric_ids():
    assert ar.refresh_bucket("01590120", 4) == 1590120 % 4
    assert ar.refresh_bucket("RO123", 4) == 123 % 4
    assert ar.refresh_bucket("abc", 4) == ar.refresh_bucket("abc", 4) in range(4)


def test_bridge_skips_the_carried_firms(tmp_path):
    from scraper import bridge
    assert bridge._done_ids(['{"id": "00000001", "website": []}\n', '{"id": "00000003"}\n']) == {"00000001", "00000003"}


def test_new_cycle_drops_firms_that_left_the_firm_list(tmp_path):
    import gzip
    st = _state(tmp_path, True)
    _docs(st, ["00000001", "00000003", "00000005"])
    with gzip.open(st / "firms_active.jsonl.gz", "wt", encoding="utf-8") as fh:
        fh.write('{"cif": "00000001", "company": "A"}\n{"cif": "00000005", "company": "C"}\n')
    res = ar.new_cycle(st, refresh_every=4)
    assert _ids(st / "docs.jsonl") == ["00000001", "00000005"] and res["carried"] == 2
