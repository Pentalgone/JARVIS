from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QDialog

from gui.onboarding import OnboardingDialog


_APP: QApplication | None = None


def _app() -> QApplication:
    global _APP
    _APP = QApplication.instance() or QApplication([])
    return _APP


def test_first_run_can_finish_without_gemini_key():
    _app()
    dialog = OnboardingDialog(language="en")
    dialog._agreement_check.setChecked(True)
    received = []
    dialog.completed.connect(received.append)

    dialog._finish_without_gemini()

    assert len(received) == 1
    assert received[0]["gemini_api_key"] == ""
    assert received[0]["terms_accepted"] is True
    assert received[0]["cloud_voice_consent"] is False
    assert received[0]["reconfigure"] is False
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_gemini_reconfiguration_cannot_be_skipped():
    _app()
    dialog = OnboardingDialog(language="en", reconfigure=True)
    received = []
    dialog.completed.connect(received.append)

    dialog._finish_without_gemini()

    assert received == []
    assert dialog.result() == QDialog.DialogCode.Rejected
