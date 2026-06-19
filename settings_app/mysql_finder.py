import os
import subprocess
import sys
from typing import List, Tuple


def _mysql_cli_name(base: str) -> str:
    return f'{base}.exe' if sys.platform == 'win32' else base


def _registry_mysql_paths() -> List[str]:
    if sys.platform != 'win32':
        return []

    import winreg

    paths = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\MySQL AB') as key:
            location = winreg.QueryValue(key, 'Location')
            if location:
                paths.append(location)
    except OSError:
        pass

    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r'SOFTWARE\WOW6432Node\MySQL AB\MySQL Server 8.0',
        ) as key:
            location = winreg.QueryValueEx(key, 'Location')[0]
            if location:
                paths.append(location)
    except OSError:
        pass

    return paths


def find_mysql_installations() -> List[Tuple[str, bool]]:
    """
    Find MySQL client binaries on the current platform.
    Returns a list of tuples (path, exists).
    """
    if sys.platform != 'win32':
        mysqldump = _mysql_cli_name('mysqldump')
        mysql = _mysql_cli_name('mysql')
        return [(mysqldump, True), (mysql, True)]

    possible_paths = []
    common_paths = [
        r'C:\xampp\mysql',
        r'D:\xampp\mysql',
        r'C:\wamp64\bin\mysql',
        r'C:\laragon\bin\mysql',
        r'C:\Program Files\MySQL',
        r'C:\Program Files (x86)\MySQL',
    ]
    common_paths.extend(_registry_mysql_paths())

    for base_path in common_paths:
        if not os.path.exists(base_path):
            continue

        bin_path = os.path.join(base_path, 'bin')
        if os.path.exists(bin_path):
            mysqldump_path = os.path.join(bin_path, 'mysqldump.exe')
            possible_paths.append((mysqldump_path, os.path.exists(mysqldump_path)))
            continue

        for root, dirs, _files in os.walk(base_path):
            for directory in dirs:
                if directory.lower().startswith('mysql'):
                    candidate_bin = os.path.join(root, directory, 'bin')
                    if os.path.exists(candidate_bin):
                        mysqldump_path = os.path.join(candidate_bin, 'mysqldump.exe')
                        possible_paths.append((mysqldump_path, os.path.exists(mysqldump_path)))

    try:
        result = subprocess.run(['where', 'mysqldump'], capture_output=True, text=True, check=False)
        if result.returncode == 0:
            for path in result.stdout.splitlines():
                possible_paths.append((path.strip(), os.path.exists(path.strip())))
    except Exception:
        pass

    return possible_paths


def mysql_client_paths() -> List[str]:
    """Return candidate paths for the mysql CLI used during restore."""
    installations = find_mysql_installations()
    paths = []
    for exe_path, exists in installations:
        if not exists:
            continue
        if exe_path.endswith('mysqldump.exe'):
            paths.append(exe_path.replace('mysqldump.exe', 'mysql.exe'))
        elif exe_path == 'mysqldump':
            paths.append('mysql')
        elif exe_path.endswith('mysqldump'):
            paths.append(exe_path.replace('mysqldump', 'mysql'))

    paths.append(_mysql_cli_name('mysql'))
    return paths
