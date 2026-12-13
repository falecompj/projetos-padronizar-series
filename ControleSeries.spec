# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['padronizar_nomes_gui.py'],
    pathex=[],
    binaries=[],
    datas=[('C:/Projetos/padronizar-series/icone.ico', '.'), ('C:/Projetos/.env', '.')],
    hiddenimports=['padronizar_db', 'padronizar_telas', 'padronizar_extras', 'padronizar_painel', 'padronizar_bot', 'legendas_serie', 'legendas_busca', 'legendas_client', 'requests'],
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
    a.binaries,
    a.datas,
    [],
    name='ControleSeries',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['C:/Projetos/padronizar-series/icone.ico'],
)
