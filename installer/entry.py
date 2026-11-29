"""PyInstaller entry point."""
import sys

from titan_desktop.__main__ import main

if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
