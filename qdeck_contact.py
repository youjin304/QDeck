"""A reviewable draft for contacting the QDeck author."""

import os
import re
from urllib.parse import quote, urlencode

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QPlainTextEdit

import qdeck_diagnostics
import qdeck_hardware
from qdeck_dialogs import PanelDialog
from qdeck_widgets import button, label, row


CONTACT_EMAIL = "1340647163@qq.com"
WINDOWS_PATH = re.compile(r"""(?:[a-z]:[\\/]|\\\\)[^"'·|\r\n]*?\.(?:exe|dll|sys|json|log|txt)\b""", re.I)
USER_PATH = re.compile(r"([a-z]:[\\/]Users[\\/])[^\\/\r\n]+", re.I)


def redact_log(lines):
    device = os.environ.get("COMPUTERNAME", "")
    result = []
    for line in lines:
        line = WINDOWS_PATH.sub("[本地文件]", line)
        line = USER_PATH.sub(r"\1[用户]", line)
        if device:
            line = re.sub(rf"\b{re.escape(device)}\b", "[设备名]", line, flags=re.I)
        result.append(line)
    return "\n".join(result)


def draft_url(body=""):
    fields = {"subject": "QDeck 使用反馈"}
    if body:
        fields["body"] = body.replace("\n", "\r\n")
    return f"mailto:{CONTACT_EMAIL}?{urlencode(fields, quote_via=quote)}"


class ContactDialog(PanelDialog):
    def __init__(self, owner, *, version, model, board):
        super().__init__(owner, "联系作者")
        self.resize(580, 490)
        firmware = qdeck_hardware.smbios_bios_ec()
        self.draft = QPlainTextEdit()
        self.draft.setAccessibleName("邮件正文")
        self.draft.setPlainText(
            f"机型（可补充完整商品型号）：{model}\n"
            f"主板型号：{board or '未知'}\n"
            f"BIOS：{firmware.get('version') or '未知'}\n"
            f"EC：{firmware.get('ec') or '未知'}\n"
            f"QDeck：{version}\n\n问题描述：\n"
        )
        self.body.addWidget(label("请检查或编辑下面的正文，再打开邮件草稿。", "muted"))
        self.body.addWidget(self.draft, 1)
        self.feedback = label("", "muted")
        self.feedback.setWordWrap(True)
        self.body.addWidget(self.feedback)
        self.add_logs = button("插入最近 EC 日志", self.insert_logs)
        row(self.body, self.add_logs, button("复制正文", self.copy_draft),
            button("打开邮件草稿", self.open_draft, primary=True))

    def insert_logs(self):
        try:
            recent = qdeck_diagnostics.recent_ec_log(limit=10)
        except OSError:
            self.feedback.setText("无法读取 QDeck 运行日志。")
            return
        if not recent:
            self.feedback.setText("暂无 EC 日志。")
            return
        self.draft.appendPlainText("\n最近 EC 日志\n" + redact_log(recent))
        self.add_logs.setEnabled(False)
        self.feedback.setText("已插入 EC 日志。发送前可编辑或删除正文中的任意内容。")

    def copy_draft(self):
        QApplication.clipboard().setText(self.draft.toPlainText())
        self.feedback.setText("正文已复制，可粘贴到邮件。")

    def open_draft(self):
        url = draft_url(self.draft.toPlainText())
        if len(url) > 1800:
            if QDesktopServices.openUrl(QUrl(draft_url())):
                self.feedback.setText("正文较长。请点「复制正文」，再粘贴到已打开的邮件草稿。")
                return
        elif QDesktopServices.openUrl(QUrl(url)):
            return
        self.feedback.setText(f"无法打开默认邮件应用。可复制正文并自行发送到 {CONTACT_EMAIL}。")
