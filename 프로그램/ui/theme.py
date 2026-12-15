"""공통 UI 테마 (좌측 다크 네이비 사이드바 + 중앙/우측 밝은 카드형 작업 영역)."""
from __future__ import annotations

GRADIENT_PRIMARY = (
    "qlineargradient(x1:0, y1:0, x2:1, y2:0, "
    "stop:0 #6366F1, stop:0.55 #A855F7, stop:1 #F97316)"
)
GRADIENT_PRIMARY_HOVER = (
    "qlineargradient(x1:0, y1:0, x2:1, y2:0, "
    "stop:0 #4F46E5, stop:0.55 #9333EA, stop:1 #EA580C)"
)

APP_QSS = f"""
QMainWindow, QWidget {{
    background-color: #F4F6FB;
    color: #1E293B;
    font-family: "Malgun Gothic", "맑은 고딕", sans-serif;
    font-size: 15px;
}}

/* 좌측 사이드바 */
QFrame#Sidebar {{
    background-color: #141627;
    border-right: 1px solid #1E2238;
}}
QFrame#Sidebar QWidget {{
    background-color: transparent;
    color: #E2E8F0;
}}
QLabel#SidebarTitle {{
    color: #FFFFFF;
    font-size: 18px;
    font-weight: bold;
}}
QLabel#SidebarSub {{
    color: #F59E0B;
    font-size: 14px;
    font-weight: bold;
}}
QLabel#SidebarVersion {{
    color: #64748B;
    font-size: 11px;
}}
QFrame#SidebarDivider {{
    background-color: rgba(255, 255, 255, 0.10);
    max-height: 1px;
    border: none;
}}
QLabel#SidebarGroup {{
    color: #C3C9E0;
    font-size: 14px;
    font-weight: bold;
    padding: 2px 6px 0 6px;
}}
QPushButton#NavBtn {{
    background-color: transparent;
    color: #CBD5E1;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 10px 14px;
    text-align: left;
    font-size: 16px;
    font-weight: 600;
}}
QPushButton#NavBtn:hover {{
    background-color: rgba(255, 255, 255, 0.08);
    color: #FFFFFF;
}}
QPushButton#NavBtn:checked {{
    background-color: qlineargradient(
        x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(99, 102, 241, 0.42),
        stop:1 rgba(139, 92, 246, 0.22)
    );
    border: 1px solid rgba(165, 180, 252, 0.35);
    color: #FFFFFF;
    font-weight: bold;
}}
QFrame#Sidebar QPushButton#SidebarOneClick {{
    background: {GRADIENT_PRIMARY};
    color: #FFFFFF;
    border: none;
    border-radius: 12px;
    padding: 11px 12px;
    font-size: 13px;
    font-weight: bold;
}}
QFrame#Sidebar QPushButton#SidebarOneClick:hover {{
    background: {GRADIENT_PRIMARY_HOVER};
}}

/* 카드 · 그룹박스 */
QFrame#CardFrame {{
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 14px;
}}
QGroupBox {{
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    margin-top: 12px;
    padding: 14px 12px 12px 12px;
    font-weight: bold;
    color: #4F46E5;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 14px;
    padding: 0 6px;
    background-color: #FFFFFF;
}}

/* 내부 탭 */
QTabWidget::pane {{
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    background-color: #FFFFFF;
}}
QTabBar::tab {{
    background-color: #E2E8F0;
    color: #475569;
    padding: 8px 14px;
    margin-right: 4px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    font-weight: bold;
}}
QTabBar::tab:selected {{
    background-color: #4F46E5;
    color: #FFFFFF;
}}

/* 버튼 */
QPushButton {{
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: #F1F5F9;
    border-color: #94A3B8;
}}
QPushButton:disabled {{
    background-color: #F1F5F9;
    color: #94A3B8;
    border-color: #E2E8F0;
}}
QPushButton#PrimaryGradientBtn {{
    background: {GRADIENT_PRIMARY};
    color: #FFFFFF;
    border: none;
    border-radius: 10px;
    padding: 11px 18px;
    font-size: 14px;
    font-weight: bold;
}}
QPushButton#PrimaryGradientBtn:hover {{
    background: {GRADIENT_PRIMARY_HOVER};
}}

/* 입력창 · 테이블 · 리스트 */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QTableWidget, QListWidget {{
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 5px 8px;
}}
QLineEdit:focus, QComboBox:focus, QTextEdit:focus {{
    border-color: #6366F1;
}}
QHeaderView::section {{
    background-color: #F1F5F9;
    color: #334155;
    border: 1px solid #E2E8F0;
    padding: 6px;
    font-weight: bold;
}}
QProgressBar {{
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    text-align: center;
    background-color: #E2E8F0;
    color: #1E293B;
}}
QProgressBar::chunk {{
    background-color: #6366F1;
    border-radius: 5px;
}}
QStatusBar {{
    background-color: #FFFFFF;
    color: #64748B;
    border-top: 1px solid #E2E8F0;
}}
"""
