"""Audio capture with Windows' own audio system (WASAPI), plain ctypes, no extra packages.

- ProcessCapture: one program's sound (and its child processes'), through Windows' process
  loopback (Windows 10 2004 or later). Windows' audio engine hands over what the program
  plays; the program itself isn't opened or touched, so it's safe next to anti-cheat.
- DeviceCapture: a microphone (the default one, or one picked by name).

Both deliver 48 kHz stereo 16-bit packets with the time Windows stamped on them (QPC, in
100 ns units, the same clock as time.perf_counter), so tracks can be lined up afterwards.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import threading
import time
import uuid

RATE, CHANNELS, BITS = 48000, 2, 16
BLOCK = CHANNELS * BITS // 8

CLSCTX_ALL = 23
COINIT_MULTITHREADED = 0
AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_STREAMFLAGS_EVENTCALLBACK = 0x00040000
AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY = 0x08000000
AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM = 0x80000000
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR = 0x4
VT_BLOB = 65
E_NOINTERFACE = 0x80004002
DEVICE_STATE_ACTIVE = 0x1
E_CAPTURE, E_CONSOLE = 1, 0


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def of(cls, text: str) -> "GUID":
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)

    def __eq__(self, other):
        return bytes(self) == bytes(other)


IID_IUnknown = GUID.of("00000000-0000-0000-C000-000000000046")
IID_IAgileObject = GUID.of("94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90")
IID_Handler = GUID.of("41D949AB-9862-444A-80F6-C261334DA5EB")
IID_IAudioClient = GUID.of("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2")
IID_IAudioCaptureClient = GUID.of("C8ADBD64-E71E-48a0-A4DE-185C395CD317")
CLSID_MMDeviceEnumerator = GUID.of("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = GUID.of("A95664D2-9614-4F35-A746-DE8DB63617E6")
PKEY_FriendlyName = (GUID.of("a45c254e-df1c-4efd-8020-67d146a850e0"), 14)


class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("wFormatTag", w.WORD), ("nChannels", w.WORD), ("nSamplesPerSec", w.DWORD),
                ("nAvgBytesPerSec", w.DWORD), ("nBlockAlign", w.WORD), ("wBitsPerSample", w.WORD),
                ("cbSize", w.WORD)]


def pcm_format() -> WAVEFORMATEX:
    return WAVEFORMATEX(1, CHANNELS, RATE, RATE * BLOCK, BLOCK, BITS, 0)


class BLOB(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("pBlobData", ctypes.c_void_p)]


class _PVU(ctypes.Union):
    _fields_ = [("blob", BLOB), ("pwszVal", ctypes.c_wchar_p), ("raw", ctypes.c_ubyte * 16)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                ("r3", ctypes.c_ushort), ("u", _PVU)]


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", w.DWORD)]


class LOOPBACK_PARAMS(ctypes.Structure):
    _fields_ = [("TargetProcessId", w.DWORD), ("ProcessLoopbackMode", ctypes.c_int)]


class ACTIVATION_PARAMS(ctypes.Structure):
    _fields_ = [("ActivationType", ctypes.c_int), ("ProcessLoopbackParams", LOOPBACK_PARAMS)]


ACTIVATION_TYPE_PROCESS_LOOPBACK = 1
LOOPBACK_MODE_INCLUDE_TREE = 0

_ole = ctypes.OleDLL("ole32")
_k32 = ctypes.windll.kernel32
_k32.CreateEventW.restype = w.HANDLE
_k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]


def com_init():
    """This thread joins the multithreaded COM apartment (needed once per capture thread)."""
    try:
        _ole.CoInitializeEx(None, COINIT_MULTITHREADED)
    except OSError:
        pass                                   # already initialised in another mode: fine


def _m(obj, index: int, *argtypes, restype=ctypes.HRESULT):
    """A COM method by its slot in the vtable, bound to obj."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])
    return lambda *a: fn(obj, *a)


def _release(obj):
    if obj:
        _m(obj, 2, restype=ctypes.c_ulong)()


def _qi(obj, iid: GUID) -> ctypes.c_void_p:
    out = ctypes.c_void_p()
    _m(obj, 0, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))(ctypes.byref(iid), ctypes.byref(out))
    return out


# --- the completion handler ActivateAudioInterfaceAsync calls back (a tiny COM object) -----

_QI = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))
_REF = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
_DONE = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.c_void_p)


class _VTBL(ctypes.Structure):
    _fields_ = [("QueryInterface", _QI), ("AddRef", _REF), ("Release", _REF), ("ActivateCompleted", _DONE)]


class _HandlerObj(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(_VTBL))]


class _Handler:
    def __init__(self):
        self.done = threading.Event()
        self.result = None
        self.client = ctypes.c_void_p()

        def qi(this, riid, ppv):
            if riid.contents in (IID_IUnknown, IID_IAgileObject, IID_Handler):
                ppv[0] = this
                return 0
            ppv[0] = None
            return ctypes.c_long(E_NOINTERFACE - (1 << 32)).value

        def completed(this, op):
            hr, unk = ctypes.HRESULT(), ctypes.c_void_p()
            try:
                # IActivateAudioInterfaceAsyncOperation::GetActivateResult (slot 3)
                _m(op, 3, ctypes.POINTER(ctypes.HRESULT), ctypes.POINTER(ctypes.c_void_p))(
                    ctypes.byref(hr), ctypes.byref(unk))
                self.result = hr.value
                self.client = unk
            except OSError as e:
                self.result = e.winerror if hasattr(e, "winerror") else -1
            self.done.set()
            return 0

        self._fns = (_QI(qi), _REF(lambda this: 1), _REF(lambda this: 1), _DONE(completed))
        self._vtbl = _VTBL(*self._fns)
        self.obj = _HandlerObj(ctypes.pointer(self._vtbl))


def _process_client(pid: int) -> ctypes.c_void_p:
    """An IAudioClient for one process's sound (and its children's)."""
    params = ACTIVATION_PARAMS(ACTIVATION_TYPE_PROCESS_LOOPBACK, LOOPBACK_PARAMS(pid, LOOPBACK_MODE_INCLUDE_TREE))
    pv = PROPVARIANT()
    pv.vt = VT_BLOB
    pv.u.blob.cbSize = ctypes.sizeof(params)
    pv.u.blob.pBlobData = ctypes.addressof(params)
    h = _Handler()
    op = ctypes.c_void_p()
    ctypes.OleDLL("Mmdevapi").ActivateAudioInterfaceAsync(
        ctypes.c_wchar_p("VAD\\Process_Loopback"), ctypes.byref(IID_IAudioClient), ctypes.byref(pv),
        ctypes.byref(h.obj), ctypes.byref(op))
    if not h.done.wait(5):
        raise TimeoutError("Windows didn't answer the process audio request")
    _release(op)
    if h.result != 0 or not h.client:
        raise OSError(f"process audio capture refused (HRESULT {h.result & 0xFFFFFFFF:#x})")
    client = _qi(h.client, IID_IAudioClient)
    _release(h.client)
    return client


def _enumerator() -> ctypes.c_void_p:
    e = ctypes.c_void_p()
    _ole.CoCreateInstance(ctypes.byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
                          ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(e))
    return e


def _name(dev) -> str:
    store = ctypes.c_void_p()
    _m(dev, 4, w.DWORD, ctypes.POINTER(ctypes.c_void_p))(0, ctypes.byref(store))    # OpenPropertyStore(READ)
    key = PROPERTYKEY(*PKEY_FriendlyName)
    pv = PROPVARIANT()
    _m(store, 5, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))(ctypes.byref(key), ctypes.byref(pv))
    name = pv.u.pwszVal or "?"
    _ole.PropVariantClear(ctypes.byref(pv))
    _release(store)
    return name


def microphones() -> list[tuple[str, bool]]:
    """(name, is the default) for every active recording device."""
    com_init()
    e = _enumerator()
    out = []
    try:
        default = ctypes.c_void_p()
        default_id = None
        try:
            _m(e, 4, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(E_CAPTURE, E_CONSOLE, ctypes.byref(default))
            default_id = _name(default)
            _release(default)
        except OSError:
            pass
        coll = ctypes.c_void_p()
        _m(e, 3, ctypes.c_int, w.DWORD, ctypes.POINTER(ctypes.c_void_p))(E_CAPTURE, DEVICE_STATE_ACTIVE, ctypes.byref(coll))
        n = w.UINT()
        _m(coll, 3, ctypes.POINTER(w.UINT))(ctypes.byref(n))
        for i in range(n.value):
            dev = ctypes.c_void_p()
            _m(coll, 4, w.UINT, ctypes.POINTER(ctypes.c_void_p))(i, ctypes.byref(dev))
            nm = _name(dev)
            out.append((nm, nm == default_id))
            _release(dev)
        _release(coll)
    finally:
        _release(e)
    return out


def _device_client(match: str | None) -> tuple[ctypes.c_void_p, str]:
    """An IAudioClient for a microphone: the first whose name contains `match`, else the default."""
    e = _enumerator()
    dev = ctypes.c_void_p()
    try:
        if match:
            coll = ctypes.c_void_p()
            _m(e, 3, ctypes.c_int, w.DWORD, ctypes.POINTER(ctypes.c_void_p))(E_CAPTURE, DEVICE_STATE_ACTIVE, ctypes.byref(coll))
            n = w.UINT()
            _m(coll, 3, ctypes.POINTER(w.UINT))(ctypes.byref(n))
            for i in range(n.value):
                d = ctypes.c_void_p()
                _m(coll, 4, w.UINT, ctypes.POINTER(ctypes.c_void_p))(i, ctypes.byref(d))
                if match.lower() in _name(d).lower():
                    dev = d
                    break
                _release(d)
            _release(coll)
            if not dev:
                raise OSError(f"no recording device named like '{match}'")
        else:
            _m(e, 4, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(E_CAPTURE, E_CONSOLE, ctypes.byref(dev))
        name = _name(dev)
        client = ctypes.c_void_p()
        _m(dev, 3, ctypes.POINTER(GUID), w.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
            ctypes.byref(IID_IAudioClient), CLSCTX_ALL, None, ctypes.byref(client))
        return client, name
    finally:
        _release(dev)
        _release(e)


class _Capture:
    """Pull packets from an initialised IAudioClient on a thread: on_packet(bytes, qpc_100ns,
    silent) for each. on_error(exc) when the stream dies (the program closed, the mic was
    unplugged)."""

    flags = AUDCLNT_STREAMFLAGS_EVENTCALLBACK | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY

    def __init__(self, on_packet, on_error=None):
        self.on_packet, self.on_error = on_packet, on_error
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._err = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.label = ""

    def _client(self) -> ctypes.c_void_p:
        raise NotImplementedError

    def start(self, timeout=10.0):
        self.thread.start()
        self._ready.wait(timeout)
        if self._err:
            raise self._err
        return self

    def stop(self):
        self._stop.set()
        self.thread.join(3)

    @property
    def alive(self) -> bool:
        return self.thread.is_alive() and not self._stop.is_set()

    def _run(self):
        com_init()
        client = cap = None
        event = _k32.CreateEventW(None, False, False, None)
        try:
            client = self._client()
            fmt = pcm_format()
            _m(client, 3, ctypes.c_int, w.DWORD, ctypes.c_int64, ctypes.c_int64, ctypes.POINTER(WAVEFORMATEX),
               ctypes.c_void_p)(AUDCLNT_SHAREMODE_SHARED, self.flags, 2_000_000, 0, ctypes.byref(fmt), None)
            _m(client, 13, w.HANDLE)(event)                                         # SetEventHandle
            cap = ctypes.c_void_p()
            _m(client, 14, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))(
                ctypes.byref(IID_IAudioCaptureClient), ctypes.byref(cap))            # GetService
            get = _m(cap, 3, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(w.UINT), ctypes.POINTER(w.DWORD),
                     ctypes.POINTER(ctypes.c_uint64), ctypes.POINTER(ctypes.c_uint64))
            rel = _m(cap, 4, w.UINT)
            nxt = _m(cap, 5, ctypes.POINTER(w.UINT))
            _m(client, 10)()                                                        # Start
        except Exception as e:      # noqa: BLE001 (handed to start())
            self._err = e
            self._ready.set()
            _release(cap)
            _release(client)
            return
        self._ready.set()
        data, frames, fl, dev, qpc, n = (ctypes.c_void_p(), w.UINT(), w.DWORD(), ctypes.c_uint64(),
                                         ctypes.c_uint64(), w.UINT())
        try:
            while not self._stop.is_set():
                _k32.WaitForSingleObject(event, 100)
                while True:
                    nxt(ctypes.byref(n))
                    if n.value == 0:
                        break
                    get(ctypes.byref(data), ctypes.byref(frames), ctypes.byref(fl), ctypes.byref(dev), ctypes.byref(qpc))
                    k = frames.value
                    silent = bool(fl.value & AUDCLNT_BUFFERFLAGS_SILENT) or not data.value
                    buf = b"" if silent else ctypes.string_at(data.value, k * BLOCK)
                    stamp = None if fl.value & AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR or not qpc.value else qpc.value
                    rel(k)
                    self.on_packet(buf if not silent else bytes(k * BLOCK), stamp, silent)
        except Exception as e:      # noqa: BLE001
            if self.on_error and not self._stop.is_set():
                self.on_error(e)
        finally:
            try:
                _m(client, 11)()                                                    # Stop
            except OSError:
                pass
            _release(cap)
            _release(client)
            _k32.CloseHandle(event)


class ProcessCapture(_Capture):
    """A program's own sound and its children's (Windows process loopback)."""
    flags = AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_EVENTCALLBACK | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM

    def __init__(self, pid: int, on_packet, on_error=None):
        super().__init__(on_packet, on_error)
        self.pid = pid
        self.label = f"process {pid}"

    def _client(self):
        return _process_client(self.pid)


class DeviceCapture(_Capture):
    """A microphone: the default recording device, or the first named like `match`."""

    def __init__(self, match: str | None, on_packet, on_error=None):
        super().__init__(on_packet, on_error)
        self.match = match

    def _client(self):
        client, self.label = _device_client(self.match)
        return client


def qpc_now_100ns() -> int:
    """Now, on the clock audio packets are stamped with."""
    return time.perf_counter_ns() // 100
