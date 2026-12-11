"""Responsive startup progress. No integrity bypass, no secrets in timings."""
from time import perf_counter
from threading import Thread


def run_visible(app, title, function):
    from PySide6.QtCore import QEventLoop, QTimer, Qt
    from PySide6.QtWidgets import QDialog, QLabel, QProgressBar, QVBoxLayout

    class StartupDialog(QDialog):
        def reject(self):
            pass  # do not exit while a mandatory startup operation is running

    dialog = StartupDialog()
    dialog.setWindowTitle('SimpleLocalRAG — Avvio')
    dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
    dialog.setMinimumWidth(440)
    layout = QVBoxLayout(dialog)
    label = QLabel(title)
    label.setWordWrap(True)
    layout.addWidget(label)
    bar = QProgressBar()
    bar.setRange(0, 0)
    layout.addWidget(bar)
    detail = QLabel('Controlli locali in corso…')
    layout.addWidget(detail)
    loop = QEventLoop()
    result = []
    start = perf_counter()

    def worker():
        try:
            result.append((True, function()))
        except BaseException as exc:
            result.append((False, exc))

    thread = Thread(target=worker, name='slr-startup')
    def tick():
        detail.setText(f'Controlli locali in corso… {perf_counter()-start:.0f} s')
        if not thread.is_alive():
            loop.quit()
    timer = QTimer(dialog)
    timer.timeout.connect(tick)
    previous = app.quitOnLastWindowClosed()
    app.setQuitOnLastWindowClosed(False)
    try:
        dialog.show()
        app.processEvents()
        thread.start()
        timer.start(100)
        if thread.is_alive():
            loop.exec()
        thread.join()
    finally:
        timer.stop()
        dialog.hide()
        app.setQuitOnLastWindowClosed(previous)
    if not result[0][0]:
        raise result[0][1]
    return result[0][1]
