# KiCad Reload: GUI setup. FreeCAD runs this file once at startup.


def _kicad_reload_setup():
    import FreeCAD

    try:
        from kicad_reload import commands

        commands.register()
        commands.ensure_toolbar()
    except Exception as err:  # never block FreeCAD from starting
        FreeCAD.Console.PrintError("KiCad Reload could not start: {}\n".format(err))


_kicad_reload_setup()
del _kicad_reload_setup
