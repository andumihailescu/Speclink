import sys

from app.gui import main


if __name__ == "__main__":
    if sys.platform == "win32":
        from ctypes import windll

        windll.shell32.SetCurrentProcessExplicitAppUserModelID("TT02ULTRA.SpecLink")
    main()
