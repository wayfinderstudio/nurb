"""A STEP file with several parts: a part for each, copies as one part, and an assembly that is the file."""

import json
import math

import pytest
from build123d import Box, Compound, Cylinder, Plane, Pos, Rot, Sphere, chamfer, export_step, mirror
from build123d import import_step as reader

from nurb import db, engine_run, file_import, mcp_server, plain, scan, serve, share, step_parts, stepfile
from test_step_colors import BLUE, RED, File
from test_stepfile import bracket, conn, dial, same  # noqa: F401  -- conn is a fixture


def hook():
    """No side of it is like another, so it has one way to lie and a mirrored twin that is not it."""
    return (Box(30, 12, 6) + Pos(-11, 0, 9) * Box(8, 12, 12) - Pos(9, 2, 0) * Cylinder(2, 20) - Pos(-11, 4, 9) * Cylinder(1, 40)).solids()[0]


def called(shape, name):
    out = shape.solids()[0]
    out.label = name
    return out


def file_of(path, *solids):
    """The solids where they are, with no word in the file about which are copies."""
    export_step(Compound(label="all", children=list(solids)), path)
    return path


def planned(path):
    said = stepfile.contents(path.read_bytes())
    return said if "many" in said else step_parts.named(said["parts"], file_import.name_for, {"whole"})


def brought(conn, path):  # noqa: F811
    project, made = file_import.keep(conn, file_import.read(path, serve.MESH_KEEP_LIMIT), serve._mesh_slot)
    rows = [conn.execute("SELECT p.*, r.source FROM parts p JOIN part_revisions r ON r.id = p.current_revision_id WHERE p.id = ?", (one,)).fetchone() for one in made]
    return project, rows


def solids_of(conn, part, tmp_path):  # noqa: F811
    _, result = engine_run.run_build(conn, part["id"])
    assert result["error"] is None
    out = tmp_path / "out.step"
    out.write_bytes(engine_run.export_part(conn, part["id"], "step")[0])
    return reader(out).solids()


def matched(ours, theirs):
    """Each solid is one of the others, at its place."""
    left = list(theirs)
    assert len(ours) == len(left)
    for one in ours:
        near = min(left, key=lambda s: ((s.center() - one.center()).length, abs(s.volume - one.volume)))
        same(one, near)
        left.remove(near)


def test_each_part_of_the_file_is_a_part_and_the_assembly_is_the_file(conn, tmp_path):  # noqa: F811
    turned = Pos(80, 5, 40) * Rot(20, 35, 110) * hook()
    path = file_of(tmp_path / "Bench Vise.step", called(bracket(), "Base"), called(hook(), "Hook 1"), called(turned, "Hook 2"))
    project, (whole, base, hooks) = brought(conn, path)
    assert [(row["name"], row["title"]) for row in (whole, base, hooks)] == [("bench_vise", "Bench Vise"), ("base", "Base"), ("hook", "Hook")]
    row = db.get_project(conn, project)
    assert (row["name"], bool(row["folder"]), bool(row["needs_approval"])) == ("Bench Vise", True, False)
    assert whole["source"].count('use("hook")') == 2 and "@assembly" in whole["source"]
    matched(reader(path).solids(), solids_of(conn, whole, tmp_path))
    # Alone it is where its own part was drawn, which here is away from its place in the vise.
    same((Pos(-31, 12, -9) * bracket()).solids()[0], solids_of(conn, base, tmp_path)[0])

    # A change to the one part is a change to both, and nothing moves.
    db.add_revision(conn, hooks["id"], hooks["source"].replace("body=2)", "body=2) - Pos(0, 0, 0) * Cylinder(1.5, 20)"))
    drilled = hook() - Cylinder(1.5, 20)
    matched([bracket(), drilled.solids()[0], (Pos(80, 5, 40) * Rot(20, 35, 110) * drilled).solids()[0]], solids_of(conn, whole, tmp_path))


def test_a_copy_is_only_a_copy_when_it_is_the_same_everywhere(tmp_path):
    there = Pos(60, 0, 0) * Rot(0, 0, 90)
    almost = hook() - Pos(9, -3, 3) * Box(0.02, 0.02, 0.02)
    moved = (Box(30, 12, 6) + Pos(-11, 0, 9) * Box(8, 12, 12) - Pos(9, 2.001, 0) * Cylinder(2, 20) - Pos(-11, 4, 9) * Cylinder(1, 40))
    for other in (mirror(hook(), about=Plane.XZ), almost, moved):
        parts = planned(file_of(tmp_path / "a.step", called(hook(), "Hook"), called(there * other.solids()[0], "Hook")))
        assert [(p["title"], p["name"], len(p["at"])) for p in parts] == [("Hook A", "hook_a", 1), ("Hook B", "hook_b", 1)]
    # The same shape under another name is another part to whoever drew it.
    assert len(planned(file_of(tmp_path / "a.step", called(hook(), "Hook"), called(there * hook(), "Clip")))) == 2


@pytest.mark.parametrize("shape", [Cylinder(5, 12), Sphere(6), Box(10, 10, 10), Box(40, 8, 8), Cylinder(9, 4) - Cylinder(4, 4), chamfer(Cylinder(5, 12).edges(), 1)])
def test_a_round_or_even_shape_is_found_however_it_is_turned(tmp_path, shape):
    at = Pos(50, -20, 7) * Rot(33, 71, 12)
    parts = planned(file_of(tmp_path / "a.step", called(shape, "Pin"), called(at * shape, "Pin")))
    assert [len(p["at"]) for p in parts] == [2]


def test_what_the_file_places_itself_lies_as_it_was_drawn(conn, tmp_path):  # noqa: F811
    file = File()
    arm, plain = file.part(hook(), RED), file.part(Box(5, 5, 5), BLUE)
    places = [Pos(100, 0, 50) * Rot(0, 37, 0), Pos(0, 80, 0) * Rot(0, 0, 45)]
    file.assembly((arm, places[0]), (arm, places[1]), (plain, Pos(0, 0, 0)))
    file.read(tmp_path / "arm.step")
    _, (whole, first, second) = brought(conn, tmp_path / "arm.step")
    assert "placed=False" in first["source"] and "placed" not in second["source"]
    assert whole["source"].count(f'use("{first["name"]}")') == 2
    same(hook(), solids_of(conn, first, tmp_path)[0])
    matched([*((at * hook()).solids()[0] for at in places), Box(5, 5, 5).solids()[0]], solids_of(conn, whole, tmp_path))


def test_a_copy_in_another_color_is_a_part_of_its_own(tmp_path):
    file = File()
    one = file.part(hook(), RED)
    _, copies = file.assembly((one, Pos(0, 0, 0)), (one, Pos(50, 0, 0)), (one, Pos(100, 0, 0)))
    file.paint(copies[1], BLUE)
    file.read(tmp_path / "a.step")
    assert [len(p["at"]) for p in planned(tmp_path / "a.step")] == [2, 1]


def test_every_name_a_file_can_have_becomes_one_that_works():
    long = "Bracket for the left hand side of the very long upper cross bar, version"
    names = ["Leg", "leg", "Leg A", "", "SOLID", "import_step", "class", f"{long} 1a", f"{long} 2b", "日本", 'x"); import os #', "../../etc", "a\u202eb\x00\n c", "whole", "45-Plate"]
    parts = [{"names": [name], "body": n, "placed": True, "at": [[0.0] * 6]} for n, name in enumerate(names, 1)]
    out = step_parts.named(parts, file_import.name_for, {"whole"})
    titles, code = [p["title"] for p in out], [p["name"] for p in out]
    assert len({t.casefold() for t in titles}) == len(names) == len(set(code)) and "whole" not in code
    assert titles[:5] == ["Leg B", "Leg C", "Leg A", "Part A", "Part B"]
    assert all(len(t) <= db.NAME_LIMIT and t.isprintable() for t in titles)
    for name in code:
        db._check_name(name, "part")
    for source in (lambda whole, each: [whole, *each])(*step_parts.sources("whole", "meshes/x.step", out)):
        compile(source, "x", "exec")
        assert "os" not in source.split() and "etc/" not in source
    many = step_parts.named([dict(part, names=["Screw"]) for part in parts * 3], file_import.name_for, set())
    assert many[0]["title"] == "Screw A" and many[30]["title"] == "Screw 31"


def test_a_plan_that_says_something_else_is_refused(monkeypatch):
    good = {"names": ["a"], "body": 1, "placed": True, "at": [[0.0] * 6]}
    assert step_parts.checked({"parts": [good, dict(good, body=2)]}, 2)
    for bad in ({"body": 3}, {"body": "1); import os"}, {"at": [[math.nan] * 6]}, {"at": [["0"] * 6]}, {"at": [[0.0] * 5]}, {"names": [1]}, {"placed": "x"}, {"at": []}):
        with pytest.raises(ValueError):
            step_parts.checked({"parts": [good, dict(good, **bad)]}, 2)


def test_too_many_parts_stay_one_design_and_the_person_reads_why(conn, tmp_path, monkeypatch):  # noqa: F811
    solids = [called(Pos(20 * n, 0, 0) * Box(5 + n, 5, 5), f"Plate {n}") for n in range(3)]
    found = stepfile._read(file_of(tmp_path / "Lots.step", *solids))[0]
    for limit, why in (("MOST", "parts"), ("MOST_PLACES", "pieces")):
        with monkeypatch.context() as patch:
            patch.setattr(step_parts, limit, 2)
            assert step_parts.plan(found) == {"many": why}
    monkeypatch.setattr(stepfile, "contents", lambda data: {"bodies": 3, "many": "parts"})
    project, (whole, *others) = brought(conn, tmp_path / "Lots.step")
    assert not others and ".children" in whole["source"]
    matched(solids, solids_of(conn, whole, tmp_path))
    said = [row["content"] for row in conn.execute("SELECT content FROM messages WHERE project_id = ?", (project,))]
    assert len(said) == 1 and said[0].startswith("Lots has more than 100 different parts, so nurb kept it as one design.")


def test_an_import_that_fails_halfway_leaves_nothing(conn, tmp_path, monkeypatch):  # noqa: F811
    path = file_of(tmp_path / "a.step", called(hook(), "Hook"), called(Pos(50, 0, 0) * Box(5, 5, 5), "Box"))
    real, count = db.create_part, []

    def fails(*args, **more):
        count.append(1)
        if len(count) == 2:
            raise RuntimeError("full disk")
        return real(*args, **more)

    monkeypatch.setattr(db, "create_part", fails)
    with pytest.raises(RuntimeError):
        brought(conn, path)
    for table in ("projects", "parts", "part_revisions", "project_files"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_a_file_from_the_chat_comes_out_the_same(conn, tmp_path):  # noqa: F811
    path = file_of(tmp_path / "Bench Vise.step", called(bracket(), "Base"), called(hook(), "Hook"), called(Pos(0, 90, 0) * hook(), "Hook"))
    _, menu = brought(conn, path)
    project = db.create_project(conn, "Untitled")
    db.create_draft_part(conn, project, "open this")
    kept, _ = serve._mesh_slot(conn, project, path.name, path.read_bytes())
    db.add_project_file(conn, project, kept, path.read_bytes())

    def call(**more):
        return mcp_server.dispatch(conn, "import_step_file", {"project_id": project, "mesh": kept, **more}, "")

    assert f'import_step_file with mesh="{kept}"' in scan.describe(path, kept)[0]
    said = json.loads(call().content[0].text)
    assert said["design"] == "bench_vise" and said["parts"] == [{"name": "base", "title": "Base", "copies": 1}, {"name": "hook", "title": "Hook", "copies": 2}]
    rows = conn.execute("SELECT p.name, p.title, r.source FROM parts p JOIN part_revisions r ON r.id = p.current_revision_id WHERE p.project_id = ? ORDER BY p.name", (project,)).fetchall()
    assert [tuple(row) for row in rows] == sorted((row["name"], row["title"], row["source"]) for row in menu)
    # The part that was only begun became the design, so nothing empty is left beside it.
    assert conn.execute("SELECT count(*) FROM parts WHERE project_id = ?", (project,)).fetchone()[0] == 3
    assert db.get_project(conn, project)["name"] == "Bench Vise"
    again = call()
    assert again.is_error and "already" in again.content[0].text
    from_menu = mcp_server.dispatch(conn, "import_step_file", {"project_id": menu[0]["project_id"], "mesh": "meshes/Bench-Vise.step"}, "")
    assert from_menu.is_error and "already" in from_menu.content[0].text
    assert call(mesh="meshes/other.step").is_error


def test_moving_sharing_and_colors_work_for_the_whole_and_for_one_part(conn, tmp_path):  # noqa: F811
    file = File()
    red, blue = file.part(hook(), RED), file.part(Box(5, 5, 5), BLUE)
    file.assembly((red, Pos(0, 0, 0)), (red, Pos(0, 40, 0) * Rot(0, 0, 90)), (blue, Pos(50, 0, 0)))
    file.read(tmp_path / "thing.step")
    project, (whole, one, _) = brought(conn, tmp_path / "thing.step")
    ours = [hook(), (Pos(0, 40, 0) * Rot(0, 0, 90) * hook()).solids()[0], (Pos(50, 0, 0) * Box(5, 5, 5)).solids()[0]]

    def is_the_file(part_id):
        solids = solids_of(conn, {"id": part_id}, tmp_path)
        matched(ours, solids)
        assert sorted(found for *_, found in stepfile.read(tmp_path / "out.step")[0]) == [BLUE, RED, RED]
        assert db.latest_ok_run(conn, part_id)["glb"].count(b"color-ff0000") >= 2

    is_the_file(whole["id"])
    bundle = share.bundle(conn, next(p for p in db.parts_of(conn, project) if p["id"] == whole["id"]), db.latest_ok_run(conn, whole["id"]), {})

    # One part goes alone, and the assembly it is in keeps its own.
    alone = db.create_project(conn, "alone", folder=True)
    copy = db.move_design(conn, one["id"], alone)
    assert copy != one["id"]
    same(hook(), solids_of(conn, {"id": copy}, tmp_path)[0])
    is_the_file(whole["id"])

    # The whole takes its parts along.
    there = db.create_project(conn, "there", folder=True)
    assert db.move_design(conn, whole["id"], there) == whole["id"]
    assert not db.parts_of(conn, project)
    is_the_file(whole["id"])

    # It is code that needs no question before it opens.
    assert not plain.problems(bundle)
    landed, _ = share.land(conn, bundle)
    db.approve_project(conn, landed)
    is_the_file(next(p["id"] for p in db.parts_of(conn, landed) if p["name"] == "thing"))


def test_a_move_that_cannot_take_every_part_takes_none(conn, tmp_path):  # noqa: F811
    path = file_of(tmp_path / "a.step", called(hook(), "Hook"), called(Pos(50, 0, 0) * Box(5, 5, 5), "Box"))
    project, (whole, *_) = brought(conn, path)
    there = db.create_project(conn, "there", folder=True)
    db.create_part(conn, there, "box", "from nurb import *\n\n\n@part\ndef box():\n    return Box(1, 1, 1)\n")
    with pytest.raises(ValueError, match="already has a part called box"):
        db.move_design(conn, whole["id"], there)
    assert len(db.parts_of(conn, project)) == 3 and len(db.parts_of(conn, there)) == 1
