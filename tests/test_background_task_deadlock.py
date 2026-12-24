"""Finishing background tasks must never freeze the window."""

from __future__ import annotations

import subprocess
import sys
import threading
import weakref
from pathlib import Path

from PySide6.QtCore import QEventLoop, Qt
from PySide6.QtWidgets import QApplication

import ui.workers as workers

ROOT = Path(__file__).resolve().parents[1]

# A deadlock keeps the GIL, so no Python timeout inside the process can fire:
# the stress runs in a child that the parent can kill.
STRESS = """
import os, time
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget
from ui.workers import AsyncTask

app = QApplication([])
started = [0]

def callback():
    return 1

callback.requires_sqlite_lock = False
tasks = [AsyncTask() for _ in range(6)]

def launch(task):
    started[0] += 1
    task.start(callback)

for task in tasks:
    task.finished.connect(
        lambda _cancelled, task=task: QTimer.singleShot(0, lambda: launch(task))
    )
    launch(task)

host = QWidget()
layout = QVBoxLayout(host)
labels = [QLabel(str(index)) for index in range(40)]
for label in labels:
    layout.addWidget(label)
host.setStyleSheet('QLabel[tone="a"]{color:red} QLabel[tone="b"]{color:blue}')
host.show()
deadline = time.monotonic() + 60

def restyle():
    for label in labels:
        label.setProperty("tone", "a" if label.property("tone") == "b" else "b")
        label.style().unpolish(label)
        label.style().polish(label)
    button = QPushButton("x", host)
    button.setStyleSheet("color:red")
    button.deleteLater()
    if started[0] >= 2500 or time.monotonic() > deadline:
        print("finished", started[0], flush=True)
        os._exit(0)

timer = QTimer()
timer.timeout.connect(restyle)
timer.start(0)
app.exec()
"""


def test_finishing_tasks_while_widgets_are_styled_does_not_deadlock():
    result = subprocess.run(
        [sys.executable, "-c", STRESS],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=100,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert "finished" in result.stdout


def test_task_workers_are_destroyed_in_the_gui_thread(monkeypatch):
    app = QApplication.instance() or QApplication([])
    references = []
    destroyed_in = []
    original = workers._TaskWorker.__init__

    def tracked(self, callback):
        original(self, callback)
        references.append(weakref.ref(self))
        self.destroyed.connect(
            lambda *_args: destroyed_in.append(threading.get_ident()),
            Qt.DirectConnection,
        )

    monkeypatch.setattr(workers._TaskWorker, "__init__", tracked)
    monkeypatch.setattr(workers, "log_exception", lambda *_args: None)

    def fail():
        raise ValueError("synthetic")

    for index in range(30):
        task = workers.AsyncTask()
        assert task.start(fail if index % 3 == 0 else dict)
        if index % 5 == 0:
            task.cancel()
        while task.is_running():
            app.processEvents(QEventLoop.AllEvents, 5)

    assert len(references) == 30
    assert all(reference() is None for reference in references)
    assert destroyed_in == [threading.get_ident()] * 30
