-- Portal AI Uninstaller for Autodesk 3ds Max

(
    python.Execute "import os, shutil, sys, pymxs\nif 'portal_ai' in sys.modules:\n    w = getattr(sys.modules['portal_ai'], '_WINDOW_INSTANCE', None)\n    if w is not None:\n        try: w.close()\n        except Exception: pass\np = os.path.join(str(pymxs.runtime.getDir(pymxs.runtime.Name('userScripts'))), 'PortalAI')\nif os.path.isdir(p): shutil.rmtree(p, ignore_errors=True)"

    local macrosDir = getDir #userMacros
    local mcrPath = macrosDir + "\\PortalAI-Open.mcr"
    if (doesFileExist mcrPath) do deleteFile mcrPath

    local iniPath = (getDir #userScripts) + "\\portal_ai.ini"
    local msg = "Portal AI scripts and macro have been removed.\n\n"
    msg += "Your settings/API key file was preserved at:\n" + iniPath + "\n"
    msg += "Delete it manually if you wish to remove saved settings."
    messageBox msg title:"Portal AI Uninstalled"
)
