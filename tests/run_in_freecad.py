"""End to end test. Run it inside the FreeCAD GUI with the addon installed:

    freecad tests/run_in_freecad.py

It needs kicad-cli. The result is written to the file named by the
KIFETCH_TEST_LOG environment variable (default: kifetch_test.log in
the temp folder), and FreeCAD exits with code 0 on success.
"""

import os
import shutil
import tempfile
import traceback

import FreeCAD
import FreeCADGui

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.environ.get("KIFETCH_TEST_LOG", os.path.join(tempfile.gettempdir(), "kifetch_test.log"))
SHOT = os.environ.get("KIFETCH_TEST_IMAGE", "")
lines = []
if os.path.exists(LOG):
    os.remove(LOG)


def log(text):
    lines.append(str(text))
    with open(LOG, "a") as handle:
        handle.write(str(text) + "\n")


def check(condition, text):
    log(("ok    " if condition else "FAIL  ") + text)
    if not condition:
        raise AssertionError(text)


def face_colors(obj):
    view = obj.ViewObject
    if hasattr(view, "ShapeAppearance"):
        return [tuple(round(c, 2) for c in m.DiffuseColor[:3]) for m in view.ShapeAppearance]
    return [tuple(round(c, 2) for c in color[:3]) for color in view.DiffuseColor]


def has_color(colors, rgb):
    return any(all(abs(a - b) < 0.03 for a, b in zip(color, rgb)) for color in colors)


def run():
    from kifetch import board, commands
    from PySide import QtWidgets

    def fail_instead_of_dialog(title, err):
        raise AssertionError("{}: {}".format(title, err))

    commands._show_error = fail_instead_of_dialog

    work = tempfile.mkdtemp(prefix="kifetch_test_")
    shutil.copytree(os.path.join(HERE, "sample"), os.path.join(work, "pcb"))
    pcb = os.path.join(work, "pcb", "sample.kicad_pcb")
    cli = board.find_cli()
    check(bool(cli), "kicad-cli found at {}".format(cli))

    # The commands and the toolbar exist.
    registered = FreeCADGui.listCommands()
    check("Kifetch_Import" in registered and "Kifetch_Reload" in registered, "commands are registered")
    bars = [bar.windowTitle() for bar in FreeCADGui.getMainWindow().findChildren(QtWidgets.QToolBar)]
    check("KiCad Reload" not in bars, "toolbar from the old addon name is gone")
    check("kifetch" in bars, "toolbar is present in the {} workbench".format(FreeCADGui.activeWorkbench().name()))

    # The options window builds, and greys out options this KiCad does not have.
    from kifetch import kicad_cli
    dialog = commands.ImportOptionsDialog(pcb, board.default_options(), kicad_cli.supported_flags(cli) - {"--include-zones"})
    chosen = dialog.options()
    check(chosen["Mode"] == board.MODE_MERGED and chosen["SubstituteModels"] is True, "options window has the expected defaults")
    check(not dialog.boxes["IncludeZones"].isEnabled(), "unsupported options are disabled")

    doc = FreeCAD.newDocument("Machine")
    options = {"Mode": board.MODE_MERGED, "IncludeTracks": True, "IncludePads": True}
    merged = board.import_board(doc, pcb, options, cli)
    name = merged.Name
    faces_before = len(merged.Shape.Faces)
    colors = face_colors(merged)
    check(merged.TypeId == "Part::Feature", "merged board is one Part::Feature")
    check(len(colors) == faces_before, "one color per face ({} faces)".format(faces_before))
    check(has_color(colors, (0.8, 0.1, 0.1)), "red component color came through")
    check(has_color(colors, (0.1, 0.2, 0.9)), "blue component color came through")
    check(len(set(colors)) >= 4, "board and copper have their own colors ({} distinct)".format(len(set(colors))))
    check(FreeCAD.ActiveDocument is doc, "active document is unchanged after import")
    check(len(FreeCAD.listDocuments()) == 1, "no temporary document is left open")
    box_before = merged.Shape.BoundBox
    check(abs(box_before.XLength - 30) < 0.5 and abs(box_before.YLength - 20) < 0.5, "board outline is 30 x 20 mm")

    # Move the board, and make another object depend on it.
    placement = FreeCAD.Placement(FreeCAD.Vector(50, 60, 70), FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 30))
    merged.Placement = placement
    merged.Label = "Motherboard"
    link = doc.addObject("App::Link", "BoardLink")
    link.LinkedObject = merged
    doc.recompute()

    # Edit the board in "KiCad": wider outline, resistor moved.
    with open(pcb) as handle:
        text = handle.read()
    text = text.replace("(end 130 120)", "(end 145 120)").replace("(at 110 105)", "(at 112 115)")
    with open(pcb, "w") as handle:
        handle.write(text)

    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(merged)
    FreeCADGui.runCommand("Kifetch_Reload")
    merged = doc.getObject(name)
    check(merged is not None and merged.Label == "Motherboard", "same object and label after reload")
    check(merged.Placement.isSame(placement, 1e-6), "placement is kept after reload")
    check(link.LinkedObject is merged, "an object that depends on the board still points at it")
    local = merged.Shape.copy()
    local.Placement = FreeCAD.Placement()
    check(abs(local.BoundBox.XLength - 45) < 0.5, "new outline (45 mm wide) was loaded")
    colors = face_colors(merged)
    check(len(colors) == len(merged.Shape.Faces) and has_color(colors, (0.8, 0.1, 0.1)), "colors are kept after reload")
    check(FreeCAD.ActiveDocument is doc and len(FreeCAD.listDocuments()) == 1, "documents are unchanged after reload")
    doc.undo()
    doc.recompute()
    local = doc.getObject(name).Shape.copy()
    local.Placement = FreeCAD.Placement()
    check(abs(local.BoundBox.XLength - 30) < 0.5, "undo brings the previous board back")
    doc.redo()
    doc.recompute()

    # The board is still found after the project moves to another folder.
    saved = os.path.join(work, "machine.FCStd")
    doc.saveAs(saved)
    board.reload_board(merged, cli)
    check(merged.BoardFileRelative == "pcb/sample.kicad_pcb", "relative path is stored ({})".format(merged.BoardFileRelative))
    merged.BoardFile = "/somewhere/else/sample.kicad_pcb"
    board.reload_board(merged, cli)
    check(os.path.samefile(merged.BoardFile, pcb), "relative path is used when the absolute path is gone")

    # Separate components.
    parts = board.import_board(doc, pcb, {"Mode": board.MODE_COMPONENTS}, cli)
    parts_name = parts.Name
    check(parts.TypeId == "App::Part", "components board is an App::Part")
    solids = [doc.getObject(n) for n in parts.ImportedObjects]
    solids = [o for o in solids if o.isDerivedFrom("Part::Feature")]
    check(len(solids) == 3, "board body and two components are separate objects")
    child_colors = [face_colors(o)[0] for o in solids]
    check(has_color(child_colors, (0.8, 0.1, 0.1)) and has_color(child_colors, (0.1, 0.2, 0.9)), "component colors came through")
    count = len(doc.Objects)
    parts.Placement = placement
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(solids[0])
    FreeCADGui.runCommand("Kifetch_Reload")
    parts = doc.getObject(parts_name)
    check(parts is not None and parts.Placement.isSame(placement, 1e-6), "components board keeps its name and placement")
    check(len(doc.Objects) == count, "old components are replaced, not duplicated")
    check(all(doc.getObject(n) is not None for n in parts.ImportedObjects), "new components are inside the board")

    # Reload with nothing selected reloads every board.
    merged.LastReload = ""
    parts.LastReload = ""
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.runCommand("Kifetch_Reload")
    check(bool(merged.LastReload) and bool(parts.LastReload), "reload with no selection reloads all boards")

    # A missing file gives a clear error and leaves the board alone.
    faces = len(merged.Shape.Faces)
    os.rename(pcb, pcb + ".gone")
    merged.BoardFile = pcb
    try:
        board.reload_board(merged, cli)
        check(False, "missing board file raises an error")
    except board.KifetchError as err:
        check("not found" in str(err), "missing board file raises a clear error")
    check(len(merged.Shape.Faces) == faces, "board is untouched after a failed reload")
    os.rename(pcb + ".gone", pcb)

    # The document opens again with the board intact.
    doc.save()
    FreeCAD.closeDocument(doc.Name)
    doc = FreeCAD.openDocument(saved)
    merged = doc.getObject(name)
    check(board.is_board(merged) and has_color(face_colors(merged), (0.1, 0.2, 0.9)), "saved document reopens with colors")
    board.reload_board(merged, cli)
    check(True, "reload works after reopening")

    if SHOT:
        parts = doc.getObject(parts_name)
        parts.ViewObject.Visibility = False
        merged.Placement = FreeCAD.Placement()
        doc.recompute()
        view = FreeCADGui.getDocument(doc.Name).activeView()
        view.viewIsometric()
        view.fitAll()
        view.saveImage(SHOT, 1200, 800, "White")
        log("image " + SHOT)
    shutil.rmtree(work, ignore_errors=True)


code = 0
try:
    run()
    log("PASSED")
except Exception:
    log(traceback.format_exc())
    log("FAILED")
    code = 1
os._exit(code)
