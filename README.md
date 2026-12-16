# Portal AI for Autodesk 3ds Max

AI architectural render enhancement, multi-object visual editing, local `1:1` masked inpainting, multi-camera batching, render queueing, and non-destructive PSD layer compositing directly inside **Autodesk 3ds Max** (`V-Ray`, `Corona`, and `Viewport`).

## Highlights (v1.4-beta2)
- **Multi-Provider AI Engine**:
  - **Google Gemini API** (Nano Banana 3, Nano Banana 2.1, Nano Banana Pro — up to 8K)
  - **RunningHub API** (Nano Banana 3 Edit & Upsample, Nano Banana 2.1 Official, Nano Banana 2 Lite)
  - **Antigravity CLI (`agy`)** & **Google Flow (`gflow`)** subscription quota modes
- **3-Pane Modern Studio UI**:
  - Collapsible & resizable panels, neutral charcoal theme, full **DPI Scaling** (`Auto` + `50%`–`200%` override in Settings), and screen-clamped window restore across multi-monitor setups.
  - Right dock with **History**, **Layers**, **Presets** (48+ categorized ArchViz presets + Atmosphere Mixer), and **Render Queue**.
- **Render Queue & Multi-Camera Batch**:
  - Queue additional prompts, batches, or scene cameras while rendering.
  - **Pause / Resume**, **Skip Current**, **Cancel All**, reorder (`▲`/`▼`), remove individual jobs, and 1-click **Retry** on failed/cancelled jobs.
  - **Camera Batch** automatically switches active 3ds Max cameras, captures each angle cleanly, suffixes filenames with camera names, and supports **Look-Lock from Camera #1**.
- **Nano Banana 3 Edit Studio**:
  - One-click **Analyze** segmentation, Box / Multi-Object Group Select, drag-to-move with resize/flip/rotate, queued multi-edits (**Move**, **Remove**, **Recolor**, **Prompt**), **Cutout**, **Split Layers**, and **Dense Maps** (Depth / Normals / Segmentation).
- **1:1 Cropped Masking & Non-Destructive Layers**:
  - Brush, Eraser, WireColor picker, Feather, live `Edit Mask`, A|B split / Ghost / Diff compare, and layered **PSD Export**.
- **Built-In GitHub Update Checker**:
  - Checks GitHub Releases automatically (once per 12h, configurable in **Settings → General**) with release notes viewer, **View on GitHub**, **Download `.mzp`**, and optional **1-Click Download & Install**.

## Installation (Drag & Drop `.mzp`)
1. Download the latest `PortalAI_v*.mzp` from **[GitHub Releases](https://github.com/NawrasRyhan/portal-ai-3dsmax/releases)**.
2. Drag and drop the `.mzp` directly into the **Autodesk 3ds Max** viewport.
   - Updating an existing installation preserves your `portal_ai.ini` (API keys, saved prompts, and preferences).
3. Add a toolbar button via **Customize → Customize User Interface → Toolbars → Category: "Portal AI" → Drag "Portal AI"** onto any toolbar.

## Running Unit Tests
```powershell
& "C:\Program Files\Autodesk\3ds Max 2026\Python\python.exe" -m unittest discover -s tests -p "test_core.py" -v
```
