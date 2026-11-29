# PyInstaller 빌드 설정 — build.ps1이 사용합니다. (직접 실행: pyinstaller bangboo.spec --noconfirm --clean)
#
# onedir(폴더) 방식으로 만듭니다.
#  - onefile(파일 하나)은 실행할 때마다 임시 폴더에 풀어서 느리고, 백신 오탐도 더 잦습니다.
#  - UPX 압축은 백신 오탐을 늘려서 쓰지 않습니다.
# -*- mode: python ; coding: utf-8 -*-

import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

ROOT = Path(SPECPATH)
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "logic_core" / "version.py").read_text(encoding="utf-8")).group(1)
NUMS = tuple(int(x) for x in (VERSION.split(".") + ["0", "0", "0"])[:4])

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=NUMS, prodvers=NUMS),
    kids=[
        StringFileInfo([StringTable("041204B0", [   # 한국어, 유니코드
            StringStruct("CompanyName", "EpenSia"),
            StringStruct("FileDescription", "방부 집사 - AI 데스크톱 비서"),
            StringStruct("FileVersion", VERSION),
            StringStruct("InternalName", "Bangboo"),
            StringStruct("OriginalFilename", "Bangboo.exe"),
            StringStruct("ProductName", "방부 집사"),
            StringStruct("ProductVersion", VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0412, 1200])]),
    ],
)

hiddenimports = (
    collect_submodules("keyring.backends")      # Windows 자격 증명 관리자 백엔드
    + ["win32ctypes.core", "win32ctypes.pywin32"]
)
datas = [
    (str(ROOT / "assets"), "assets"),                                    # 기본 캐릭터 그림, 아이콘
    (str(ROOT / "config" / "settings.example.json"), "config"),          # 첫 실행 때 사용자 폴더로 복사
] + copy_metadata("keyring")                                             # keyring이 백엔드를 찾을 때 필요

a = Analysis(
    [str(ROOT / "run_bangboo.pyw")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "tests", "tkinter", "matplotlib", "numpy"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Bangboo",
    icon=str(ROOT / "assets" / "bangboo.ico"),
    version=version_info,
    console=False,          # 콘솔 창 없이 (오류는 %LOCALAPPDATA%\BangbooButler\data\logs에)
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Bangboo", upx=False)
