"""Live Windows master volume via Core Audio (pure ctypes, no deps).

Used by the LoudnessCorrection node: its shelf gains depend on the system
volume, so the analysis volume follows the real Windows master volume.
"""

import ctypes
import math
import threading
import time
from ctypes import POINTER, byref, c_float, c_int, c_ulong, c_ushort
from ctypes import c_ubyte, c_void_p, HRESULT, WINFUNCTYPE

class GUID(ctypes.Structure):
    _fields_ = [("d1", c_ulong), ("d2", c_ushort), ("d3", c_ushort),
                ("d4", c_ubyte * 8)]

_CLSID_MMDeviceEnumerator = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_IID_IMMDeviceEnumerator = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
_IID_IMMDevice = "{D666063F-1587-4E43-81F1-B948E807363F}"
_IID_IAudioEndpointVolume = "{5CDF2C82-841E-4546-9722-0CF74078229A}"

_QI = WINFUNCTYPE(HRESULT, c_void_p, POINTER(GUID), POINTER(c_void_p))
_RELEASE = WINFUNCTYPE(HRESULT, c_void_p)
_GET_DEFAULT = WINFUNCTYPE(HRESULT, c_void_p, c_int, c_int, POINTER(c_void_p))
_ACTIVATE = WINFUNCTYPE(HRESULT, c_void_p, POINTER(GUID), c_ulong,
                        c_void_p, POINTER(c_void_p))
_GET_SCALAR = WINFUNCTYPE(HRESULT, c_void_p, POINTER(c_float), POINTER(GUID))


def _guid(s):
    g = GUID()
    hr = ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(s), byref(g))
    if hr != 0:
        raise OSError("CLSIDFromString: 0x%08x" % (hr & 0xFFFFFFFF))
    return g


def _method(obj, index, proto):
    """Fetch a COM vtable slot as a callable with `this` as first arg."""
    p = ctypes.cast(obj, POINTER(c_void_p))
    vtbl = ctypes.cast(p[0], POINTER(c_void_p))
    return proto(vtbl[index])


# ---------------------------------------------------------------------------
# Persistent live reader: opens the endpoint once in a background thread and
# polls it at ~20 Hz (a GetMasterVolumeLevelScalar call is ~microseconds).
# HTTP handlers just read the latest value — no COM work on the request path.

_live = {"ok": False, "value": (0.0, -100.0)}


def _reader_loop():
    ole32 = ctypes.windll.ole32
    while True:
        enum_p = dev_p = vol_p = None
        try:
            ole32.CoInitializeEx(None, 0x2)  # COINIT_MULTITHREADED
            enum_p = c_void_p()
            hr = ole32.CoCreateInstance(byref(_guid(_CLSID_MMDeviceEnumerator)),
                                        None, 23,
                                        byref(_guid(_IID_IMMDeviceEnumerator)),
                                        byref(enum_p))
            if hr != 0:
                raise OSError("CoCreateInstance: 0x%08x" % (hr & 0xFFFFFFFF))
            dev_p = c_void_p()
            _method(enum_p, 4, _GET_DEFAULT)(enum_p, 0, 0, byref(dev_p))
            if not dev_p.value:
                raise OSError("GetDefaultAudioEndpoint failed")
            vol_p = c_void_p()
            hr = _method(dev_p, 3, _ACTIVATE)(
                dev_p, byref(_guid(_IID_IAudioEndpointVolume)), 23, None,
                byref(vol_p))
            if hr != 0:
                raise OSError("IMMDevice::Activate: 0x%08x" % (hr & 0xFFFFFFFF))

            fails = 0
            while True:
                scalar = c_float(0.0)
                hr = _method(vol_p, 9, _GET_SCALAR)(vol_p, byref(scalar), None)
                if hr == 0:
                    s = float(scalar.value)
                    db = 20.0 * math.log10(s) if s > 0 else -100.0
                    _live["value"] = (round(s, 4), round(max(db, -100.0), 1))
                    _live["ok"] = True
                    fails = 0
                else:
                    fails += 1
                    if fails > 20:      # device gone → reopen
                        break
                time.sleep(0.05)
        except Exception:
            _live["ok"] = False
            time.sleep(1.0)             # e.g. no audio device yet → retry
        finally:
            for obj in (vol_p, dev_p, enum_p):
                if obj and obj.value:
                    try:
                        _method(obj, 2, _RELEASE)(obj)
                    except Exception:
                        pass
            try:
                ole32.CoUninitialize()
            except Exception:
                pass


def _start_reader():
    global _reader_thread
    if not _reader_thread or not _reader_thread.is_alive():
        _reader_thread = threading.Thread(target=_reader_loop, daemon=True)
        _reader_thread.start()


_reader_thread = None


def get_live_volume():
    """(ok, (scalar, dB)) — latest reading of the background poller."""
    global _reader_thread
    _start_reader()
    return _live["ok"], _live["value"]


def get_master_volume():
    """One-shot read (kept for tests/diagnostics)."""
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx(None, 0x2)  # COINIT_MULTITHREADED
    enum_p = dev_p = vol_p = None
    try:
        enum_p = c_void_p()
        hr = ole32.CoCreateInstance(byref(_guid(_CLSID_MMDeviceEnumerator)),
                                    None, 23,  # CLSCTX_ALL
                                    byref(_guid(_IID_IMMDeviceEnumerator)),
                                    byref(enum_p))
        if hr != 0:
            raise OSError("CoCreateInstance: 0x%08x" % (hr & 0xFFFFFFFF))

        dev_p = c_void_p()
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint (vtable slot 4)
        hr = _method(enum_p, 4, _GET_DEFAULT)(enum_p, 0, 0,  # eRender, eConsole
                                              byref(dev_p))
        if hr != 0:
            raise OSError("GetDefaultAudioEndpoint: 0x%08x" % (hr & 0xFFFFFFFF))

        vol_p = c_void_p()
        # IMMDevice::Activate (vtable slot 3)
        hr = _method(dev_p, 3, _ACTIVATE)(dev_p,
                                          byref(_guid(_IID_IAudioEndpointVolume)),
                                          23, None, byref(vol_p))
        if hr != 0:
            raise OSError("IMMDevice::Activate: 0x%08x" % (hr & 0xFFFFFFFF))

        scalar = c_float(0.0)
        # IAudioEndpointVolume::GetMasterVolumeLevelScalar (vtable slot 9;
        # see Windows SDK endpointvolume.h — slots 3+ start after IUnknown)
        hr = _method(vol_p, 9, _GET_SCALAR)(vol_p, byref(scalar), None)
        if hr != 0:
            raise OSError("GetMasterVolumeLevelScalar: 0x%08x" % (hr & 0xFFFFFFFF))

        s = float(scalar.value)
        db = 20.0 * math.log10(s) if s > 0 else -100.0
        return round(s, 4), round(max(db, -100.0), 1)
    finally:
        for obj in (vol_p, dev_p, enum_p):
            if obj and obj.value:
                try:
                    _method(obj, 2, _RELEASE)(obj)
                except Exception:
                    pass
        ole32.CoUninitialize()


# COM init on an audio device is not instant: cache the reading and do it
# off the request thread so polling never blocks the HTTP event loop.
_cache = {"ts": 0.0, "value": (0.0, -100.0)}
_lock = threading.Lock()
_TTL = 0.5  # seconds


def get_master_volume_cached(ttl=_TTL):
    now = time.monotonic()
    with _lock:
        if now - _cache["ts"] < ttl:
            return _cache["value"]
    value = get_master_volume()
    with _lock:
        _cache["ts"] = time.monotonic()
        _cache["value"] = value
    return value
