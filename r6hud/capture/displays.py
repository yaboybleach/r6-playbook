"""Which DXGI output (ddagrab's output_idx) is which monitor: desktop rectangles from DXGI.

Desktop Duplication (ffmpeg's ddagrab) numbers the outputs of the default graphics adapter,
which isn't the order Windows shows monitors in. This asks DXGI directly (plain ctypes, no
extra packages). Nothing here touches the game.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import uuid
from dataclasses import dataclass


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def of(cls, text: str) -> "GUID":
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


class DXGI_OUTPUT_DESC(ctypes.Structure):
    _fields_ = [("DeviceName", ctypes.c_wchar * 32), ("DesktopCoordinates", w.RECT),
                ("AttachedToDesktop", w.BOOL), ("Rotation", ctypes.c_int), ("Monitor", w.HMONITOR)]


class DXGI_ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [("Description", ctypes.c_wchar * 128), ("VendorId", w.UINT), ("DeviceId", w.UINT),
                ("SubSysId", w.UINT), ("Revision", w.UINT), ("DedicatedVideoMemory", ctypes.c_size_t),
                ("DedicatedSystemMemory", ctypes.c_size_t), ("SharedSystemMemory", ctypes.c_size_t),
                ("AdapterLuid", ctypes.c_int64), ("Flags", w.UINT)]


IID_IDXGIFactory1 = "770aae78-f26f-4dba-a829-253c83d1b387"


def _call(obj, index: int, *argtypes, restype=ctypes.HRESULT):
    """A COM method by its slot in the vtable."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])


def _release(obj):
    _call(obj, 2, restype=ctypes.c_ulong)(obj)


@dataclass
class Output:
    index: int          # ddagrab output_idx
    adapter: str
    name: str
    left: int
    top: int
    right: int
    bottom: int

    @property
    def primary(self) -> bool:
        return self.left == 0 and self.top == 0

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom


def outputs() -> list[Output]:
    """The outputs of the default adapter (adapter 0), in ddagrab's numbering."""
    factory = ctypes.c_void_p()
    ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(GUID.of(IID_IDXGIFactory1)), ctypes.byref(factory))
    out = []
    try:
        adapter = ctypes.c_void_p()
        # IDXGIFactory1::EnumAdapters1 is slot 12
        if _call(factory, 12, w.UINT, ctypes.POINTER(ctypes.c_void_p))(factory, 0, ctypes.byref(adapter)) != 0:
            return out
        desc = DXGI_ADAPTER_DESC1()
        _call(adapter, 10, ctypes.POINTER(DXGI_ADAPTER_DESC1))(adapter, ctypes.byref(desc))   # GetDesc1
        i = 0
        while True:
            o = ctypes.c_void_p()
            try:
                # IDXGIAdapter::EnumOutputs is slot 7
                _call(adapter, 7, w.UINT, ctypes.POINTER(ctypes.c_void_p))(adapter, i, ctypes.byref(o))
            except OSError:
                break                          # DXGI_ERROR_NOT_FOUND: no more outputs
            od = DXGI_OUTPUT_DESC()
            _call(o, 7, ctypes.POINTER(DXGI_OUTPUT_DESC))(o, ctypes.byref(od))                # GetDesc
            r = od.DesktopCoordinates
            out.append(Output(i, desc.Description, od.DeviceName, r.left, r.top, r.right, r.bottom))
            _release(o)
            i += 1
        _release(adapter)
    finally:
        _release(factory)
    return out


def output_for(monitor: int | None = None, point: tuple[int, int] | None = None) -> Output:
    """The output to record: the one holding `point` (e.g. the game window's centre), else
    monitor number `monitor` (1 = main, then left to right), else the main monitor."""
    outs = [o for o in outputs()]
    if not outs:
        raise RuntimeError("no monitor found on the main graphics card")
    if point is not None:
        for o in outs:
            if o.contains(*point):
                return o
    if monitor is not None:
        ordered = sorted(outs, key=lambda o: (not o.primary, o.left, o.top))
        return ordered[max(0, min(len(ordered) - 1, monitor - 1))]
    return next((o for o in outs if o.primary), outs[0])


def window_centre(pid: int) -> tuple[int, int] | None:
    """Centre of the biggest visible window a program has, from Windows' window list (the
    window's position only; the program itself isn't opened)."""
    user32 = ctypes.windll.user32
    best = [0, None]

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd, _):
        owner = w.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            r = w.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            area = max(0, r.right - r.left) * max(0, r.bottom - r.top)
            if area > best[0]:
                best[0], best[1] = area, ((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        return True

    user32.EnumWindows(each, 0)
    return best[1] if best[0] >= 640 * 360 else None
