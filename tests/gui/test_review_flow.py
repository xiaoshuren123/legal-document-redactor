# -*- coding: utf-8 -*-

from PySide6.QtCore import QCoreApplication

from src.gui import RecognizeWorker
from src.review import DocumentBlock, OccurrenceStatus


def test_gui_recognition_returns_automatic_candidates_as_pending():
    app = QCoreApplication.instance() or QCoreApplication([])
    block = DocumentBlock(
        id="txt-body",
        format="txt",
        path="txt/body",
        text="法定代表人：张明远",
    )
    results = []
    errors = []
    worker = RecognizeWorker([block], "zh", "source.txt")
    worker.finished_signal.connect(
        lambda session, occurrences: results.append((session, occurrences))
    )
    worker.error_signal.connect(errors.append)

    worker.run()
    app.processEvents()

    assert errors == []
    assert len(results) == 1
    _, occurrences = results[0]
    assert occurrences
    assert all(item.status is OccurrenceStatus.PENDING for item in occurrences)
