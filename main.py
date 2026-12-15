"""Start Violet Launcher:  python main.py"""
import sys

if sys.version_info < (3, 9):
    sys.exit("Violet Launcher needs Python 3.9 or newer.")

from craftlaunch.gui import main

if __name__ == "__main__":
    main()
