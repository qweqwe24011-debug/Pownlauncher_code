"""Возврат фокуса окну игры после закрытия оверлея."""
from __future__ import annotations

import os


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


def _focus_x11(pid: int) -> bool:
    try:
        from Xlib import X, display
    except Exception:
        return False
    d = None
    try:
        d = display.Display()
        root = d.screen().root
        pid_atom = d.intern_atom("_NET_WM_PID")

        def find(win, depth=0):
            if depth > 5:
                return None
            try:
                prop = win.get_full_property(pid_atom, X.AnyPropertyType)
                if prop and prop.value and int(prop.value[0]) == pid:
                    return win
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
        try:
            win.map()  # запрос на восстановление, если игра свернулась
        except Exception:
            pass
        try:
            # Mutter/GNOME и другие WM слушают _NET_ACTIVE_WINDOW,
            # простого XMapWindow для свёрнутого окна недостаточно.
            from Xlib import protocol
            ev = protocol.event.ClientMessage(
                window=win,
                client_type=d.intern_atom("_NET_ACTIVE_WINDOW"),
                data=(32, [1, X.CurrentTime, 0, 0, 0]))
            root.send_event(ev, event_mask=(X.SubstructureRedirectMask
                                            | X.SubstructureNotifyMask))
        except Exception:
            pass
        try:
            win.configure(stack_mode=X.Above)
            d.set_input_focus(win, X.RevertToParent, X.CurrentTime)
        except Exception:
            pass
        d.flush()
        return True
    except Exception:
        return False
    finally:
        if d is not None:
            try:
                d.close()
            except Exception:
                pass
