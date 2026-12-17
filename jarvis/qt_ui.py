from __future__ import annotations

import os
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, Slot, QTimer, QEvent
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
    QPlainTextEdit, QProgressBar, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
    QDialogButtonBox, QTreeView, QFileSystemModel, QStackedWidget
)

from .agent import Agent
from .config import ensure_workspace, save_config
from .providers import ModelProvider

STYLE = """
* { font-family: 'Segoe UI', Arial, sans-serif; color: #eceaf6; }
QPushButton#nav, QPushButton#primary { font-family: 'Segoe UI Symbol', 'Segoe UI', sans-serif; }
QLabel#icon { font-family: 'Segoe UI Symbol', 'Segoe UI', sans-serif; }
QMainWindow,QDialog { background:#0b0e17; }
QWidget#root { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #151a2a,stop:.55 #0b0e17,stop:1 #21152c); }
QFrame#sidebar { background:rgba(13,17,29,235); border:1px solid rgba(255,255,255,18); border-radius:20px; }
QFrame#glass { background:rgba(28,33,51,205); border:1px solid rgba(190,174,255,42); border-radius:18px; }
QFrame#top { background:rgba(34,36,57,185); border:1px solid rgba(255,255,255,22); border-radius:16px; }
QFrame#userBubble { background:rgba(111,83,194,95); border:1px solid rgba(191,165,255,65); border-radius:16px; }
QFrame#aiBubble { background:rgba(27,35,51,225); border:1px solid rgba(160,177,215,30); border-radius:16px; }
QLabel#brand { color:#d5c5ff; font-size:19px; font-weight:800; letter-spacing:3px; }
QLabel#title { font-size:23px; font-weight:750; color:#f3efff; }
QLabel#muted { color:#929bb1; }
QLabel#eyebrow { color:#a997e8; font-size:10px; font-weight:700; letter-spacing:1.5px; }
QPushButton { background:rgba(75,77,111,160); border:1px solid rgba(205,195,255,35); border-radius:10px; padding:9px 13px; font-weight:600; }
QPushButton:hover { background:rgba(112,91,173,210); border-color:rgba(205,185,255,110); }
QPushButton:disabled { color:#74798b; background:rgba(50,53,68,100); }
QPushButton#primary { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #9476ff,stop:1 #6750c8); border:1px solid #bba8ff; }
QPushButton#nav { text-align:left; background:transparent; border:1px solid transparent; color:#aeb4c8; padding:12px; }
QPushButton#nav:hover,QPushButton#nav[active="true"] { background:rgba(147,117,239,35); border:1px solid rgba(180,155,255,50); color:#f2edff; }
QLineEdit,QPlainTextEdit,QComboBox,QSpinBox { background:rgba(9,12,21,200); border:1px solid rgba(174,163,220,48); border-radius:10px; padding:10px; selection-background-color:#7258c8; }
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus { border:1px solid #a58dff; }
QComboBox QAbstractItemView { background:#1b2031; selection-background-color:#604da4; }
QTreeView { background:rgba(9,12,21,150); border:1px solid rgba(255,255,255,18); border-radius:12px; padding:7px; }
QTreeView::item { padding:6px; } QTreeView::item:selected { background:#55448c; }
QProgressBar { background:rgba(255,255,255,15); border:0; border-radius:4px; height:6px; }
QProgressBar::chunk { background:#a18aff; border-radius:4px; }
"""

class Worker(QThread):
    answer = Signal(str, object)
    error = Signal(str)
    status = Signal(str)
    approval = Signal(str, str, object)
    def __init__(self, config, prompt, history):
        super().__init__()
        self.config, self.prompt, self.history = config.copy(), prompt, list(history)
    def ask_approval(self, title, details):
        event, result = threading.Event(), {"ok": False}
        self.approval.emit(title, details, (event, result))
        event.wait()
        return result["ok"]
    def run(self):
        try:
            text, history = Agent(self.config, self.ask_approval).run(self.prompt, self.history, on_step=self.status.emit)
            self.answer.emit(text, history)
        except Exception as exc:
            self.error.emit(str(exc))

class Settings(QDialog):
    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config.copy()
        self.setWindowTitle("Jarvis · Настройки")
        self.setMinimumWidth(570)
        layout = QVBoxLayout(self)
        heading = QLabel("Настройки подключения"); heading.setObjectName("title")
        layout.addWidget(heading)
        form = QFormLayout(); form.setSpacing(12)
        self.provider = QComboBox(); self.provider.addItems(["ollama", "openai"]); self.provider.setCurrentText(config.get("provider","ollama"))
        self.url = QLineEdit(config.get("base_url","http://localhost:11434"))
        self.key = QLineEdit(config.get("api_key","")); self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.model = QComboBox(); self.model.setEditable(True); self.model.addItems([config.get("model","")]); self.model.setCurrentText(config.get("model",""))
        self.workspace = QLineEdit(config.get("workspace",""))
        self.steps = QSpinBox(); self.steps.setRange(1,16); self.steps.setValue(int(config.get("max_steps",8)))
        self.timeout = QSpinBox(); self.timeout.setRange(15,600); self.timeout.setValue(int(config.get("request_timeout",120))); self.timeout.setSuffix(" сек.")
        form.addRow("Провайдер",self.provider); form.addRow("URL API",self.url); form.addRow("API Key",self.key)
        form.addRow("Модель",self.model); form.addRow("Рабочая папка",self.workspace); form.addRow("Максимум шагов",self.steps); form.addRow("Таймаут",self.timeout)
        layout.addLayout(form)
        row=QHBoxLayout()
        browse=QPushButton("Папка…"); browse.clicked.connect(self.pick_folder); row.addWidget(browse)
        refresh=QPushButton("↻ Получить модели"); refresh.clicked.connect(self.fetch_models); row.addWidget(refresh)
        row.addStretch()
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel|QDialogButtonBox.StandardButton.Save)
        buttons.rejected.connect(self.reject); buttons.accepted.connect(self.accept); row.addWidget(buttons)
        layout.addLayout(row)
        note=QLabel("Ключ хранится локально в профиле Windows. Для Ollama API Key не нужен."); note.setObjectName("muted"); layout.addWidget(note)
    def pick_folder(self):
        path=QFileDialog.getExistingDirectory(self,"Рабочая папка",self.workspace.text())
        if path: self.workspace.setText(path)
    def values(self):
        data=self.config.copy()
        data.update(provider=self.provider.currentText(),base_url=self.url.text().strip().rstrip("/"),api_key=self.key.text(),
                    model=self.model.currentText().strip(),workspace=self.workspace.text().strip(),
                    max_steps=self.steps.value(),request_timeout=self.timeout.value())
        return data
    def fetch_models(self):
        try:
            models=ModelProvider(self.values()).list_models()
            current=self.model.currentText()
            self.model.clear(); self.model.addItems(models)
            if current: self.model.setCurrentText(current)
            QMessageBox.information(self,"Модели",f"Найдено: {len(models)}")
        except Exception as exc: QMessageBox.warning(self,"API",str(exc))

class Window(QMainWindow):
    def __init__(self, config):
        super().__init__()
        self.config=config.copy(); self.history=[]; self.worker=None
        self.setWindowTitle("Malahitt Jarvis"); self.resize(1250,830); self.setMinimumSize(900,620); self.setStyleSheet(STYLE)
        root=QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        outer=QHBoxLayout(root); outer.setContentsMargins(14,14,14,14); outer.setSpacing(14)
        side=QFrame(); side.setObjectName("sidebar"); side.setFixedWidth(225); sl=QVBoxLayout(side); sl.setContentsMargins(15,20,15,16)
        brand=QLabel("MALAHITT"); brand.setObjectName("brand"); sl.addWidget(brand)
        sub=QLabel("PERSONAL AI SYSTEM"); sub.setObjectName("eyebrow"); sl.addWidget(sub); sl.addSpacing(25)
        self.nav=[]
        for text in ("◈   Ассистент","▤   Файлы","⌁   Возможности"):
            b=QPushButton(text); b.setObjectName("nav"); b.setProperty("active",len(self.nav)==0); b.clicked.connect(lambda checked=False,i=len(self.nav):self.switch(i)); sl.addWidget(b); self.nav.append(b)
        sl.addSpacing(20); tag=QLabel("ПОДКЛЮЧЕНИЕ"); tag.setObjectName("eyebrow"); sl.addWidget(tag)
        self.connection=QLabel("●  Ожидает проверки"); self.connection.setObjectName("muted"); sl.addWidget(self.connection)
        self.model_info=QLabel(); self.model_info.setWordWrap(True); self.model_info.setStyleSheet("color:#c6b8f5;"); sl.addWidget(self.model_info)
        sl.addStretch()
        wc=QFrame(); wc.setObjectName("glass"); wl=QVBoxLayout(wc); tag=QLabel("РАБОЧАЯ ПАПКА"); tag.setObjectName("eyebrow"); wl.addWidget(tag)
        self.path_label=QLabel(); self.path_label.setWordWrap(True); self.path_label.setObjectName("muted"); wl.addWidget(self.path_label)
        pick=QPushButton("Выбрать папку"); pick.clicked.connect(self.choose_workspace); wl.addWidget(pick); sl.addWidget(wc)
        sett=QPushButton("⚙  Настройки"); sett.clicked.connect(self.settings); sl.addWidget(sett)
        outer.addWidget(side)
        self.pages=QStackedWidget(); outer.addWidget(self.pages,1)
        self.pages.addWidget(self.chat_page()); self.pages.addWidget(self.files_page()); self.pages.addWidget(self.tools_page())
        self.refresh_header()
        self.message("JARVIS","Привет. Я готов работать с файлами, проектами и PowerShell.\n\n**Попробуй:** «Посмотри файлы в рабочей папке и объясни структуру проекта».")
        QTimer.singleShot(300,self.refresh_models)

    def label(self,text,kind="muted"):
        x=QLabel(text); x.setObjectName(kind); return x
    def card(self):
        f=QFrame(); f.setObjectName("glass"); return f
    def chat_page(self):
        p=QWidget(); l=QVBoxLayout(p); l.setContentsMargins(0,0,0,0); l.setSpacing(12)
        top=QFrame(); top.setObjectName("top"); t=QHBoxLayout(top)
        col=QVBoxLayout(); col.addWidget(self.label("Ваш AI-ассистент","title")); col.addWidget(self.label("Локальный интеллект · Инструменты · Контроль"))
        t.addLayout(col); t.addStretch()
        self.model_picker=QComboBox(); self.model_picker.setMinimumWidth(190); self.model_picker.currentTextChanged.connect(self.change_model); t.addWidget(self.model_picker)
        ref=QPushButton("↻"); ref.setFixedWidth(42); ref.clicked.connect(self.refresh_models); t.addWidget(ref)
        st=QPushButton("⚙"); st.setFixedWidth(42); st.clicked.connect(self.settings); t.addWidget(st); l.addWidget(top)
        self.scroll=QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.messages=QWidget(); self.message_layout=QVBoxLayout(self.messages); self.message_layout.setContentsMargins(10,10,10,10); self.message_layout.setSpacing(12); self.message_layout.addStretch()
        self.scroll.setWidget(self.messages); l.addWidget(self.scroll,1)
        status=self.card(); sr=QHBoxLayout(status); self.status=QLabel("●  Готов к работе"); self.status.setObjectName("muted"); sr.addWidget(self.status,1)
        self.progress=QProgressBar(); self.progress.setRange(0,0); self.progress.setFixedWidth(100); self.progress.hide(); sr.addWidget(self.progress); l.addWidget(status)
        composer=self.card(); cl=QVBoxLayout(composer); self.input=QPlainTextEdit(); self.input.setPlaceholderText("Напиши, что нужно сделать…  (Ctrl + Enter — отправить)"); self.input.setFixedHeight(90); self.input.installEventFilter(self); cl.addWidget(self.input)
        row=QHBoxLayout(); hint=self.label("Изменения файлов и команды требуют подтверждения."); row.addWidget(hint,1)
        clear=QPushButton("Очистить"); clear.clicked.connect(self.clear_chat); row.addWidget(clear)
        self.send_btn=QPushButton("Отправить  ➤"); self.send_btn.setObjectName("primary"); self.send_btn.clicked.connect(self.send); row.addWidget(self.send_btn); cl.addLayout(row); l.addWidget(composer)
        return p
    def files_page(self):
        p=QWidget(); l=QVBoxLayout(p); top=QFrame(); top.setObjectName("top"); row=QHBoxLayout(top)
        row.addWidget(self.label("Файловый обозреватель","title")); row.addStretch()
        b=QPushButton("Открыть в проводнике"); b.clicked.connect(self.open_folder); row.addWidget(b); l.addWidget(top)
        l.addWidget(self.label("Операции агента ограничены выбранной рабочей папкой."))
        self.fs=QFileSystemModel(self); path=str(ensure_workspace(self.config)); self.fs.setRootPath(path)
        self.tree=QTreeView(); self.tree.setModel(self.fs); self.tree.setRootIndex(self.fs.index(path)); self.tree.setColumnWidth(0,370); l.addWidget(self.tree,1)
        return p
    def tools_page(self):
        p=QWidget(); l=QVBoxLayout(p); l.addWidget(self.label("Инструменты Jarvis","title"))
        info=[("Файлы","Список, чтение, поиск, создание и изменение файлов в рабочей папке."),
              ("PowerShell","Команды запускаются с подтверждением и таймаутом."),
              ("Провайдеры","Ollama Native API и OpenAI-compatible endpoints."),
              ("Agent Loop","Модель вызывает функции, получает результат и продолжает задачу."),
              ("Защита","Лимит шагов, ограничение размеров файлов и блокировка ряда опасных команд."),
              ("Контекст","История текущего диалога передаётся модели; постоянная память ещё не реализована.")]
        for name,desc in info:
            c=self.card(); row=QHBoxLayout(c); n=QLabel("✦"); n.setStyleSheet("color:#a990ff;font-size:23px;"); row.addWidget(n)
            col=QVBoxLayout(); title=QLabel(name); title.setStyleSheet("font-weight:700;font-size:14px;"); col.addWidget(title); col.addWidget(self.label(desc)); row.addLayout(col,1); l.addWidget(c)
        l.addStretch(); return p
    def eventFilter(self,obj,event):
        if obj is self.input and event.type()==QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.send(); return True
        return super().eventFilter(obj,event)
    def switch(self,index):
        self.pages.setCurrentIndex(index)
        for i,b in enumerate(self.nav):
            b.setProperty("active",i==index); b.style().unpolish(b); b.style().polish(b)
    def refresh_header(self):
        self.path_label.setText(self.config.get("workspace","")); self.model_info.setText(f"{self.config.get('provider','ollama').upper()} · {self.config.get('model','модель не выбрана')}")
        if hasattr(self,"fs"):
            path=str(ensure_workspace(self.config)); self.fs.setRootPath(path); self.tree.setRootIndex(self.fs.index(path))
    def change_model(self,value):
        if value and value!=self.config.get("model"):
            self.config["model"]=value; save_config(self.config); self.refresh_header()
    def refresh_models(self):
        try:
            models=ModelProvider(self.config).list_models(); current=self.config.get("model","")
            self.model_picker.blockSignals(True); self.model_picker.clear(); self.model_picker.addItems(models)
            if current: self.model_picker.setCurrentText(current)
            self.model_picker.blockSignals(False)
            self.connection.setText(f"●  API доступен · {len(models)} моделей"); self.connection.setStyleSheet("color:#82d8ad;")
        except Exception as exc:
            self.connection.setText("●  Нет подключения"); self.connection.setStyleSheet("color:#e18b9b;")
            self.status.setText(str(exc)[:180])
    def message(self,who,text,user=False):
        bubble=QFrame(); bubble.setObjectName("userBubble" if user else "aiBubble"); bubble.setMaximumWidth(790)
        v=QVBoxLayout(bubble); v.setContentsMargins(16,12,16,13); name=QLabel(who); name.setStyleSheet("font-weight:800;color:#d4c6ff;" if user else "font-weight:800;color:#92dfc0;"); v.addWidget(name)
        body=QLabel(text); body.setTextFormat(Qt.TextFormat.MarkdownText); body.setWordWrap(True); body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse|Qt.TextInteractionFlag.LinksAccessibleByMouse); body.setOpenExternalLinks(True); v.addWidget(body)
        row=QHBoxLayout()
        if user: row.addStretch(); row.addWidget(bubble)
        else: row.addWidget(bubble); row.addStretch()
        self.message_layout.insertLayout(self.message_layout.count()-1,row)
        QTimer.singleShot(60,lambda:self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()))
    def send(self):
        if self.worker and self.worker.isRunning(): return
        prompt=self.input.toPlainText().strip()
        if not prompt: return
        if not self.config.get("model"):
            QMessageBox.information(self,"Модель","Сначала выбери модель в настройках."); self.settings(); return
        self.input.clear(); self.message("ВЫ",prompt,True); self.send_btn.setEnabled(False); self.progress.show(); self.status.setText("Агент выполняет задачу…")
        self.worker=Worker(self.config,prompt,self.history)
        self.worker.status.connect(self.status.setText); self.worker.answer.connect(self.done); self.worker.error.connect(self.failed); self.worker.approval.connect(self.approve); self.worker.finished.connect(self.thread_stopped); self.worker.start()
    @Slot(str,object)
    def done(self,text,history):
        self.history=history; self.message("JARVIS",text); self.finish()
    @Slot(str)
    def failed(self,error):
        self.message("ОШИБКА",error); self.finish()
    def finish(self):
        self.progress.hide(); self.status.setText("Готов к работе")
    @Slot()
    def thread_stopped(self):
        self.send_btn.setEnabled(True)
        self.worker=None
    @Slot(str,str,object)
    def approve(self,title,details,payload):
        event,result=payload
        answer=QMessageBox.question(self,title,f"<b>Jarvis запрашивает разрешение</b><br><br><pre>{details}</pre><br>Разрешить?",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        result["ok"]=answer==QMessageBox.StandardButton.Yes; event.set()
    def clear_chat(self):
        if self.worker and self.worker.isRunning(): return
        self.history.clear()
        while self.message_layout.count()>1:
            item=self.message_layout.takeAt(0)
            if item.layout():
                while item.layout().count():
                    child=item.layout().takeAt(0)
                    if child.widget(): child.widget().deleteLater()
            elif item.widget(): item.widget().deleteLater()
        self.message("JARVIS","История очищена.")
    def settings(self):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self,"Задача выполняется","Дождись завершения текущей задачи."); return
        dialog=Settings(self.config,self)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            data=dialog.values()
            try:
                if data["provider"] not in ("ollama","openai"): raise ValueError("Неизвестный провайдер.")
                if not data["base_url"].startswith(("http://","https://")): raise ValueError("URL должен начинаться с http:// или https://")
                data["workspace"]=str(ensure_workspace(data)); self.config=data; save_config(data); self.refresh_header()
                self.model_picker.clear(); self.model_picker.addItem(data["model"]); self.message("СИСТЕМА","Настройки сохранены.")
            except Exception as exc: QMessageBox.warning(self,"Настройки",str(exc))
    def choose_workspace(self):
        path=QFileDialog.getExistingDirectory(self,"Рабочая папка",self.config.get("workspace",""))
        if path:
            self.config["workspace"]=path; ensure_workspace(self.config); save_config(self.config); self.refresh_header()
    def open_folder(self):
        os.startfile(str(ensure_workspace(self.config)))
    def closeEvent(self,event):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self,"Jarvis работает","Дождись завершения текущей задачи."); event.ignore()
        else: event.accept()

def run_app(config):
    app=QApplication.instance() or QApplication([])
    app.setApplicationName("Malahitt Jarvis"); app.setOrganizationName("Malahitt"); app.setFont(QFont("Segoe UI",10))
    window=Window(config); window.show()
    return app.exec()
