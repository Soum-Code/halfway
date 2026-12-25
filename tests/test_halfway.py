import gzip
import json
import sqlite3
import sys

import pytest

from halfway import power
from halfway.__main__ import main, report_power
from halfway.explore import Explorer, judge, sample
from halfway.state import clean, mask, snapshot
from halfway.trace import outside, parse
from tests.planted import EXPECTED

SPEC = {"name": "planted", "cmd": [sys.executable, "/app/tests/planted.py"]}


@pytest.mark.parametrize("name", EXPECTED)
def test_planted_verdict(name, tmp_path):
    verdict, twice = EXPECTED[name]
    r = Explorer(SPEC, {"tool": name, "args": {"id": "A1"}}, tmp_path).run()
    assert r["verdict"] == verdict, r
    if verdict != "cannot tell":
        assert r["judged"] == r["tried"], r
        assert r["baseline_twice"] == twice


@pytest.mark.parametrize("tool, args, code", [
    ("atomic_order", [], 0), ("two_file_order", ["--point", "3"], 1), ("no_such_tool", [], 2),
    ("atomic_order", ["--tool", "typo"], 2)])
def test_exit_code(tool, args, code, tmp_path):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({**SPEC, "cases": [{"tool": tool, "args": {"id": "A1"}}]}))
    assert main([str(spec), *args]) == code


@pytest.mark.parametrize("name, verdict, lost, on_ext4, forgotten", [
    ("atomic_order", "stuck", True, "safe", True),  # replaced by a file whose content never reached the disk
    ("flushed_order", "safe", False, "safe", False),
    ("in_place_forgiving", "torn", True, "safe", True),  # the reply was already out
    ("sql_one_transaction", "safe", False, "safe", False)])
def test_power_cut(name, verdict, lost, on_ext4, forgotten, tmp_path):
    e = Explorer(SPEC, {"tool": name, "args": {"id": "A1"}, "setup": [{"tool": name, "args": {"id": "A0"}}]}, tmp_path)
    e.run(only=[])
    p = e.power()
    assert (p["verdict"], p["lost_old_data"], p["ext4"]["verdict"], p["forgotten"]) == (verdict, lost, on_ext4, forgotten), p


def test_power_cut_model_follows_every_way_to_write(tmp_path):
    e = Explorer(SPEC, {"tool": "many_ways", "args": {"id": "A1"}}, tmp_path, max_points=3)
    e.run(only=[])
    p = e.power()
    assert not p["why"] and p["states"] > 5, p


def test_a_power_cut_that_loses_data_fails_the_check(tmp_path, capsys):
    spec = tmp_path / "spec.json"
    case = {"tool": "atomic_order", "args": {"id": "A1"}, "setup": [{"tool": "atomic_order", "args": {"id": "A0"}}]}
    spec.write_text(json.dumps({**SPEC, "cases": [case]}))
    assert main([str(spec), "--power"]) == 1
    said = capsys.readouterr().out
    assert "OLDER DATA IS LOST, even after the tool reported success; ext4" in said, said


@pytest.mark.parametrize("part", ["replay", "restore"])
def test_a_failure_in_the_power_part_costs_only_its_result(part, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(power, part, lambda *_: 1 / 0)
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({**SPEC, "cases": [{"tool": "atomic_order", "args": {"id": "A1"}}]}))
    assert main([str(spec), "--power"]) == 2  # not a pass either
    said = capsys.readouterr().out
    assert said.startswith("SAFE") and "power cut: cannot tell (ZeroDivisionError" in said, said


def test_ext4_is_only_said_to_help_if_it_prevents_every_loss(capsys):
    hit = {"after": "rename a", "verdict": "torn", "lost": ["x"], "after_reply": True, "ext4": False}
    p = {"verdict": "torn", "lost_old_data": True, "forgotten": False}
    for others, helps in ([], True), ([{**hit, "after_reply": False, "ext4": True}], False):
        report_power({"verdict": "safe", "power": {**p, "hits": [hit, *others]}})
        assert ("prevents this" in capsys.readouterr().out) == helps


def test_a_damaged_gzip_file_can_still_be_compared(tmp_path):
    whole = gzip.compress(b"tea and milk " * 9)
    (tmp_path / "a.gz").write_bytes(whole[:10] + b"\xff" * 9 + whole[19:])
    assert snapshot(str(tmp_path))[0][0] == "./a.gz"


def test_only_the_last_message_is_the_reply(tmp_path):
    (tmp_path / "a").write_text("old")
    disk = power.Disk(str(tmp_path), [])
    disk.tables[7] = {}
    say = '7 write(1<pipe:[9]>, "x", 1) = 1'
    failed = say[:-1] + "-1 EAGAIN (Resource temporarily unavailable)"
    log = [say, failed, f'7 openat(AT_FDCWD</>, "{tmp_path}/a", O_WRONLY|O_TRUNC) = 3<{tmp_path}/a>', say]
    assert [replied for _, replied in power.replay(disk, log, "pipe:[9]")] == [False, False, True]


def test_power_cut_model_admits_what_it_missed(tmp_path):
    (tmp_path / "a").write_text("changed behind its back")
    disk = power.Disk(str(tmp_path), [])
    (tmp_path / "a").write_text("again")
    with pytest.raises(power.Unclear):
        power.leftovers(disk, [], "")


def test_exit_code_when_the_server_does_not_start(tmp_path):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"name": "x", "cmd": ["false"], "cases": []}))
    assert main([str(spec)]) == 2


def test_a_missed_kill_is_not_a_pass(tmp_path):
    r = Explorer(SPEC, {"tool": "uneven_writes", "args": {"id": "A1"}}, tmp_path).run(only=[1] * 8)
    assert {(c["at"], c["verdict"]) for c in r["crashes"]} == {("write /work/settings.json", "stuck")}, r


def test_parse_counts_per_thread_and_ignores_reads():
    log = ['7 openat(AT_FDCWD</r/work>, "/etc/x", O_RDONLY) = 3',
           '7 openat(AT_FDCWD</r/work>, "a", O_WRONLY|O_CREAT, 0666) = 4</r/work/a>',
           '8 write(4</r/work/a>, ""..., 5 <unfinished ...>',
           '8 <... write resumed>) = 5',
           '7 write(2</dev/null>, ""..., 5) = 5',
           '7 write(1<pipe:[9]>, ""..., 5) = 5']
    assert [tuple(e) for e in parse(log, "/r", "pipe:[9]", [7])] == [
        ("openat", 2, "a", True, 0, False), ("write", 1, "/work/a", True, None, False),
        ("write", 2, "reply", True, 0, False)]


def test_parse_tells_finished_calls_from_cut_ones():
    log = ['7 unlink("a") = 0', '7 unlink("b") = ?', '8 unlink("c" <unfinished ...>',
           '9 unlink("d" <unfinished ...>', '9 <... unlink resumed>) = 0', '8 <... unlink resumed>) = ?']
    assert [e.cut for e in parse(log, "/r", "")] == [False, True, True, False]


def test_a_hidden_point_needs_a_known_thread():
    log = ['7 unlink("a") = 0', '8 unlink("b") = 0', '9 unlink("c") = 0', '8 unlink("d") = 0']
    events = parse(log, "/r", "", [7, 8])
    assert [e.first for e in events] == [True, False, False, True]
    assert [e.reachable for e in events] == [True, True, False, True]


@pytest.mark.parametrize("name", ["atomic_order", "random_temp_file"])
def test_partial_evidence_never_passes(name, tmp_path, monkeypatch):
    real = Explorer.crash

    def crash(self, events, k, *rest):
        return {"point": k, "verdict": "cannot tell"} if k == 0 else real(self, events, k, *rest)

    monkeypatch.setattr(Explorer, "crash", crash)
    r = Explorer(SPEC, {"tool": name, "args": {"id": "A1"}}, tmp_path).run()
    assert r["verdict"] == "cannot tell"


def test_forgetting_old_starts_is_not_data_loss(tmp_path):
    r = Explorer(SPEC, {"tool": "append_log", "args": {"id": "A1"}, "setup": [
        {"tool": "append_log", "args": {"id": "A0"}}]}, tmp_path).run()
    assert r["verdict"] == "duplicated" and not r["lost_old_data"], r
    assert not any("starts.json" in line for c in r["crashes"] for line in c.get("diff", [])), r


def test_changes_outside_the_folder_are_noticed():
    log = ['7 openat(AT_FDCWD</r/work>, "a", O_WRONLY|O_CREAT, 0666) = 4</r/work/a>',
           '7 write(4</srv/x/db.json>, ""..., 5) = 5', '7 unlink("/r/work/a") = 0',
           '7 openat(AT_FDCWD</srv/y>, "log", O_WRONLY) = 5', '7 rename("/etc/a", "/etc/b") = -1 EACCES',
           '7 write(2</dev/null>, ""..., 5) = 5', '7 openat(AT_FDCWD</srv>, "z", O_RDONLY) = 5',
           '7 write(2</tmp/#41280>(deleted), ""..., 5) = 5']
    assert outside(log, "/r") == ["/srv/x/db.json", "/srv/y/log"]


def test_judge():
    once, twice = [("a", "1")], [("a", "11")]
    assert judge(True, once, [(once, twice, True)]) == "safe"
    assert judge(True, twice, [(once, twice, True)]) == "duplicated"
    assert judge(True, once + [("t", "")], [(once, twice, True)]) == "litter"
    assert judge(True, [("a", "")], [(once, twice, True)]) == "torn"
    assert judge(False, [("a", "")], [(once, twice, True)]) == "stuck"
    assert judge(False, once + [("lock", "")], [(once, twice, True)]) == "stuck"
    assert judge(False, once + [("t", "")], [(once, once, False)]) == "litter"
    restarted = [("a", "1"), ("starts", "2")]  # the server itself counts its starts
    assert judge(True, restarted, [(once, twice, True), (restarted, twice, True)]) == "safe"


def test_noise_is_masked_but_data_is_not():
    assert clean("id 1b4e28ba-2fa1-11d2-883f-0016d3cca427", "/r") == "id <uuid>"
    assert clean("/r at 2026-12-22T10:00:00Z n=10", "/r") == "<root> at <time> n=10"


@pytest.mark.parametrize("a, b", [
    ("a1", "b2"), ("1b4e28ba-abcd-11d2-883f-0016d3cca427", "1b4e28ba-1234-11d2-883f-0016d3cca427")])
def test_order_does_not_depend_on_random_ids(a, b, tmp_path):
    seen = []
    for ids in (a, b), (b, a):
        (tmp_path / "work").mkdir(exist_ok=True)
        (tmp_path / "work/n.json").write_text(json.dumps(dict(zip(ids, ("tea", "milk")))))
        seen.append([mask(body, {"tea", "milk", "uuid"}) for _, body in snapshot(str(tmp_path))])
    assert seen[0] == seen[1]


def test_full_text_index_layout_is_not_data(tmp_path):
    seen = []
    for writes in (1, 2):
        root = tmp_path / str(writes)
        (root / "work").mkdir(parents=True)
        with sqlite3.connect(root / "work/a.db") as db:
            db.execute("create virtual table notes using fts5(body)")
        for _ in range(writes):
            with sqlite3.connect(root / "work/a.db") as db:
                db.execute("insert or replace into notes(rowid, body) values(1, 'tea')")
        seen.append(snapshot(str(root)))
    assert seen[0] == seen[1]
    assert "tea" in seen[0][0][1]


def test_mask_hides_ids_but_keeps_wrong_values():
    known = {"stock", "9", "tmp"}
    assert mask("stock 9", known) == "stock 9"
    assert mask("stock 8", known) == "stock <id>"
    assert mask("a.143.tmp 12ab-34cd", known) == mask("b.7.tmp 99", known)


def test_sample_keeps_both_ends():
    assert sample(3, 60) == [0, 1, 2]
    s = sample(500, 60)
    assert s[0] == 0 and s[-1] == 499 and len(s) == 60
