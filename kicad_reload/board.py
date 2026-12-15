"""Importing a KiCad board into FreeCAD and reloading it in place.

A board is exported to STEP by kicad-cli, and the STEP file is read by
FreeCAD's own importer so that colors come along.

There are two kinds of board object:

* Merged: one Part::Feature that holds the whole board, with a color per
  face. A reload replaces its shape and colors. The object itself, its name
  and its placement stay the same.
* Components: an App::Part that holds one object per component. A reload
  replaces the objects inside it. The App::Part itself stays the same.

Both are plain FreeCAD objects with extra properties, so a document that
contains them still opens on a computer without this addon.
"""

import datetime
import os
import shutil
import tempfile

import FreeCAD

from . import kicad_cli

PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/KiCadReload"
GROUP = "KiCad Board"

MODE_MERGED = "Merged"
MODE_COMPONENTS = "Components"

ORIGINS = ["Board default", "Grid origin", "Drill origin"]
ORIGIN_FLAGS = {"Grid origin": "--grid-origin", "Drill origin": "--drill-origin"}

# (property name, kicad-cli flag, default, label, tooltip)
OPTIONS = [
    ("SubstituteModels", "--subst-models", True, "Substitute STEP models for VRML models",
     "When a footprint only lists a VRML model, use the STEP model with the same name."),
    ("BoardOnly", "--board-only", False, "Board only, no components",
     "Leave out all component models."),
    ("SkipDNP", "--no-dnp", False, "Skip components marked Do Not Populate", ""),
    ("SkipUnspecified", "--no-unspecified", False, "Skip components with an unspecified footprint type", ""),
    ("IncludeTracks", "--include-tracks", False, "Include tracks and vias", ""),
    ("IncludePads", "--include-pads", False, "Include pads", ""),
    ("IncludeZones", "--include-zones", False, "Include copper zones", ""),
    ("IncludeInnerCopper", "--include-inner-copper", False, "Include inner copper layers", ""),
    ("IncludeSilkscreen", "--include-silkscreen", False, "Include silkscreen", ""),
    ("IncludeSoldermask", "--include-soldermask", False, "Include soldermask", ""),
]


class KiCadReloadError(Exception):
    """Raised when a board can't be imported or reloaded."""


# ---------------------------------------------------------------- settings

def params():
    return FreeCAD.ParamGet(PARAM_PATH)


def default_options():
    """Return the options used for the next import, as last chosen by the user."""
    p = params()
    options = {name: p.GetBool(name, default) for name, _flag, default, _l, _t in OPTIONS}
    origin = p.GetString("Origin", ORIGINS[0])
    options["Origin"] = origin if origin in ORIGINS else ORIGINS[0]
    options["Mode"] = MODE_COMPONENTS if p.GetBool("SeparateComponents", False) else MODE_MERGED
    return options


def save_default_options(options):
    p = params()
    for name, _flag, _default, _l, _t in OPTIONS:
        if name in options:
            p.SetBool(name, bool(options[name]))
    p.SetString("Origin", options.get("Origin", ORIGINS[0]))
    p.SetBool("SeparateComponents", options.get("Mode") == MODE_COMPONENTS)


def find_cli():
    """Return the kicad-cli path, or None when it can't be found."""
    return kicad_cli.find(params().GetString("KiCadCliPath", ""))


def set_cli(path):
    params().SetString("KiCadCliPath", path)


# ------------------------------------------------------------ board objects

def is_board(obj):
    return obj is not None and hasattr(obj, "BoardFile") and hasattr(obj, "BoardMode")


def boards_in(doc):
    return [o for o in doc.Objects if is_board(o)]


def board_for(obj):
    """Return the board that `obj` is, or that `obj` sits inside, or None."""
    seen = set()
    todo = [obj]
    while todo:
        current = todo.pop()
        if current is None or current.Name in seen:
            continue
        seen.add(current.Name)
        if is_board(current):
            return current
        todo.extend(current.InList)
    return None


def _add_properties(obj, mode):
    def add(kind, name, doc, hidden=False, read_only=False):
        if not hasattr(obj, name):
            obj.addProperty(kind, name, GROUP, doc)
            if hidden:
                obj.setEditorMode(name, 2)
            elif read_only:
                obj.setEditorMode(name, 1)

    add("App::PropertyFile", "BoardFile", "The .kicad_pcb file this object is loaded from")
    add("App::PropertyString", "BoardFileRelative",
        "The same file, relative to this FreeCAD document. Used when the document moves to another computer",
        read_only=True)
    add("App::PropertyString", "BoardMode", "Merged: one object. Components: one object per component",
        read_only=True)
    add("App::PropertyString", "LastReload", "When the board was last loaded from KiCad", read_only=True)
    add("App::PropertyStringList", "ImportedObjects", "Objects created by the last reload", hidden=True)
    if not hasattr(obj, "BoardOrigin"):
        obj.addProperty("App::PropertyEnumeration", "BoardOrigin", GROUP, "Which KiCad origin becomes the FreeCAD origin")
        obj.BoardOrigin = ORIGINS
    for name, _flag, _default, label, tooltip in OPTIONS:
        add("App::PropertyBool", name, (label + ". " + tooltip).strip())
    obj.BoardMode = mode


def _apply_options(obj, options):
    for name, _flag, _default, _l, _t in OPTIONS:
        if name in options:
            setattr(obj, name, bool(options[name]))
    origin = options.get("Origin", ORIGINS[0])
    obj.BoardOrigin = origin if origin in ORIGINS else ORIGINS[0]


def _flags_for(obj):
    flags = [flag for name, flag, _d, _l, _t in OPTIONS if getattr(obj, name, False)]
    origin_flag = ORIGIN_FLAGS.get(str(getattr(obj, "BoardOrigin", "")))
    if origin_flag:
        flags.append(origin_flag)
    return flags


def resolve_board_file(obj):
    """Return the board file path for `obj`, or raise if it can't be found.

    The absolute path is tried first. If that file is gone, for example
    because the document was opened on another computer, the path relative
    to the FreeCAD document is tried.
    """
    absolute = obj.BoardFile
    if absolute and os.path.isfile(absolute):
        return os.path.abspath(absolute)
    doc_file = obj.Document.FileName
    relative = obj.BoardFileRelative
    if doc_file and relative:
        candidate = os.path.normpath(os.path.join(os.path.dirname(doc_file), relative))
        if os.path.isfile(candidate):
            return candidate
    raise KiCadReloadError(
        "The board file for '{}' was not found:\n{}\n\n"
        "Set the Board File property to the new location and reload again.".format(obj.Label, absolute or "(not set)")
    )


def _remember_board_file(obj, board_file):
    if obj.BoardFile != board_file:
        obj.BoardFile = board_file
    relative = ""
    doc_file = obj.Document.FileName
    if doc_file:
        try:
            relative = os.path.relpath(board_file, os.path.dirname(doc_file)).replace(os.sep, "/")
        except ValueError:
            relative = ""  # different drive on Windows
    if obj.BoardFileRelative != relative:
        obj.BoardFileRelative = relative


# ------------------------------------------------------------- STEP reading

def _import_step(step_file, doc):
    """Read a STEP file into `doc` and return the objects that were created."""
    before = set(o.Name for o in doc.Objects)
    try:
        import ImportGui as importer
    except ImportError:
        import Import as importer  # no GUI: geometry only, no colors
    try:
        importer.insert(step_file, doc.Name, merge=False, useLinkGroup=False)
    except TypeError:
        importer.insert(step_file, doc.Name)  # older FreeCAD without these options
    return [o for o in doc.Objects if o.Name not in before]


def _collect_leaves(obj, parent, leaves, placement_override=None):
    """Walk an imported tree and list (object, global placement) for each solid."""
    own = placement_override if placement_override is not None else getattr(obj, "Placement", FreeCAD.Placement())
    here = parent.multiply(own)
    if obj.isDerivedFrom("App::Link"):
        target = obj.LinkedObject
        if target is not None and target is not obj:
            link_placement = getattr(obj, "LinkPlacement", obj.Placement)
            _collect_leaves(target, parent, leaves, link_placement)
        return
    if hasattr(obj, "Group") and not obj.isDerivedFrom("Part::Feature"):
        for child in obj.Group:
            _collect_leaves(child, here, leaves)
        return
    if obj.isDerivedFrom("Part::Feature") and not obj.Shape.isNull():
        leaves.append((obj, here))


def _face_appearance(obj, face_count):
    """Return ("materials" or "colors", one entry per face) for an object, or None."""
    view = getattr(obj, "ViewObject", None)
    if view is None or face_count == 0:
        return None
    if hasattr(view, "ShapeAppearance"):
        values = list(view.ShapeAppearance)
        kind = "materials"
    elif hasattr(view, "DiffuseColor"):
        values = list(view.DiffuseColor)
        kind = "colors"
    else:
        return None
    if not values:
        return None
    if len(values) != face_count:
        values = [values[0]] * face_count
    return kind, values


def _read_merged(step_file):
    """Read a STEP file and return (compound shape, appearance kind, per face appearance)."""
    import Part

    previous = FreeCAD.ActiveDocument
    try:
        temp = FreeCAD.newDocument("KiCadReloadTemp", hidden=True)
    except TypeError:
        temp = FreeCAD.newDocument("KiCadReloadTemp")
    temp.UndoMode = 0
    try:
        created = _import_step(step_file, temp)
        created_names = set(o.Name for o in created)
        roots = [o for o in created if not any(p.Name in created_names for p in o.InList)]
        leaves = []
        for root in roots:
            _collect_leaves(root, FreeCAD.Placement(), leaves)
        if not leaves:
            raise KiCadReloadError("The STEP file from KiCad has no solids in it.")

        shapes = []
        appearance = []
        kinds = set()
        colors_complete = True
        for obj, placement in leaves:
            shape = obj.Shape.copy()
            shape.Placement = placement
            shapes.append(shape)
            found = _face_appearance(obj, len(shape.Faces))
            if found is None:
                colors_complete = False
            else:
                kinds.add(found[0])
                appearance.extend(found[1])
        compound = Part.makeCompound(shapes)
        if not colors_complete or len(kinds) != 1 or len(appearance) != len(compound.Faces):
            return compound, None, None
        return compound, kinds.pop(), appearance
    finally:
        FreeCAD.closeDocument(temp.Name)
        if previous is not None:
            FreeCAD.setActiveDocument(previous.Name)
            if FreeCAD.GuiUp:
                import FreeCADGui
                try:
                    FreeCADGui.setActiveDocument(previous.Name)
                except Exception:
                    pass


def _update_merged(obj, step_file):
    compound, kind, appearance = _read_merged(step_file)
    placement = obj.Placement
    obj.Shape = compound
    obj.Placement = placement  # setting Shape resets Placement, so put it back
    view = getattr(obj, "ViewObject", None)
    if view is None:
        return
    if kind == "materials":
        view.ShapeAppearance = tuple(appearance)
    elif kind == "colors":
        view.DiffuseColor = appearance
    elif FreeCAD.GuiUp:
        FreeCAD.Console.PrintWarning("KiCad Reload: colors could not be read for '{}'.\n".format(obj.Label))


def _update_components(obj, step_file):
    doc = obj.Document
    # Remove what the previous reload created, children before parents.
    old = [doc.getObject(name) for name in obj.ImportedObjects]
    old = [o for o in old if o is not None]
    for item in sorted(old, key=lambda o: len(o.InListRecursive), reverse=True):
        try:
            doc.removeObject(item.Name)
        except Exception:
            pass
    created = _import_step(step_file, doc)
    created_names = set(o.Name for o in created)
    for item in created:
        if not any(p.Name in created_names for p in item.InList):
            obj.addObject(item)
    obj.ImportedObjects = sorted(created_names)


# ------------------------------------------------------------------ actions

def reload_board(obj, cli=None):
    """Export the board from KiCad again and update `obj` in place."""
    if not is_board(obj):
        raise KiCadReloadError("'{}' is not a KiCad board object.".format(getattr(obj, "Label", obj)))
    cli = cli or find_cli()
    if not cli:
        raise KiCadReloadError("kicad-cli was not found. KiCad 7 or newer needs to be installed.")
    board_file = resolve_board_file(obj)
    doc = obj.Document
    work_dir = tempfile.mkdtemp(prefix="kicadreload_")
    step_file = os.path.join(work_dir, "board.step")
    try:
        try:
            kicad_cli.export_step(cli, board_file, step_file, _flags_for(obj))
        except kicad_cli.KiCadCliError as err:
            raise KiCadReloadError(str(err))
        doc.openTransaction("Reload KiCad Board")
        try:
            if obj.BoardMode == MODE_COMPONENTS:
                _update_components(obj, step_file)
            else:
                _update_merged(obj, step_file)
            _remember_board_file(obj, board_file)
            obj.LastReload = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            doc.commitTransaction()
        except Exception:
            doc.abortTransaction()
            raise
        doc.recompute()
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
    return obj


def import_board(doc, board_file, options=None, cli=None):
    """Create a new board object in `doc` from a .kicad_pcb file."""
    options = dict(default_options(), **(options or {}))
    board_file = os.path.abspath(board_file)
    if not os.path.isfile(board_file):
        raise KiCadReloadError("Board file not found:\n{}".format(board_file))
    mode = options.get("Mode", MODE_MERGED)
    label = os.path.splitext(os.path.basename(board_file))[0]
    kind = "App::Part" if mode == MODE_COMPONENTS else "Part::Feature"
    obj = doc.addObject(kind, "Board")
    try:
        obj.Label = label
        _add_properties(obj, mode)
        _apply_options(obj, options)
        obj.BoardFile = board_file
        reload_board(obj, cli)
    except Exception:
        doc.removeObject(obj.Name)
        raise
    return obj
