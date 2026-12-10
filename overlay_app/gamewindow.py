"""Возврат фокуса окну игры после закрытия оверлея."""
from __future__ import annotations

import os
import time


def focus_game_window(pid: int) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        return _focus_windows(pid)
    return _focus_x11(pid)


def _focus_windows(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_proc(hwnd, _lparam):
        wpid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value == pid and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
            return False
        return True

    try:
        user32.EnumWindows(enum_proc, 0)
        if not found:
            return False
        hwnd = found[0]
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _server_timestamp(d, root) -> int:
    """Свежий timestamp X-сервера (нужен для _NET_ACTIVE_WINDOW)."""
    from Xlib import X, Xatom
    try:
        root.change_attributes(event_mask=X.PropertyChangeMask)
        atom = d.intern_atom("_POWNLAUNCHER_TS")
        root.change_property(atom, Xatom.STRING, 8, b"1")
        d.flush()
        deadline = time.time() + 1.0
        while time.time() < deadline:
            if d.pending_events():
                ev = d.next_event()
                if ev.type == X.PropertyNotify and getattr(ev, "atom", None) == atom:
                    return ev.time
            time.sleep(0.01)
    except Exception:
        pass
    from Xlib import X
    return X.CurrentTime


def _focus_x11(pid: int) -> bool:
    try:
        from Xlib import X, display, protocol
    except Exception:
        return False
    d = None
    try:
        d = display.Display()
        root = d.screen().root
        pid_atom = d.intern_atom("_NET_WM_PID")
        wm_state = d.intern_atom("WM_STATE")

        def find(win, depth=0):
            if depth > 6:
                return None
            try:
                prop = win.get_full_property(pid_atom, X.AnyPropertyType)
                if prop and prop.value and int(prop.value[0]) == pid:
                    # Клиентское окно WM-a - то, у которого есть WM_STATE.
                    if win.get_full_property(wm_state, X.AnyPropertyType) is not None:
                        return win
                    for child in win.query_tree().children:
                        if child.get_full_property(wm_state,
                                                   X.AnyPropertyType) is not None:
                            return child
            except Exception:
                pass
            try:
                for child in win.query_tree().children:
                    hit = find(child, depth + 1)
                    if hit is not None:
                        return hit
            except Exception:
                pass
            return None

        win = find(root)
        if win is None:
            return False
        ts = _server_timestamp(d, root)
        try:
            ev = protocol.event.ClientMessage(
                window=win,
                client_type=d.intern_atom("_NET_ACTIVE_WINDOW"),
                data=(32, [1, ts, 0, 0, 0]))
            root.send_event(ev, event_mask=(X.SubstructureRedirectMask
                                            | X.SubstructureNotifyMask))
            d.flush()
        except Exception:
            return False
        return True
    except Exception:
        return False
    finally:
        if d is not None:
            try:
                d.close()
            except Exception:
                pass
