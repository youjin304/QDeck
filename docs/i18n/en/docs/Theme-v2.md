# Layer theme creation guide

[简体中文](../../../Theme-v2.md) · [繁體中文](../../zh-TW/docs/Theme-v2.md) · [日本語](../../ja/docs/Theme-v2.md) · [한국어](../../ko/docs/Theme-v2.md) · [Deutsch](../../de/docs/Theme-v2.md) · [Français](../../fr/docs/Theme-v2.md) · [Español](../../es/docs/Theme-v2.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v2.md) · [Italiano](../../it/docs/Theme-v2.md) · [Русский](../../ru/docs/Theme-v2.md) · [Türkçe](../../tr/docs/Theme-v2.md) · [Bahasa Indonesia](../../id/docs/Theme-v2.md) · [Tiếng Việt](../../vi/docs/Theme-v2.md) · [Polski](../../pl/docs/Theme-v2.md)

> Machine translation. Refer to the Chinese original for technical details.

[QDeck 5.37 source code](https://github.com/youjin304/QDeck) with [Theme Editor 1.1.0 source code](https://github.com/youjin304/QDeckThemeEditor) Shared qdeck_theme_pack.py. The older version of the program on the download page only supports v1.

1. Open the template in the editor, fill in the name, and check the light and dark colors respectively. Both modes share a set of transparent materials.
2. Enter "Characters and Textures", select an area, and import a transparent PNG. Supports the entire picture or one of a triptych of equal-width pictures. It is recommended to prepare each frame at 320 × 320 pixels with about 5% white space on all sides. Input up to 32 MiB, 4096 per side, 8 million pixels total.
3. Adjust the size, alignment and opacity within the area and click Done. Areas without layers are automatically collapsed. Left and right alignment within a fixed-width area may have the same effect. The tiling layer only adjusts the period and transparency. Use "Icons and Pop-ups" to replace small icons, and it is recommended to retain easily identifiable functional outlines.
4. Place the trusted QDeck 5.37 portable version folder QDeck next to the editor program. There should be QDeck.exe in the directory. Click "Full Page Preview" to switch between six pages, check hover, press and pop-up windows. Preview is started with --sim and a separate temporary configuration, which cleans the temporary directory QDeckPreview-* after closing. The small cards in the editor display color matching and thumbnails, and the final layout is subject to the full-page preview.
5. Export JSON and import in QDeck Settings → Theme and Color Matching. Keep original PNG project assets. To use an older version, export v1 after removing all layers. Third-party illustrations require separate authorization confirmation.

## Data convention

v2 inherits the name, light, dark, icons, and style of v1, sets version to an integer 2 and adds a layers object. The keys are limited to rail, cpu, gpu, memory, fans, keyboard, history, settings, help, popup, and tile, which in turn correspond to navigation, three overview cards, fans, keyboard, history, settings, description, message box, and background tile. Each item must contain exactly the following four fields.

|Field|constraint|
|---|---|
|image|160 × 160 RGBA8888, line by line starting from the upper left, no file header, standard Base64, cannot be fully transparent|
|size|Integer 20–200, unit is logical pixel, limited by the available space of the control|
|opacity|Integer 1–100, tiling actual up to 13%|
|align|Integer 0 left, 1 center, 2 right, tiling ignored|

Files can be up to 256 KiB for v1 and 2 MiB for v2. QPixmap is generated in memory after bare pixel fixed-length verification. The theme does not accept scripts, external paths, or custom QSS. Invalid imports are rejected and damaged items in the configuration are skipped. The tileless v2 uses dot patterns. The navigation selection effect is inherited dynamically, and the animation timer is not created for static materials. Window system buttons, arbitrary layouts, nine-square grid, and state-by-state maps are not yet available.

The main program prepares dependencies according to the warehouse docs/development and construction.md and executes python -m PyInstaller qdeck_520.spec. The editor installs requirements.txt according to README and executes python -m PyInstaller QDeckThemeEditor.spec. Run python -m unittest discover -s tests on the two warehouses respectively.
