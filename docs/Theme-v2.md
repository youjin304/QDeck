# 图层主题制作指南

[繁體中文](i18n/zh-TW/docs/Theme-v2.md) · [English](i18n/en/docs/Theme-v2.md) · [日本語](i18n/ja/docs/Theme-v2.md) · [한국어](i18n/ko/docs/Theme-v2.md) · [Deutsch](i18n/de/docs/Theme-v2.md) · [Français](i18n/fr/docs/Theme-v2.md) · [Español](i18n/es/docs/Theme-v2.md) · [Português (Brasil)](i18n/pt-BR/docs/Theme-v2.md) · [Italiano](i18n/it/docs/Theme-v2.md) · [Русский](i18n/ru/docs/Theme-v2.md) · [Türkçe](i18n/tr/docs/Theme-v2.md) · [Bahasa Indonesia](i18n/id/docs/Theme-v2.md) · [Tiếng Việt](i18n/vi/docs/Theme-v2.md) · [Polski](i18n/pl/docs/Theme-v2.md)

[QDeck 5.37 源码](https://github.com/youjin304/QDeck) 与 [主题编辑器 1.1.0 源码](https://github.com/youjin304/QDeckThemeEditor) 共用 qdeck_theme_pack.py。下载页的旧版程序只支持 v1。

1. 在编辑器打开模板，填写名称，分别检查浅色和深色。两种模式共用一组透明素材。
2. 进入「角色与纹理」，选区域，导入透明 PNG。支持整张图或等宽三联图中的一幅。建议为每幅准备 320 × 320 像素，四周留约 5% 空白。输入最多 32 MiB、单边 4096、总计 800 万像素。
3. 调节尺寸、区域内对齐和不透明度，点完成。没有图层的区域自动收起。固定宽度区域内左右对齐效果可能相同。平铺层只调周期及透明度。通过「图标与弹窗」替换小图标，建议保留易识别的功能轮廓。
4. 将可信的 QDeck 5.37 便携版文件夹 QDeck 放到编辑器程序旁，目录内应有 QDeck.exe。点击「整页预览」，切换六个页面、检查悬停、按下及弹窗。预览以 --sim 和单独的临时配置启动，关闭后可清理临时目录 QDeckPreview-*。编辑器内的小卡展示配色与缩略图，最终布局以整页预览为准。
5. 导出 JSON，在 QDeck 设置 → 主题与配色中导入。保留原始 PNG 工程素材。要给旧版使用，移除所有图层后导出 v1。第三方插画需另行确认授权。

## 数据约定

v2 沿用 v1 的 name、light、dark、icons、style，将 version 设为整数 2 并增加 layers 对象。键限 rail、cpu、gpu、memory、fans、keyboard、history、settings、help、popup、tile，依次对应导航、三张概览卡、风扇、键盘、历史、设置、说明、消息框、背景平铺。每项必须恰含以下四个字段。

|字段|约束|
|---|---|
|image|160 × 160 RGBA8888，逐行从左上开始，无文件头，标准 Base64，不能全透明|
|size|整数 20–200，单位为逻辑像素，受控件可用空间限制|
|opacity|整数 1–100，平铺实际最多 13%|
|align|整数 0 左、1 中、2 右，平铺忽略|

v1 文件最多 256 KiB，v2 最多 2 MiB。裸像素定长校验后在内存生成 QPixmap。主题不接受脚本、外部路径或自定义 QSS。无效导入被拒绝，配置中损坏项会被跳过。无 tile 的 v2 采用点纹。动态沿用导航选中效果，静态素材不创建动画计时器。窗口系统按钮、任意布局、九宫格和逐状态贴图尚未开放。

主程序根据仓库 docs/开发与构建.md 准备依赖，执行 python -m PyInstaller qdeck_520.spec。编辑器按 README 安装 requirements.txt，执行 python -m PyInstaller QDeckThemeEditor.spec。两仓库分别运行 python -m unittest discover -s tests。
