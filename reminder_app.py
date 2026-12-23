"""Starts Reminder Splitter. The app itself is in the splitter folder; see DEVELOPER.md."""
import multiprocessing
import os
import sys

if sys.stderr is None:  # the installed app has no console, and some libraries insist on writing to one
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")

if __name__ == "__main__":
    multiprocessing.freeze_support()  # the page readers are started from this same program
    from splitter.desktop import main

    code = main()
    os._exit(code)  # everything is saved and cleaned up by now; don't wait for a self-test that is still running
