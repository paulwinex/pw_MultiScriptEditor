from multi_script_editor.icons import icons
from multi_script_editor.docs.constants import TESTED_TEXT
from multi_script_editor.vendor.Qt.QtCore import QSize, Qt
from multi_script_editor.vendor.Qt.QtGui import QFont, QIcon, QPixmap
from multi_script_editor.vendor.Qt.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpacerItem,
    QTextBrowser,
    QVBoxLayout,
)


class aboutClass(QDialog):
    def __init__(self, parent):
        super(aboutClass, self).__init__(parent)
        self._build_ui()
        if hasattr(parent, 'theme_font'):
            self.setStyleSheet(
                parent.styleSheet()
                + "\n* { font-family: '%s'; }" % parent.theme_font.family()
            )
        self.title_lb.setText(
            self.title_lb.text()
            + str("\n".join(d.strip() for d in parent.ver.split("·")))
        )
        self.text_link_lb.setText(text)
        self.icon_lb.setPixmap(
            QPixmap(icons['pw']).scaled(
                60, 60, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
        )
        self.donate_btn.setMinimumHeight(35)
        self.donate_btn.setIconSize(QSize(24, 24))
        self.donate_btn.setIcon(QIcon(icons['donate']))
        self.donate_btn.setStatusTip("Support the development of Multi Script Editor")
        self.donate_btn.setToolTip(self.donate_btn.statusTip())
        self.donate_btn.clicked.connect(lambda: parent.openLink('donate'))
        self.textBrowser.setPlainText(TESTED_TEXT)

    def _build_ui(self):
        self.setObjectName("Dialog")
        self.setWindowTitle("About Multi Script Editor")
        self.resize(465, 680)

        self.verticalLayout = QVBoxLayout(self)
        self.verticalLayout.setObjectName("verticalLayout")

        self.horizontalLayout = QHBoxLayout()
        self.horizontalLayout.setContentsMargins(-1, 20, -1, 20)
        self.horizontalLayout.setObjectName("horizontalLayout")
        self.horizontalLayout.addItem(
            QSpacerItem(40, 20, QSizePolicy.Expanding, QSizePolicy.Minimum)
        )

        title_font = QFont()
        title_font.setPointSize(20)

        self.icon_lb = QLabel(self)
        self.icon_lb.setFont(title_font)
        self.icon_lb.setObjectName("icon_lb")
        self.horizontalLayout.addWidget(self.icon_lb)

        self.title_lb = QLabel("Multi Script Editor v", self)
        self.title_lb.setFont(title_font)
        self.title_lb.setObjectName("title_lb")
        self.horizontalLayout.addWidget(self.title_lb)

        self.horizontalLayout.addItem(
            QSpacerItem(40, 20, QSizePolicy.Expanding, QSizePolicy.Minimum)
        )
        self.verticalLayout.addLayout(self.horizontalLayout)

        self.text_link_lb = QLabel(self)
        self.text_link_lb.setObjectName("text_link_lb")
        self.verticalLayout.addWidget(self.text_link_lb)

        self.textBrowser = QTextBrowser(self)
        self.textBrowser.setObjectName("textBrowser")
        self.verticalLayout.addWidget(self.textBrowser)

        self.horizontalLayout_2 = QHBoxLayout()
        self.horizontalLayout_2.setObjectName("horizontalLayout_2")
        self.donate_btn = QPushButton("Donate", self)
        self.donate_btn.setObjectName("donate_btn")
        self.horizontalLayout_2.addWidget(self.donate_btn)
        self.donate_btn.hide()
        self.verticalLayout.addLayout(self.horizontalLayout_2)
        self.verticalLayout.setStretch(2, 1)


text = '''Paul Winex 2018
Any question or bug report: paulwinex@gmail.com

Carlos Rico Adega 2026 (Python 3, PySide2/6)
Any question or bug report: carlos.rico.3d@gmail.com
'''
