"""Build a clean, drag-and-drop 3ds Max .mzp installer package for Portal AI."""

from __future__ import annotations

import os
import re
import zipfile

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
PKG_DIR = os.path.join(ROOT_DIR, "portal_ai")
DIST_DIR = os.path.join(ROOT_DIR, "dist")
_KEY_LEAK_RE = re.compile(r"AIza[0-9A-Za-z_-]{20,}")


def _read_version() -> str:
    init_path = os.path.join(PKG_DIR, "__init__.py")
    with open(init_path, "r", encoding="utf-8") as fh:
        text = fh.read()
    m = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', text)
    version = m.group(1) if m else "1.0"
    if not re.fullmatch(r"\d+(?:\.\d+){1,3}(?:-[A-Za-z0-9]+)?", version):
        raise RuntimeError(f"Invalid __version__ for MZP packaging: {version!r}")
    return version


MACRO_SCRIPT = r'''macroScript PortalAI_Open
    category:"Portal AI"
    toolTip:"Portal AI - AI Render Enhancement"
    buttonText:"Portal AI"
(
    on execute do (
        python.Execute "import os, sys, pymxs\np = os.path.join(str(pymxs.runtime.getDir(pymxs.runtime.Name('userScripts'))), 'PortalAI')\nif p not in sys.path: sys.path.insert(0, p)\nimport portal_ai; portal_ai.launch()"
    )
)
'''


def _build_mzp_run(version: str) -> str:
    # mzp.run expects a single numeric float (e.g. 1.42) for broadest 3ds Max compatibility
    base = version.split("-", 1)[0]
    parts = [p for p in base.split(".") if p.isdigit()]
    major = parts[0] if parts else "1"
    minor = parts[1] if len(parts) > 1 else "0"
    beta_match = re.search(r"beta(\d+)$", version)
    beta_num = int(beta_match.group(1)) if beta_match else 0
    numeric_ver = f"{major}.{minor}{beta_num}" if beta_num > 1 else f"{major}.{minor}"
    return (
        f'name "Portal AI v{version}"\n'
        'description "Free AI Render Enhancement, Clean Viewport, Atmosphere Mixer, 1:1 Masking & Layered PSD for 3ds Max"\n'
        f"version {numeric_ver}\n"
        "\n"
        'copy "PortalAI-Open.mcr" to "$userMacros"\n'
        'run "install_portal_ai.ms"\n'
        "clear temp on MAX exit\n"
    )


def _build_install_ms(version: str) -> str:
    return f'''(
    local srcDir = getFilenamePath (getSourceFileName())
    local srcPkg = srcDir + "portal_ai"
    if not (doesFileExist (srcPkg + "\\\\__init__.py")) do (
        messageBox ("Portal AI installer package is missing 'portal_ai\\\\__init__.py' at:\\n" + srcPkg) title:"Portal AI Installer Error"
        return false
    )

    local scriptsDir = getDir #userScripts
    local destRoot = scriptsDir + "\\\\PortalAI"
    local destPkg = destRoot + "\\\\portal_ai"
    makeDir destRoot all:true
    makeDir destPkg all:true

    -- Close any live Portal AI window safely before overwriting package files
    local prePy = "import importlib, os, shutil, sys, pymxs\\n"
    prePy += "old_mod = sys.modules.get('portal_ai')\\n"
    prePy += "if old_mod is not None:\\n"
    prePy += "    inst = getattr(old_mod, '_WINDOW_INSTANCE', None)\\n"
    prePy += "    if inst is not None:\\n"
    prePy += "        try:\\n"
    prePy += "            if not inst.close():\\n"
    prePy += "                raise RuntimeError('Please finish or cancel the active Portal AI generation before reinstalling.')\\n"
    prePy += "            inst.deleteLater()\\n"
    prePy += "        except RuntimeError as _exc:\\n"
    prePy += "            if 'before reinstalling' in str(_exc):\\n"
    prePy += "                raise\\n"
    prePy += "for k in [m for m in list(sys.modules.keys()) if m == 'portal_ai' or m.startswith('portal_ai.')]:\\n"
    prePy += "    del sys.modules[k]\\n"
    prePy += "pkg_dir = os.path.join(str(pymxs.runtime.getDir(pymxs.runtime.Name('userScripts'))), 'PortalAI', 'portal_ai')\\n"
    prePy += "for sub in ('__pycache__', 'portal_ai'):\\n"
    prePy += "    p = os.path.join(pkg_dir, sub)\\n"
    prePy += "    if os.path.isdir(p): shutil.rmtree(p, ignore_errors=True)\\n"
    prePy += "importlib.invalidate_caches()\\n"
    try (
        python.Execute prePy
    ) catch (
        messageBox ("Cannot update Portal AI right now:\\n" + (getCurrentException())) title:"Portal AI Install Cancelled"
        return false
    )

    for oldPy in (getFiles (destPkg + "\\\\*.py")) do deleteFile oldPy
    for f in (getFiles (srcPkg + "\\\\*.py")) do (
        local dst = destPkg + "\\\\" + (filenameFromPath f)
        if doesFileExist dst do deleteFile dst
        if not (copyFile f dst) do (
            messageBox ("Failed to copy file:\\n" + dst) title:"Portal AI Installer Error"
            return false
        )
    )

    -- Explicitly overwrite PortalAI-Open.mcr so macro updates never get skipped by mzp.run
    local srcMacro = srcDir + "PortalAI-Open.mcr"
    local macroPath = (getDir #userMacros) + "\\\\PortalAI-Open.mcr"
    if doesFileExist srcMacro do (
        if doesFileExist macroPath do deleteFile macroPath
        copyFile srcMacro macroPath
    )
    if doesFileExist macroPath do (
        try (fileIn macroPath) catch ()
    )

    local launchPy = "import importlib, os, sys, pymxs\\n"
    launchPy += "p = os.path.join(str(pymxs.runtime.getDir(pymxs.runtime.Name('userScripts'))), 'PortalAI')\\n"
    launchPy += "sys.path = [p] + [x for x in sys.path if os.path.normcase(os.path.abspath(x)) != os.path.normcase(os.path.abspath(p))]\\n"
    launchPy += "importlib.invalidate_caches()\\n"
    launchPy += "import portal_ai\\n"
    launchPy += "portal_ai.launch()\\n"

    try (
        python.Execute launchPy
        format "[Portal AI v{version}] Installed successfully!\\n"
        messageBox (
            "Portal AI v{version} installed successfully!\\n\\n" +
            "To add a toolbar button:\\n" +
            "Customize -> Customize User Interface -> Toolbars -> Category: Portal AI -> Drag 'Portal AI' onto any toolbar."
        ) title:"Portal AI v{version} Installed"
    ) catch (
        messageBox (
            "Portal AI v{version} files were copied, but auto-launch failed:\\n" +
            (getCurrentException())
        ) title:"Portal AI Install Warning"
    )
)
'''


def build_mzp() -> str:
    version = _read_version()
    os.makedirs(DIST_DIR, exist_ok=True)
    out_path = os.path.join(DIST_DIR, f"PortalAI_v{version}.mzp")
    tmp_out = out_path + ".tmp"
    pkg_real = os.path.realpath(PKG_DIR)

    py_files: list[str] = []
    for f in sorted(os.listdir(PKG_DIR)):
        if not f.endswith(".py"):
            continue
        full = os.path.join(PKG_DIR, f)
        if os.path.islink(full):
            raise RuntimeError(f"Refusing to package symlink inside portal_ai: {f}")
        if not os.path.isfile(full):
            continue
        real_f = os.path.realpath(full)
        if os.path.commonpath([real_f, pkg_real]) != pkg_real:
            raise RuntimeError(f"Refusing to package file outside portal_ai: {f}")
        with open(full, "r", encoding="utf-8") as fh:
            if _KEY_LEAK_RE.search(fh.read()):
                raise RuntimeError(f"Possible hardcoded API key detected in {f}")
        py_files.append(f)

    if not py_files:
        raise RuntimeError(f"No .py files found in {PKG_DIR}")

    try:
        with zipfile.ZipFile(tmp_out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            zf.writestr("mzp.run", _build_mzp_run(version))
            zf.writestr("PortalAI-Open.mcr", MACRO_SCRIPT)
            zf.writestr("install_portal_ai.ms", _build_install_ms(version))
            for fname in py_files:
                zf.write(os.path.join(PKG_DIR, fname), arcname=f"portal_ai/{fname}")

        # Verify archive integrity and cleanliness (explicit RuntimeErrors, never assert)
        with zipfile.ZipFile(tmp_out, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                raise RuntimeError(f"Corrupt entry in MZP: {bad}")
            names = zf.namelist()
            for req in ("mzp.run", "PortalAI-Open.mcr", "install_portal_ai.ms", "portal_ai/__init__.py"):
                if req not in names:
                    raise RuntimeError(f"Missing required MZP entry: {req}")
            bad_exts = (".ini", ".bak", ".pyc", ".pyo", ".png", ".jpg", ".jpeg", ".webp", ".bmp")
            for n in names:
                low = n.lower()
                if ".." in n or "__pycache__" in low or "history_cache" in low or low.endswith(bad_exts):
                    raise RuntimeError(f"Disallowed entry in MZP: {n}")

        os.replace(tmp_out, out_path)
    except Exception:
        if os.path.isfile(tmp_out):
            try:
                os.remove(tmp_out)
            except OSError:
                pass
        raise

    print(f"Built: {out_path} ({os.path.getsize(out_path):,} bytes, {len(names)} files)")
    return out_path


if __name__ == "__main__":
    build_mzp()
