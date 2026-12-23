"""Settings panel for updates and author contact."""

import os
from pathlib import Path

import qdeck_i18n as lang
from PySide6.QtCore import QIODevice, QSaveFile, QUrl
from PySide6.QtGui import QDesktopServices

import qdeck_data
from qdeck_contact import CONTACT_EMAIL, ContactDialog
from qdeck_updates import LATEST_RELEASE_API, RELEASES_URL, SETUP_NAME, available_update, installed_build
from qdeck_widgets import button, card, label, row


def about_panel(window, version, *, can_install, install_downloaded):
    frame, box = card(f"QDeck {version}")
    box.addWidget(label("广达第三方控制台", "muted"))
    status = label("", "muted")
    status.setWordWrap(True)
    network = None
    asset = None

    def contact():
        ContactDialog(window, version=version, model=window.model, board=window.device_profile.board).exec()

    def open_release():
        tag = release.property("tag")
        page = f"{RELEASES_URL}/tag/{tag}" if tag else RELEASES_URL
        if not QDesktopServices.openUrl(QUrl(page)):
            lang.put(status, "无法打开浏览器。")
        else:
            window.set_notice("update", "")

    def finished(reply):
        from PySide6.QtNetwork import QNetworkReply, QNetworkRequest
        nonlocal asset
        code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        error = reply.error()
        rate_limited = code == 429 or (code == 403 and reply.rawHeader("X-RateLimit-Remaining") == b"0")
        body = bytes(reply.readAll())
        reply.deleteLater()
        check.setEnabled(True)
        if error != QNetworkReply.NetworkError.NoError:
            qdeck_data.Log.write(f"[update] GitHub HTTP {code or '—'} · {error.name}")
            if code == 404:
                lang.put(status, "GitHub 暂无可读取的公开发布。")
            elif rate_limited:
                lang.put(status, "GitHub 请求次数已达上限，可打开发布页查看版本。")
            elif code:
                lang.put(status, f"GitHub 返回 HTTP {code}，可打开发布页查看版本。")
            elif error in (QNetworkReply.NetworkError.TimeoutError,
                           QNetworkReply.NetworkError.OperationCanceledError):
                lang.put(status, "连接 GitHub 超时，可打开发布页查看版本。")
            elif error == QNetworkReply.NetworkError.SslHandshakeFailedError:
                lang.put(status, "GitHub 安全连接建立失败，可打开发布页查看版本。")
            else:
                lang.put(status, "无法连接 GitHub，可打开发布页查看版本。")
            return
        try:
            tag, asset = available_update(body, version)
        except ValueError:
            lang.put(status, "无法识别 GitHub 返回的版本信息。")
            return
        lang.put(status, f"发现新版 {tag.removeprefix('v')}" if tag else "当前已是最新正式版。")
        window.set_notice("update", f"发现新版本 {tag}" if tag else "")
        if tag:
            release.setProperty("tag", tag)
            lang.put(release, "查看新版")
            install.setVisible(bool(asset and installed_build() and not (window.options.sim or window.options.benchmark)))

    def request_release(url, *, download=False):
        nonlocal network
        from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxyFactory, QNetworkProxyQuery, QNetworkRequest
        if network is None:
            network = QNetworkAccessManager(frame)
        url = QUrl(url)
        proxies = QNetworkProxyFactory.systemProxyForQuery(QNetworkProxyQuery(url))
        if proxies:
            network.setProxy(proxies[0])
        request = QNetworkRequest(url)
        request.setRawHeader(b"User-Agent", b"QDeck")
        request.setTransferTimeout(30_000 if download else 15_000)
        policy = QNetworkRequest.RedirectPolicy
        redirect = policy.NoLessSafeRedirectPolicy if download else policy.SameOriginRedirectPolicy
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, redirect)
        if not download:
            request.setRawHeader(b"Accept", b"application/vnd.github+json")
        return network.get(request)

    def check_for_updates():
        check.setEnabled(False)
        release.setProperty("tag", None)
        lang.put(release, "打开发布页")
        install.hide()
        lang.put(status, "正在检查 GitHub 发布…")
        reply = request_release(LATEST_RELEASE_API)
        reply.finished.connect(lambda: finished(reply))

    def install_update():
        import hashlib
        from PySide6.QtNetwork import QNetworkReply
        if not asset or not can_install() or not installed_build():
            return
        directory = Path(os.environ.get("LOCALAPPDATA") or qdeck_data.app_data_dir()) / "QDeck" / "updates"
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            lang.put(status, "无法创建更新目录。可从发布页下载安装包。")
            return
        destination = directory / SETUP_NAME
        output = QSaveFile(str(destination), frame)
        if not output.open(QIODevice.OpenModeFlag.WriteOnly):
            output.deleteLater()
            lang.put(status, "无法写入更新目录。可从发布页下载安装包。")
            return
        check.setEnabled(False)
        install.setEnabled(False)
        lang.put(status, "正在下载更新…")
        candidate = asset
        digest = hashlib.sha256()
        received = 0
        valid = True
        reply = request_release(candidate.url, download=True)
        reply.setReadBufferSize(256 * 1024)

        def read_chunk():
            nonlocal received, valid
            if not valid:
                return
            chunk = reply.readAll()
            received += chunk.size()
            if received > candidate.size or output.write(chunk) != chunk.size():
                valid = False
                reply.abort()
                return
            digest.update(bytes(chunk))
            lang.put(status, f"正在下载更新… {received * 100 // candidate.size}%")

        def complete_download():
            read_chunk()
            success = (valid and reply.error() == QNetworkReply.NetworkError.NoError
                       and received == candidate.size and digest.hexdigest() == candidate.sha256
                       and output.commit())
            if not success:
                output.cancelWriting()
                qdeck_data.Log.write(f"[update] {received}/{candidate.size} B · {reply.error().name} · 校验或下载未完成")
            reply.deleteLater()
            output.deleteLater()
            check.setEnabled(True)
            install.setEnabled(True)
            if success and can_install():
                lang.put(status, "下载并校验完成，正在退出以安装更新…")
                install_downloaded(destination)
            elif not success:
                lang.put(status, "下载或校验失败。可以重试，或打开发布页。")

        reply.readyRead.connect(read_chunk)
        reply.finished.connect(complete_download)

    check = button("检查更新", check_for_updates)
    release = button("打开发布页", open_release)
    install = button("立即更新", install_update)
    install.setToolTip("下载并核验安装包后，QDeck 会退出并原地升级。")
    email = button("联系作者", contact)
    email.setToolTip(CONTACT_EMAIL)
    row(box, check, install, release, email)
    install.hide()
    box.addWidget(status)
    return frame
