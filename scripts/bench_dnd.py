"""Drag and drop of files from Explorer onto a Tk window (Windows only, no extra packages).

Subclasses the window procedure of the Tk window, accepts WM_DROPFILES, and passes the dropped
paths to a callback on the Tk thread. On other platforms enable() does nothing and returns False.
"""

from __future__ import annotations

import os
import sys

WM_DROPFILES = 0x0233
GWLP_WNDPROC = -4

_hooks = {}  # hwnd -> (new proc, old proc); kept alive for the life of the window


def enable(widget, callback):
    """Call callback(list_of_paths) when files are dropped on widget's window. Returns True when active."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return False
    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
    set_long.restype = ctypes.c_void_p
    set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    user32.CallWindowProcW.restype = LRESULT
    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    shell32.DragQueryFileW.restype = wintypes.UINT
    shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    shell32.DragFinish.argtypes = [wintypes.HANDLE]
    shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
    widget.update_idletasks()
    hwnd = widget.winfo_id()
    if hwnd in _hooks:
        return True

    def window_proc(handle, message, wparam, lparam):
        if message == WM_DROPFILES:
            drop = wintypes.HANDLE(wparam)
            count = shell32.DragQueryFileW(drop, 0xFFFFFFFF, None, 0)
            paths = []
            for index in range(count):
                length = shell32.DragQueryFileW(drop, index, None, 0)
                buffer = ctypes.create_unicode_buffer(length + 1)
                shell32.DragQueryFileW(drop, index, buffer, length + 1)
                paths.append(os.path.normpath(buffer.value))
            shell32.DragFinish(drop)
            # Leave the window procedure before touching Tk.
            widget.after(0, lambda: callback(paths))
            return 0
        return user32.CallWindowProcW(_hooks[hwnd][1], handle, message, wparam, lparam)

    proc = WNDPROC(window_proc)
    old = set_long(hwnd, GWLP_WNDPROC, ctypes.cast(proc, ctypes.c_void_p))
    if not old:
        return False
    _hooks[hwnd] = (proc, old)
    shell32.DragAcceptFiles(hwnd, True)
    return True
