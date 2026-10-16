from __future__ import annotations

"""Thin ctypes bridge for the Windows ExplorerBrowser shell control.

This module intentionally contains no Qt imports. It is the Windows shell layer
beneath the shared LMS Course Builder file-browser contract; the Qt host and
workflow routing remain separate.
"""

import ctypes
import os
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import quote


# ExplorerBrowser / Shell constants documented by the Windows SDK.
CLSID_EXPLORER_BROWSER = "71F96385-DDD6-48D3-A0C1-AE06E8B055FB"
IID_IEXPLORER_BROWSER = "DFD3B6B5-C10C-4BE9-85F6-A66969F402F6"
IID_IFOLDER_VIEW = "CDE725B0-CCC9-4519-917E-325D72FAB4CE"
IID_ISHELL_ITEM_ARRAY = "B63EA76D-1F85-456F-A19C-48159EFA858B"
IID_ISHELL_VIEW = "000214E3-0000-0000-C000-000000000046"
IID_IUNKNOWN = "00000000-0000-0000-C000-000000000046"
IID_IDISPATCH = "00020400-0000-0000-C000-000000000046"
IID_ICONNECTION_POINT_CONTAINER = "B196B284-BAB4-101A-B69C-00AA00341D07"
DIID_DSHELL_FOLDER_VIEW_EVENTS = "62112AA2-EBE4-11CF-A5FB-0020AFE7292D"
IID_ISERVICE_PROVIDER = "6D5140C1-7436-11CE-8034-00AA006009FA"
IID_IEXPLORER_PANE_VISIBILITY = "E07010EC-BC17-44C0-97B0-46C7C95B9EDC"
SID_EXPLORER_PANE_VISIBILITY = IID_IEXPLORER_PANE_VISIBILITY

EP_NAV_PANE = "CB316B22-25F7-42B8-8A09-540D23A43C2F"
EP_COMMANDS = "D9745868-CA5F-4A76-91CD-F5A129FBB076"
EP_COMMANDS_ORGANIZE = "72E81700-E3EC-4660-BF24-3C3B7B648806"
EP_COMMANDS_VIEW = "21F7C32D-EEAA-439B-BB51-37B96FD6A943"
EP_RIBBON = "D27524A8-C9F2-4834-A106-DF8889FD4F37"

CLSCTX_INPROC_SERVER = 0x1
EBO_SHOWFRAMES = 0x2
EBO_NOBORDER = 0x40
FVM_DETAILS = 4
FWF_AUTOARRANGE = 0x1
FWF_SINGLESEL = 0x40
SBSP_ABSOLUTE = 0x0000
SVGIO_SELECTION = 0x00000001
SVGIO_ALLVIEW = 0x00000002
SVGIO_BACKGROUND = 0x00000000
SVSI_SELECT = 0x00000001
SVSI_DESELECTOTHERS = 0x00000004
SVSI_ENSUREVISIBLE = 0x00000008
SVSI_FOCUSED = 0x00000010
SVSI_SELECTIONMARK = 0x00000040
SIGDN_DESKTOPABSOLUTEPARSING = 0x80028000
SIGDN_FILESYSPATH = 0x80058000

S_OK = 0
S_FALSE = 1
E_NOINTERFACE = -2147467262  # 0x80004002
E_POINTER = -2147467261  # 0x80004003
E_NOTIMPL = -2147467263  # 0x80004001
RPC_E_CHANGED_MODE = -2147417850  # 0x80010106

DISPID_SELECTIONCHANGED = 0x000000C8

# Windows 11's File Explorer "Home" shell namespace. Starting with Windows 11,
# Quick Access is surfaced as Home using this namespace object.
WINDOWS_SHELL_HOME_CLSID = "F874310E-B6B7-47DC-BC84-B9E6B38F5903"
WINDOWS_SHELL_HOME_PARSING_NAME = f"shell:::{{{WINDOWS_SHELL_HOME_CLSID}}}"


def is_windows_shell_home_location(value: object) -> bool:
    """Return True when a Shell parsing name identifies Explorer Home."""
    text = str(value or "").strip().casefold()
    if not text:
        return False
    clsid = WINDOWS_SHELL_HOME_CLSID.casefold()
    return clsid in text or text in {"home", "shell:home"}

EPS_DONTCARE = 0x0
EPS_DEFAULT_ON = 0x1
EPS_DEFAULT_OFF = 0x2
EPS_FORCE = 0x20000


class WindowsExplorerBrowserError(RuntimeError):
    """Raised when the native ExplorerBrowser bridge cannot complete an operation."""


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_text(cls, value: str) -> "GUID":
        return cls.from_buffer_copy(uuid.UUID(str(value)).bytes_le)


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class FOLDERSETTINGS(ctypes.Structure):
    _fields_ = [
        ("ViewMode", ctypes.c_uint),
        ("fFlags", ctypes.c_uint),
    ]


@dataclass(frozen=True)
class ShellBrowserSnapshot:
    current_location: str
    selected_items: tuple[str, ...]


_WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)


def is_windows_explorer_browser_available() -> bool:
    return sys.platform == "win32" and hasattr(ctypes, "windll")


def normalize_shell_start_path(raw_path: str | os.PathLike[str] | None) -> Path:
    """Return a safe filesystem start directory for the prototype."""
    candidate = Path(raw_path).expanduser() if raw_path else Path.home()
    try:
        if candidate.is_file():
            candidate = candidate.parent
        if candidate.is_dir():
            return candidate.resolve(strict=False)
    except OSError:
        pass
    return Path.home().resolve(strict=False)


def build_search_ms_uri(query: str, scope_path: str | os.PathLike[str]) -> str:
    """Return a Windows ``search-ms:`` URI scoped to one filesystem folder."""
    text = str(query or "").strip()
    if not text:
        return ""
    scope = normalize_shell_start_path(scope_path)
    return (
        f"search-ms:query={quote(text, safe='')}"
        f"&crumb=location:{quote(str(scope), safe='')}"
    )


def _hresult_failed(hr: int) -> bool:
    return ctypes.c_int32(int(hr)).value < 0


def _format_hresult(hr: int) -> str:
    unsigned = ctypes.c_uint32(int(hr)).value
    return f"0x{unsigned:08X}"


_QUERY_INTERFACE = _WINFUNCTYPE(
    ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)
)
_ADD_REF = _WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
_RELEASE = _WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
_QUERY_SERVICE = _WINFUNCTYPE(
    ctypes.c_long,
    ctypes.c_void_p,
    ctypes.POINTER(GUID),
    ctypes.POINTER(GUID),
    ctypes.POINTER(ctypes.c_void_p),
)
_GET_PANE_STATE = _WINFUNCTYPE(
    ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_uint32)
)
_GET_TYPE_INFO_COUNT = _WINFUNCTYPE(
    ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)
)
_GET_TYPE_INFO = _WINFUNCTYPE(
    ctypes.c_long,
    ctypes.c_void_p,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.POINTER(ctypes.c_void_p),
)
_GET_IDS_OF_NAMES = _WINFUNCTYPE(
    ctypes.c_long,
    ctypes.c_void_p,
    ctypes.POINTER(GUID),
    ctypes.POINTER(ctypes.c_wchar_p),
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.POINTER(ctypes.c_long),
)
_INVOKE = _WINFUNCTYPE(
    ctypes.c_long,
    ctypes.c_void_p,
    ctypes.c_long,
    ctypes.POINTER(GUID),
    ctypes.c_uint32,
    ctypes.c_uint16,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_uint32),
)


class _ServiceProviderVTable(ctypes.Structure):
    _fields_ = [
        ("QueryInterface", _QUERY_INTERFACE),
        ("AddRef", _ADD_REF),
        ("Release", _RELEASE),
        ("QueryService", _QUERY_SERVICE),
    ]


class _ServiceProviderInterface(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(_ServiceProviderVTable))]


class _ExplorerPaneVisibilityVTable(ctypes.Structure):
    _fields_ = [
        ("QueryInterface", _QUERY_INTERFACE),
        ("AddRef", _ADD_REF),
        ("Release", _RELEASE),
        ("GetPaneState", _GET_PANE_STATE),
    ]


class _ExplorerPaneVisibilityInterface(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(_ExplorerPaneVisibilityVTable))]


class _DispatchVTable(ctypes.Structure):
    _fields_ = [
        ("QueryInterface", _QUERY_INTERFACE),
        ("AddRef", _ADD_REF),
        ("Release", _RELEASE),
        ("GetTypeInfoCount", _GET_TYPE_INFO_COUNT),
        ("GetTypeInfo", _GET_TYPE_INFO),
        ("GetIDsOfNames", _GET_IDS_OF_NAMES),
        ("Invoke", _INVOKE),
    ]


class _DispatchInterface(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(_DispatchVTable))]


class _ShellFolderViewEventSink:
    """Minimal IDispatch sink for DShellFolderViewEvents.SelectionChanged.

    ``IExplorerBrowser`` does not expose selection changes itself. The current
    Shell view does expose the documented ``DShellFolderViewEvents`` dispatch
    source, whose SelectionChanged event is DISPID 0xC8. Subscribing to that
    source makes Explorer selection changes authoritative immediately instead of
    waiting for a Qt polling interval.
    """

    def __init__(self, selection_changed: Callable[[], None]):
        self._selection_changed = selection_changed
        self._ref_count = 1
        self._query_interface_cb = _QUERY_INTERFACE(self._query_interface)
        self._add_ref_cb = _ADD_REF(self._add_ref)
        self._release_cb = _RELEASE(self._release)
        self._get_type_info_count_cb = _GET_TYPE_INFO_COUNT(self._get_type_info_count)
        self._get_type_info_cb = _GET_TYPE_INFO(self._get_type_info)
        self._get_ids_of_names_cb = _GET_IDS_OF_NAMES(self._get_ids_of_names)
        self._invoke_cb = _INVOKE(self._invoke)
        self._vtable = _DispatchVTable(
            self._query_interface_cb,
            self._add_ref_cb,
            self._release_cb,
            self._get_type_info_count_cb,
            self._get_type_info_cb,
            self._get_ids_of_names_cb,
            self._invoke_cb,
        )
        self._interface = _DispatchInterface(ctypes.pointer(self._vtable))

    def dispatch_pointer(self) -> ctypes.c_void_p:
        return ctypes.c_void_p(ctypes.addressof(self._interface))

    def _query_interface(self, _this, riid, ppv) -> int:
        iid = _ExplorerPaneVisibilitySite._guid_text(riid)
        if iid in {
            IID_IUNKNOWN.casefold(),
            IID_IDISPATCH.casefold(),
            DIID_DSHELL_FOLDER_VIEW_EVENTS.casefold(),
        }:
            self._add_ref(None)
            return _ExplorerPaneVisibilitySite._assign_interface(
                ppv, self.dispatch_pointer().value or 0
            )
        if ppv:
            ctypes.cast(ppv, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.c_void_p()
        return E_NOINTERFACE

    def _add_ref(self, _this) -> int:
        self._ref_count += 1
        return self._ref_count

    def _release(self, _this) -> int:
        self._ref_count = max(1, self._ref_count - 1)
        return self._ref_count

    def _get_type_info_count(self, _this, count) -> int:
        if count:
            ctypes.cast(count, ctypes.POINTER(ctypes.c_uint32))[0] = ctypes.c_uint32(0)
        return S_OK

    def _get_type_info(self, _this, _index, _lcid, type_info) -> int:
        if type_info:
            ctypes.cast(type_info, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.c_void_p()
        return E_NOTIMPL

    def _get_ids_of_names(self, _this, _riid, _names, _count, _lcid, _dispids) -> int:
        return E_NOTIMPL

    def _invoke(
        self,
        _this,
        dispid,
        _riid,
        _lcid,
        _flags,
        _params,
        _result,
        _exception,
        _arg_error,
    ) -> int:
        if int(dispid) == DISPID_SELECTIONCHANGED:
            try:
                self._selection_changed()
            except Exception:
                # Never let a Python callback propagate through a COM event sink.
                pass
        return S_OK


class _ExplorerPaneVisibilitySite:
    """Minimal COM site exposing IServiceProvider + IExplorerPaneVisibility.

    ExplorerBrowser asks its site for SID_ExplorerPaneVisibility. Expanded LMS
    browser mode keeps the standard navigation pane while forcing the shell's
    command/ribbon modules off, leaving navigation controls to LMS chrome.
    """

    _HIDDEN_COMMAND_PANES = {
        EP_COMMANDS.casefold(),
        EP_COMMANDS_ORGANIZE.casefold(),
        EP_COMMANDS_VIEW.casefold(),
        EP_RIBBON.casefold(),
    }

    def __init__(self):
        self._ref_count = 1
        self._query_interface_cb = _QUERY_INTERFACE(self._query_interface)
        self._add_ref_cb = _ADD_REF(self._add_ref)
        self._release_cb = _RELEASE(self._release)
        self._query_service_cb = _QUERY_SERVICE(self._query_service)
        self._get_pane_state_cb = _GET_PANE_STATE(self._get_pane_state)

        self._service_vtable = _ServiceProviderVTable(
            self._query_interface_cb,
            self._add_ref_cb,
            self._release_cb,
            self._query_service_cb,
        )
        self._pane_vtable = _ExplorerPaneVisibilityVTable(
            self._query_interface_cb,
            self._add_ref_cb,
            self._release_cb,
            self._get_pane_state_cb,
        )
        self._service_interface = _ServiceProviderInterface(ctypes.pointer(self._service_vtable))
        self._pane_interface = _ExplorerPaneVisibilityInterface(ctypes.pointer(self._pane_vtable))

    @staticmethod
    def _guid_text(value: ctypes.POINTER(GUID) | None) -> str:
        if not value:
            return ""
        raw = bytes(ctypes.string_at(value, ctypes.sizeof(GUID)))
        try:
            return str(uuid.UUID(bytes_le=raw)).casefold()
        except (ValueError, AttributeError):
            return ""

    @staticmethod
    def _assign_interface(ppv: ctypes.POINTER(ctypes.c_void_p), address: int) -> int:
        if not ppv:
            return E_POINTER
        ctypes.cast(ppv, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.c_void_p(int(address))
        return S_OK

    def service_pointer(self) -> ctypes.c_void_p:
        return ctypes.c_void_p(ctypes.addressof(self._service_interface))

    def pane_pointer(self) -> ctypes.c_void_p:
        return ctypes.c_void_p(ctypes.addressof(self._pane_interface))

    def _query_interface(self, _this, riid, ppv) -> int:
        iid = self._guid_text(riid)
        if iid in {IID_IUNKNOWN.casefold(), IID_ISERVICE_PROVIDER.casefold()}:
            self._add_ref(None)
            return self._assign_interface(ppv, self.service_pointer().value or 0)
        if iid == IID_IEXPLORER_PANE_VISIBILITY.casefold():
            self._add_ref(None)
            return self._assign_interface(ppv, self.pane_pointer().value or 0)
        if ppv:
            ctypes.cast(ppv, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.c_void_p()
        return E_NOINTERFACE

    def _add_ref(self, _this) -> int:
        self._ref_count += 1
        return self._ref_count

    def _release(self, _this) -> int:
        self._ref_count = max(1, self._ref_count - 1)
        return self._ref_count

    def _query_service(self, _this, service_guid, riid, ppv) -> int:
        service = self._guid_text(service_guid)
        iid = self._guid_text(riid)
        if (
            service == SID_EXPLORER_PANE_VISIBILITY.casefold()
            and iid in {IID_IEXPLORER_PANE_VISIBILITY.casefold(), IID_IUNKNOWN.casefold()}
        ):
            self._add_ref(None)
            return self._assign_interface(ppv, self.pane_pointer().value or 0)
        if ppv:
            ctypes.cast(ppv, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.c_void_p()
        return E_NOINTERFACE

    def _get_pane_state(self, _this, pane_guid, pane_state) -> int:
        if not pane_state:
            return E_POINTER
        pane = self._guid_text(pane_guid)
        state_pointer = ctypes.cast(pane_state, ctypes.POINTER(ctypes.c_uint32))
        if pane == EP_NAV_PANE.casefold():
            state_pointer[0] = int(EPS_DEFAULT_ON | EPS_FORCE)
        elif pane in self._HIDDEN_COMMAND_PANES:
            state_pointer[0] = int(EPS_DEFAULT_OFF | EPS_FORCE)
        else:
            state_pointer[0] = int(EPS_DONTCARE)
        return S_OK


class WindowsExplorerBrowserBridge:
    """Own and interrogate one native ``IExplorerBrowser`` instance.

    The caller must create and use this object on the GUI thread.  The parent
    HWND must remain valid until ``close()`` is called.
    """

    def __init__(
        self,
        parent_hwnd: int,
        *,
        width: int,
        height: int,
        start_path: str | os.PathLike[str] | None = None,
        multiple: bool = True,
        show_frames: bool = True,
        selection_changed_callback: Callable[[], None] | None = None,
    ):
        if not is_windows_explorer_browser_available():
            raise WindowsExplorerBrowserError("Windows ExplorerBrowser is only available on Windows.")
        if not int(parent_hwnd):
            raise WindowsExplorerBrowserError("A valid native parent window handle is required.")

        self._ole32 = ctypes.windll.ole32
        self._shell32 = ctypes.windll.shell32
        self._shlwapi = ctypes.windll.shlwapi
        self._user32 = ctypes.windll.user32
        self._parent_hwnd = int(parent_hwnd)
        self._browser = ctypes.c_void_p()
        self._last_browser_rect: tuple[int, int] | None = None
        self._ole_initialized = False
        self._initialized = False
        self._closed = False
        self._multiple = bool(multiple)
        self._show_frames = bool(show_frames)
        self._selection_changed_callback = selection_changed_callback
        self._pane_visibility_site: _ExplorerPaneVisibilitySite | None = None
        self._selection_event_sink: _ShellFolderViewEventSink | None = None
        self._selection_connection_point = ctypes.c_void_p()
        self._selection_connection_cookie = ctypes.c_uint32(0)

        self._configure_api_signatures()
        self._initialize_ole()
        try:
            self._create_browser()
            self._install_pane_visibility_site()
            self._initialize_browser(int(parent_hwnd), width=max(1, int(width)), height=max(1, int(height)))
            if start_path is None:
                self.navigate_home()
            else:
                self.navigate(start_path)
        except Exception:
            self.close()
            raise

    def _configure_api_signatures(self) -> None:
        self._ole32.OleInitialize.argtypes = [ctypes.c_void_p]
        self._ole32.OleInitialize.restype = ctypes.c_long
        self._ole32.OleUninitialize.argtypes = []
        self._ole32.OleUninitialize.restype = None
        self._ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(GUID),
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self._ole32.CoCreateInstance.restype = ctypes.c_long
        self._ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        self._ole32.CoTaskMemFree.restype = None
        self._shell32.SHParseDisplayName.argtypes = [
            ctypes.c_wchar_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        self._shell32.SHParseDisplayName.restype = ctypes.c_long
        self._user32.GetClientRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(RECT)]
        self._user32.GetClientRect.restype = ctypes.c_int
        self._shlwapi.IUnknown_SetSite.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self._shlwapi.IUnknown_SetSite.restype = ctypes.c_long

    def _initialize_ole(self) -> None:
        hr = int(self._ole32.OleInitialize(None))
        if hr in (S_OK, S_FALSE):
            self._ole_initialized = True
            return
        if ctypes.c_int32(hr).value == RPC_E_CHANGED_MODE:
            raise WindowsExplorerBrowserError(
                "The GUI thread is not running in an OLE-compatible apartment, so ExplorerBrowser cannot be hosted safely."
            )
        raise WindowsExplorerBrowserError(f"OleInitialize failed with {_format_hresult(hr)}.")

    def _create_browser(self) -> None:
        clsid = GUID.from_text(CLSID_EXPLORER_BROWSER)
        iid = GUID.from_text(IID_IEXPLORER_BROWSER)
        hr = int(
            self._ole32.CoCreateInstance(
                ctypes.byref(clsid),
                None,
                CLSCTX_INPROC_SERVER,
                ctypes.byref(iid),
                ctypes.byref(self._browser),
            )
        )
        if _hresult_failed(hr) or not self._browser.value:
            raise WindowsExplorerBrowserError(
                f"CoCreateInstance(CLSID_ExplorerBrowser) failed with {_format_hresult(hr)}."
            )

    def _install_pane_visibility_site(self) -> None:
        self._pane_visibility_site = _ExplorerPaneVisibilitySite()
        hr = int(
            self._shlwapi.IUnknown_SetSite(
                self._browser,
                self._pane_visibility_site.service_pointer(),
            )
        )
        if _hresult_failed(hr):
            self._pane_visibility_site = None
            raise WindowsExplorerBrowserError(
                f"ExplorerBrowser pane-visibility site failed with {_format_hresult(hr)}."
            )

    @staticmethod
    def _com_function(interface: ctypes.c_void_p, index: int, restype, *argtypes):
        if not interface or not interface.value:
            raise WindowsExplorerBrowserError("The requested COM interface is no longer available.")
        vtable_pointer = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
        function_address = vtable_pointer.contents[index]
        prototype = _WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
        return prototype(function_address)

    @classmethod
    def _release_interface(cls, interface: ctypes.c_void_p) -> None:
        if not interface or not interface.value:
            return
        release = cls._com_function(interface, 2, ctypes.c_ulong)
        release(interface)
        interface.value = None

    @classmethod
    def _query_interface(cls, interface: ctypes.c_void_p, iid_text: str) -> ctypes.c_void_p:
        result = ctypes.c_void_p()
        if not interface or not interface.value:
            return result
        query = cls._com_function(
            interface,
            0,
            ctypes.c_long,
            ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p),
        )
        iid = GUID.from_text(iid_text)
        hr = int(query(interface, ctypes.byref(iid), ctypes.byref(result)))
        if _hresult_failed(hr):
            result.value = None
        return result

    def _browser_call(self, index: int, *signature_and_args):
        argtypes, args = signature_and_args[0], signature_and_args[1:]
        method = self._com_function(self._browser, index, ctypes.c_long, *argtypes)
        return int(method(self._browser, *args))

    def _parent_client_rect(self, *, fallback_width: int = 1, fallback_height: int = 1) -> RECT:
        """Return the native parent client rectangle in Win32 device pixels.

        Qt widget geometry is expressed in device-independent coordinates when
        high-DPI scaling is active, while ExplorerBrowser expects coordinates
        relative to the native parent HWND. Reading the HWND client rectangle
        directly avoids the DPI mismatch that can leave the Shell view smaller
        than its Qt host.
        """
        rect = RECT()
        ok = int(self._user32.GetClientRect(ctypes.c_void_p(self._parent_hwnd), ctypes.byref(rect)))
        width = int(rect.right - rect.left) if ok else 0
        height = int(rect.bottom - rect.top) if ok else 0
        if width <= 0 or height <= 0:
            return RECT(0, 0, max(1, int(fallback_width)), max(1, int(fallback_height)))
        return RECT(0, 0, width, height)

    @staticmethod
    def _rect_size(rect: RECT) -> tuple[int, int]:
        return max(1, int(rect.right - rect.left)), max(1, int(rect.bottom - rect.top))

    def _initialize_browser(self, parent_hwnd: int, *, width: int, height: int) -> None:
        rect = self._parent_client_rect(fallback_width=width, fallback_height=height)
        flags = FWF_AUTOARRANGE | (0 if self._multiple else FWF_SINGLESEL)
        settings = FOLDERSETTINGS(FVM_DETAILS, flags)
        # IExplorerBrowser::Initialize is vtable slot 3 after IUnknown.
        hr = self._browser_call(
            3,
            (ctypes.c_void_p, ctypes.POINTER(RECT), ctypes.POINTER(FOLDERSETTINGS)),
            ctypes.c_void_p(parent_hwnd),
            ctypes.byref(rect),
            ctypes.byref(settings),
        )
        if _hresult_failed(hr):
            raise WindowsExplorerBrowserError(f"IExplorerBrowser.Initialize failed with {_format_hresult(hr)}.")
        self._initialized = True
        self._last_browser_rect = self._rect_size(rect)

        self._apply_browser_options()

    def _apply_browser_options(self) -> None:
        if self._closed or not self._initialized:
            return
        options = EBO_NOBORDER | (EBO_SHOWFRAMES if self._show_frames else 0)
        hr = self._browser_call(11, (ctypes.c_uint32,), ctypes.c_uint32(options))
        if _hresult_failed(hr):
            raise WindowsExplorerBrowserError(
                f"IExplorerBrowser.SetOptions failed with {_format_hresult(hr)}."
            )


    def _apply_rect(self, rect: RECT) -> bool:
        if self._closed or not self._initialized:
            return False
        size = self._rect_size(rect)
        if size == self._last_browser_rect:
            return False
        # IExplorerBrowser::SetRect is slot 5. The first argument is an optional
        # HDWP* and may be NULL; RECT is passed by value.
        hr = self._browser_call(
            5,
            (ctypes.POINTER(ctypes.c_void_p), RECT),
            None,
            rect,
        )
        if _hresult_failed(hr):
            raise WindowsExplorerBrowserError(f"IExplorerBrowser.SetRect failed with {_format_hresult(hr)}.")
        self._last_browser_rect = size
        return True


    def sync_to_parent_client_rect(self) -> bool:
        """Resize ExplorerBrowser to exactly match the native parent client area."""
        return self._apply_rect(self._parent_client_rect())


    def _browse_to_parsing_name(self, parsing_name: str, *, label: str | None = None) -> None:
        if self._closed:
            raise WindowsExplorerBrowserError("The ExplorerBrowser host has already been closed.")
        target = str(parsing_name or "").strip()
        if not target:
            raise WindowsExplorerBrowserError("A Windows Shell location is required.")
        pidl = ctypes.c_void_p()
        attributes = ctypes.c_uint32(0)
        hr = int(
            self._shell32.SHParseDisplayName(
                target,
                None,
                ctypes.byref(pidl),
                0,
                ctypes.byref(attributes),
            )
        )
        display_label = str(label or target)
        if _hresult_failed(hr) or not pidl.value:
            raise WindowsExplorerBrowserError(
                f"Windows Shell could not resolve '{display_label}' ({_format_hresult(hr)})."
            )
        try:
            # IExplorerBrowser::BrowseToIDList is slot 13.
            hr = self._browser_call(13, (ctypes.c_void_p, ctypes.c_uint32), pidl, ctypes.c_uint32(SBSP_ABSOLUTE))
            if _hresult_failed(hr):
                raise WindowsExplorerBrowserError(
                    f"ExplorerBrowser could not navigate to '{display_label}' ({_format_hresult(hr)})."
                )
        finally:
            self._ole32.CoTaskMemFree(pidl)

    def navigate(self, raw_path: str | os.PathLike[str]) -> None:
        path = normalize_shell_start_path(raw_path)
        self._disconnect_selection_events()
        self._browse_to_parsing_name(str(path), label=str(path))

    def navigate_home(self) -> None:
        """Navigate to the Windows 11 Explorer Home namespace."""
        self._disconnect_selection_events()
        self._browse_to_parsing_name(WINDOWS_SHELL_HOME_PARSING_NAME, label="Home")

    def navigate_shell_parsing_name(self, parsing_name: str) -> None:
        """Navigate to a Shell parsing name such as a ``search-ms:`` result folder.

        Filesystem navigation should continue to use :meth:`navigate`; this method
        exists for hosted Shell surfaces that need Windows-native virtual folders.
        """
        self._disconnect_selection_events()
        self._browse_to_parsing_name(parsing_name)

    def ensure_selection_change_events(self) -> bool:
        """Subscribe to the current Shell view's SelectionChanged event.

        Navigation replaces the underlying Shell view, so callers should invoke
        this after the view is available and again after navigation. Repeated
        calls are cheap once the current connection point is active.
        """
        if self._closed or self._selection_changed_callback is None:
            return False
        if self._selection_connection_point.value and self._selection_connection_cookie.value:
            return True

        shell_view = ctypes.c_void_p()
        dispatch = ctypes.c_void_p()
        container = ctypes.c_void_p()
        connection_point = ctypes.c_void_p()
        try:
            iid_shell_view = GUID.from_text(IID_ISHELL_VIEW)
            hr = self._browser_call(
                17,
                (ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)),
                ctypes.byref(iid_shell_view),
                ctypes.byref(shell_view),
            )
            if _hresult_failed(hr) or not shell_view.value:
                return False

            get_item_object = self._com_function(
                shell_view,
                15,
                ctypes.c_long,
                ctypes.c_uint32,
                ctypes.POINTER(GUID),
                ctypes.POINTER(ctypes.c_void_p),
            )
            iid_dispatch = GUID.from_text(IID_IDISPATCH)
            hr = int(
                get_item_object(
                    shell_view,
                    ctypes.c_uint32(SVGIO_BACKGROUND),
                    ctypes.byref(iid_dispatch),
                    ctypes.byref(dispatch),
                )
            )
            if _hresult_failed(hr) or not dispatch.value:
                return False

            container = self._query_interface(dispatch, IID_ICONNECTION_POINT_CONTAINER)
            if not container.value:
                return False

            find_connection_point = self._com_function(
                container,
                4,
                ctypes.c_long,
                ctypes.POINTER(GUID),
                ctypes.POINTER(ctypes.c_void_p),
            )
            events_iid = GUID.from_text(DIID_DSHELL_FOLDER_VIEW_EVENTS)
            hr = int(
                find_connection_point(
                    container,
                    ctypes.byref(events_iid),
                    ctypes.byref(connection_point),
                )
            )
            if _hresult_failed(hr) or not connection_point.value:
                return False

            sink = _ShellFolderViewEventSink(self._selection_changed_callback)
            advise = self._com_function(
                connection_point,
                5,
                ctypes.c_long,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_uint32),
            )
            cookie = ctypes.c_uint32(0)
            hr = int(advise(connection_point, sink.dispatch_pointer(), ctypes.byref(cookie)))
            if _hresult_failed(hr) or not cookie.value:
                return False

            self._selection_event_sink = sink
            self._selection_connection_point = connection_point
            self._selection_connection_cookie = cookie
            connection_point = ctypes.c_void_p()
            return True
        finally:
            self._release_interface(connection_point)
            self._release_interface(container)
            self._release_interface(dispatch)
            self._release_interface(shell_view)

    def _disconnect_selection_events(self) -> None:
        connection_point = self._selection_connection_point
        cookie = int(self._selection_connection_cookie.value or 0)
        sink = self._selection_event_sink
        self._selection_connection_point = ctypes.c_void_p()
        self._selection_connection_cookie = ctypes.c_uint32(0)
        if not connection_point.value:
            self._selection_event_sink = None
            return
        try:
            if cookie:
                unadvise = self._com_function(
                    connection_point,
                    6,
                    ctypes.c_long,
                    ctypes.c_uint32,
                )
                unadvise(connection_point, ctypes.c_uint32(cookie))
        except Exception:
            pass
        finally:
            self._release_interface(connection_point)
            # Keep the Python-backed COM sink alive through Unadvise/Release.
            _ = sink
            self._selection_event_sink = None

    def current_location(self) -> str:
        folder_view = self._get_current_folder_view()
        if folder_view is None:
            return ""
        array = ctypes.c_void_p()
        try:
            # IFolderView::GetFolder explicitly supports IShellItemArray with the
            # current folder represented as its single element.
            iid = GUID.from_text(IID_ISHELL_ITEM_ARRAY)
            get_folder = self._com_function(
                folder_view,
                5,
                ctypes.c_long,
                ctypes.POINTER(GUID),
                ctypes.POINTER(ctypes.c_void_p),
            )
            hr = int(get_folder(folder_view, ctypes.byref(iid), ctypes.byref(array)))
            if _hresult_failed(hr) or not array.value:
                return ""
            names = tuple(self._shell_item_array_names(array))
            return names[0] if names else ""
        finally:
            self._release_interface(array)
            self._release_interface(folder_view)

    def selected_items(self) -> tuple[str, ...]:
        folder_view = self._get_current_folder_view()
        if folder_view is None:
            return ()
        array = ctypes.c_void_p()
        try:
            iid = GUID.from_text(IID_ISHELL_ITEM_ARRAY)
            items = self._com_function(
                folder_view,
                8,
                ctypes.c_long,
                ctypes.c_uint32,
                ctypes.POINTER(GUID),
                ctypes.POINTER(ctypes.c_void_p),
            )
            hr = int(items(folder_view, SVGIO_SELECTION, ctypes.byref(iid), ctypes.byref(array)))
            if _hresult_failed(hr) or not array.value:
                return ()
            return tuple(self._shell_item_array_names(array))
        finally:
            self._release_interface(array)
            self._release_interface(folder_view)

    def select_paths(self, paths: Iterable[str | os.PathLike[str]]) -> int:
        """Restore filesystem selections in the current Shell view.

        ExplorerBrowser can require recreation when its frame presentation changes.
        This helper lets the Qt host restore the existing LMS selection after that
        recreation instead of leaving the workflow action bound to stale paths.
        """
        requested: list[str] = []
        requested_keys: set[str] = set()
        for raw_path in paths:
            raw_text = str(raw_path or "").strip()
            if not raw_text:
                continue
            try:
                normalized = str(Path(raw_text).expanduser().resolve(strict=False))
            except (OSError, RuntimeError, ValueError):
                normalized = os.path.normpath(raw_text)
            key = os.path.normcase(normalized).casefold()
            if key in requested_keys:
                continue
            requested_keys.add(key)
            requested.append(normalized)
            if requested and not self._multiple:
                break
        if not requested:
            return 0

        folder_view = self._get_current_folder_view()
        if folder_view is None:
            return 0
        array = ctypes.c_void_p()
        try:
            iid = GUID.from_text(IID_ISHELL_ITEM_ARRAY)
            items = self._com_function(
                folder_view,
                8,
                ctypes.c_long,
                ctypes.c_uint32,
                ctypes.POINTER(GUID),
                ctypes.POINTER(ctypes.c_void_p),
            )
            hr = int(items(folder_view, SVGIO_ALLVIEW, ctypes.byref(iid), ctypes.byref(array)))
            if _hresult_failed(hr) or not array.value:
                return 0

            get_count = self._com_function(array, 7, ctypes.c_long, ctypes.POINTER(ctypes.c_uint32))
            count = ctypes.c_uint32(0)
            hr = int(get_count(array, ctypes.byref(count)))
            if _hresult_failed(hr):
                return 0
            get_item_at = self._com_function(
                array,
                8,
                ctypes.c_long,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_void_p),
            )
            select_item = self._com_function(
                folder_view,
                15,
                ctypes.c_long,
                ctypes.c_int,
                ctypes.c_uint32,
            )

            selected_count = 0
            first = True
            for index in range(int(count.value)):
                item = ctypes.c_void_p()
                try:
                    hr = int(get_item_at(array, ctypes.c_uint32(index), ctypes.byref(item)))
                    if _hresult_failed(hr) or not item.value:
                        continue
                    name = self._shell_item_name(item)
                    if not name:
                        continue
                    try:
                        normalized = str(Path(name).expanduser().resolve(strict=False))
                    except (OSError, RuntimeError, ValueError):
                        normalized = os.path.normpath(name)
                    key = os.path.normcase(normalized).casefold()
                    if key not in requested_keys:
                        continue
                    flags = SVSI_SELECT | SVSI_ENSUREVISIBLE
                    if first:
                        flags |= SVSI_DESELECTOTHERS | SVSI_FOCUSED | SVSI_SELECTIONMARK
                    hr = int(select_item(folder_view, ctypes.c_int(index), ctypes.c_uint32(flags)))
                    if not _hresult_failed(hr):
                        selected_count += 1
                        first = False
                        if selected_count >= len(requested):
                            break
                finally:
                    self._release_interface(item)
            return selected_count
        finally:
            self._release_interface(array)
            self._release_interface(folder_view)

    def refresh(self) -> None:
        """Refresh the current native Shell view, matching Explorer's F5 behavior."""
        if self._closed:
            return
        shell_view = ctypes.c_void_p()
        try:
            iid = GUID.from_text(IID_ISHELL_VIEW)
            hr = self._browser_call(
                17,
                (ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)),
                ctypes.byref(iid),
                ctypes.byref(shell_view),
            )
            if _hresult_failed(hr) or not shell_view.value:
                raise WindowsExplorerBrowserError(
                    f"ExplorerBrowser could not acquire the Shell view ({_format_hresult(hr)})."
                )
            # IShellView inherits IOleWindow. Refresh is vtable slot 8.
            refresh_view = self._com_function(shell_view, 8, ctypes.c_long)
            hr = int(refresh_view(shell_view))
            if _hresult_failed(hr):
                raise WindowsExplorerBrowserError(
                    f"IShellView.Refresh failed with {_format_hresult(hr)}."
                )
        finally:
            self._release_interface(shell_view)

    def snapshot(self) -> ShellBrowserSnapshot:
        return ShellBrowserSnapshot(
            current_location=self.current_location(),
            selected_items=self.selected_items(),
        )

    def _get_current_folder_view(self) -> ctypes.c_void_p | None:
        view = ctypes.c_void_p()
        iid = GUID.from_text(IID_IFOLDER_VIEW)
        # IExplorerBrowser::GetCurrentView is slot 17.
        hr = self._browser_call(
            17,
            (ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)),
            ctypes.byref(iid),
            ctypes.byref(view),
        )
        if _hresult_failed(hr) or not view.value:
            return None
        return view

    def _shell_item_array_names(self, array: ctypes.c_void_p) -> Iterable[str]:
        get_count = self._com_function(array, 7, ctypes.c_long, ctypes.POINTER(ctypes.c_uint32))
        count = ctypes.c_uint32(0)
        hr = int(get_count(array, ctypes.byref(count)))
        if _hresult_failed(hr):
            return ()

        values: list[str] = []
        get_item_at = self._com_function(
            array,
            8,
            ctypes.c_long,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        )
        for index in range(int(count.value)):
            item = ctypes.c_void_p()
            try:
                hr = int(get_item_at(array, ctypes.c_uint32(index), ctypes.byref(item)))
                if _hresult_failed(hr) or not item.value:
                    continue
                name = self._shell_item_name(item)
                if name:
                    values.append(name)
            finally:
                self._release_interface(item)
        return values

    def _shell_item_name(self, item: ctypes.c_void_p) -> str:
        for display_kind in (SIGDN_FILESYSPATH, SIGDN_DESKTOPABSOLUTEPARSING):
            name_ptr = ctypes.c_void_p()
            get_display_name = self._com_function(
                item,
                5,
                ctypes.c_long,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_void_p),
            )
            hr = int(get_display_name(item, ctypes.c_uint32(display_kind), ctypes.byref(name_ptr)))
            if _hresult_failed(hr) or not name_ptr.value:
                continue
            try:
                value = ctypes.wstring_at(name_ptr.value)
                if value:
                    return value
            finally:
                self._ole32.CoTaskMemFree(name_ptr)
        return ""

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._disconnect_selection_events()
        if self._browser.value:
            if self._pane_visibility_site is not None:
                try:
                    self._shlwapi.IUnknown_SetSite(self._browser, None)
                except Exception:
                    pass
                self._pane_visibility_site = None
            if self._initialized:
                try:
                    # IExplorerBrowser::Destroy is slot 4.
                    self._browser_call(4, ())
                except Exception:
                    pass
                self._initialized = False
                self._last_browser_rect = None
            self._release_interface(self._browser)
        if self._ole_initialized:
            try:
                self._ole32.OleUninitialize()
            finally:
                self._ole_initialized = False

    def __enter__(self) -> "WindowsExplorerBrowserBridge":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass
