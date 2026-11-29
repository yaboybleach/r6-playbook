"""Running programs by name, from the system's process list (a Toolhelp snapshot).

This only reads the list Windows keeps of running programs (name, id, parent id), the same
list Task Manager shows. It never opens the game's process, so nothing here touches the game.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
from dataclasses import dataclass

GAME_EXES = ["RainbowSix.exe", "RainbowSix_Vulkan.exe", "RainbowSix_DX11.exe"]   # r6playbook record --game-exe adds more
DISCORD_EXES = ("Discord.exe", "DiscordPTB.exe", "DiscordCanary.exe")

TH32CS_SNAPPROCESS = 0x2


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ProcessID", w.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", w.DWORD), ("cntThreads", w.DWORD),
                ("th32ParentProcessID", w.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", w.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


@dataclass(frozen=True)
class Proc:
    pid: int
    ppid: int
    name: str


def processes() -> list[Proc]:
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = w.HANDLE
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == w.HANDLE(-1).value:
        return []
    out = []
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out.append(Proc(e.th32ProcessID, e.th32ParentProcessID, e.szExeFile))
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return out


def find_root(names, procs: list[Proc] | None = None) -> Proc | None:
    """The top process of a program (one whose parent isn't the same program): its audio
    capture then includes the helper processes it starts (Discord plays voice from a child)."""
    procs = processes() if procs is None else procs
    lower = {n.lower() for n in names}
    mine = [p for p in procs if p.name.lower() in lower]
    pids = {p.pid for p in mine}
    roots = [p for p in mine if p.ppid not in pids]
    return min(roots, key=lambda p: p.pid) if roots else None


def game(procs=None) -> Proc | None:
    return find_root(GAME_EXES, procs)


def discord(procs=None) -> Proc | None:
    return find_root(DISCORD_EXES, procs)
