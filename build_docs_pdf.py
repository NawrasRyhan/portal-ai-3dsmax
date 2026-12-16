"""Generate the print-ready Portal AI v1.30 User Guide PDF using PySide6 QTextDocument + QPrinter."""

from __future__ import annotations

import base64
import os
import sys

from PySide6 import QtCore, QtGui, QtPdf, QtPrintSupport, QtWidgets


OUTPUT_PDF = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "dist",
    "PortalAI_v1.30_User_Guide.pdf",
)
ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs_assets")


CSS = """
body {
    font-family: 'Segoe UI', Arial, sans-serif;
    font-size: 8.8pt;
    line-height: 1.32;
    color: #1F2937;
    margin: 0;
    padding: 0;
}

p {
    margin-top: 0;
    margin-bottom: 5px;
}

ul, ol {
    margin-top: 2px;
    margin-bottom: 5px;
    padding-left: 17px;
}

li {
    margin-bottom: 2.5px;
}

code {
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 8.0pt;
    background-color: #F3F4F6;
    color: #111827;
    padding: 0px 3px;
}

.chapter-break {
    page-break-before: always;
}

table.chapter-hdr {
    width: 100%;
    border-collapse: collapse;
    margin-bottom: 8px;
}

table.chapter-hdr td {
    padding-bottom: 4px;
    border-bottom: 2px solid #D4A853;
}

.chapter-tag {
    font-size: 7.6pt;
    font-weight: 700;
    letter-spacing: 1.2px;
    text-transform: uppercase;
    color: #9A6B16;
}

.chapter-title {
    font-size: 14.5pt;
    font-weight: 700;
    color: #18181B;
    margin-top: 1px;
}

.section-h3 {
    font-size: 9.9pt;
    font-weight: 700;
    color: #18181B;
    margin-top: 8px;
    margin-bottom: 3.5px;
}

.ui-btn {
    font-family: 'Segoe UI', Arial, sans-serif;
    font-size: 8.0pt;
    font-weight: 700;
    background-color: #EFECE6;
    color: #18181B;
    padding: 0px 4px;
}

.keycap {
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 7.8pt;
    font-weight: 700;
    background-color: #F4F4F5;
    color: #18181B;
    border: 1px solid #D4D4D8;
    padding: 0px 3.5px;
}

table.data-table {
    width: 100%;
    border-collapse: collapse;
    margin-top: 3px;
    margin-bottom: 7px;
    font-size: 8.2pt;
}

table.data-table th {
    background-color: #18181B;
    color: #F4F4F5;
    text-align: left;
    font-weight: 700;
    padding: 4px 6px;
    border: 1px solid #27272A;
}

table.data-table td {
    padding: 3.5px 6px;
    border: 1px solid #E5E7EB;
    vertical-align: top;
}

table.data-table tr.alt td {
    background-color: #F9FAFB;
}

table.callout {
    width: 100%;
    border-collapse: collapse;
    margin-top: 6px;
    margin-bottom: 6px;
    page-break-inside: avoid;
}

table.callout td.tip-cell {
    background-color: #FDF9EE;
    border: 1px solid #EBD7A7;
    border-left: 4px solid #D4A853;
    padding: 6px 9px;
    font-size: 8.3pt;
    color: #27272A;
}

table.callout td.note-cell {
    background-color: #F4F6FA;
    border: 1px solid #D7E0EE;
    border-left: 4px solid #3B82F6;
    padding: 6px 9px;
    font-size: 8.3pt;
    color: #1E293B;
}

table.toc-table {
    width: 100%;
    border-collapse: collapse;
    margin-top: 3px;
    margin-bottom: 8px;
    font-size: 8.4pt;
}

table.toc-table td {
    padding: 3.5px 6px;
    border-bottom: 1px solid #E5E7EB;
    vertical-align: top;
}

.toc-num {
    width: 24px;
    font-weight: 700;
    color: #9A6B16;
}

.toc-name {
    width: 205px;
    font-weight: 700;
    color: #18181B;
}

.toc-desc {
    color: #4B5563;
}

table.fig-card {
    margin-top: 7px;
    margin-bottom: 8px;
    border-collapse: collapse;
    border: 1px solid #CBD5E1;
    background-color: #F8FAFC;
    page-break-inside: avoid;
}

table.fig-card td.fig-img-cell {
    background-color: #F8FAFC;
    padding: 7px 8px 3px 8px;
    text-align: center;
    line-height: 1.0;
}

table.fig-card td.fig-cap-cell {
    background-color: #F8FAFC;
    padding: 2px 10px 6px 10px;
    font-size: 7.9pt;
    line-height: 1.28;
    color: #475569;
    font-style: italic;
    text-align: center;
}
"""


def figure_block(filename: str, fig_num: int, caption_html: str, width: int = 520) -> str:
    """Build a page-break-safe figure card embedding a local PNG screenshot as a data URI."""
    img_path = os.path.join(ASSETS_DIR, filename)
    if not os.path.isfile(img_path):
        raise FileNotFoundError(f"Missing documentation screenshot: {img_path}")
    qimg = QtGui.QImage(img_path)
    if qimg.isNull() or qimg.width() <= 0:
        raise RuntimeError(f"Unreadable documentation screenshot: {img_path}")
    height = max(1, int(round(width * (qimg.height() / float(qimg.width())))))
    with open(img_path, "rb") as fh:
        b64 = base64.b64encode(fh.read()).decode("ascii")
    return f"""
<table class="fig-card" align="center" cellspacing="0" cellpadding="0" style="page-break-inside: avoid;">
  <tr style="page-break-inside: avoid;">
    <td class="fig-img-cell" align="center" style="page-break-inside: avoid;">
      <img src="data:image/png;base64,{b64}" width="{int(width)}" height="{height}" />
    </td>
  </tr>
  <tr style="page-break-inside: avoid;">
    <td class="fig-cap-cell" align="center" style="page-break-inside: avoid;">
      <strong>Figure {fig_num}</strong> &mdash; {caption_html}
    </td>
  </tr>
</table>"""


def chapter_header(num: str, title_html: str, page_break: bool = True) -> str:
    brk = '<div class="chapter-break"></div>' if page_break else ""
    return f"""{brk}
<table class="chapter-hdr" width="100%" cellspacing="0" cellpadding="0">
  <tr>
    <td>
      <div class="chapter-tag">Chapter {num}</div>
      <div class="chapter-title">{title_html}</div>
    </td>
  </tr>
</table>"""


def build_html() -> str:
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
{CSS}
</style>
</head>
<body>

<!-- ===================== PAGE 1: COVER & CONTENTS ===================== -->
<table width="100%" cellspacing="0" cellpadding="0" style="background-color: #18181B; border: 1px solid #27272A; margin-bottom: 9px;">
  <tr>
    <td style="padding: 14px 18px 12px 18px;">
      <table width="100%" cellspacing="0" cellpadding="0">
        <tr>
          <td style="vertical-align: middle;">
            <div style="font-size: 7.8pt; font-weight: 700; letter-spacing: 1.4px; color: #D4A853; text-transform: uppercase; margin-bottom: 3px;">
              OFFICIAL USER MANUAL &amp; REFERENCE GUIDE
            </div>
            <div style="font-size: 21pt; font-weight: 700; color: #FAFAFA; line-height: 1.15; margin-bottom: 3px;">
              Portal AI <span style="color: #E2B45A;">v1.30</span>
            </div>
            <div style="font-size: 9.4pt; color: #D4D4D8; margin-bottom: 5px;">
              AI Architectural Visualization &amp; Nano Banana 3 Interactive Editing Studio for Autodesk 3ds Max
            </div>
          </td>
          <td align="right" style="vertical-align: top; width: 88px;">
            <table cellspacing="0" cellpadding="0" style="background-color: #27272A; border: 1px solid #D4A853;">
              <tr>
                <td style="padding: 4px 10px; text-align: center;">
                  <div style="font-size: 6.8pt; color: #D4D4D8; text-transform: uppercase; letter-spacing: 0.8px;">Release</div>
                  <div style="font-size: 10.5pt; font-weight: 700; color: #E2B45A;">v1.30</div>
                </td>
              </tr>
            </table>
          </td>
        </tr>
      </table>
      <table width="100%" cellspacing="0" cellpadding="0" style="border-top: 1px solid #3F3F46; margin-top: 3px;">
        <tr>
          <td style="padding-top: 6px; font-size: 8.1pt; color: #E4E4E7;">
            <span style="color: #E2B45A; font-weight: 700;">Compatible With:</span>
            &nbsp;Autodesk 3ds Max 2024–2026 &nbsp;&middot;&nbsp; Chaos V-Ray &nbsp;&middot;&nbsp; Chaos Corona &nbsp;&middot;&nbsp; 3ds Max Viewport
          </td>
        </tr>
      </table>
    </td>
  </tr>
</table>

<p style="font-size: 8.8pt; color: #374151; margin-bottom: 7px;">
  <strong>Portal AI v1.30</strong> integrates Google Gemini image generation, multi-camera Look-Lock batch rendering,
  cropped <code>1:1</code> masked inpainting, non-destructive compositing layers with Photoshop PSD export, and the
  <strong>Nano Banana 3 Interactive Edit Studio</strong> directly inside Autodesk 3ds Max.
</p>

<div class="section-h3" style="margin-top: 3px;">Table of Contents</div>
<table class="toc-table" width="100%">
  <tr>
    <td class="toc-num">01</td>
    <td class="toc-name">Overview &amp; Installation (.mzp)</td>
    <td class="toc-desc">System requirements, drag-and-drop .mzp install, toolbar setup, upgrades &amp; uninstall</td>
  </tr>
  <tr>
    <td class="toc-num">02</td>
    <td class="toc-name">Authentication, Models &amp; Cost</td>
    <td class="toc-desc">DPAPI key security, Nano Banana 3 / 2.1, Antigravity CLI, Thinking, BG mode &amp; live cost</td>
  </tr>
  <tr>
    <td class="toc-num">03</td>
    <td class="toc-name">Source Capture, Contours &amp; Cameras</td>
    <td class="toc-desc">V-Ray/Corona VFB, Viewport passes, live contour settings, Camera Switcher &amp; Look-Lock Batch</td>
  </tr>
  <tr>
    <td class="toc-num">04</td>
    <td class="toc-name">Prompting, References &amp; Batch</td>
    <td class="toc-desc">Vision-aware Enhance Prompt, Alignment Lock, Chain Turn, Reference Panel &amp; Batch Moods</td>
  </tr>
  <tr>
    <td class="toc-num">05</td>
    <td class="toc-name">Nano Banana 3 Edit Studio</td>
    <td class="toc-desc">One-shot multi-edit queue, Analyze &amp; Click, Box, Move/Flip/Rotate, Cutout, Split Layers, Maps &amp; 8K</td>
  </tr>
  <tr>
    <td class="toc-num">06</td>
    <td class="toc-name">Masking, Layers &amp; PSD Export</td>
    <td class="toc-desc">1:1 ROI inpainting, WireColor picker, non-destructive Edit Layers &amp; layered Photoshop PSD export</td>
  </tr>
  <tr>
    <td class="toc-num">07</td>
    <td class="toc-name">Preview Canvas, History &amp; Presets</td>
    <td class="toc-desc">A|B split, Ghost overlay, per-folder History &amp; restore, 48+ architectural presets &amp; Manager</td>
  </tr>
  <tr>
    <td class="toc-num">08</td>
    <td class="toc-name">Settings &amp; Keyboard Shortcuts</td>
    <td class="toc-desc">General, Notifications, Capture, Storage &amp; Cost tabs, plus complete keyboard shortcut reference</td>
  </tr>
</table>

<table class="callout" width="100%" style="margin-top: 6px;">
  <tr>
    <td class="tip-cell">
      <strong>Quick-Start Workflow (60 Seconds)</strong><br>
      1. Drop <code>PortalAI_v1.30.mzp</code> into 3ds Max &rarr; add the <strong>Portal AI</strong> toolbar button &rarr; enter your Gemini API key (or pick <strong>Antigravity CLI</strong>).<br>
      2. Choose <strong>V-Ray VFB</strong>, <strong>Corona VFB</strong>, or <strong>3ds Max Viewport</strong> and click <span class="ui-btn">Grab</span>.<br>
      3. Type a brief prompt (or click <span class="ui-btn">&#10024; Enhance Prompt</span>), attach optional References, and press <span class="keycap">Ctrl+Enter</span> to generate.
    </td>
  </tr>
</table>

<!-- ===================== PAGE 2: CHAPTER 1 ===================== -->
{chapter_header("01", "Overview &amp; Installation (<code>.mzp</code>)")}

<p>
  Portal AI uses a clean <strong>3-pane studio window</strong>: the left column manages Source capture, AI Model,
  References, and Prompting; the center canvas handles zoom/pan, A|B comparison, Mask painting, and Nano Banana 3
  Interactive Edit Studio overlays; and the right column houses <strong>History</strong>, <strong>Layers</strong>,
  and <strong>Presets</strong>.
</p>

{figure_block("01_main_workspace.png", 1, "Portal AI v1.30 3-pane workspace in Result mode with Prompt controls, active render canvas, and History thumbnail gallery.", width=520)}

<div class="section-h3">System Requirements</div>
<table class="data-table" width="100%">
  <tr>
    <th style="width: 26%;">Component</th>
    <th style="width: 74%;">Requirement</th>
  </tr>
  <tr>
    <td><strong>Host Software</strong></td>
    <td>Autodesk 3ds Max <strong>2024, 2025, or 2026</strong> on Windows (Python 3 with PySide2 or PySide6).</td>
  </tr>
  <tr class="alt">
    <td><strong>Renderers &amp; Views</strong></td>
    <td>Chaos V-Ray (VFB2), Chaos Corona (VFB), and native 3ds Max Nitrous Viewport (plus external image files).</td>
  </tr>
  <tr>
    <td><strong>AI Authentication</strong></td>
    <td>A <strong>Google Gemini API Key</strong> from Google AI Studio <em>or</em> signed-in <strong>Antigravity CLI (<code>agy</code>)</strong> with a Google Pro subscription (no API key or per-image API billing required).</td>
  </tr>
</table>

<div class="section-h3">Step-by-Step Installation</div>
<ol>
  <li><strong>Install the <code>.mzp</code> Package:</strong> Drag and drop <code>PortalAI_v1.30.mzp</code> directly into any 3ds Max viewport. Alternatively, go to <strong>Scripting &rarr; Run Script...</strong> and select <code>install.ms</code>.</li>
  <li><strong>Create Toolbar Button:</strong> Open <strong>Customize &rarr; Customize User Interface &rarr; Toolbars</strong>. Set <strong>Category</strong> to <code>Portal AI</code>, then drag <strong>Portal AI</strong> onto your preferred toolbar.</li>
  <li><strong>Launch &amp; Configure:</strong> Click the Portal AI toolbar icon. Expand <strong>API Key / Model</strong>, paste your Gemini API key and click <span class="ui-btn">Save Key</span> (or select <strong>Antigravity CLI</strong> from the Model dropdown), and pick an Output Folder.</li>
</ol>

<table class="callout" width="100%">
  <tr>
    <td class="tip-cell">
      <strong>Tip: Safe Upgrades &amp; Clean Uninstall</strong><br>
      Installing a newer <code>.mzp</code> updates plugin modules while preserving your DPAPI-encrypted API key,
      window preferences, and custom presets in <code>portal_ai.ini</code>. To uninstall cleanly, run
      <code>uninstall.ms</code> via <strong>Scripting &rarr; Run Script...</strong>.
    </td>
  </tr>
</table>

<!-- ===================== PAGE 3: CHAPTER 2 ===================== -->
{chapter_header("02", "Authentication, AI Models &amp; Cost Tracking")}

<div class="section-h3">Authentication &amp; DPAPI Key Encryption</div>
<p>
  Google AI Studio API keys are encrypted via <strong>Windows DPAPI</strong> (<code>CryptProtectData</code>, bound to
  your Windows user &amp; machine) inside <code>portal_ai.ini</code> in 3ds Max <code>userScripts</code>, with
  automatic <code>.bak</code> backups.
</p>

<div class="section-h3">Supported AI Models &amp; Estimated API Pricing</div>
<table class="data-table" width="100%">
  <tr>
    <th style="width: 21%;">Model</th>
    <th style="width: 24%;">Model ID</th>
    <th style="width: 14%;">Resolutions</th>
    <th style="width: 41%;">Capabilities &amp; Est. API Cost (USD / image)</th>
  </tr>
  <tr>
    <td><strong>Nano Banana 3</strong><br><span style="font-size: 7.5pt; color: #9A6B16;">Default Flagship</span></td>
    <td><code>gemini-nano-banana-3</code></td>
    <td>1K, 2K, 4K, 8K</td>
    <td>Full Edit Studio (Analyze/Click, Multi-Edit Queue, Cutout, Split Layers, Maps), Thinking &amp; BG modes. 1K ~$0.034 &middot; 2K ~$0.050 &middot; 4K ~$0.113 &middot; 8K ~$0.340</td>
  </tr>
  <tr class="alt">
    <td><strong>Nano Banana 2.1</strong></td>
    <td><code>gemini-nano-banana-2.1</code></td>
    <td>1K, 2K, 4K</td>
    <td>Fast photorealistic architectural generation. 1K ~$0.034 &middot; 2K ~$0.050 &middot; 4K ~$0.113</td>
  </tr>
  <tr>
    <td><strong>Nano Banana Pro</strong></td>
    <td><code>gemini-3-pro-image</code></td>
    <td>1K, 2K, 4K</td>
    <td>High-reasoning pro image model. 1K/2K ~$0.134 &middot; 4K ~$0.240</td>
  </tr>
  <tr class="alt">
    <td><strong>Nano Banana 2 Lite</strong></td>
    <td><code>gemini-3.1-flash-lite-image</code></td>
    <td>1K</td>
    <td>Ultra-fast 1K ideation and prompt testing. 1K ~$0.034</td>
  </tr>
  <tr>
    <td><strong>Antigravity CLI</strong><br><span style="font-size: 7.5pt; color: #2563EB;">Google Pro Mode</span></td>
    <td><code>antigravity-cli</code></td>
    <td>1K, 2K, 4K</td>
    <td>Uses signed-in local <code>agy</code> CLI Google Pro quota. <strong>$0.00</strong> per-image API billing.</td>
  </tr>
</table>

<div class="section-h3">Nano Banana 3 Controls &amp; Live Cost Tracker</div>
<ul>
  <li><strong>Thinking Levels (<code>Minimal</code> / <code>Medium</code> / <code>High</code>):</strong> Tunes spatial reasoning depth (<code>Minimal</code> for fast tests, <code>Medium</code> default, <code>High</code> for dense multi-edit queues).</li>
  <li><strong>Background Mode (<code>Auto</code> / <code>Opaque</code> / <code>Transparent</code>):</strong> Choose <code>Transparent</code> for isolated RGBA cutouts, signage, or foliage.</li>
  <li><strong>Live Cost Tracking:</strong> Shows per-run estimate and Session spend under <span class="ui-btn">Generate AI</span> (hover for Lifetime spend). Toggle or reset in <strong>Settings (<span class="ui-btn">&#9881;</span>) &rarr; Storage &amp; Cost</strong>.</li>
</ul>

<table class="callout" width="100%">
  <tr>
    <td class="note-cell">
      <strong>Note: Antigravity CLI (Google Pro) Mode</strong><br>
      Sign into the Antigravity CLI (<code>agy</code>) with your Google Pro account on Windows, then pick
      <strong>Antigravity CLI (No API Key)</strong> in the Model selector—no Gemini API key is required.
    </td>
  </tr>
</table>

<!-- ===================== PAGE 4: CHAPTER 3 ===================== -->
{chapter_header("03", "Source Capture, Contours &amp; 3ds Max Cameras")}

<div class="section-h3">Capture Sources &amp; Scene Helpers</div>
<ul>
  <li><strong>Sources:</strong> Grab from <strong>V-Ray VFB</strong> (tone-mapped RGB + Alpha or elements), <strong>Corona VFB</strong> (Beauty or elements + Alpha), or <strong>3ds Max Viewport</strong>.</li>
  <li><strong><span class="ui-btn">Setup Passes</span> &amp; <span class="ui-btn">Sky BG</span>:</strong> Auto-creates <code>Diffuse / SourceColor</code>, <code>AO</code>, and <code>WireColor</code> render elements. Toggle <strong>Sky BG</strong> to fill transparent alpha areas with a clean sky backdrop on grab.</li>
  <li><strong><span class="ui-btn">Send to VFB</span>:</strong> Pushes the active AI Result straight into V-Ray VFB as an <code>"AI Result"</code> layer.</li>
</ul>

<div class="section-h3">Viewport Passes &amp; Live Contour Settings (&#9881;)</div>
<table class="data-table" width="100%">
  <tr>
    <th style="width: 31%;">Viewport Pass</th>
    <th style="width: 69%;">Description</th>
  </tr>
  <tr>
    <td><strong>Clean Flat + Contours</strong></td>
    <td>Clean flat-shaded viewport materials overlaid with extracted architectural edge contours.</td>
  </tr>
  <tr class="alt">
    <td><strong>Clean + Contours (Fast)</strong></td>
    <td>Accelerated contour pass optimized for dense scenes and rapid camera look-dev.</td>
  </tr>
  <tr>
    <td><strong>Clean Flat (No Contours)</strong></td>
    <td>Pure flat material/clay colors without outlines—ideal for soft lighting or painterly restyling.</td>
  </tr>
  <tr class="alt">
    <td><strong>Active Viewport (Safe Frame)</strong></td>
    <td>Direct Nitrous viewport capture cropped precisely to the 3ds Max Safe Frame aspect ratio.</td>
  </tr>
</table>
<p>
  Click <span class="ui-btn">&#9881;</span> next to <strong>Pass</strong> to tune <strong>Strength</strong>, <strong>Threshold</strong>,
  <strong>Softness</strong>, <strong>Thickness</strong> (<code>1 px</code> / <code>2 px</code>), and <strong>Color</strong>
  with <em>instant live recomposite preview</em> on your grabbed Input. Toggle <strong>Keep Splines / Shapes</strong>,
  <strong>Viewport Ambient Occlusion</strong>, and <strong>Silhouettes Only</strong> for the next <span class="ui-btn">Re-grab</span>,
  or click <span class="ui-btn">Reset Defaults</span>.
</p>

{figure_block("02_contour_settings.png", 2, "Contour &amp; Viewport Settings dialog with live contour recomposite controls and Nitrous capture flags.", width=280)}

<div class="section-h3">3ds Max Camera Switcher &amp; Look-Lock Batch Cameras</div>
<p>
  Switch active 3ds Max cameras directly from the <strong>Cam</strong> dropdown (with optional auto-grab), or click
  <span class="ui-btn">Batch...</span> to render multiple cameras with <strong>Look-Lock Style Reference</strong>:
</p>
<ul>
  <li><strong>Auto-Lock from First Camera's Result:</strong> Renders Cam #1 first, then automatically feeds its result as a Look-Lock reference into Cam #2..N.</li>
  <li><strong>Lock using Selected Generated / Image Reference(s):</strong> Pick 1+ History results or disk images to lock look across all checked cameras.</li>
  <li><strong>Use Current References Panel only:</strong> Uses only the images currently loaded in your References panel.</li>
</ul>

{figure_block("03_camera_batch.png", 3, "Batch Render 3ds Max Cameras dialog showing scene camera selection, Auto-Lock mode, and History style references.", width=310)}

<div class="section-h3">External &amp; Clipboard Inputs</div>
<p>
  Load external renders via <span class="ui-btn">Load...</span>, paste via <span class="ui-btn">Paste</span>
  (<span class="keycap">Ctrl+Shift+V</span>), or <strong>drag-and-drop</strong> any <code>PNG</code>, <code>JPG</code>,
  <code>WebP</code>, <code>BMP</code>, or <code>TIF</code> onto the canvas.
</p>

<!-- ===================== PAGE 5: CHAPTER 4 ===================== -->
{chapter_header("04", "Prompting, References &amp; Batch Moods")}

<div class="section-h3">Prompt Editor &amp; Generation Modifiers</div>
<p>
  Drag the bottom grip handle under the Prompt box to resize it vertically. Combine architectural prompts with
  Portal AI's smart modifiers:
</p>
<table class="data-table" width="100%">
  <tr>
    <th style="width: 28%;">Control</th>
    <th style="width: 72%;">Behavior</th>
  </tr>
  <tr>
    <td><strong><span class="ui-btn">&#10024; Enhance Prompt</span> &amp; <span class="ui-btn">Undo</span></strong></td>
    <td>Vision-aware enhancement: inspects your grabbed Input plus active Reference images, then writes a focused 2–4 sentence architectural prompt (lighting direction, Kelvin temperature, PBR textures, dynamic range). Click <span class="ui-btn">Undo</span> to revert immediately.</td>
  </tr>
  <tr class="alt">
    <td><strong>Photorealism</strong></td>
    <td>Automatically adds photographic realism and natural camera dynamic-range cues (uncheck for sketches, clay, or stylized illustration passes).</td>
  </tr>
  <tr>
    <td><strong>Lock Alignment</strong></td>
    <td>Pads non-square inputs into a square frame before sending to the AI and crops back cleanly afterward, preserving strict camera framing and straight verticals.</td>
  </tr>
  <tr class="alt">
    <td><strong>Chain Turn</strong></td>
    <td>Chains the next generation onto the active Gemini conversation turn so iterative follow-up edits refine the current render instead of starting over.</td>
  </tr>
</table>

<div class="section-h3">References Panel (Style &amp; Material Locking)</div>
<p>
  Expand <strong>References</strong> to lock mood, material palettes, furniture pieces, or sky lighting across shots.
  Add multiple references via <span class="ui-btn">Add...</span>, <span class="keycap">Ctrl+V</span> clipboard paste,
  file drag-and-drop, or by clicking <span class="ui-btn">&rarr; Ref</span> on any generated Result.
</p>

<div class="section-h3">Batch Moods &amp; Variations (<span class="ui-btn">Batch...</span>)</div>
<p>
  Click <span class="ui-btn">Batch...</span> beside the Generate controls to open the non-modal <strong>Batch Queue</strong>:
</p>
<ul>
  <li><strong>Searchable Preset Queue:</strong> Filter presets by keyword or category pills with vector icons, and check multiple atmosphere/lighting presets to queue in one run.</li>
  <li><strong>Live Model Switcher &amp; Variations:</strong> Switch models inside the dialog and choose <code>1x</code>, <code>2x</code>, or <code>4x</code> variations per preset with live USD cost estimation.</li>
  <li><strong>Background Processing:</strong> Keep browsing History, zooming the canvas, or painting masks while the batch runs.</li>
</ul>

<table class="callout" width="100%">
  <tr>
    <td class="tip-cell">
      <strong>Pro-Tip: Rapid Look-Dev with Variations + Chain Turn</strong><br>
      Run a quick <code>2x</code> or <code>4x</code> Batch Mood test at <code>1K</code> or <code>2K</code> to select the strongest
      atmosphere, then enable <strong>Chain Turn</strong> (or <span class="ui-btn">&rarr; Ref</span>) to refine details
      and render final output at <code>4K</code> or <code>8K</code>.
    </td>
  </tr>
</table>

<!-- ===================== PAGE 6: CHAPTER 5 ===================== -->
{chapter_header("05", "Interactive Nano Banana 3 Edit Studio")}

<p>
  Click <span class="ui-btn">Edit</span> in the canvas toolbar to activate the <strong>Nano Banana 3 Edit Studio</strong>.
  Its <strong>One-Shot Multi-Edit Queue</strong> lets you combine spatial transforms (Move, Resize, Flip H, Rotate) and
  semantic edits (Remove, Recolor, Prompt/Replace) across multiple objects, executing everything in a
  <strong>single API call</strong> to save credits and keep lighting coherent.
</p>

<div class="section-h3">Edit Studio Toolbar Reference</div>
<table class="data-table" width="100%">
  <tr>
    <th style="width: 24%;">Tool / Action</th>
    <th style="width: 76%;">Function &amp; Usage</th>
  </tr>
  <tr>
    <td><strong><span class="ui-btn">&#10022; Analyze</span></strong></td>
    <td>Performs Google Flow-style scene object segmentation, detecting interactive objects across the render.</td>
  </tr>
  <tr class="alt">
    <td><strong><span class="ui-btn">Click</span></strong> (<span class="keycap">C</span>)</td>
    <td>Click any analyzed object to select and drag-move it directly. Hold <span class="keycap">Shift+Click</span> to group multiple objects into one combined selection.</td>
  </tr>
  <tr>
    <td><strong><span class="ui-btn">Box</span></strong> (<span class="keycap">X</span>)</td>
    <td>Draw an 8-handle resizable red selection box anywhere on the image. Hold <span class="keycap">Shift</span> on corner handles to lock aspect ratio.</td>
  </tr>
  <tr class="alt">
    <td><strong><span class="ui-btn">Move</span></strong> (<span class="keycap">M</span>)<br><span class="ui-btn">Flip H</span> &middot; <span class="ui-btn">&#10226; / 0&deg; / &#10227;</span></td>
    <td>Drag the selected box to its cyan target footprint, resize it, mirror horizontally (<span class="ui-btn">Flip H</span>), or rotate in 15&deg; steps (<span class="ui-btn">&#10226;</span> / <span class="ui-btn">&#10227;</span>; click <code>0&deg;</code> to reset).</td>
  </tr>
  <tr>
    <td><strong>Queue Actions</strong></td>
    <td>
      <span class="ui-btn">+ Move</span> queues Move/Resize/Flip/Rotate &middot;
      <span class="ui-btn">+ Remove</span> removes the object cleanly &middot;
      <strong>Color Swatch + <span class="ui-btn">+ Recolor</span></strong> applies an exact color &middot;
      <span class="ui-btn">+ Prompt</span> queues a custom replacement or local edit.
    </td>
  </tr>
  <tr class="alt">
    <td><strong><span class="ui-btn">Cutout</span></strong></td>
    <td>Extracts the selected object or box as an isolated transparent RGBA cutout layer.</td>
  </tr>
  <tr>
    <td><strong><span class="ui-btn">Split Layers...</span></strong></td>
    <td>Decomposes the scene into <strong>3 to 6 registered transparent RGBA layers</strong> (e.g., Foreground, Furniture, Architecture, Sky) with live cost readout.</td>
  </tr>
  <tr class="alt">
    <td><strong><span class="ui-btn">Maps &#9662;</span></strong></td>
    <td>Generates dense auxiliary maps directly from your image: <strong>Depth Map</strong>, <strong>3D Normals</strong>, or <strong>Instance Segmentation</strong>.</td>
  </tr>
  <tr>
    <td><strong><span class="ui-btn">8K</span></strong></td>
    <td>Direct native <strong>8K</strong> Nano Banana 3 upsample of the active image.</td>
  </tr>
</table>

<div class="section-h3">Editing, Toggling &amp; Restoring Queued Boxes</div>
<ul>
  <li><strong>Inline Edits &amp; Handles:</strong> Click any queued chip or canvas box to edit its prompt or color inline, or click <span class="ui-btn">Resize / Move</span> to adjust its source/target box handles.</li>
  <li><strong>Clean Before/After (<span class="ui-btn">Show Boxes</span> / <span class="keycap">H</span>):</strong> Toggle box visibility anytime. Boxes stay on <code>Input</code> while <code>Result</code> stays clean for Before/After comparison.</li>
  <li><strong>Restore &amp; History Persistence (<span class="ui-btn">&#8634; Restore (N)</span>):</strong> Brings back the last run's edit boxes with one click; History entries also save and auto-restore edit boxes.</li>
  <li><strong>Box Shortcuts:</strong> <span class="keycap">Ctrl+Z</span> / <span class="keycap">Ctrl+Y</span> (or <span class="keycap">Ctrl+Shift+Z</span>) to Undo/Redo, <span class="keycap">Ctrl+D</span> to duplicate a box + prompt, and <span class="keycap">Del</span> / <span class="keycap">Backspace</span> to remove.</li>
</ul>

{figure_block("04_edit_studio.png", 4, "Nano Banana 3 Edit Studio in Input mode with four queued operations (Move, Remove, Recolor, Prompt) and the inline box editor open on #4.", width=520)}

<!-- ===================== PAGE 7: CHAPTER 6 ===================== -->
{chapter_header("06", "Mask Painting, Non-Destructive Layers &amp; PSD Export")}

<div class="section-h3">Cropped 1:1 ROI Mask Painting (<span class="ui-btn">Mask</span>)</div>
<p>
  Toggle <span class="ui-btn">Mask</span> to regenerate a specific region while leaving the surrounding render untouched.
  Portal AI extracts a padded <code>1:1</code> square crop around your mask so Gemini works at maximum native detail on
  4K+ renders, then feathers the result seamlessly back into place.
</p>
<table class="data-table" width="100%">
  <tr>
    <th style="width: 26%;">Mask Control</th>
    <th style="width: 74%;">Purpose</th>
  </tr>
  <tr>
    <td><strong><span class="ui-btn">Brush</span> (<span class="keycap">B</span>) / <span class="ui-btn">Erase</span> (<span class="keycap">E</span>)</strong></td>
    <td>Paint or erase mask strokes directly on the canvas. Supports <span class="ui-btn">Undo</span>, <span class="ui-btn">Redo</span>, <span class="ui-btn">Invert</span>, and <span class="ui-btn">Clear</span>.</td>
  </tr>
  <tr class="alt">
    <td><strong><span class="ui-btn">WireColor...</span> Picker</strong></td>
    <td>Click any color ID from your 3ds Max <code>WireColor</code> pass to auto-select an entire object or material group with pixel-accurate edges.</td>
  </tr>
  <tr>
    <td><strong>Brush Size / Feather / Context Margin</strong></td>
    <td>Adjust <strong>Brush Size</strong> (or press <span class="keycap">[</span> / <span class="keycap">]</span> / <span class="keycap">Shift+Wheel</span>), <strong>Feather</strong> for soft blend falloff, and <strong>Context Margin</strong> to control how much surrounding lighting context is sent to Gemini.</td>
  </tr>
</table>

{figure_block("05_mask_and_layers.png", 5, "Mask painting bar with 1:1 ROI crop preview alongside the non-destructive Layers stack and PSD Export controls.", width=520)}

<div class="section-h3">Non-Destructive Edit Layers (<span class="ui-btn">Layers</span> Tab)</div>
<p>
  Build flexible multi-pass composites in the right-hand <strong>Layers</strong> tab without overwriting your base render:
</p>
<ul>
  <li><strong>Stack Layers:</strong> Click <span class="ui-btn">+ Result</span> or <span class="ui-btn">+ Input</span> (or right-click a History entry &rarr; <em>Add as Edit Layer</em>) to append non-destructive layers.</li>
  <li><strong>Live Layer Adjustments:</strong> Toggle visibility, adjust <strong>Opacity</strong>, edge <strong>Feather</strong>, and <strong>X / Y Offset</strong>, toggle <strong>Show/Hide Mask</strong>, and click <strong>Edit Mask</strong> to brush or refine a layer's mask live over the composite Result.</li>
  <li><strong>History Persistence:</strong> Complete layer stacks and masks are saved inside History entries for non-destructive reopening.</li>
</ul>

<div class="section-h3">Layered Photoshop PSD Export</div>
<p>
  Click <strong>Export PSD...</strong> to save your entire compositing stack as a native multi-layer Adobe Photoshop
  <code>.psd</code> file on a background thread. Portal AI preserves <strong>full uncut layer pixels alongside editable
  alpha masks</strong> for every Edit Layer, enabling instant non-destructive post-production in Photoshop.
</p>

<table class="callout" width="100%">
  <tr>
    <td class="tip-cell">
      <strong>Tip: Exact Pixel Match for 3ds Max / VFB Compositing</strong><br>
      In <strong>Settings &rarr; General</strong>, set <strong>Saved Output Size</strong> to <em>Match 3ds Max grab size</em>
      whenever you need exported images to align 1:1 with your V-Ray or Corona render elements.
    </td>
  </tr>
</table>

<!-- ===================== PAGE 8: CHAPTER 7 ===================== -->
{chapter_header("07", "Preview Canvas, History &amp; Presets")}

<div class="section-h3">Preview Canvas &amp; Comparison Tools</div>
<table class="data-table" width="100%">
  <tr>
    <th style="width: 25%;">Canvas Control</th>
    <th style="width: 75%;">Function</th>
  </tr>
  <tr>
    <td><strong><span class="ui-btn">Input</span> / <span class="ui-btn">Result</span></strong></td>
    <td>Inspect the source grab (<span class="keycap">1</span>) or AI result (<span class="keycap">2</span>). Press <span class="keycap">\</span> or <span class="keycap">`</span> to toggle rapidly between Input and Result.</td>
  </tr>
  <tr class="alt">
    <td><strong><span class="ui-btn">A|B</span> Split</strong> (<span class="keycap">A</span>)</td>
    <td>Interactive draggable divider comparing Input vs. Result. Hold <span class="keycap">Ctrl+Click</span> on any two History entries to run a custom A|B comparison between two different AI generations.</td>
  </tr>
  <tr>
    <td><strong><span class="ui-btn">Ghost</span> Overlay</strong></td>
    <td>Overlays a semi-transparent Input/wireframe ghost onto the Result to verify geometric alignment and proportions.</td>
  </tr>
  <tr class="alt">
    <td><strong><span class="ui-btn">Fit</span> (<span class="keycap">F</span>) / <span class="ui-btn">100%</span></strong></td>
    <td>Zoom to fit the window or inspect native 1:1 pixels. Use Mouse Wheel to zoom and Middle/Right drag to pan.</td>
  </tr>
</table>

{figure_block("06_ab_compare.png", 6, "Interactive A|B split comparison showing Clean Flat + Contours Input (left) vs. Nano Banana 3 Result (right).", width=520)}

<div class="section-h3">Per-Folder History Tab</div>
<ul>
  <li><strong>Per-Folder Isolation:</strong> Each output folder maintains its own <code>PortalAI_history.txt</code> log with thumbnails, prompts, and metadata. Cached Input grabs default to <strong>Unlimited</strong> retention so older jobs remain reproducible.</li>
  <li><strong>Filters &amp; Search:</strong> Filter by <code>All</code>, <code>&#9733; Starred</code>, or <code>Layers</code>, and search across saved prompts.</li>
  <li><strong>Non-Destructive Browsing While Generating:</strong> Browse past renders freely while an active job runs. When the new render finishes, a clickable <span class="ui-btn">&#10022; New #N ready</span> pill alerts you; press <span class="keycap">Esc</span> anytime to exit History override.</li>
  <li><strong>Full State Restoration &amp; Context Menu:</strong> Loading a History item restores its prompt, Edit Layers, and Nano Banana 3 Edit Boxes. Right-click any entry for <em>Use as Input</em>, <em>Use as Reference</em>, <em>Add as Edit Layer</em>, <em>Star</em>, <em>Compare</em>, or <em>Open in Explorer</em>.</li>
</ul>

<div class="section-h3">Presets Tab &amp; Custom Preset Manager</div>
<p>
  Explore <strong>48+ built-in ArchViz presets</strong> organized into <em>Lighting &amp; Sky</em>, <em>Weather &amp; Seasons</em>,
  <em>Add &amp; Populate</em>, <em>Materials &amp; Cleanup</em>, <em>Render &amp; Styles</em>, and <em>Custom</em>. Filter by
  search text, enable <strong>Append Mode</strong> to combine multiple preset phrases into one prompt, and click
  <span class="ui-btn">Save Preset...</span> or open the <strong>Presets Manager</strong> to curate custom studio presets.
</p>

<!-- ===================== PAGE 9: CHAPTER 8 (SETTINGS) ===================== -->
{chapter_header("08", "Settings (&#9881;) &amp; Preferences")}

<p>
  Click the <span class="ui-btn">&#9881;</span> Settings icon in the top bar to configure capture automation, output sizing,
  completion alerts, disk cache limits, and API cost tracking across four dedicated tabs.
</p>

<div class="section-h3">Settings Dialog Reference (4 Tabs)</div>
<table class="data-table" width="100%">
  <tr>
    <th style="width: 20%;">Tab</th>
    <th style="width: 80%;">Configuration Options</th>
  </tr>
  <tr>
    <td><strong>General</strong></td>
    <td>
      &bull; <strong>Auto-Grab before Generate:</strong> Automatically captures the latest Viewport/VFB frame before sending to AI.<br>
      &bull; <strong>Viewport only:</strong> Optional sub-setting to skip V-Ray / Corona VFB during auto-grab.<br>
      &bull; <strong>Auto-Grab when switching 3ds Max Camera:</strong> Refreshes Input automatically whenever you pick a camera in the Cam dropdown.<br>
      &bull; <strong>Confirm before discarding unsaved Edit Layers:</strong> Prevents accidental layer loss.<br>
      &bull; <strong>Saved Output Size:</strong> Choose <em>Full AI resolution (2K / 4K / 8K)</em> or <em>Match 3ds Max grab size (for 1:1 compositing)</em>.<br>
      &bull; <strong>Default Model &amp; Default Resolution:</strong> Sets your startup model and resolution preset.
    </td>
  </tr>
  <tr class="alt">
    <td><strong>Notifications</strong></td>
    <td>
      &bull; <strong>Live elapsed timer:</strong> Displays active generation duration (e.g., <code>Generating 4K &middot; 18s</code>).<br>
      &bull; <strong>Completion sound:</strong> Plays a subtle audio chime when generation finishes.<br>
      &bull; <strong>Flash Windows taskbar:</strong> Highlights the 3ds Max / Portal AI taskbar button when a background render completes.<br>
      &bull; <strong>Notify on every Batch image:</strong> When unchecked, notifies once when the entire batch finishes.
    </td>
  </tr>
  <tr>
    <td><strong>Capture</strong></td>
    <td>
      &bull; Displays a live summary of your active Viewport Contour &amp; Capture defaults.<br>
      &bull; Includes a direct shortcut button: <span class="ui-btn">Open Live Contour &amp; Viewport Settings...</span>.
    </td>
  </tr>
  <tr class="alt">
    <td><strong>Storage &amp; Cost</strong></td>
    <td>
      &bull; <strong>Cached Input Retention:</strong> Choose <em>Keep All (Unlimited)</em> (default), <em>Last 30</em>, <em>Last 100</em>, or <em>Last 250 Inputs</em>.<br>
      &bull; <strong>Temp Cache Manager:</strong> Shows live temp cache disk footprint with a one-click <span class="ui-btn">Clear Temp Cache</span> button.<br>
      &bull; <strong>Cost Tracking:</strong> Toggle <em>Show Cost Estimate under Generate button</em>, view Session &amp; Lifetime spend totals, and click <span class="ui-btn">Reset Session Spend</span> or <span class="ui-btn">Reset Lifetime Spend</span>.
    </td>
  </tr>
</table>

{figure_block("07_settings_dialog.png", 7, "Tabbed Settings dialog (General tab) showing Auto-Grab automation, Saved Output Size, and startup defaults.", width=330)}

<table class="callout" width="100%">
  <tr>
    <td class="tip-cell">
      <strong>Tip: Portable &amp; Safe Configuration</strong><br>
      All settings persist automatically to <code>portal_ai.ini</code> in your 3ds Max <code>userScripts</code> folder,
      with an automatic <code>portal_ai.ini.bak</code> backup maintained on every save.
    </td>
  </tr>
</table>

<!-- ===================== PAGE 10: KEYBOARD SHORTCUTS ===================== -->
<div class="chapter-break"></div>
<table class="chapter-hdr" width="100%" cellspacing="0" cellpadding="0">
  <tr>
    <td>
      <div class="chapter-tag">Chapter 08 &middot; Quick Reference</div>
      <div class="chapter-title">Complete Keyboard Shortcuts</div>
    </td>
  </tr>
</table>

<table class="data-table" width="100%">
  <tr>
    <th style="width: 22%;">Context</th>
    <th style="width: 25%;">Shortcut</th>
    <th style="width: 53%;">Action</th>
  </tr>
  <tr>
    <td rowspan="4"><strong>Actions &amp; Clipboard</strong></td>
    <td><span class="keycap">Ctrl+Enter</span></td>
    <td>Run <strong>Generate AI</strong> (active even while editing text in Prompt box)</td>
  </tr>
  <tr class="alt">
    <td><span class="keycap">Ctrl+C</span></td>
    <td>Copy current AI Result image to Windows clipboard</td>
  </tr>
  <tr>
    <td><span class="keycap">Ctrl+Shift+V</span></td>
    <td>Paste clipboard image as active <strong>Input</strong></td>
  </tr>
  <tr class="alt">
    <td><span class="keycap">Ctrl+V</span></td>
    <td>Paste clipboard image into <strong>References</strong> panel</td>
  </tr>
  <tr>
    <td rowspan="5"><strong>Preview &amp; Compare</strong></td>
    <td><span class="keycap">A</span></td>
    <td>Toggle <strong>A|B</strong> draggable split comparison</td>
  </tr>
  <tr class="alt">
    <td><span class="keycap">1</span> &nbsp;/&nbsp; <span class="keycap">2</span></td>
    <td>Switch canvas directly to <strong>Input</strong> (<code>1</code>) or <strong>Result</strong> (<code>2</code>)</td>
  </tr>
  <tr>
    <td><span class="keycap">\</span> &nbsp;or&nbsp; <span class="keycap">`</span></td>
    <td>Quick toggle between <strong>Input</strong> and <strong>Result</strong></td>
  </tr>
  <tr class="alt">
    <td><span class="keycap">F</span></td>
    <td><strong>Fit</strong> canvas image to viewport</td>
  </tr>
  <tr>
    <td><span class="keycap">Esc</span></td>
    <td>Exit temporary History preview override back to live view</td>
  </tr>
  <tr class="alt">
    <td rowspan="4"><strong>Mask Painting</strong></td>
    <td><span class="keycap">B</span> &nbsp;/&nbsp; <span class="keycap">E</span></td>
    <td>Activate Mask mode with <strong>Brush</strong> (<code>B</code>) or <strong>Eraser</strong> (<code>E</code>)</td>
  </tr>
  <tr>
    <td><span class="keycap">[</span> / <span class="keycap">]</span> or <span class="keycap">Shift+Wheel</span></td>
    <td>Decrease / Increase mask brush size</td>
  </tr>
  <tr class="alt">
    <td><span class="keycap">M</span></td>
    <td>Toggle Mask overlay visibility (when Edit Studio is closed)</td>
  </tr>
  <tr>
    <td><span class="keycap">Ctrl+Z</span> &nbsp;/&nbsp; <span class="keycap">Ctrl+Y</span></td>
    <td>Undo / Redo mask strokes (also <span class="keycap">Ctrl+Shift+Z</span> for Redo)</td>
  </tr>
  <tr class="alt">
    <td rowspan="5"><strong>Edit Studio</strong><br><span style="font-size: 7.4pt; color: #6B7280;">(when Edit active)</span></td>
    <td><span class="keycap">C</span> &nbsp;/&nbsp; <span class="keycap">X</span> &nbsp;/&nbsp; <span class="keycap">M</span></td>
    <td>Select <strong>Click</strong> (segmented), <strong>Box</strong>, or <strong>Move</strong> tool</td>
  </tr>
  <tr>
    <td><span class="keycap">H</span></td>
    <td>Toggle <strong>Show Boxes</strong> overlay on/off</td>
  </tr>
  <tr class="alt">
    <td><span class="keycap">Ctrl+D</span></td>
    <td>Duplicate selected Edit Box and its prompt/settings</td>
  </tr>
  <tr>
    <td><span class="keycap">Del</span> / <span class="keycap">Backspace</span></td>
    <td>Remove selected Edit Box or clear active box selection</td>
  </tr>
  <tr class="alt">
    <td><span class="keycap">Ctrl+Z</span> &nbsp;/&nbsp; <span class="keycap">Ctrl+Y</span></td>
    <td>Undo / Redo queued Edit Studio boxes (also <span class="keycap">Ctrl+Shift+Z</span>)</td>
  </tr>
</table>

<table class="callout" width="100%">
  <tr>
    <td class="note-cell">
      <strong>Note: Focus-Safe Shortcut Handling</strong><br>
      Single-key shortcuts yield automatically whenever a text field or inline box editor has keyboard focus, while
      <span class="keycap">Ctrl+Enter</span> triggers <strong>Generate AI</strong> from anywhere inside Portal AI.
    </td>
  </tr>
</table>

</body>
</html>
"""


def render_pdf(output_path: str) -> int:
    """Render the HTML manual into a vector A4 PDF and return verified page count."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication(sys.argv)

    printer = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.HighResolution)
    printer.setOutputFormat(QtPrintSupport.QPrinter.PdfFormat)
    printer.setOutputFileName(output_path)

    page_layout = QtGui.QPageLayout(
        QtGui.QPageSize(QtGui.QPageSize.A4),
        QtGui.QPageLayout.Portrait,
        QtCore.QMarginsF(14.0, 14.0, 14.0, 14.0),
        QtGui.QPageLayout.Millimeter,
    )
    printer.setPageLayout(page_layout)
    printer.setDocName("Portal AI v1.30 User Guide")
    printer.setCreator("Portal AI Documentation Builder")

    doc = QtGui.QTextDocument()
    doc.setDefaultFont(QtGui.QFont("Segoe UI", 9))
    doc.setHtml(build_html())
    doc.print_(printer)

    pdf = QtPdf.QPdfDocument()
    pdf.load(output_path)
    return pdf.pageCount()


def main() -> int:
    pages = render_pdf(OUTPUT_PDF)
    if not os.path.isfile(OUTPUT_PDF):
        print(f"ERROR: PDF was not created at {OUTPUT_PDF}", file=sys.stderr)
        return 1
    size_bytes = os.path.getsize(OUTPUT_PDF)
    with open(OUTPUT_PDF, "rb") as f:
        header = f.read(5)
    if header != b"%PDF-":
        print(f"ERROR: Invalid PDF header {header!r}", file=sys.stderr)
        return 1
    print(f"OK: {OUTPUT_PDF} | pages={pages} | size={size_bytes} bytes | header={header.decode('ascii')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
