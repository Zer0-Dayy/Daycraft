"""Daycraft's AppKit host. The web view only navigates within its private planner."""

import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from uuid import uuid4

import AppKit as Mac
import Foundation as NS
import objc
import Security as Sec
import truststore
import WebKit as WK
from PyObjCTools import AppHelper

from . import InvalidInput, local

BUNDLE = "io.github.Zer0Dayy.Daycraft"


def keychain(device, *value):
    """Use the login keychain, keeping the pairing token out of SQLite and process arguments."""
    with objc.autorelease_pool():
        query = {
            Sec.kSecClass: Sec.kSecClassGenericPassword,
            Sec.kSecAttrService: BUNDLE + ".sync",
            Sec.kSecAttrAccount: device,
        }
        if not value:
            status, data = Sec.SecItemCopyMatching({**query, Sec.kSecReturnData: True}, None)
            if status == Sec.errSecItemNotFound:
                return None
            if status == Sec.errSecSuccess:
                return bytes(data).decode()
        elif value[0] is None:
            status = Sec.SecItemDelete(query)
            if status in (Sec.errSecItemNotFound, Sec.errSecSuccess):
                return
        else:
            raw = value[0].encode()
            secret = NS.NSData.dataWithBytes_length_(raw, len(raw))
            status, _ = Sec.SecItemAdd({**query, Sec.kSecValueData: secret}, None)
            if status == Sec.errSecDuplicateItem:
                status = Sec.SecItemUpdate(query, {Sec.kSecValueData: secret})
            if status == Sec.errSecSuccess:
                return
        raise InvalidInput("Unlock your Mac login keychain and try again.")


def message(text, question=False):
    alert = Mac.NSAlert.alloc().init()
    alert.setMessageText_("Daycraft")
    alert.setInformativeText_(text)
    alert.addButtonWithTitle_("Continue" if question else "OK")
    if question:
        alert.addButtonWithTitle_("Cancel")
    return alert.runModal() == Mac.NSAlertFirstButtonReturn


def menus(app):
    bar = Mac.NSMenu.alloc().init()
    for name, items in (
        ("Daycraft", [("Hide Daycraft", "hide:", "h"), ("Quit Daycraft", "terminate:", "q")]),
        (
            "Edit",
            [
                ("Undo", "undo:", "z"),
                ("Redo", "redo:", "Z"),
                ("Cut", "cut:", "x"),
                ("Copy", "copy:", "c"),
                ("Paste", "paste:", "v"),
                ("Select All", "selectAll:", "a"),
            ],
        ),
        (
            "Window",
            [
                ("Minimize", "performMiniaturize:", "m"),
                ("Zoom", "performZoom:", ""),
                ("Enter Full Screen", "toggleFullScreen:", "f"),
                ("Close", "performClose:", "w"),
            ],
        ),
    ):
        menu = Mac.NSMenu.alloc().initWithTitle_(name)
        bar.addItemWithTitle_action_keyEquivalent_(name, None, "").setSubmenu_(menu)
        for title, action, key in items:
            item = menu.addItemWithTitle_action_keyEquivalent_(title, action, key)
            if action == "toggleFullScreen:":
                item.setKeyEquivalentModifierMask_(
                    Mac.NSEventModifierFlagControl | Mac.NSEventModifierFlagCommand
                )
    app.setMainMenu_(bar)


class Controller(NS.NSObject):
    def applicationShouldTerminateAfterLastWindowClosed_(self, app):
        return True

    def applicationWillTerminate_(self, notification):
        self.stopPlanner()

    @objc.python_method
    def stopPlanner(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        for staging, _ in self.downloads.values():
            staging.unlink(missing_ok=True)

    def applicationDidFinishLaunching_(self, notification):
        if self.smoke:
            print("Starting AppKit", flush=True)
        style = (
            Mac.NSWindowStyleMaskTitled
            | Mac.NSWindowStyleMaskClosable
            | Mac.NSWindowStyleMaskMiniaturizable
            | Mac.NSWindowStyleMaskResizable
        )
        screen = Mac.NSScreen.mainScreen().visibleFrame()
        frame = NS.NSMakeRect(0, 0, min(1200, screen.size.width), min(800, screen.size.height - 32))
        self.window = Mac.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            frame, style, Mac.NSBackingStoreBuffered, False
        )
        self.window.setReleasedWhenClosed_(False)
        self.window.setTitle_("Daycraft")
        self.window.setCollectionBehavior_(Mac.NSWindowCollectionBehaviorFullScreenPrimary)
        self.window.center()
        config = WK.WKWebViewConfiguration.alloc().init()
        config.setWebsiteDataStore_(WK.WKWebsiteDataStore.nonPersistentDataStore())
        if self.smoke:
            source = """window.smokeErrors=[];
              window.addEventListener('error',e=>smokeErrors.push(e.message || e.target.tagName),true);
              window.addEventListener('unhandledrejection',e=>smokeErrors.push(String(e.reason)));"""
            config.userContentController().addUserScript_(
                WK.WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_(
                    source, WK.WKUserScriptInjectionTimeAtDocumentStart, True
                )
            )
        self.web = WK.WKWebView.alloc().initWithFrame_configuration_(frame, config)
        self.web.setNavigationDelegate_(self)
        self.web.setUIDelegate_(self)
        self.window.setContentView_(self.web)
        self.window.makeKeyAndOrderFront_(None)
        Mac.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.web.loadRequest_(NS.NSURLRequest.requestWithURL_(NS.NSURL.URLWithString_(self.url)))

    def webView_decidePolicyForNavigationAction_decisionHandler_(self, view, action, decide):
        url = action.request().URL().absoluteString()
        if action.shouldPerformDownload() and url.startswith("blob:" + self.origin):
            decide(WK.WKNavigationActionPolicyDownload)
        elif url.startswith(self.origin):
            decide(WK.WKNavigationActionPolicyAllow)
        else:
            decide(WK.WKNavigationActionPolicyCancel)

    def webView_runJavaScriptAlertPanelWithMessage_initiatedByFrame_completionHandler_(
        self, view, text, frame, done
    ):
        message(text)
        done()

    def webView_runJavaScriptConfirmPanelWithMessage_initiatedByFrame_completionHandler_(
        self, view, text, frame, done
    ):
        done(message(text, True))

    def webView_runOpenPanelWithParameters_initiatedByFrame_completionHandler_(
        self, view, params, frame, done
    ):
        panel = Mac.NSOpenPanel.openPanel()
        panel.setCanChooseDirectories_(False)
        panel.setAllowsMultipleSelection_(params.allowsMultipleSelection())
        done(panel.URLs() if panel.runModal() == Mac.NSModalResponseOK else None)

    def webView_navigationAction_didBecomeDownload_(self, view, action, download):
        download.setDelegate_(self)

    def download_decideDestinationUsingResponse_suggestedFilename_completionHandler_(
        self, download, response, suggested, done
    ):
        if self.smoke:
            print("Saving", suggested, flush=True)
            target = self.root / Path(suggested).name
        else:
            panel = Mac.NSSavePanel.savePanel()
            panel.setNameFieldStringValue_(Path(suggested).name)
            if panel.runModal() != Mac.NSModalResponseOK:
                done(None)
                return
            target = Path(panel.URL().path())
        # WKDownload requires a nonexistent path. Only replace a confirmed file on success.
        staging = target.with_name(".daycraft-" + uuid4().hex)
        self.downloads[download] = (staging, target)
        done(NS.NSURL.fileURLWithPath_(str(staging)))

    def downloadDidFinish_(self, download):
        staging, target = self.downloads.pop(download)
        try:
            staging.replace(target)
        except OSError as error:
            message(str(error))

    def download_didFailWithError_resumeData_(self, download, error, data):
        pending = self.downloads.pop(download, None)
        if pending:
            pending[0].unlink(missing_ok=True)
            if self.smoke:
                print(error, flush=True)
            else:
                message(error.localizedDescription())

    def webView_didFinishNavigation_(self, view, navigation):
        if self.smoke:
            AppHelper.callLater(1, self.checkPlanner)

    @objc.python_method
    def checkPlanner(self):
        # Exercise the packaged web assets and both blob download paths in a disposable profile.
        script = """
        (() => {
          if (!document.body.hasAttribute('data-desktop') || document.querySelector('#home-pdf').disabled)
            return false;
          document.querySelector('#home-pdf').click();
          return true;
        })()
        """

        def completed(ready, error):
            if error:
                print(error, flush=True)
                self.window.close()
            elif ready:
                print("Planner ready", flush=True)
                AppHelper.callLater(1, self.checkFiles)
            else:
                self.diagnose()
                AppHelper.callLater(1, self.checkPlanner)

        self.web.evaluateJavaScript_completionHandler_(script, completed)

    @objc.python_method
    def diagnose(self):
        self.web.evaluateJavaScript_completionHandler_(
            "JSON.stringify([document.title,document.body.innerText.slice(-150),window.smokeErrors])",
            lambda value, error: print("Waiting", value, error, flush=True),
        )

    @objc.python_method
    def exportBackup(self):
        self.web.evaluateJavaScript_completionHandler_(
            """
          (() => {
          location.hash='#settings';
          document.querySelector('#backup-password').value='temporary-test';
          document.querySelector('#backup-export').click();
          })()
        """,
            None,
        )

    @objc.python_method
    def checkFiles(self):
        if not self.requested_zip and (self.root / "Daycraft-week.pdf").exists():
            self.requested_zip = True
            self.exportBackup()
        files = list(self.root.glob("*.zip"))
        if files and (self.root / "Daycraft-week.pdf").exists():
            from .backups import unpack

            with files[0].open("rb") as handle:
                unpack(handle, "temporary-test", False)
            assert (self.root / "Daycraft-week.pdf").read_bytes().startswith(b"%PDF")
            self.passed = True
            print("WKWebView, PDF and encrypted ZIP verified", flush=True)
            AppHelper.callLater(10, self.window.close)
        else:
            self.diagnose()
            AppHelper.callLater(1, self.checkFiles)


def run(root, smoke):
    truststore.inject_into_ssl()
    app = Mac.NSApplication.sharedApplication()
    app.setActivationPolicy_(Mac.NSApplicationActivationPolicyRegular)
    menus(app)
    controller = Controller.alloc().init()
    controller.smoke = smoke
    controller.passed = False
    controller.requested_zip = False
    controller.downloads = {}
    controller.root = root
    if smoke:
        assert hasattr(sqlite3.Connection, "deserialize")
        assert sqlite3.connect(":memory:").execute("SELECT json_valid('{}')").fetchone()[0]
        device = "smoke-" + uuid4().hex
        keychain(device, "test-token")
        try:
            assert keychain(device) == "test-token"
        finally:
            keychain(device, None)
        print("SQLite and Keychain verified", flush=True)
    zone = str(NS.NSTimeZone.localTimeZone().name())
    controller.server, host, controller.url = local.start(root, zone, keychain, "Mac")
    controller.origin = "http://" + host + "/"
    app.setDelegate_(controller)
    try:
        if smoke:
            AppHelper.callLater(45, app.terminate_, None)
        app.run()
    finally:
        controller.stopPlanner()
    return int(smoke and not controller.passed)


def main():
    os.umask(0o077)
    with objc.autorelease_pool():
        if "--smoke-test" in sys.argv:
            with tempfile.TemporaryDirectory() as tmp:
                return run(Path(tmp), True)
        return run(Path.home() / "Library/Application Support/Daycraft", False)
