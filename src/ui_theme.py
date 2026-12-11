"""KOMA-inspired premium dark desktop theme (original SLR visual system).

Qt widgets and Qt stylesheets only: no web assets, fonts, telemetry or UI SDKs.
"""
THEME = r"""
QWidget { background: #090d18; color: #edf0ff; font-family: "Segoe UI", "Inter", Arial; font-size: 14px; }
QWidget#sidebar { background: #0d1221; border-right: 1px solid #22283b; }
QWidget#mainContent, QScrollArea#mainScroll, QScrollArea#mainScroll > QWidget,
QScrollArea#mainScroll > QWidget > QWidget { background: #090d18; border: none; }
QWidget#heroCard {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #20213c, stop:0.62 #15172d, stop:1 #10192b);
    border: 1px solid #33355b; border-radius: 18px;
}
QWidget#panel, QWidget#chatPanel, QWidget#sourcePanel {
    background: #121829; border: 1px solid #2a3148; border-radius: 16px;
}
QWidget#chatPanel { border-color: #354066; }
QLabel { background: transparent; border: none; }
QLabel#brand { font-size: 21px; font-weight: 800; color: #f4f2ff; }
QLabel#brandSubtitle { font-size: 10px; letter-spacing: 2px; color: #8790af; }
QLabel#sidebarSection { color: #7784a5; font-size: 10px; font-weight: bold; letter-spacing: 2px; }
QLabel#heroEyebrow { color: #a99bff; font-size: 11px; font-weight: 700; letter-spacing: 1px; }
QLabel#heroTitle { color: #f6f6ff; font-size: 27px; font-weight: 800; }
QLabel#heroSubtitle { color: #b4bed9; font-size: 13px; }
QLabel#sectionTitle { color: #f1f4ff; font-size: 16px; font-weight: 700; }
QLabel#sectionHint { color: #8795b1; font-size: 11px; }
QLabel#statusBadge { color: #afcef6; background: #1b2945; border: 1px solid #32496f;
    border-radius: 9px; padding: 8px 12px; font-weight: 600; }
QLabel#runtimeBadge { color: #b9aaff; background: #211e3c; border: 1px solid #3b3562;
    border-radius: 10px; padding: 8px 12px; }
QLabel#privacyWarn { color: #ffcb80; font-size: 11px; }
QLabel#footer { color: #71809f; font-size: 11px; }
QLineEdit, QComboBox, QTextEdit, QPlainTextEdit, QTextBrowser {
    background: #0b1120; border: 1px solid #343d56; border-radius: 10px;
    selection-background-color: #6f5ce5; color: #f3f4ff; padding: 10px;
}
QLineEdit:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus, QTextBrowser:focus {
    border: 1px solid #917dff; background: #10162a;
}
QComboBox { min-height: 22px; padding-right: 22px; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: #151c31; color: #f2f3ff; border: 1px solid #465071;
    selection-background-color: #504c9f; padding: 6px; outline: 0; }
QTextBrowser#sources { background: #0d1322; }
QPlainTextEdit#conversation { font-size: 13px; line-height: 1.3; }
QPushButton { background: #20293e; border: 1px solid #38445e; border-radius: 10px;
    padding: 10px 14px; font-weight: 600; color: #e6eafe; min-height: 22px; }
QPushButton:hover { background: #2a3550; border-color: #7185b1; }
QPushButton:pressed { background: #141d32; }
QPushButton:disabled { color: #68728c; border-color: #242a3b; background: #161b29; }
QPushButton#primary { background: #7666e9; border: 1px solid #a698ff; color: white; }
QPushButton#primary:hover { background: #8f7dff; border-color: #c3b9ff; }
QPushButton#primary:disabled { background: #282b43; border-color: #303450; color: #8584a1; }
QPushButton#secondary { background: #172d3a; border-color: #2c596b; color: #95dcf0; }
QPushButton#secondary:hover { background: #204455; }
QPushButton#danger { background: #2d202f; border-color: #643b55; color: #fac2d1; }
QPushButton#danger:hover { background: #452438; }
QPushButton#nav { text-align: left; background: transparent; border: none; color: #a5b0ce;
    border-radius: 10px; padding: 12px 16px; }
QPushButton#nav:hover { background: #232b46; color: #ffffff; }
QPushButton#nav:checked { background: #2a2550; color: #ded7ff;
    border-left: 3px solid #9d8dff; font-weight: 700; }
QPushButton#privacyToggle { background: #20342d; border-color: #427b64; color: #aeefd2; }
QPushButton#privacyToggle:!checked { background: #38272b; border-color: #83545e; color: #ffccd6; }
QScrollBar:vertical { background: #101624; width: 9px; margin: 0px; }
QScrollBar::handle:vertical { background: #3b4464; border-radius: 4px; min-height: 36px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: #101624; height: 9px; }
QScrollBar::handle:horizontal { background: #3b4464; border-radius: 4px; min-width: 36px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QProgressBar { background: #192038; border: 1px solid #333b56; border-radius: 6px;
    min-height: 8px; max-height: 8px; text-align: center; }
QProgressBar::chunk { border-radius: 6px; background: #8071f4; }
QPushButton#stopGeneration { background: #392235; border: 1px solid #a35778; color: #ffdbe8; }
QPushButton#stopGeneration:hover { background: #512c45; }
QLabel#performanceBadge { color: #81dbce; background: #10272d; border: 1px solid #23565a;
    border-radius: 8px; padding: 7px 11px; font-size: 11px; }
QMessageBox { background: #141b2f; }
QToolTip { color: #eef0ff; background: #202a43; border: 1px solid #6872a2; padding: 6px; }
"""

THEME += r"""
/* UI clarity / action semantics; no extra widget dependencies. */
QLabel#actionHint { color: #a1b4d2; background: #171e32; border: 1px solid #313f5d;
    border-radius: 9px; padding: 11px; font-size: 12px; }
QTextBrowser#sources { font-size: 14px; line-height: 1.5; }
QPushButton#primary { font-size: 14px; font-weight: 750; min-height: 28px; }
QPushButton#secondary { font-size: 14px; min-height: 28px; }

"""

THEME += r"""
/* Quick home controls: compact, responsive, and visually subordinate to chat. */
QWidget#homeQuickPanel { background: #151d32; border: 1px solid #354464; border-radius: 14px; }
QLabel#quickLabel { color: #cad3f4; font-size: 12px; font-weight: 700; min-width: 68px; }
QLabel#homeSummary { color: #9cb2d4; font-size: 12px; }
QWidget#homeQuickPanel QPushButton { padding: 7px 10px; min-height: 23px; }
QWidget#homeQuickPanel QComboBox { padding: 6px 8px; min-height: 25px; }
"""

THEME += r"""
/* Explicit opt-in: persistent visual distinction between OFF and ON. */
QPushButton#semanticRerank { background: #20293e; color: #c7d5ef; border: 1px solid #445270; }
QPushButton#semanticRerank:checked { background: #213d3f; color: #aff1e7; border: 2px solid #4aa69c; }
QPushButton#semanticRerank:disabled { background: #161b29; color: #68728c; }
"""
