"""A file from another program as a design of its own, opened straight from the library with no agent in between.

Each kind of file is a row in KINDS: the module that reads it. Such a module has `contents(data)`, which says
what is in the file without loading the kernel here, or raises ValueError with what to do instead, and
`source(name, path, bodies)`, the design that starts from the file kept at `path`. STEP is the only kind so far.

A file with several parts becomes a part for each and an assembly that places them (step_parts.py). The chat's
`import_step_file` tool ends in `add` too, so a file attached there comes out the same.
"""

import keyword
import pathlib
import re

from . import db, platform_support, step_parts, stepfile, variants

KINDS = {suffix: stepfile for suffix in stepfile.SUFFIXES}

# What a design made here calls itself. Taking one of these names would hide the word from its own code.
TAKEN = {"part", "assembly", "import_step", "mirror", "use"}
# What the other hand of a part is called where its page lists its sizes, so it can be opened, printed and exported there.
OTHER_HAND = "Mirrored"


def name_for(stem):
    """A file's name as the name of a design: "Motor Mount v2" is motor_mount_v2."""
    name = db.part_name_from(stem)[:60].strip("_")
    if not name:
        return "imported"
    if not name[0].isalpha() or keyword.iskeyword(name) or name in TAKEN or not platform_support.portable_component(name):
        name = f"imported_{name}"
    return name


def read(path, limit):
    """What `keep` needs of the file at `path`. The slow half, kept apart so that nothing waits for it."""
    path = pathlib.Path(path).expanduser()
    kind = KINDS.get(path.suffix.lower())
    if kind is None:
        raise ValueError(f"nurb can't import {path.name}. Choose a STEP file, which ends in .step or .stp")
    try:
        size = path.stat().st_size
        if size > limit:
            raise ValueError(
                f"{path.name} is {size / 2**20:.0f} MB, and nurb imports files up to {limit // 2**20} MB. "
                "Export it again with only the part you need"
            )
        data = path.read_bytes()
    except OSError as exc:
        raise ValueError(f"cannot read {path}: {exc.strerror}") from None
    try:
        held = kind.contents(data)
    except ValueError as exc:
        raise ValueError(f"{path.name} {exc}") from None
    return {"filename": path.name, "data": data, "kind": kind, **held, **called(path.stem)}


def called(stem):
    """The title and the name of a design made from the file called `stem`."""
    title = re.sub(r"\s+", " ", re.sub(r"[_\x00-\x1f]+", " ", stem)).strip()[: db.NAME_LIMIT] or "Imported"
    return {"title": title, "name": name_for(stem)}


def as_one(found):
    """Why a file with several parts came in as one design, for the person, or None when it didn't."""
    most = {"parts": f"{step_parts.MOST} different parts", "pieces": f"{step_parts.MOST_PLACES} pieces"}.get(found.get("many"))
    return most and (
        f"{found['title']} has more than {most}, so nurb kept it as one design. "
        "To get its parts one by one, export fewer of them at a time and import that file."
    )


def keep(conn, found, slot):
    """The file and what starts from it, as a new project. `slot` says where a project keeps a file.
    Returns (project id, [part ids]), the design to open first."""
    several = "parts" in found
    # One transaction, so that an import that fails halfway leaves nothing behind.
    with db.transaction(conn):
        project_id = db.create_project(conn, found["title"], folder=several)
        path, _ = slot(conn, project_id, found["filename"], found["data"])
        db.add_project_file(conn, project_id, path, found["data"])
        made = add(conn, project_id, found, path)
        # A folder of parts can be renamed after one of them on the way in.
        conn.execute("UPDATE projects SET name = ? WHERE id = ?", (found["title"], project_id))
        if why := as_one(found):
            db.add_message(conn, project_id, "assistant", why, {})
    return project_id, made


def add(conn, project_id, found, path, draft_id=None):
    """The designs that start from the file kept at `path`, in a project that exists. Returns their ids, first the one that is
    the whole file, which takes over the part `draft_id` that somebody has only begun to describe."""
    note = f"Imported {found['filename']}"

    def made(name, title, source, draft=None, card=None):
        if draft:
            db.adopt_draft(conn, draft, name, source, note=note)
        part_id = draft or db.create_part(conn, project_id, name, source, card_md=card, note=note)
        conn.execute("UPDATE parts SET title = ? WHERE id = ?", (title, part_id))
        return part_id

    with db.transaction(conn):
        # What a deleted part said is still there under its name.
        taken = {row[0] for row in conn.execute(
            "SELECT name FROM parts WHERE project_id = ? UNION SELECT part FROM messages WHERE project_id = ? AND part IS NOT NULL",
            (project_id, project_id),
        )}
        name, n = found["name"], 1
        while name in taken:
            n += 1
            name = f"{found['name']}_{n}"
        if "parts" not in found:
            return [made(name, found["title"], found["kind"].source(name, path, found["bodies"]), draft_id)]
        parts = step_parts.named(found["parts"], name_for, {*taken, name})
        whole, each = step_parts.sources(name, path, parts)
        other = variants.save("", OTHER_HAND, {"mirrored": True})
        ids = [made(part["name"], part["title"], source, card=other if any(part["mirrored"]) else None) for part, source in zip(parts, each)]
        return [made(name, found["title"], whole, draft_id), *ids]
