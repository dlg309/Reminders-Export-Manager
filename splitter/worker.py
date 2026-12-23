"""Runs in the background processes that read pages."""
import ctypes
import multiprocessing
import os
import threading

import split_pledges as engine

from .saving import page_print


def start():
    """Stay out of the way of other programs, and never outlive the app even if it is killed."""
    parent = multiprocessing.parent_process()
    if parent:
        threading.Thread(target=lambda: (parent.join(), os._exit(0)), daemon=True).start()
    below_normal = 0x00004000
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), below_normal)
    try:
        import onnxruntime

        onnxruntime.disable_telemetry_events()
    except (ImportError, AttributeError):
        pass


def read(path, page):
    """Everything the app needs to know about one page. A bad page is reported, never dropped."""
    try:
        result = engine.read_page(page, path)
        result["content"] = page_print(engine.open_pdf(path)[page])
        return result
    except Exception as e:
        return failed(f"This page could not be read ({type(e).__name__})")


def failed(message):
    return {**engine.empty_result("Not read", error=message), "content": None}
