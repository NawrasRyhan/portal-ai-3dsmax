"""GitHub Releases update checker, changelog viewer, and optional 1-click .mzp updater."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import re
import shutil
import tempfile
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse
import urllib.request
import zipfile

from . import __version__
from .dpi import dp, fit_dialog_to_screen
from .qt_compat import Qt, QtCore, QtGui, QtWidgets, Signal, Slot
from .styles import get_dark_stylesheet

GITHUB_REPO = "NawrasRyhan/portal-ai-3dsmax"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"
UPDATE_CHECK_INTERVAL_SEC = 12 * 3600

_TRUSTED_DOWNLOAD_HOSTS = {
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
}

_VER_RE = re.compile(
    r"^[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-._]?(alpha|a|beta|b|rc)(\d*))?$"
)


@dataclass(frozen=True)
class ReleaseInfo:
    """Metadata for a GitHub Release."""

    version: str
    tag_name: str
    title: str
    notes: str
    html_url: str
    mzp_url: str = ""
    mzp_name: str = ""
    mzp_size: int = 0
    published_at: str = ""
    prerelease: bool = False


def parse_version_key(version: str) -> Tuple[int, int, int, int, int]:
    """Parse version strings like '1.4-beta2', 'v1.4', '1.5.1' into a sortable tuple.

    Pre-release ordering: alpha (0) < beta (1) < rc (2) < stable (3).
    """
    text = str(version or "").strip()
    m = _VER_RE.match(text)
    if not m:
        nums = [int(n) for n in re.findall(r"\d+", text)[:3]]
        while len(nums) < 3:
            nums.append(0)
        return (nums[0], nums[1], nums[2], 3, 0)
    major = int(m.group(1) or 0)
    minor = int(m.group(2) or 0)
    patch = int(m.group(3) or 0)
    pre_kind = (m.group(4) or "").lower()
    pre_num_raw = m.group(5) or ""
    if not pre_kind:
        return (major, minor, patch, 3, 0)
    rank = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "rc": 2}.get(pre_kind, 1)
    pre_num = int(pre_num_raw) if pre_num_raw.isdigit() else 1
    return (major, minor, patch, rank, pre_num)


def is_newer_version(remote_version: str, current_version: str = __version__) -> bool:
    """Return True when remote_version is strictly newer than current_version."""
    if not str(remote_version or "").strip():
        return False
    return parse_version_key(remote_version) > parse_version_key(current_version)


def is_trusted_github_url(url: str, repo: str = GITHUB_REPO) -> bool:
    """Validate that a download or release URL points strictly to GitHub over HTTPS."""
    try:
        parsed = urlparse(str(url or "").strip())
    except Exception:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").lower()
    if host not in _TRUSTED_DOWNLOAD_HOSTS:
        return False
    if host == "github.com":
        repo_prefix = f"/{repo.strip('/')}/".lower()
        return parsed.path.lower().startswith(repo_prefix)
    return True


def _pick_best_release(items: List[Dict[str, Any]], repo: str = GITHUB_REPO) -> Optional[ReleaseInfo]:
    """Select the highest non-draft release from GitHub Releases API JSON."""
    best: Optional[ReleaseInfo] = None
    best_key: Optional[Tuple[int, int, int, int, int]] = None
    for rel in items:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        tag = str(rel.get("tag_name") or "").strip()
        if not tag:
            continue
        ver = tag.lstrip("vV")
        key = parse_version_key(ver)
        if best_key is not None and key <= best_key:
            continue

        mzp_url = ""
        mzp_name = ""
        mzp_size = 0
        for asset in rel.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            aname = str(asset.get("name") or "")
            aurl = str(asset.get("browser_download_url") or "")
            if aname.lower().endswith(".mzp") and is_trusted_github_url(aurl, repo=repo):
                mzp_url = aurl
                mzp_name = os.path.basename(aname)
                mzp_size = int(asset.get("size") or 0)
                break

        html_url = str(rel.get("html_url") or f"https://github.com/{repo}/releases/tag/{tag}")
        if not is_trusted_github_url(html_url, repo=repo):
            html_url = f"https://github.com/{repo}/releases"

        best = ReleaseInfo(
            version=ver,
            tag_name=tag,
            title=str(rel.get("name") or tag).strip(),
            notes=str(rel.get("body") or "").strip(),
            html_url=html_url,
            mzp_url=mzp_url,
            mzp_name=mzp_name,
            mzp_size=mzp_size,
            published_at=str(rel.get("published_at") or "")[:10],
            prerelease=bool(rel.get("prerelease", False)),
        )
        best_key = key
    return best


def fetch_latest_release(
    repo: str = GITHUB_REPO,
    *,
    timeout_s: float = 6.0,
    no_cache: bool = False,
) -> Optional[ReleaseInfo]:
    """Fetch the newest non-draft GitHub Release (supports both stable and beta tags)."""
    api_url = f"https://api.github.com/repos/{repo}/releases?per_page=10"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"PortalAI-3dsMax/{__version__}",
    }
    if no_cache:
        headers["Cache-Control"] = "no-cache"
        headers["Pragma"] = "no-cache"
    req = urllib.request.Request(api_url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    data = json.loads(raw)
    if isinstance(data, list):
        return _pick_best_release(data, repo=repo)
    if isinstance(data, dict):
        return _pick_best_release([data], repo=repo)
    return None


def validate_mzp_archive(mzp_path: str) -> None:
    """Verify a downloaded .mzp is a clean, uncorrupted Portal AI installer ZIP."""
    with zipfile.ZipFile(mzp_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"Downloaded .mzp archive is corrupted ({bad}).")
        names = set(zf.namelist())
        for req in ("mzp.run", "install_portal_ai.ms", "portal_ai/__init__.py"):
            if req not in names:
                raise ValueError(f"Downloaded .mzp is missing required file: {req}")
        for name in names:
            norm = name.replace("\\", "/")
            if norm.startswith("/") or ".." in norm.split("/"):
                raise ValueError(f"Unsafe path in downloaded .mzp: {name}")


def download_mzp_release(
    url: str,
    dest_dir: str,
    filename: str = "",
    *,
    repo: str = GITHUB_REPO,
    timeout_s: float = 45.0,
) -> str:
    """Download and validate a Portal AI .mzp asset from GitHub Releases."""
    if not is_trusted_github_url(url, repo=repo):
        raise ValueError("Refused untrusted update download URL.")

    os.makedirs(dest_dir, exist_ok=True)
    safe_name = os.path.basename(filename or urlparse(url).path or "PortalAI_update.mzp")
    if not safe_name.lower().endswith(".mzp"):
        safe_name += ".mzp"
    out_path = os.path.join(dest_dir, safe_name)
    tmp_path = out_path + ".part"

    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"PortalAI-3dsMax/{__version__}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            final_url = resp.geturl()
            if final_url and not is_trusted_github_url(final_url, repo=repo):
                raise ValueError(f"Refused redirect to untrusted host: {final_url}")
            with open(tmp_path, "wb") as fh:
                shutil.copyfileobj(resp, fh, length=65536)
        validate_mzp_archive(tmp_path)
        os.replace(tmp_path, out_path)
        return out_path
    except Exception:
        if os.path.isfile(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def extract_mzp_for_install(mzp_path: str) -> str:
    """Safely extract a validated .mzp into a temp directory and return install_portal_ai.ms path."""
    validate_mzp_archive(mzp_path)
    extract_dir = tempfile.mkdtemp(prefix="portal_ai_update_")
    real_root = os.path.realpath(extract_dir)
    with zipfile.ZipFile(mzp_path, "r") as zf:
        for info in zf.infolist():
            target = os.path.realpath(os.path.join(real_root, info.filename))
            if os.path.commonpath([target, real_root]) != real_root:
                raise ValueError(f"Refused unsafe archive path: {info.filename}")
        zf.extractall(real_root)
    install_ms = os.path.join(real_root, "install_portal_ai.ms")
    if not os.path.isfile(install_ms):
        raise FileNotFoundError("install_portal_ai.ms not found in extracted update.")
    return install_ms


class UpdateCheckWorker(QtCore.QObject):
    """Non-blocking background worker for GitHub Releases update checks."""

    finished = Signal(object, str)  # ReleaseInfo | None, error_message

    def __init__(self, repo: str = GITHUB_REPO, *, no_cache: bool = False) -> None:
        super().__init__()
        self._repo = repo
        self._no_cache = bool(no_cache)

    @Slot()
    def run(self) -> None:
        try:
            rel = fetch_latest_release(self._repo, no_cache=self._no_cache)
            self.finished.emit(rel, "")
        except Exception as exc:
            self.finished.emit(None, str(exc))


class UpdateDownloadWorker(QtCore.QObject):
    """Non-blocking background worker that downloads and validates a release .mzp."""

    succeeded = Signal(str, bool)  # downloaded_mzp_path, auto_install
    failed = Signal(str)

    def __init__(
        self,
        url: str,
        dest_dir: str,
        filename: str,
        *,
        auto_install: bool = False,
        repo: str = GITHUB_REPO,
    ) -> None:
        super().__init__()
        self._url = url
        self._dest_dir = dest_dir
        self._filename = filename
        self._auto_install = bool(auto_install)
        self._repo = repo

    @Slot()
    def run(self) -> None:
        try:
            path = download_mzp_release(
                self._url,
                self._dest_dir,
                self._filename,
                repo=self._repo,
            )
            self.succeeded.emit(path, self._auto_install)
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateDialog(QtWidgets.QDialog):
    """Clean dialog showing release changelog, GitHub link, and 1-click Download/Install."""

    install_requested = Signal(str)  # validated local mzp_path
    skip_version_requested = Signal(str)  # version string

    def __init__(
        self,
        release: ReleaseInfo,
        *,
        current_version: str = __version__,
        in_3dsmax: bool = False,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._release = release
        self._current_version = current_version
        self._in_3dsmax = bool(in_3dsmax)
        self._dl_thread: Optional[QtCore.QThread] = None
        self._dl_worker: Optional[UpdateDownloadWorker] = None

        self.setWindowTitle(f"Portal AI Update — v{release.version}")
        self.setStyleSheet(get_dark_stylesheet())
        self._build_ui()
        fit_dialog_to_screen(self, 560, 460, min_w=460, min_h=360)

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        m = dp(14)
        root.setContentsMargins(m, m, m, dp(12))
        root.setSpacing(dp(10))

        # Header
        title = QtWidgets.QLabel(f"Portal AI v{self._release.version} is available")
        title.setStyleSheet(f"font-size: {dp(15)}px; font-weight: 700; color: #f4f4f6;")
        root.addWidget(title)

        meta_parts = [f"Installed: v{self._current_version}"]
        if self._release.published_at:
            meta_parts.append(f"Released: {self._release.published_at}")
        if self._release.mzp_size > 0:
            kb = max(1, int(round(self._release.mzp_size / 1024.0)))
            meta_parts.append(f"Package: {kb} KB")
        if self._release.prerelease:
            meta_parts.append("Pre-release")
        sub = QtWidgets.QLabel(" · ".join(meta_parts))
        sub.setObjectName("MutedLabel")
        root.addWidget(sub)

        # Changelog box
        notes_hdr = QtWidgets.QLabel("WHAT'S NEW")
        notes_hdr.setObjectName("SectionTitle")
        root.addWidget(notes_hdr)

        self.notes_view = QtWidgets.QTextBrowser()
        self.notes_view.setOpenExternalLinks(True)
        body = self._release.notes or "No release notes provided for this version."
        if hasattr(self.notes_view, "setMarkdown"):
            self.notes_view.setMarkdown(body)
        else:
            self.notes_view.setPlainText(body)
        root.addWidget(self.notes_view, 1)

        # Status line
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("MutedLabel")
        self.status_label.setWordWrap(True)
        self.status_label.setVisible(False)
        root.addWidget(self.status_label)

        # Actions row
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.setSpacing(dp(6))

        self.github_btn = QtWidgets.QPushButton("View on GitHub")
        self.github_btn.setToolTip(self._release.html_url)
        self.github_btn.clicked.connect(self._on_open_github)
        btn_row.addWidget(self.github_btn)

        self.skip_btn = QtWidgets.QPushButton("Skip Version")
        self.skip_btn.setToolTip("Don't notify again for this release")
        self.skip_btn.clicked.connect(self._on_skip_clicked)
        btn_row.addWidget(self.skip_btn)

        btn_row.addStretch(1)

        self.download_only_btn = QtWidgets.QPushButton("Download .mzp")
        self.download_only_btn.setEnabled(bool(self._release.mzp_url))
        self.download_only_btn.setToolTip("Download the .mzp installer to your Downloads folder")
        self.download_only_btn.clicked.connect(lambda: self._start_download(auto_install=False))
        btn_row.addWidget(self.download_only_btn)

        self.install_btn = QtWidgets.QPushButton(
            "Download && Install" if self._in_3dsmax else "Download & Open"
        )
        self.install_btn.setObjectName("PrimaryButton")
        self.install_btn.setEnabled(bool(self._release.mzp_url))
        self.install_btn.setToolTip(
            "Download the verified .mzp from GitHub and run the 3ds Max installer automatically"
            if self._in_3dsmax
            else "Download the verified .mzp from GitHub and reveal it in Explorer"
        )
        self.install_btn.clicked.connect(lambda: self._start_download(auto_install=True))
        btn_row.addWidget(self.install_btn)

        self.later_btn = QtWidgets.QPushButton("Later")
        self.later_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.later_btn)

        root.addLayout(btn_row)

    @Slot()
    def _on_open_github(self) -> None:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(self._release.html_url))

    @Slot()
    def _on_skip_clicked(self) -> None:
        self.skip_version_requested.emit(self._release.version)
        self.reject()

    def _set_busy(self, busy: bool, msg: str = "") -> None:
        has_mzp = bool(self._release.mzp_url)
        self.install_btn.setEnabled(has_mzp and not busy)
        self.download_only_btn.setEnabled(has_mzp and not busy)
        self.skip_btn.setEnabled(not busy)
        if msg:
            self.status_label.setText(msg)
            self.status_label.setVisible(True)

    def _start_download(self, *, auto_install: bool) -> None:
        if self._dl_thread is not None or not self._release.mzp_url:
            return
        if auto_install and self._in_3dsmax:
            dest_dir = os.path.join(tempfile.gettempdir(), "PortalAI_Update")
        else:
            downloads = os.path.join(os.path.expanduser("~"), "Downloads")
            dest_dir = downloads if os.path.isdir(downloads) else tempfile.gettempdir()

        self._set_busy(True, f"Downloading {self._release.mzp_name or 'update'} from GitHub...")
        thread = QtCore.QThread(self)
        worker = UpdateDownloadWorker(
            self._release.mzp_url,
            dest_dir,
            self._release.mzp_name or f"PortalAI_v{self._release.version}.mzp",
            auto_install=auto_install,
        )
        worker.moveToThread(thread)
        self._dl_thread = thread
        self._dl_worker = worker

        thread.started.connect(worker.run)
        worker.succeeded.connect(self._on_download_succeeded)
        worker.failed.connect(self._on_download_failed)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self._on_download_thread_finished)
        thread.start()

    @Slot(str, bool)
    def _on_download_succeeded(self, mzp_path: str, auto_install: bool) -> None:
        if auto_install and self._in_3dsmax:
            self._set_busy(False, f"Verified {os.path.basename(mzp_path)} — launching installer...")
            self.install_requested.emit(mzp_path)
            self.accept()
            return
        self._set_busy(
            False,
            f"Saved to: {mzp_path}  (Drag and drop this .mzp into 3ds Max to update.)",
        )
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(os.path.dirname(mzp_path)))

    @Slot(str)
    def _on_download_failed(self, err: str) -> None:
        self._set_busy(False, f"Download failed: {err}")

    @Slot()
    def _on_download_thread_finished(self) -> None:
        self._dl_thread = None
        self._dl_worker = None
