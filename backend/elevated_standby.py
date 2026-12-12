"""
Standalone Win32 Standby List & Modified Page List flush helper.
Executed via explicit UAC elevation only when requested by the user.
"""

import ctypes
from ctypes import wintypes
import sys


SE_PROFILE_SINGLE_PROCESS_NAME = "SeProfileSingleProcessPrivilege"
SE_PRIVILEGE_ENABLED = 0x00000002
TOKEN_ADJUST_PRIVILEGES = 0x0020
TOKEN_QUERY = 0x0008
SYSTEM_MEMORY_LIST_INFORMATION = 80
MEMORY_FLUSH_MODIFIED_LIST = 3
MEMORY_PURGE_STANDBY_LIST = 4


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [
        ("PrivilegeCount", wintypes.DWORD),
        ("Privileges", LUID_AND_ATTRIBUTES * 1),
    ]


def enable_privilege(priv_name: str) -> bool:
    advapi32 = ctypes.windll.advapi32
    kernel32 = ctypes.windll.kernel32
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(),
        TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
        ctypes.byref(token),
    ):
        return False
    try:
        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(None, priv_name, ctypes.byref(luid)):
            return False
        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
        if not advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0, None, None):
            return False
        return kernel32.GetLastError() == 0
    finally:
        kernel32.CloseHandle(token)


def purge_standby_list() -> tuple[bool, int]:
    if not enable_privilege(SE_PROFILE_SINGLE_PROCESS_NAME):
        return False, ctypes.windll.kernel32.GetLastError()
    ntdll = ctypes.windll.ntdll
    ntdll.NtSetSystemInformation.argtypes = [
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_ulong,
    ]
    ntdll.NtSetSystemInformation.restype = ctypes.c_long

    cmd_mod = ctypes.c_int(MEMORY_FLUSH_MODIFIED_LIST)
    ntdll.NtSetSystemInformation(
        SYSTEM_MEMORY_LIST_INFORMATION, ctypes.byref(cmd_mod), ctypes.sizeof(cmd_mod)
    )
    cmd_standby = ctypes.c_int(MEMORY_PURGE_STANDBY_LIST)
    status = ntdll.NtSetSystemInformation(
        SYSTEM_MEMORY_LIST_INFORMATION, ctypes.byref(cmd_standby), ctypes.sizeof(cmd_standby)
    )
    return status == 0, int(status)


if __name__ == "__main__":
    ok, code = purge_standby_list()
    sys.exit(0 if ok else 1)
