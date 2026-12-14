"""탭 6: 1~9단계 진행 대시보드 · 체크리스트 · 소재 테스트 · 수익화/정산 (책 1~9장)."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.storage import (
    load_material_tests,
    load_monetization,
    load_progress,
    parse_checklist,
    save_material_tests,
    save_monetization,
    save_progress,
    update_checklist_item,
)


class DashboardTab(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.progress_data = load_progress()
        self.material_tests = load_material_tests()
        self.monetization = load_monetization()
        self._build_ui()
        self.refresh_progress_ui()
        self.refresh_checklist_ui()
        self.refresh_tests_table()
        self.refresh_monetization_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        tabs = QTabWidget()

        # 1. 1~9단계 진행판
        step_page = QWidget()
        step_lay = QVBoxLayout(step_page)

        top_bar = QHBoxLayout()
        self.lbl_cur_step = QLabel("현재 단계: -")
        self.lbl_cur_step.setStyleSheet("font-size: 15px; font-weight: bold;")
        self.cmb_set_step = QComboBox()
        for i in range(1, 10):
            self.cmb_set_step.addItem(f"{i}단계", i)
        btn_save_step = QPushButton("현재 단계 저장 (진행상태.json)")
        btn_save_step.clicked.connect(self.on_save_step)
        top_bar.addWidget(self.lbl_cur_step, 1)
        top_bar.addWidget(self.cmb_set_step)
        top_bar.addWidget(btn_save_step)
        step_lay.addLayout(top_bar)

        self.tbl_steps = QTableWidget(0, 4)
        self.tbl_steps.setHorizontalHeaderLabels(["단계", "이름", "연결 명령문", "상태"])
        self.tbl_steps.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        step_lay.addWidget(self.tbl_steps, 1)

        # 2. 체크리스트 (05_체크리스트/체크리스트.md 연동)
        chk_page = QWidget()
        chk_lay = QVBoxLayout(chk_page)
        self.tbl_checklist = QTableWidget(0, 3)
        self.tbl_checklist.setHorizontalHeaderLabels(["완료", "구분", "확인 항목 (체크 시 체크리스트.md 자동 저장)"])
        self.tbl_checklist.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_checklist.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_checklist.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl_checklist.itemChanged.connect(self.on_checklist_toggled)
        chk_lay.addWidget(self.tbl_checklist, 1)

        # 3. 일주일 단위 소재 테스트 기록 (책 5장)
        test_page = QWidget()
        test_lay = QVBoxLayout(test_page)
        t_form = QFormLayout()
        self.ed_test_account = QLineEdit()
        self.ed_test_account.setPlaceholderText("예: @law_tips_kr")
        self.ed_test_topic = QLineEdit()
        self.ed_test_topic.setPlaceholderText("예: 생활 법률 상식 (일주일 테스트)")
        self.spin_test_views = QSpinBox()
        self.spin_test_views.setRange(0, 100_000_000)
        self.spin_test_views.setSingleStep(10000)
        self.cmb_test_decision = QComboBox()
        self.cmb_test_decision.addItems(
            [
                "계속 유지 (하루 1~2개)",
                "조회수 50만+ → 하루 4~5개로 늘림",
                "조회수 100만+ → 하루 10개 + 범위 확장",
                "반응 없음 → 과감하게 소재 변경",
            ]
        )
        btn_add_test = QPushButton("소재 테스트 기록 추가")
        btn_add_test.clicked.connect(self.on_add_test)
        t_form.addRow("계정:", self.ed_test_account)
        t_form.addRow("테스트 소재:", self.ed_test_topic)
        t_form.addRow("주간 총 조회수:", self.spin_test_views)
        t_form.addRow("다음 주 결정:", self.cmb_test_decision)
        t_form.addRow("", btn_add_test)
        test_lay.addLayout(t_form)

        self.tbl_tests = QTableWidget(0, 5)
        self.tbl_tests.setHorizontalHeaderLabels(["날짜", "계정", "테스트 소재", "주간 조회수", "다음 주 결정"])
        self.tbl_tests.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        test_lay.addWidget(self.tbl_tests, 1)

        # 4. 수익화 조건 & 정산 점검 (책 4장·9장)
        mon_page = QWidget()
        mon_lay = QVBoxLayout(mon_page)
        mon_box = QGroupBox("수익화 조건 (3개월 매달 게시물 조회수 100만 · 팔로워 1,000명 · 심사 없음)")
        m_form = QFormLayout(mon_box)

        self.spin_m1 = QSpinBox()
        self.spin_m1.setRange(0, 200_000_000)
        self.spin_m1.setSingleStep(100_000)
        self.spin_m2 = QSpinBox()
        self.spin_m2.setRange(0, 200_000_000)
        self.spin_m2.setSingleStep(100_000)
        self.spin_m3 = QSpinBox()
        self.spin_m3.setRange(0, 200_000_000)
        self.spin_m3.setSingleStep(100_000)
        self.spin_followers = QSpinBox()
        self.spin_followers.setRange(0, 10_000_000)
        self.chk_pro = QCheckBox("프로페셔널 계정 (비즈니스 또는 크리에이터) 전환 완료")
        self.cmb_payout = QComboBox()
        self.cmb_payout.addItems(
            [
                "계좌 이체 (원화 · 최소 $25 · 2~3일 · 저자 추천)",
                "PayPal (최소 $25)",
                "전신 송금 (USD · 최소 $100 · 7~10일 · 수수료 높음)",
            ]
        )
        self.ed_payout_owner = QLineEdit()
        self.ed_payout_owner.setPlaceholderText("정산 계좌 명의 / 세금 유리한 사업자 등 메모")
        self.lbl_mon_status = QLabel()
        self.lbl_mon_status.setWordWrap(True)
        btn_save_mon = QPushButton("수익화 · 정산 현황 저장")
        btn_save_mon.clicked.connect(self.on_save_monetization)

        m_form.addRow("1개월차 게시물 조회수:", self.spin_m1)
        m_form.addRow("2개월차 게시물 조회수:", self.spin_m2)
        m_form.addRow("3개월차 게시물 조회수:", self.spin_m3)
        m_form.addRow("현재 팔로워 수:", self.spin_followers)
        m_form.addRow("", self.chk_pro)
        m_form.addRow("정산 수단:", self.cmb_payout)
        m_form.addRow("정산 계좌 메모:", self.ed_payout_owner)
        m_form.addRow("달성 판정:", self.lbl_mon_status)
        m_form.addRow("", btn_save_mon)
        mon_lay.addWidget(mon_box)

        guide_box = QGroupBox("2026 캐러셀 수익화 로드맵 & 업로드 4규격 (100% 한글 가이드)")
        g_lay = QVBoxLayout(guide_box)
        lbl_roadmap = QLabel(
            "• 단계 로드맵: ① 1~3일차 쿠키 예열(게시물 0개·하루 1~2회 10~20분) → ② 1~3주차 짧은 영상으로 팔로워 500~1,000명 확보 → ③ 4~8주차 캐러셀 10~15장 집중 발행(일 1~2편 → 일 50만뷰 시 4~5편 → 일 100만뷰 시 10편)\n"
            "• 수익화 지급 상한: 하루 10개 · 2주 150개 · 한 달 300개 (월 2회 정산 · 원화계좌 최소 25달러)\n"
            "• 업로드 4규격: 4:5 세로(1080×1350) · 7장 이상(정보·저장형 10~15장) · 모바일 앱 업로드 · 인기 음원 반드시 추가(릴스 탭 동시 노출)\n"
            "• 알고리즘 핵심: 저장(단일 이미지 대비 9배) + 친구에게 보내기 공유(좋아요 대비 3~5배 가중치) · 2~3장 재노출 대비 2~3장 몰입 유지 · 사망/성범죄/미성년자 사건 소재 제외"
        )
        lbl_roadmap.setWordWrap(True)
        lbl_roadmap.setStyleSheet("color: #cbd5e1; line-height: 1.45;")
        g_lay.addWidget(lbl_roadmap)
        mon_lay.addWidget(guide_box)
        mon_lay.addStretch()

        tabs.addTab(step_page, "1~9단계 진행판")
        tabs.addTab(chk_page, "책 핵심 체크리스트")
        tabs.addTab(test_page, "일주일 소재 테스트 (5장)")
        tabs.addTab(mon_page, "수익화 · 정산 점검 (4·9장)")
        root.addWidget(tabs)

    def refresh_progress_ui(self) -> None:
        self.progress_data = load_progress()
        cur = self.progress_data.get("현재_단계", 1)
        state = self.progress_data.get("현재_상태", "")
        self.lbl_cur_step.setText(f"현재 단계: {cur}단계 — {state}")
        idx = self.cmb_set_step.findData(cur)
        if idx >= 0:
            self.cmb_set_step.setCurrentIndex(idx)

        steps = self.progress_data.get("단계", {})
        self.tbl_steps.setRowCount(0)
        for k in sorted(steps.keys(), key=lambda x: int(x) if x.isdigit() else 99):
            info = steps[k]
            r = self.tbl_steps.rowCount()
            self.tbl_steps.insertRow(r)
            cmds = ", ".join(info.get("명령", [])) or "-"
            for c, val in enumerate([f"{k}단계", info.get("이름", ""), cmds, info.get("상태", "")]):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.tbl_steps.setItem(r, c, item)

    def on_save_step(self) -> None:
        new_step = self.cmb_set_step.currentData()
        self.progress_data["현재_단계"] = new_step
        steps = self.progress_data.get("단계", {})
        step_name = steps.get(str(new_step), {}).get("이름", f"{new_step}단계")
        self.progress_data["현재_상태"] = f"{step_name} 진행 중"
        for k, info in steps.items():
            if k.isdigit():
                kn = int(k)
                if kn < new_step:
                    info["상태"] = "완료"
                elif kn == new_step:
                    info["상태"] = "진행 중"
                else:
                    info["상태"] = "대기"
        save_progress(self.progress_data)
        self.refresh_progress_ui()
        QMessageBox.information(self, "저장 완료", f"04_진행/진행상태.json을 {new_step}단계로 저장했습니다.")

    def refresh_checklist_ui(self) -> None:
        items = parse_checklist()
        self.tbl_checklist.blockSignals(True)
        self.tbl_checklist.setRowCount(0)
        for it in items:
            r = self.tbl_checklist.rowCount()
            self.tbl_checklist.insertRow(r)
            chk_item = QTableWidgetItem()
            chk_item.setData(Qt.ItemDataRole.UserRole, it["line_idx"])
            chk_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            chk_item.setCheckState(Qt.CheckState.Checked if it["checked"] else Qt.CheckState.Unchecked)

            sec_item = QTableWidgetItem(it["section"])
            sec_item.setFlags(sec_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            txt_item = QTableWidgetItem(it["text"])
            txt_item.setFlags(txt_item.flags() & ~Qt.ItemFlag.ItemIsEditable)

            self.tbl_checklist.setItem(r, 0, chk_item)
            self.tbl_checklist.setItem(r, 1, sec_item)
            self.tbl_checklist.setItem(r, 2, txt_item)
        self.tbl_checklist.blockSignals(False)

    def on_checklist_toggled(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        line_idx = item.data(Qt.ItemDataRole.UserRole)
        if line_idx is not None:
            update_checklist_item(int(line_idx), item.checkState() == Qt.CheckState.Checked)

    def refresh_tests_table(self) -> None:
        self.tbl_tests.setRowCount(0)
        for row in self.material_tests:
            r = self.tbl_tests.rowCount()
            self.tbl_tests.insertRow(r)
            vals = [
                row.get("date", ""),
                row.get("account", ""),
                row.get("topic", ""),
                f"{row.get('views', 0):,}",
                row.get("decision", ""),
            ]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.tbl_tests.setItem(r, c, item)

    def on_add_test(self) -> None:
        row = {
            "date": datetime.now().strftime("%Y-%m-%d"),
            "account": self.ed_test_account.text().strip() or "-",
            "topic": self.ed_test_topic.text().strip() or "-",
            "views": self.spin_test_views.value(),
            "decision": self.cmb_test_decision.currentText(),
        }
        self.material_tests.insert(0, row)
        save_material_tests(self.material_tests)
        self.refresh_tests_table()

    def refresh_monetization_ui(self) -> None:
        m = self.monetization
        self.spin_m1.setValue(int(m.get("month1_views", 0)))
        self.spin_m2.setValue(int(m.get("month2_views", 0)))
        self.spin_m3.setValue(int(m.get("month3_views", 0)))
        self.spin_followers.setValue(int(m.get("followers", 0)))
        self.chk_pro.setChecked(bool(m.get("professional_account", False)))
        idx = self.cmb_payout.findText(m.get("payout_method", ""))
        if idx >= 0:
            self.cmb_payout.setCurrentIndex(idx)
        self.ed_payout_owner.setText(m.get("payout_owner", ""))
        self._update_mon_label()

    def _update_mon_label(self) -> None:
        m1, m2, m3 = self.spin_m1.value(), self.spin_m2.value(), self.spin_m3.value()
        fol = self.spin_followers.value()
        ok_3m = m1 >= 1_000_000 and m2 >= 1_000_000 and m3 >= 1_000_000
        ok_fol = fol >= 1000
        if ok_3m and ok_fol and self.chk_pro.isChecked():
            self.lbl_mon_status.setText(
                "수익화 조건 충족! (셋째 달 100만 넘긴 시점 기준 약 2~3일 뒤 수익 발생 · 정산 월 2회 7~11일/23~30일)"
            )
        else:
            self.lbl_mon_status.setText(
                f"진행 중 — 100만 달성 개월: {sum(1 for v in (m1, m2, m3) if v >= 1_000_000)}/3 | "
                f"팔로워: {fol:,}/1,000명 | 프로페셔널: {'완료' if self.chk_pro.isChecked() else '미전환'}"
            )

    def on_save_monetization(self) -> None:
        self.monetization.update(
            {
                "month1_views": self.spin_m1.value(),
                "month2_views": self.spin_m2.value(),
                "month3_views": self.spin_m3.value(),
                "followers": self.spin_followers.value(),
                "professional_account": self.chk_pro.isChecked(),
                "payout_method": self.cmb_payout.currentText(),
                "payout_owner": self.ed_payout_owner.text().strip(),
            }
        )
        save_monetization(self.monetization)
        self._update_mon_label()
        QMessageBox.information(self, "저장 완료", "수익화 조건 및 정산 설정을 저장했습니다.")
