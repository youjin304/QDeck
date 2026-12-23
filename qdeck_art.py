from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainter, QPixmap, QBrush, QColor, QPalette
from PySide6.QtWidgets import QApplication, QWidget, QSizePolicy
from qdeck_theme_pack import picture


class Art(QWidget):
    def __init__(self, key, limit=64, stretch=False):
        super().__init__()
        self.key, self.limit, self.stretch = key, limit, stretch
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.refresh()

    def refresh(self):
        entry = getattr(QApplication.instance(), 'artwork', {}).get(self.key)
        spec = getattr(QApplication.instance(), "dashboard", {})
        if spec.get("headers", {}).get(self.key, 0) % 3:
            entry = None
        self.entry=entry
        if not entry: self.hide()
        if entry:
            self.size = min(self.limit, entry[0]['size'])
            if self.stretch:
                self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Ignored)
                self.setMinimumHeight(0)
            else:
                self.setFixedHeight(self.size)
                self.setMaximumWidth(self.size)
                self.setMinimumWidth(0)
                self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            if self.parent(): self.show()
        self.update()

    def sizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(self.size,self.size) if self.entry else QSize(0,0)

    def paintEvent(self,event):
        if not self.entry:return
        item, pix=self.entry
        size=min(self.size,self.width(),self.height())
        if size<24:return
        x=(self.width()-size)*item["align"]/2
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.setOpacity(item["opacity"]/100)
            p.drawPixmap(QRectF(x,(self.height()-size)/2,size,size),pix,QRectF(pix.rect()))


def install(window,theme):
    app=QApplication.instance()
    from qdeck_theme_pack import default_layout
    app.imported_theme = theme is not None
    app.dashboard = (theme or {}).get("layout") or default_layout()
    from qdeck_theme_pack import decode_icon
    app.state_icons = {key: [decode_icon(frame) for frame in frames]
                       for key, frames in app.dashboard["faces"].items()}
    from qdeck_widgets import PerformanceButton
    for choice in window.findChildren(PerformanceButton):
        choice.refresh_face()
    if hasattr(window, "dashboard_box"):
        arrange(window)
    app.artwork={k:(v,picture(v["image"])) for k,v in (theme or {}).get("layers",{}).items()}
    for w in window.findChildren(Art): w.refresh()
    for w in getattr(window, "metric_headers", []):
        w.refresh_header()
    if hasattr(window, "rail"):
        set_rail(window)
    window.wall = None
    if theme and theme.get("version") in (2, 3):
        item,pix=app.artwork.get("tile",(None,None))
        n=item["size"] if item else 44
        tile=QPixmap(n,n)
        tile.fill(Qt.GlobalColor.transparent)
        with QPainter(tile) as painter:
            painter.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform|QPainter.RenderHint.Antialiasing)
            if item:
                painter.setOpacity(min(.13,item["opacity"]/100))
                painter.drawPixmap(tile.rect(),pix)
            else:
                color=QColor(window.theme_colors["accent"])
                color.setAlpha(35)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                for x in (8,30):
                    painter.drawEllipse(QRectF(x,x,2.4,2.4))
        window.wall=tile
    window.update()


def extra_style(window):
    c=window.theme_colors
    from qdeck_theme_pack import highlight_style
    spec = QApplication.instance().dashboard
    variant = spec.get("highlight", 0)
    skin = ""
    if QApplication.instance().imported_theme:
        for prop, radius in (("navSelection", 14), ("sectionSelection", 8), ("railSelection", 8)):
            skin += f'QFrame[{prop}="true"] {{' + highlight_style(c, variant, radius) + '}\n'
        skin += 'QPushButton[side="true"]:checked { background:transparent; border-color:transparent; }'
        skin += 'QPushButton[side="true"]:checked:hover, QPushButton[segment="true"]:checked:hover { background:transparent; border-color:transparent; }'
        skin += 'QPushButton[side="true"]:checked:focus { background:transparent; border-color:transparent; }'
        skin += 'QPushButton[segment="true"]:checked:focus { background:transparent; border-color:transparent; }'
    if window.wall is None:
        return skin
    return """
    QFrame[card="true"] {{ border:1px solid {line}; }}
    QPushButton:hover:enabled {{ border-color:{popup_line}; }}
    QPushButton:pressed:enabled {{ background:{selection}; color:{accent}; }}
    QPushButton:disabled {{ border-color:transparent; }}

    QPushButton[primary="true"]:hover {{ background:{text}; color:{on_accent}; }}
    QToolTip {{border:1px solid {popup_line}; background:{popup_bg};}}
    """.format(**c) + skin


def arrange(window):
    from PySide6.QtWidgets import QHBoxLayout
    from qdeck_theme_pack import METRICS
    spec = QApplication.instance().dashboard
    box = window.dashboard_box
    while box.count():
        row = box.takeAt(0).layout()
        while row.count():
            row.takeAt(0)
        row.deleteLater()
    box.setSpacing(spec["gap"])
    for keys in spec["rows"]:
        row = QHBoxLayout()
        row.setSpacing(spec["gap"])
        for key in keys:
            row.addWidget(window.dashboard_cards[key], spec["widths"].get(key, 1))
        box.addLayout(row, int(keys[0] in METRICS))


def set_rail(window):
    narrow = QApplication.instance().dashboard["nav_icons"] or window.rail_collapsed
    window.rail.setFixedWidth(56 if narrow else 152)
    for tab in window.nav.buttons():
        tab.setAccessibleName(tab.text())
        tab.setToolTip(tab.text() if narrow else "")
