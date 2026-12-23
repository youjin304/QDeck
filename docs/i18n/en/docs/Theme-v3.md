# Visual typography trial guide

[简体中文](../../../Theme-v3.md) · [繁體中文](../../zh-TW/docs/Theme-v3.md) · [日本語](../../ja/docs/Theme-v3.md) · [한국어](../../ko/docs/Theme-v3.md) · [Deutsch](../../de/docs/Theme-v3.md) · [Français](../../fr/docs/Theme-v3.md) · [Español](../../es/docs/Theme-v3.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v3.md) · [Italiano](../../it/docs/Theme-v3.md) · [Русский](../../ru/docs/Theme-v3.md) · [Türkçe](../../tr/docs/Theme-v3.md) · [Bahasa Indonesia](../../id/docs/Theme-v3.md) · [Tiếng Việt](../../vi/docs/Theme-v3.md) · [Polski](../../pl/docs/Theme-v3.md)

> Machine translation. Refer to the Chinese original for technical details.

Please use it together [QDeck 5.37](https://github.com/youjin304/QDeck/releases/tag/v5.37) and [Theme Editor 1.1.0](https://github.com/youjin304/QDeckThemeEditor/releases/tag/v1.1.0) Official version. Please update the earlier trial builds with the same version number manually.

1. Import a theme in the editor or start from a preset and give your creation a new name. Click "Layout and Controls".
2. Select "Performance Priority" or "Dual Column Monitoring" to quickly switch the overview layout. Drag the two monitoring cards to swap positions. Dragging to an exclusive row of device information, performance mode, or graphics card and internal screen will swap the entire row. You can also select a card and use the buttons on the right to move it.
3. "Single row" will move the selected monitoring card to the next row. Adjacent monitoring rows can be merged. Row splitting may require rolling. The width slider is only valid for side-by-side monitoring cards. The setting is a relative ratio, and the main program will retain the minimum width of the text.
4. Adjust spacing, switches, and curve control point shapes. Undo retains up to the last 30 steps. Cancel will discard all modifications in this dialog box. "Default" only resets the arrangement and width, and "Restore All" also resets the spacing and controls. Color matching and illustrations are unaffected.
5. Click Done, then click "Full Page Preview". The schematic diagram on the left is used to adjust the sequence. The actual size is subject to the independent simulation window. Check fans and settings, turn off preview, export JSON. Import it in the settings of the supporting QDeck → Theme and color matching.

## Format

Inherit [v2 layer](Theme-v2.md) and 2 MiB cap. Only upgrade to integer version 3 if there are changes to typography or control appearance. layout.rows has 4–6 non-blank rows. Device, performance, and graphics occupy one row. CPU, gpu, and memory can be combined. Each key appears once. layout.widths gives integers from 2–5 for each of the three monitor keys. The gap is 4–22 logical pixels, the switch is 0 circle, 1 rounded square, and 2 engraved lines, and the marker is 0 circle, 1 square, 2 diamond, and 3 snowflake. Reject unknown keys and missing cards. After restoring all and completing, v2 is exported with layers and v1 is exported without layers.

Currently only overview cards support typesetting. Other pages maintain their original structure. The switch and fan nodes are drawn by the main program without changing their logic. The theme package does not have any control injection, scripting, absolute coordinates or external resource loading capabilities.


## Expressions and status

Open "Layout and Controls → Status Emoticons" and first select Office, Game, Furious, Switch On or Switch Off. Click "Import Image" to select a local file, or select an existing character layer from the drop-down menu and click "Reuse Layer". After setting up one by one, click "Save emoticon → Done → Full page preview". No need to upload to the web. In small sizes, it is recommended to use large avatars with transparent backgrounds, and keep the same center in each pose.

- Performance mode supports PNG or 1–6 frame GIF, displays 24 logical pixels, has a uniform loop interval of 160 milliseconds, and does not retain the original GIF delay. It will only play when it is selected and visible and interface animation is enabled. Displays the first frame after turning off the animation.
- The switch only supports static images, displaying 14 logical pixels. State diagrams take precedence over engravings. When no picture is set, the control's own shape is used.
- Maximum 4 MiB per file, 512 on a side for GIFs and 2048 on a side for PNGs. Extra long GIFs need to be shortened in advance. The editor does not provide frame-by-frame drawing functionality.
- layout.faces uses PowerSaving, Game, HighPerformance, switch_on, switch_off as keys. Value is a non-empty frame array, switching only one frame, standard Base64 of 48 × 48 RGBA8888 pixels per frame. The main program only reads fixed-length pixels and does not decode GIFs.



## Replace icons and hidden text

Enter "Layout and Controls → Icons and Text". Select "Original icon + right decoration", "Replace original icon with character" or "Use original icon only" for CPU, GPU and memory respectively. You can check to hide the title and hover the icon to view the name. The replacement image uses the "Character and Texture" corresponding area, the icon size is limited to 24–42 logical pixels, and the opacity is minimum 50%. Fallback to built-in icons if the image is missing.

Check Show only icons in the sidebar to collapse the sidebar by default and still expand it through the menu button. The sidebar pattern can be changed in "Icons and Pop-ups". When the performance mode only displays expressions, the first frame is displayed for unselected items, and the text is retained for missing images. Alarms, temperatures, statuses, values ​​and operating instructions are retained. To set icons and text, you need to click Save Display Mode and then click Finish.

layout.headers must contain cpu, gpu, memory. 0, 1, and 2 are side-by-side, replacement, and original icons respectively, and adding 3 means hiding the title. nav_icons and mode_icons are Boolean values ​​that control the sidebar and performance button text. The old theme remains unchanged.

## Selection

Update both apps. In Layout and Controls, set the selection style for navigation, settings and segmented buttons. Fan presets share performance icons. Scheduling and custom modes have their own slots. For older builds, keep the default style and remove the new icons.

0 = Default · 1 = Fill · 2 = Outline · 3 = Pill

 `layout.highlight` · `layout.faces.fan_custom` · `layout.faces.fan_read` · `layout.faces.fan_follow`
