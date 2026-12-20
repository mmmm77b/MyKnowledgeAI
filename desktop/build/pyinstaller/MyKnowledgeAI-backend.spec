# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

datas = []
datas += collect_data_files('uvicorn')


a = Analysis(
    ['D:/kafa/AIProjects/MyKnowledegeAI/desktop/backend_entry.py'],
    pathex=['D:/kafa/AIProjects/MyKnowledegeAI'],
    binaries=[('D:/kafa/AIProjects/MyKnowledegeAI/.venv/Lib/site-packages/sqlite_vec/vec0.dll', 'sqlite_vec')],
    datas=datas,
    hiddenimports=['backend.main', 'uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto', 'uvicorn.protocols', 'uvicorn.protocols.http', 'uvicorn.protocols.http.auto', 'uvicorn.protocols.websockets', 'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan', 'uvicorn.lifespan.on', 'sqlite_vec', 'langgraph', 'mcp', 'pdfplumber', 'docx', 'pypdf', 'yt_dlp', 'backend.main', 'backend.mcp_server'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='MyKnowledgeAI-backend',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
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
    upx=True,
    upx_exclude=[],
    name='MyKnowledgeAI-backend',
)
