"""Colours and style sheet."""

BG, SURFACE, SECONDARY = "#090B0F", "#11151C", "#171D26"
GOLD, JADE, EMERALD, CLOUD = "#D4AF72", "#00A884", "#00D6A0", "#163A5F"
TEXT, MUTED, BORDER, DANGER, WARNING = "#F1F3F5", "#9AA4B2", "#26303D", "#E5646A", "#E0A94A"
#: Validated for colour-blind separation and contrast on SURFACE. Fixed order, never cycled.
SERIES = ("#00A884", "#B8893E", "#3F7FBF")
STATUS = {"PASS": EMERALD, "COMPLETED": EMERALD, "VALIDATED": EMERALD, "VERIFIED": EMERALD, "DONE": EMERALD, "OK": EMERALD, "SUCCESS": EMERALD, "FAIL": DANGER, "FAILED": DANGER, "FAILURE": DANGER, "DISABLED": DANGER, "ERROR": DANGER, "DISPUTED": DANGER,
          "BLOCKED": WARNING, "WAITING_API": WARNING, "WAITING_APPROVAL": WARNING, "PAUSED": WARNING, "UNVERIFIED": WARNING, "TESTED": WARNING, "WARNING": WARNING, "SKIPPED": MUTED, "CANCELLED": MUTED, "OBSOLETE": MUTED}

QSS = f"""
* {{ font-family: "Segoe UI", "Inter", "Helvetica Neue", sans-serif; font-size: 13px; color: {TEXT}; }}
QMainWindow, QWidget#root, QScrollArea, QWidget#page, QDialog {{ background: {BG}; }}
QScrollArea {{ border: none; }}
QWidget#sidebar {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
QWidget#topbar {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
QLabel {{ background: transparent; }}
QLabel#brand {{ color: {GOLD}; font-size: 16px; font-weight: 600; letter-spacing: 3px; }}
QLabel#group {{ color: {MUTED}; font-size: 11px; padding: 12px 16px 4px 16px; }}
QLabel#title {{ font-size: 24px; font-weight: 600; }}
QLabel#subtitle, QLabel#muted {{ color: {MUTED}; }}
QLabel#h2 {{ font-size: 15px; font-weight: 600; }}
QLabel#value {{ font-size: 26px; font-weight: 600; }}
QFrame#card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#toast {{ background: {SECONDARY}; border: 1px solid {GOLD}; border-radius: 8px; }}
QFrame#toast[kind="error"] {{ border-color: {DANGER}; }}
QFrame#toast[kind="ok"] {{ border-color: {JADE}; }}
QPushButton {{ background: {SECONDARY}; border: 1px solid {BORDER}; border-radius: 7px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {GOLD}; }}
QPushButton:pressed {{ background: {BG}; }}
QPushButton:focus {{ border-color: {EMERALD}; }}
QPushButton:disabled {{ color: {MUTED}; border-color: {BORDER}; background: {SURFACE}; }}
QPushButton#primary {{ background: {JADE}; border-color: {JADE}; color: #04120E; font-weight: 600; }}
QPushButton#primary:hover {{ background: {EMERALD}; }}
QPushButton#primary:disabled {{ background: {SECONDARY}; color: {MUTED}; border-color: {BORDER}; }}
QPushButton#danger {{ border-color: {DANGER}; color: {DANGER}; }}
QPushButton#danger:hover {{ background: {DANGER}; color: #1A0506; }}
QPushButton#nav {{ background: transparent; border: none; border-left: 2px solid transparent; border-radius: 0; text-align: left; padding: 7px 16px; color: {MUTED}; }}
QPushButton#nav:hover {{ color: {TEXT}; background: {SECONDARY}; }}
QPushButton#nav:focus {{ background: {SECONDARY}; color: {TEXT}; }}
QPushButton#nav:checked {{ color: {TEXT}; border-left: 2px solid {GOLD}; background: {SECONDARY}; }}
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QListWidget {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 8px; selection-background-color: {CLOUD}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {JADE}; }}
QComboBox QAbstractItemView {{ background: {SECONDARY}; selection-background-color: {CLOUD}; }}
QTableWidget {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 7px; gridline-color: {BORDER}; alternate-background-color: {SURFACE}; selection-background-color: {CLOUD}; selection-color: {TEXT}; }}
QTableWidget::item {{ padding: 3px 8px; }}
QHeaderView::section {{ background: {SECONDARY}; color: {MUTED}; border: none; border-bottom: 1px solid {BORDER}; padding: 6px 8px; }}
QTableCornerButton::section {{ background: {SECONDARY}; border: none; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 7px; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 14px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {GOLD}; }}
QCheckBox {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {MUTED}; border-radius: 4px; background: {BG}; }}
QCheckBox::indicator:checked {{ background: {JADE}; border-color: {JADE}; }}
QCheckBox::indicator:focus {{ border-color: {EMERALD}; }}
QProgressBar {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 5px; height: 8px; text-align: center; }}
QProgressBar::chunk {{ background: {JADE}; border-radius: 4px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; height: 0; width: 0; }}
QToolTip {{ background: {SECONDARY}; color: {TEXT}; border: 1px solid {GOLD}; padding: 5px; }}
"""
