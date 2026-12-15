"""Independent creation tabs. Only the GUI thread owns the worker queue."""
from collections import deque
from copy import deepcopy
from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import QTabWidget,QPushButton,QMessageBox
from ui.tab_content import ContentTab
from ui.topic_recommender_widget import TopicRecommendationPanel

class ContentWorkspace(QTabWidget):
    def __init__(self,host,first):
        super().__init__(host)
        self.host=host
        self.first=first
        self.serial=0
        self.active={}
        self.queue=deque()
        self.setObjectName("CreationJobs")
        self.setTabsClosable(True)
        self.setUsesScrollButtons(True)
        self.tabBar().setExpanding(False)
        self.tabBar().setElideMode(Qt.TextElideMode.ElideRight)
        self.add_button=QPushButton("＋ 새 작업")
        self.add_button.setStyleSheet("QPushButton{background:#5146e5;color:white;font-weight:bold;border-radius:7px;padding:7px 16px;margin:0 0 4px 8px} QPushButton:hover{background:#3930bd}")
        self.add_button.clicked.connect(self.new_job)
        self.setCornerWidget(self.add_button)
        self.tabCloseRequested.connect(self.close_job)
        self.attach(first)
        first.topic_panel.recommendations_updated.connect(self.seed_empty)

    def attach(self,page):
        self.serial+=1
        page.job_number=self.serial
        page.job_title=""
        page.topic_panel.studio=page.simple
        page.submit_job=self.enqueue
        page.channels.submit_cover=self.enqueue_cover
        page.job_state.connect(self.update_state)
        self.addTab(page,f"작업 {self.serial}")
        self.setCurrentWidget(page)

    def seed_empty(self,result):
        for i in range(1,self.count()):
            panel=self.widget(i).topic_panel
            if panel._result is None and not panel._is_search_mode and not self.searching(panel):
                panel.set_recommendation_result(deepcopy(result))

    @Slot()
    def new_job(self):
        panel=TopicRecommendationPanel()
        page=ContentTab(topic_panel=panel)
        cached=self.currentWidget().topic_panel._cached_recommend_result or self.first.topic_panel._cached_recommend_result
        if cached is not None:
            panel.set_recommendation_result(deepcopy(cached))
        else:
            panel.lbl_status.setText("추천을 기다리거나 검색어를 입력하세요.")
        self.host.wire_content(page)
        self.attach(page)
        panel.ed_search.setFocus()
        return page

    @staticmethod
    def searching(panel):
        return bool(getattr(getattr(panel,"studio",None),"classifier",None)) or any(w is not None and w.isRunning() for w in (panel._worker,panel._search_worker))

    def busy(self):
        return bool(self.active or self.queue) or any(self.widget(i).occupied() or self.searching(self.widget(i).topic_panel) for i in range(self.count()))

    def close_job(self,i):
        if not 0<=i<self.count():return
        page=self.widget(i)
        if page.occupied() or self.searching(page.topic_panel):
            self.host.statusBar().showMessage("검색·제작이 끝난 뒤 작업 탭을 닫을 수 있습니다.",4500)
            return
        if QMessageBox.question(self,"작업 탭 닫기","저장하지 않은 입력을 닫을까요? 완성 폴더는 유지됩니다.",
             QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        if self.indexOf(page)!=i or page.occupied() or self.searching(page.topic_panel):return
        if self.count()==1:self.new_job()
        notice=getattr(self.host,'format_notice',None)
        if notice and notice.target and notice.target[0] is page:
            notice.hide()
            notice.clicked.disconnect()
            notice.target=None
        self.removeTab(i)
        if page is self.first:
            page.topic_panel.recommendations_updated.disconnect(self.seed_empty)
            self.first=self.widget(0)
            self.first.topic_panel.recommendations_updated.connect(self.seed_empty)
            self.host.switch_primary(self.first)
        page.deleteLater()

    def launch(self,page,payload,batch=False):
        if getattr(page.channels,"cover_job",None) is not None:
            page.channels.waiting.show()
            page.channels.waiting.raise_()
            return
        if page.occupied():
            choice=page.channels.key()
            page=self.new_job()
            page.channels.restore(choice)
        self.setCurrentWidget(page)
        if batch:page.run_batch_from_recommendations(list(payload))
        elif getattr(page,"simple",None) is not None:
            # 만들기는 새 화면 하나로만 한다(옛 원클릭 제작은 쓰지 않음).
            page.advanced(False)
            page.simple.open_payload(payload)
        else:page.run_from_recommendation(payload,auto_render=True)

    @Slot(str)
    def update_state(self,state):
        page=self.sender()
        i=self.indexOf(page)
        if i<0:return
        title=page.job_title.strip().replace('&','&&')
        short=title[:12]+('…' if len(title)>12 else '')
        self.setTabText(i,f"{page.job_number} · {short or '작업'} · {state}")
        self.setTabToolTip(i,f"작업 {page.job_number} · {state}\n{title}")

    def enqueue_cover(self,worker):
        self.queue.append((None,worker))
        self.pump()

    def enqueue(self,page,worker):
        page._submitted=True
        self.queue.append((page,worker))
        self.pump()

    def pump(self):
        while len(self.active)<2 and self.queue:
            page,worker=self.queue.popleft()
            self.active[worker]=page
            worker.finished.connect(self.release)
            if getattr(worker,"simple",False):worker.progress.emit("제작 준비 중")
            elif getattr(worker,"cover_only",False):pass
            elif page is None:worker.progress.emit("4종 제작 시작")
            else:page.job_state.emit("진행 중")
            worker.start()
        for n,(page,worker) in enumerate(self.queue,1):
            if getattr(worker,"simple",False):
                worker.progress.emit(f"대기 {n}번째")
                continue
            if getattr(worker,"cover_only",False):
                worker.step_changed.emit(0,0,f"표지 준비 대기 {n}번째")
                continue
            if page is None:
                worker.progress.emit(f"4종 제작 대기 {n}번째 · 진행 중인 작업 한 개가 끝나면 시작합니다.")
                continue
            page.job_state.emit(f"대기 {n}")
            page.progress_card.set_step(0,0,f"대기 {n}번째 · 진행 중인 제작이 끝나면 자동 시작합니다.")

    @Slot()
    def release(self):
        worker=self.sender()
        page=self.active.pop(worker)
        if page is not None:page._submitted=False
        self.pump()

