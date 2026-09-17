# -*- mode: python ; coding: utf-8 -*-
# PyInstaller — ヘッドレスエンジン（デスクトップシェル子プロセス）のみ。
# onedir 出力: --distpath 配下に voxera-engine/ フォルダ（onefile の _MEI* 展開失敗を避ける）
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

block_cipher = None

_extra_binaries = []
for _pkg in ('numpy', 'scipy', 'soundfile'):
    try:
        _extra_binaries += collect_dynamic_libs(_pkg)
    except Exception:
        pass

a = Analysis(
    ['engine_main.py'],
    pathex=[],
    binaries=_extra_binaries,
    datas=[
        ('landing/assets/app_icon.ico', 'assets'),
        ('landing/assets/app_icon.png', 'assets'),
    ]
    + collect_data_files('jieba')
    # pykakasi は同音表記の読み統一（辞書 apply）に必須。dict データを取りこぼすと runtime で None になる
    + collect_data_files('pykakasi'),
    hiddenimports=[
        'groq',
        'sounddevice',
        'keyboard',
        'pyperclip',
        'numpy',
        'scipy',
        'scipy.io.wavfile',
        'numpy.core._methods',
        'numpy.lib.format',
        'openai',
        'jieba',
        'tinysegmenter',
        'jaconv',
        # 遅延 import（_load_kakasi）で PyInstaller の静的解析が拾い損ねる
        'pykakasi',
        'pykakasi.kakasi',
        'httpx',
        'httpcore',
        'h11',
        'certifi',
        'idna',
        'sniffio',
        'soundfile',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'matplotlib',
        'tkinter',
        'PIL',
        'cv2',
        'PySide6',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Voxera',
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
    icon='landing/assets/app_icon.ico',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='voxera-engine',
)
