# KiCad Reload

A FreeCAD addon that imports a KiCad board with its colors, and reloads it from the `.kicad_pcb` file with one click.

The board object remembers which file it came from. When the board changes in KiCad, click Reload KiCad Board. The object keeps its name, its label, and its placement, so there is nothing to delete, import again, or move back into position.

## Requirements

- FreeCAD 1.0 or newer
- KiCad 7 or newer. The addon uses `kicad-cli`, which is installed with KiCad.

Tested with FreeCAD 26.3 and KiCad 10.0.9.

## Install

In FreeCAD, open Edit > Preferences > Addon Manager, and add a custom repository:

- Repository URL: `https://github.com/reversetuna/kicad-fetcher`
- Branch: `main`

Then open Tools > Addon Manager, install KiCad Reload, and restart FreeCAD.

To install by hand instead, clone this repository into the `Mod` folder inside the FreeCAD user data folder, and restart FreeCAD. The Python console in FreeCAD prints the user data folder when you run `FreeCAD.getUserAppDataDir()`.

## Use

The addon adds a KiCad Reload toolbar with two buttons. The toolbar is shown in every workbench.

**Import KiCad Board** asks for a `.kicad_pcb` file, then shows the import options. The options are remembered for the next import.

**Reload KiCad Board** exports the board from KiCad again and updates the object in place.

- With one or more boards selected, only those boards are reloaded.
- With nothing selected, every board in the document is reloaded.
- Save the board in KiCad first. The reload reads the file on disk.
- A reload is one undo step.

## Import Options

| Option | What it does |
|---|---|
| Keep each component as a separate object | Off: the board is one object. On: the board is a container with one object per component |
| Substitute STEP models for VRML models | Uses the STEP model with the same name when a footprint only lists a VRML model |
| Board only, no components | Leaves out component models |
| Skip components marked Do Not Populate | |
| Skip components with an unspecified footprint type | |
| Include tracks and vias, pads, copper zones, inner copper layers | Adds copper to the model, in copper color |
| Include silkscreen, soldermask | Adds these layers in their board colors |
| Origin | Board default, grid origin, or drill origin |

Options that the installed KiCad version does not have are greyed out. Older KiCad versions have fewer of them.

Copper, silkscreen, and soldermask make the export slower and the model heavier, so they are off by default.

After import, the same options are properties of the board object, in the KiCad Board group. Change one, then click Reload KiCad Board.

## One Object Or Separate Components

**One object** is the default. The whole board is a single object with a color per face. This is the most stable choice: anything that refers to the board keeps referring to the same object after a reload.

**Separate components** gives one object per component, inside a container. Components can be hidden or selected on their own. On reload the container stays the same, and the objects inside it are replaced with new ones.

In both modes, a reference to one specific face or edge of the board can end up on a different face after a reload, because FreeCAD numbers the faces again when the geometry changes.

## Moving A Project

The board object stores the path to the `.kicad_pcb` file two ways: the full path, and the path relative to the FreeCAD document. If the full path does not exist, for example on another computer, the relative path is used. Keeping the FreeCAD file and the KiCad project in the same repository is enough for this to work.

To point a board at a different file, change its Board File property and reload.

## kicad-cli Location

The addon looks for `kicad-cli` on the system path and in the standard KiCad install locations on macOS, Windows, and Linux. If it is not found, the addon asks for its location once and remembers it.

## Tests

`tests/run_in_freecad.py` imports the sample board, edits it, reloads it, and checks the result. Run it with the addon installed:

```
freecad tests/run_in_freecad.py
```

## License

MIT
