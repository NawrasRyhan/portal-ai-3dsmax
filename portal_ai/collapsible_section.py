"""3ds Max-style collapsible rollout section widget."""

from __future__ import annotations

from .qt_compat import Qt, QtWidgets, Signal


class CollapsibleSection(QtWidgets.QWidget):
    """Collapsible dark rollout panel with dynamic title and disclosure triangle."""

    toggled = Signal(bool)

    def __init__(
        self,
        title: str,
        expanded: bool = True,
        stretch_body: bool = False,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._base_title = title
        self._expanded = expanded
        self._stretch_body = stretch_body

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._header_btn = QtWidgets.QPushButton()
        self._header_btn.setObjectName("RolloutHeader")
        self._header_btn.setCheckable(True)
        self._header_btn.setChecked(expanded)
        self._header_btn.setCursor(Qt.PointingHandCursor)
        self._header_btn.clicked.connect(self._on_header_clicked)
        root.addWidget(self._header_btn)

        self._body = QtWidgets.QFrame()
        self._body.setObjectName("RolloutBody")
        self._body_layout = QtWidgets.QVBoxLayout(self._body)
        self._body_layout.setContentsMargins(10, 8, 10, 10)
        self._body_layout.setSpacing(7)
        self._body.setVisible(expanded)
        if stretch_body:
            self._body.setSizePolicy(
                QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding
            )
            root.addWidget(self._body, 1)
        else:
            root.addWidget(self._body)

        self._update_size_policy()
        self._refresh_header_text()

    def body_layout(self) -> QtWidgets.QVBoxLayout:
        return self._body_layout

    def set_title(self, title: str) -> None:
        self._base_title = title
        self._refresh_header_text()

    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self._header_btn.setChecked(self._expanded)
        self._body.setVisible(self._expanded)
        self._update_size_policy()
        self._refresh_header_text()

    def _update_size_policy(self) -> None:
        v_pol = (
            QtWidgets.QSizePolicy.Expanding
            if (self._stretch_body and self._expanded)
            else QtWidgets.QSizePolicy.Maximum
        )
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, v_pol)

    def _on_header_clicked(self, checked: bool) -> None:
        self.set_expanded(checked)
        self.toggled.emit(self._expanded)

    def _refresh_header_text(self) -> None:
        arrow = "▾" if self._expanded else "▸"
        self._header_btn.setText(f"{arrow}  {self._base_title}")
