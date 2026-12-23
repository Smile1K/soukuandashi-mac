# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：生成 macOS .app（同时兼容 Windows 目录版）。

用法（在 macOS 上执行）：
    pyinstaller --noconfirm --clean "1688搜款大师.spec"
产物：
    dist/1688搜款大师.app
"""
import sys
from PyInstaller.utils.hooks import collect_submodules, collect_all

APP_NAME = '1688搜款大师'

datas = [
    ('config', 'config'),
    ('data', 'data'),
    ('assets/app_icon.png', 'assets'),
    ('assets/app_icon.png', '.'),
]
binaries = []

hiddenimports = []
try:
    hiddenimports += collect_submodules('webview')
except Exception:
    pass

# macOS: pywebview 的 Cocoa 后端依赖 pyobjc（动态导入，需要显式收集）
for _pkg in ('objc', 'Foundation', 'AppKit', 'WebKit', 'Quartz', 'CoreFoundation', 'Cocoa'):
    try:
        __import__(_pkg)
    except Exception:
        continue
    hiddenimports.append(_pkg)
    try:
        _d, _b, _h = collect_all(_pkg)
        datas += _d
        binaries += _b
        hiddenimports += _h
    except Exception:
        pass

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'gtk', 'gi', 'numpy', 'pandas', 'PIL'],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_NAME,
)

if sys.platform == 'darwin':
    app = BUNDLE(
        coll,
        name=APP_NAME + '.app',
        icon='assets/app_icon.icns',
        bundle_identifier='com.soukuandashi.mac',
        version='8.6.0',
        info_plist={
            'CFBundleDisplayName': APP_NAME,
            'CFBundleName': APP_NAME,
            'CFBundleShortVersionString': '8.6',
            'CFBundleVersion': '8.6.0',
            'NSHighResolutionCapable': True,
            'NSPrincipalClass': 'NSApplication',
            'LSMinimumSystemVersion': '10.15',
            'LSApplicationCategoryType': 'public.app-category.productivity',
            'NSRequiresAquaSystemAppearance': False,
            'CFBundleDevelopmentRegion': 'zh_CN',
            'CFBundleLocalizations': ['zh_CN'],
        },
    )
