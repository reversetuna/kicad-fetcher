# kifetch: GUI setup. FreeCAD runs this file once at startup.


def _kifetch_setup():
    import FreeCAD

    try:
        from kifetch import commands

        commands.register()
        commands.ensure_toolbar()
    except Exception as err:  # never block FreeCAD from starting
        FreeCAD.Console.PrintError("kifetch could not start: {}\n".format(err))


_kifetch_setup()
del _kifetch_setup
