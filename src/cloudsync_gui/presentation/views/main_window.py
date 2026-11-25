"""The application's main window."""

from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QSize, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QWidget,
)

from cloudsync_gui.application.accounts import (
    AuthorizationResult,
    AuthorizationSession,
)
from cloudsync_gui.domain.models import AccountProfile, ProviderType
from cloudsync_gui.presentation.dialogs import (
    AccountWizard,
    ProviderSelectionDialog,
    SignInDialog,
)
from cloudsync_gui.presentation.labels import provider_label
from cloudsync_gui.presentation.themes import Theme, apply_theme
from cloudsync_gui.presentation.views.pages import Page, PlaceholderPage

DEFAULT_SIZE = QSize(960, 640)
MINIMUM_SIZE = QSize(720, 480)
SIDEBAR_WIDTH = 180
SIDEBAR_ITEM_HEIGHT = 36


class MainWindow(QMainWindow):
    """Hosts the menu bar, the navigation sidebar, the pages and the status bar."""

    account_created = Signal(object, object)
    """Emitted when the user finishes the wizard, with the new AccountProfile
    and the user's own OAuthClient (or None). The client is passed apart
    because, unlike the profile, its secret must not be saved with it."""
    theme_changed = Signal(str)
    """Emitted with the Theme value after the user picks a theme."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        list_accounts: Callable[[], list[AccountProfile]] = list,
        protected_folders: Sequence[Path] = (),
    ) -> None:
        super().__init__(parent)
        self._list_accounts = list_accounts
        self._protected_folders = tuple(protected_folders)
        self.setObjectName("mainWindow")
        self.setMinimumSize(MINIMUM_SIZE)
        self.resize(DEFAULT_SIZE)

        self.add_account_action = self._create_add_account_action()
        self.quit_action = self._create_quit_action()
        self.about_action = self._create_about_action()
        self.theme_actions = self._create_theme_actions()
        self._build_menus()

        self.sidebar = QListWidget()
        self.pages = QStackedWidget()
        self._build_navigation()

        self.statusBar().showMessage(self.tr("Ready"))
        self.navigate_to(Page.DASHBOARD)

    @property
    def current_page(self) -> Page:
        """The page currently displayed."""
        return Page(self.pages.currentIndex())

    def navigate_to(self, page: Page) -> None:
        """Show ``page`` and select it in the sidebar."""
        self.sidebar.setCurrentRow(page)

    def add_account(self) -> None:
        """Ask for the service, then for the account's details."""
        chooser = ProviderSelectionDialog(list(ProviderType), self)
        accepted = chooser.exec() == ProviderSelectionDialog.DialogCode.Accepted
        provider = chooser.selected_provider
        _discard(chooser)
        if not accepted or provider is None:
            return

        wizard = AccountWizard(
            provider,
            self._list_accounts(),
            protected_folders=self._protected_folders,
            parent=self,
        )
        accepted = wizard.exec() == AccountWizard.DialogCode.Accepted
        profile = wizard.profile() if accepted else None
        client = wizard.oauth_client() if accepted else None
        _discard(wizard)
        if profile is not None:
            self.account_created.emit(profile, client)

    def sign_in(
        self,
        profile: AccountProfile,
        session: AuthorizationSession,
        *,
        response_placeholder: str = "",
    ) -> AuthorizationResult:
        """Show the sign-in dialog for ``profile`` and wait until it closes."""
        dialog = SignInDialog(
            session,
            account_name=profile.display_name,
            service_name=provider_label(profile.provider),
            response_placeholder=response_placeholder,
            parent=self,
        )
        dialog.exec()
        result = dialog.result_of_sign_in
        _discard(dialog)
        return result or AuthorizationResult.failure(self.tr("Sign-in was cancelled."))

    def _create_add_account_action(self) -> QAction:
        action = QAction(self.tr("&Add Account…"), self)
        action.setShortcut(QKeySequence.StandardKey.New)
        action.triggered.connect(self.add_account)
        return action

    def set_theme(self, theme: Theme) -> None:
        """Apply ``theme`` to the application and tick it in the menu."""
        app = QApplication.instance()
        if isinstance(app, QApplication):
            apply_theme(app, theme)
        self.theme_actions[theme].setChecked(True)
        self.theme_changed.emit(theme)

    def _create_theme_actions(self) -> dict[Theme, QAction]:
        names = {
            Theme.SYSTEM: self.tr("&System"),
            Theme.LIGHT: self.tr("&Light"),
            Theme.DARK: self.tr("&Dark"),
        }
        group = QActionGroup(self)
        group.setExclusive(True)
        actions: dict[Theme, QAction] = {}
        for theme in Theme:
            action = QAction(names[theme], group)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked, t=theme: self.set_theme(t))
            actions[theme] = action
        actions[Theme.SYSTEM].setChecked(True)
        return actions

    def _create_quit_action(self) -> QAction:
        action = QAction(self.tr("&Quit"), self)
        action.setShortcut(QKeySequence.StandardKey.Quit)
        action.triggered.connect(QApplication.quit)
        return action

    def _create_about_action(self) -> QAction:
        action = QAction(self.tr("&About CloudSync GUI"), self)
        action.triggered.connect(self._show_about)
        return action

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu(self.tr("&File"))
        file_menu.addAction(self.add_account_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        view_menu = self.menuBar().addMenu(self.tr("&View"))
        theme_menu = view_menu.addMenu(self.tr("&Theme"))
        for action in self.theme_actions.values():
            theme_menu.addAction(action)

        help_menu = self.menuBar().addMenu(self.tr("&Help"))
        help_menu.addAction(self.about_action)

    def _build_navigation(self) -> None:
        entries = {
            Page.DASHBOARD: (
                self.tr("Dashboard"),
                self.tr("No cloud accounts connected yet."),
            ),
            Page.ACTIVITY: (
                self.tr("Activity"),
                self.tr("Synchronization history will appear here."),
            ),
            Page.SETTINGS: (
                self.tr("Settings"),
                self.tr("Application settings will appear here."),
            ),
        }
        for page in Page:
            title, message = entries[page]
            item = QListWidgetItem(title, self.sidebar)
            item.setSizeHint(QSize(0, SIDEBAR_ITEM_HEIGHT))
            self.pages.addWidget(PlaceholderPage(message))

        self.sidebar.setObjectName("navigationSidebar")
        self.sidebar.setFixedWidth(SIDEBAR_WIDTH)
        self.sidebar.currentRowChanged.connect(self.pages.setCurrentIndex)

        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.pages, stretch=1)
        self.setCentralWidget(container)

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            self.tr("About CloudSync GUI"),
            self.tr(
                "<b>CloudSync GUI</b> {version}<br>"
                "Sync OneDrive and Google Drive on Linux.<br>"
                "Licensed under the GPL-3.0."
            ).format(version=QApplication.applicationVersion()),
        )


def _discard(dialog: QDialog) -> None:
    """Destroy a finished dialog now.

    A dialog opened with this window as parent would otherwise stay alive,
    hidden, until the window closes: one more for every use. Detaching it
    hands ownership back to Python, which frees it as soon as the caller's
    last reference goes away.
    """
    dialog.setParent(None)
