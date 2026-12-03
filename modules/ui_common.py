# -*- coding: utf-8 -*-
"""各窗口共用的屏幕适配、居中定位与控件样式。"""
import os


def window_geometry(size, work_area, parent_rect=None, margin=32):
    """返回客户区宽高与绝对坐标；限制在工作区内，兼容负坐标副屏。"""
    left, top, right, bottom = work_area
    margin = min(margin, max(0, (right - left - 1) // 2),
                 max(0, (bottom - top - 1) // 2))
    width = max(1, min(size[0], right - left - 2 * margin))
    height = max(1, min(size[1], bottom - top - 2 * margin))
    anchor = parent_rect or work_area
    x = (anchor[0] + anchor[2] - width) // 2
    y = (anchor[1] + anchor[3] - height) // 2
    x = max(left + margin, min(x, right - margin - width))
    y = max(top + margin, min(y, bottom - margin - height))
    return width, height, x, y


def get_work_area(window, parent=None):
    """Windows 优先取父窗口所在显示器的工作区；独立窗口跟随鼠标所在屏幕。"""
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes

        class MonitorInfo(ctypes.Structure):
            _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT),
                        ('rcWork', wintypes.RECT), ('dwFlags', wintypes.DWORD)]

        try:
            user32 = ctypes.windll.user32
            user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
            user32.MonitorFromWindow.restype = wintypes.HANDLE
            user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            user32.MonitorFromPoint.restype = wintypes.HANDLE
            user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
            user32.GetMonitorInfoW.restype = wintypes.BOOL
            if parent is not None and parent.winfo_viewable():
                monitor = user32.MonitorFromWindow(parent.winfo_id(), 2)
            else:
                monitor = user32.MonitorFromPoint(wintypes.POINT(*window.winfo_pointerxy()), 2)
            info = MonitorInfo()
            info.cbSize = ctypes.sizeof(info)
            if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                r = info.rcWork
                return r.left, r.top, r.right, r.bottom
        except (AttributeError, OSError, ValueError):
            pass
    return (0, 0, window.winfo_screenwidth(), window.winfo_screenheight())


def place_window(window, parent=None, size=None, min_size=(640, 480)):
    """布局完成后一次定位并显示；最小尺寸也不能超过当前屏幕工作区。"""
    window.update_idletasks()
    parent_rect = None
    if parent is not None and parent.winfo_viewable():
        x, y = parent.winfo_rootx(), parent.winfo_rooty()
        parent_rect = (x, y, x + parent.winfo_width(), y + parent.winfo_height())
    desired = size or (window.winfo_reqwidth(), window.winfo_reqheight())
    width, height, x, y = window_geometry(desired, get_work_area(window, parent), parent_rect)
    window.minsize(min(min_size[0], width), min(min_size[1], height))
    # 前导加号表示绝对坐标，副屏负坐标要保留为 +-100，而不是距右边缘 100。
    window.geometry(f'{width}x{height}+{x}+{y}')
    window.deiconify()
    return width, height, x, y


def apply_theme(window):
    """独立启动可用系统主题，共用主窗口的子窗口只配置自己的样式。"""
    from tkinter import Tk, ttk

    style = ttk.Style(window)
    if isinstance(window, Tk) and 'vista' in style.theme_names() and style.theme_use() != 'vista':
        style.theme_use('vista')
    style.configure('PW.Primary.TButton', padding=(14, 7))
    style.configure('PW.Secondary.TButton', padding=(10, 6))
    style.configure('PW.Treeview', rowheight=28)
    style.configure('PW.Treeview.Heading', padding=(6, 6))
    style.configure('PW.Muted.TLabel', foreground='#596b80')
    return style
