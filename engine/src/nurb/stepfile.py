"""A STEP file as what it is: exact solids, which a part can start from.

A STEP file carries the shape itself, every plane, bore and fillet as the program that drew
it knew them, so a part made from one starts from the file and never from a redrawing of it.
What the file doesn't carry is how it was drawn. There are no sizes in it to change, only
faces, and nothing here pretends otherwise.

`import_step` is build123d's word, and models reach for it by themselves. build123d's reads
a path from wherever the process happens to run, which is never the project, so
`import_step("meshes/bracket.step")` found no file, and whoever wrote it went on to measure
triangles and draw the part again. This one reads a path the way `load_mesh` does.
"""

import functools
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile

SUFFIXES = (".step", ".stp")

# How many files stay read. A part runs again on every save and the file never changes, and
# a board of a few thousand faces takes seconds to read.
KEPT = 4

# How long a file may take to be read before it is brought in, and how many of its bodies are named to an agent.
SECONDS = 80
NAMED = 20


def _solids(shape):
    """[(name, solid)] in the file's own order, each where the whole file puts it."""
    from build123d import Location, Solid

    out = []

    def walk(node, above, name):
        said = (node.label or "").strip()
        name = said if said and not said.startswith("=>[") else name  # what the kernel calls a copy that has no name
        if node.children:
            for child in node.children:
                walk(child, above * node.location, name)
            return
        for solid in node.solids():
            out.append((name, Solid(solid.moved(above).wrapped)))

    walk(shape, Location(), "")
    return out


def read(path):
    """([(name, solid)], how many loose faces were left out) for a STEP file, in mm."""
    from build123d import import_step as reader

    path = pathlib.Path(path)
    try:
        return _read(reader, path)
    except ValueError as exc:
        raise ValueError(f"{path.name} {exc}") from None


def _read(reader, path):
    """`read`, whose refusals go on from the file's name."""
    unreadable = (
        "could not be read as a STEP model. The download may be cut short or not a STEP file at all; "
        "download it again, or look for the same model as STL"
    )
    try:
        shape = reader(str(path))
    except Exception:
        raise ValueError(unreadable) from None
    # A file the reader cannot parse comes back as nothing rather than an error.
    faces = len(shape.faces())
    if not faces and not shape.edges():
        raise ValueError(unreadable)
    found = _solids(shape)
    if not found:
        raise ValueError(
            "has no solids in it, only surfaces or lines, so it has no inside to measure or fit around. "
            "Look for a download of the same model marked solid, or use its STL instead"
        )
    return found, faces - sum(len(solid.faces()) for _, solid in found)


@functools.lru_cache(maxsize=KEPT)
def _read_once(path, digest):
    return tuple(read(path)[0])


def import_step(file_name, body=None):
    """A STEP file's exact solid.

    It is in mm and where the file puts it. A relative path is read from the project, where
    a file attached in chat is kept under `meshes/`. One body comes back as a Solid. Several come back as a Compound with a child
    for each, and `body` picks one, by its number from 1 or by its name in the file.
    """
    from build123d import Compound, Solid

    from . import sandbox
    from .meshpart import ROOT

    given, root = pathlib.Path(file_name), ROOT.get()
    path = given if given.is_absolute() or root is None else pathlib.Path(root) / given
    sandbox.refuse(path)
    if path.suffix.lower() not in SUFFIXES:
        raise ValueError(f"{given.name} is not a STEP file (.step or .stp). load_mesh() opens an STL, 3MF, OBJ, PLY, OFF or GLB")
    if not path.is_file():
        kept = sorted(
            p.relative_to(root).as_posix() for folder in ("meshes", "objects") for p in (pathlib.Path(root) / folder).glob("*")
            if p.suffix.lower() in SUFFIXES
        ) if root else []
        hint = f"This project keeps: {', '.join(kept)}." if kept else "This project keeps no STEP file yet; one attached in chat is kept under meshes/."
        raise ValueError(f"no STEP file at {given.as_posix()}. {hint}")
    with path.open("rb") as file:
        found = _read_once(path, hashlib.file_digest(file, "sha256").hexdigest())

    def own(name, solid):
        # A new Solid each time, so that a label or a color a part gives it stays in that build.
        out = Solid(solid.wrapped)
        out.label = name
        return out

    if body is None:
        solids = [own(*one) for one in found]
        return solids[0] if len(solids) == 1 else Compound(label=given.stem, children=solids)
    names = [name for name, _ in found]
    if isinstance(body, int) and not isinstance(body, bool) and 1 <= body <= len(found):
        return own(*found[body - 1])
    if names.count(body) == 1:
        return own(*found[names.index(body)])
    listed = ", ".join(f"{i}. {name or 'unnamed'}" for i, name in enumerate(names[:NAMED], 1)) + (", ..." if len(names) > NAMED else "")
    why = "several bodies called" if body in names else "no body"
    raise ValueError(f"{given.name} has {why} {body!r}; it holds {listed}. Pick one by its number")


def bodies(data):
    """How many solids these bytes hold. Read in a process of its own, because the file is a stranger's and a fault in the
    kernel ends whatever process it happens in. Raises ValueError with a sentence that goes on from the file's name."""
    try:
        ran = subprocess.run(
            [sys.executable, "-I", "-m", "nurb.stepfile"], input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=SECONDS,
        )
        said = json.loads(ran.stdout.splitlines()[-1] if ran.stdout else b"")
    except subprocess.TimeoutExpired:
        raise ValueError(f"took longer than {SECONDS} seconds to read. Export it again with less detail, or only the part you need") from None
    except ValueError:
        raise ValueError("could not be read as a STEP model. Export it again, or look for the same model as STL") from None
    if "problem" in said:
        raise ValueError(said["problem"])
    return said["bodies"]


def source(name, path, bodies):
    """The design that is the file at `path`: one part, or its bodies where the file puts them."""
    kind, all_of_them = ("assembly", ".children") if bodies > 1 else ("part", "")
    return f'from nurb import *\n\n\n@{kind}\ndef {name}():\n    return import_step("{path}"){all_of_them}\n'


if __name__ == "__main__":
    from nurb.platform_support import import_build123d

    import_build123d()
    from build123d import import_step as _reader

    with tempfile.TemporaryDirectory(prefix="nurb-step-") as _folder:
        _path = pathlib.Path(_folder) / "file.step"
        _path.write_bytes(sys.stdin.buffer.read())
        try:
            _said = {"bodies": len(_read(_reader, _path)[0])}
        except ValueError as _exc:
            _said = {"problem": str(_exc)}
    # The kernel writes to the same place while it reads, so what is said goes last and on a line of its own.
    print("\n" + json.dumps(_said), flush=True)
