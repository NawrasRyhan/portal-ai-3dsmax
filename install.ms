-- Portal AI Installer for Autodesk 3ds Max
-- Run via: Scripting -> Run Script... -> install.ms

fn installPortalAI =
(
    local srcDir = getFilenamePath (getSourceFileName())
    local srcPkg = srcDir + "portal_ai"
    if not (doesFileExist (srcPkg + "\\__init__.py")) do (
        messageBox ("Could not find 'portal_ai' folder next to install.ms:\n" + srcPkg) title:"Portal AI Installer"
        return false
    )

    local scriptsDir = getDir #userScripts
    local macrosDir = getDir #userMacros
    local destRoot = scriptsDir + "\\PortalAI"
    local destPkg = destRoot + "\\portal_ai"

    makeDir destRoot all:true
    makeDir destPkg all:true
    makeDir macrosDir all:true

    -- Remove stale .py files and __pycache__ before copying
    for oldPy in (getFiles (destPkg + "\\*.py")) do deleteFile oldPy
    python.Execute "import os, shutil, sys, pymxs\np = os.path.join(str(pymxs.runtime.getDir(pymxs.runtime.Name('userScripts'))), 'PortalAI', 'portal_ai', '__pycache__')\nif os.path.isdir(p): shutil.rmtree(p, ignore_errors=True)"

    local pyFiles = getFiles (srcPkg + "\\*.py")
    for f in pyFiles do (
        local fname = filenameFromPath f
        local dst = destPkg + "\\" + fname
        if not (copyFile f dst) do (
            messageBox ("Failed to copy file:\n" + dst) title:"Portal AI Installer"
            return false
        )
    )

    -- Macro resolves userScripts dynamically inside Python (safe for spaces/apostrophes)
    local mcrPath = macrosDir + "\\PortalAI-Open.mcr"
    local mcrFile = createFile mcrPath
    if mcrFile == undefined do (
        messageBox ("Could not write MacroScript file:\n" + mcrPath) title:"Portal AI Installer"
        return false
    )
    format "macroScript PortalAI_Open\n" to:mcrFile
    format "    category:\"Portal AI\"\n" to:mcrFile
    format "    toolTip:\"Portal AI - AI Render Enhancement\"\n" to:mcrFile
    format "    buttonText:\"Portal AI\"\n" to:mcrFile
    format "(\n" to:mcrFile
    format "    on execute do (\n" to:mcrFile
    format "        python.Execute \"import os, sys, pymxs\\np = os.path.join(str(pymxs.runtime.getDir(pymxs.runtime.Name('userScripts'))), 'PortalAI')\\nif p not in sys.path: sys.path.insert(0, p)\\nimport portal_ai; portal_ai.launch()\"\n" to:mcrFile
    format "    )\n" to:mcrFile
    format ")\n" to:mcrFile
    close mcrFile

    fileIn mcrPath

    -- Clear any cached portal_ai modules if reinstalling in a live session
    python.Execute "import sys\nfor k in [m for m in sys.modules if m == 'portal_ai' or m.startswith('portal_ai.')]: del sys.modules[k]"

    local msg = "Portal AI has been installed!\n\n"
    msg += "To add the toolbar button:\n"
    msg += "1. Customize -> Customize User Interface...\n"
    msg += "2. Open the Toolbars tab\n"
    msg += "3. Select Category: \"Portal AI\"\n"
    msg += "4. Drag \"Portal AI\" onto any toolbar\n\n"
    msg += "Launch Portal AI now?"

    if (queryBox msg title:"Portal AI Installed") do (
        macros.run "Portal AI" "PortalAI_Open"
    )
    true
)

installPortalAI()
