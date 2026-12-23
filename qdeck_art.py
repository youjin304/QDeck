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
    app.artwork={k:(v,picture(v["image"])) for k,v in (theme or {}).get("layers",{}).items()}
    for w in window.findChildren(Art): w.refresh()
    window.wall = None
    if theme and theme.get("version")==2:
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
    if window.wall is None: return ""
    return """
    QFrame[card="true"] {{ border:1px solid {line}; }}
    QPushButton:hover:enabled {{ border-color:{popup_line}; }}
    QPushButton:pressed:enabled {{ background:{selection}; color:{accent}; }}
    QPushButton:disabled {{ border-color:transparent; }}
    QPushButton[side="true"]:checked {{ background:{selection}; }}
    QFrame[navSelection="true"] {{ border-radius:8px; }}
    QPushButton[primary="true"]:hover {{ background:{text}; color:{on_accent}; }}
    QToolTip {{border:1px solid {popup_line}; background:{popup_bg};}}
    """.format(**c)
