# PyInstaller one-folder build. Keep only explicitly selected project data.
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

datas = [
    ("app.py", "."),
    ("data", "data"),
    (".streamlit/config.toml", ".streamlit"),
    ("components/geo_map.js", "components"),
    ("components/geo_map.css", "components"),
    ("components/vendor", "components/vendor"),
    (".env.example", "."),
]
for package in ("streamlit", "plotly", "pydeck", "altair"):
    datas += collect_data_files(package)
for package in ("streamlit", "numpy", "pandas", "scipy", "plotly", "networkx", "requests", "python-dotenv"):
    datas += copy_metadata(package)

hidden = ["app", "uvicorn.logging", "uvicorn.protocols.http.h11_impl", "uvicorn.protocols.websockets.websockets_impl",
          "uvicorn.lifespan.on", "uvicorn.loops.asyncio"]
hidden += collect_submodules("streamlit", filter=lambda name: ".testing" not in name)
analysis = Analysis(["launcher.py"], pathex=["."], binaries=[], datas=datas, hiddenimports=hidden,
                    hookspath=[], hooksconfig={}, runtime_hooks=[],
                    excludes=["pytest", "IPython", "matplotlib", "tkinter", "torch", "tensorflow"], noarchive=False)
archive = PYZ(analysis.pure)
exe = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="MINOR", debug=False, strip=False,
          upx=False, console=True, icon="assets/minor.ico")
collect = COLLECT(exe, analysis.binaries, analysis.datas, strip=False, upx=False, name="MINOR")

