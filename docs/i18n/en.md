# QDeck

[简体中文](../../README.md) · [繁體中文](zh-TW.md) · [日本語](ja.md) · [한국어](ko.md) · [Deutsch](de.md) · [Français](fr.md) · [Español](es.md) · [Português (Brasil)](pt-BR.md) · [Italiano](it.md) · [Русский](ru.md) · [Türkçe](tr.md) · [Bahasa Indonesia](id.md) · [Tiếng Việt](vi.md) · [Polski](pl.md)

> Machine translation. Refer to the Chinese original for technical details.


Select the interface language in "Settings → Display & Text → Language". Duplicate mode shows each display’s signal refresh rate separately. Both displays share one desktop mode. To configure them independently, press Win + P and choose Extend.

The current source code version is **QDeck 5.37**。[Typography, icons and status emoticons v3](en/docs/Theme-v3.md) · [Layer Theme Creation and Compatibility Guide](en/docs/Theme-v2.md) · The version on the download page is subject to the Release mark.

**Quanta Notebook Third-Party Console · Windows x64**

View temperature and fan speed, edit fan curves, and switch performance profiles. QDeck displays graphics card and lighting options by firmware capabilities and supports exporting CSV and diagnostic reports.

[Download the latest version](https://github.com/youjin304/QDeck/releases/latest) · [Update record](https://github.com/youjin304/QDeck/releases) · [Feedback question](https://github.com/youjin304/QDeck/issues)

## first time use

1. **Installation version**run `QDeckSetup.exe`, follow the prompts to select the installation location.**Portable version**Complete decompression `portable.zip`, run the `QDeck.exe`。
2. Open "Overview → Device Details" to view the model, firmware version and identified functions. The default is read-only when started for the first time, and the fans are scheduled by the original machine.
3. If you need to take over the fan, first exit other speed adjustment tools, then go to "Fan → Fan Scheduling" and select "Follow Curve". If it cannot be enabled, check the check results on this page.

Both distributions include Python, Qt, samplers and `ec-probe`. There is no need to install an additional NBFC, specify an installation path, or pre-install the original ControlCenter. Some operations require administrator privileges.

For the installed version, you can check and install updates in "Settings → About QDeck". For the portable version, please exit the tray program and completely unzip the new version.[Troubleshooting on startup](en/docs/开机自启.md)

### Peripheral and keyboard management

1. Open "Peripherals → Keyboard Management". There may be multiple interfaces for the same keyboard, and a mouse receiver may also be included in the external candidates.
2. Click "Disable built-in keyboard", keep QDeck in the foreground, and press F8 with an external keyboard within 20 seconds. Only recognized external keyboards can pass verification. Devices that support temporary disabling will display "Restore built-in keyboard".
3. Click Restore, or unplug the newly verified keyboard or receiver. It will still monitor after retracting the tray, and will also try to restore when exiting. If the receiver is still online after the wireless keyboard is shut down, please restore it manually. Please keep the normal input when the device recognition is unclear and the system does not support disabling. If recovery is not confirmed, enable the keyboard in Device Manager or restart.
4. "Clean for 60 seconds" suspends all normal keyboard input, and the mouse can still be used. You can click "End Cleaning" to resume in advance. Some system security key combinations and hardware Fn keys may still work.

5.36.8 Added experimental filter entry for 911X built-in keyboard. It is only provided with matching hardware and a separately installed Interception environment. An external keyboard is still required for verification. The installation package does not contain drivers. see [911X Keyboard Review](en/docs/911X键盘评估.md)。

### Topic

Import the theme file in "Settings → Theme and Color Matching". To create and share themes, please use an independent [QDeck theme editor](https://github.com/youjin304/QDeckThemeEditor). See [Theme creation guide, examples and icon list](https://github.com/youjin304/QDeckThemeEditor/blob/v1.0.0/docs/README.md)。

### memory reading

In the overview, blue represents physical memory and amber represents the Windows page file. The width of the two sections is allocated according to their respective capacities, and the darker and lighter sections indicate used and remaining. The two items are calculated separately, and the page file usage is not equal to the system submission amount. Teal represents dedicated video memory. Hover over the label, reading, or color bar to see details.

### Curve reading

The blue and green lines of the overview show the latest 48 temperature samples of the CPU and GPU respectively, with the latest data on the right end. Both graphs are each scaled by temperature range. Move your mouse over the graph to view sampling time, temperature, and measured fan speed. The fan page hovers to display the target speed percentage corresponding to the temperature, and the control point value is displayed simultaneously when dragging.

By default, the background sampling process requests Windows to clean up the working set after the third sampling is completed. Sampling frequency and graphics card specifications remain unchanged, and memory pages may be reloaded as needed. If you want to turn off this behavior, please check "Preserve the working set when the sampling process is started" in "Settings → Memory Usage" and restart.

### Interface quick operation

press `Ctrl+K` Search function supports inputting "graphics card" or `xk`, press Enter to open the page. The small window is fixed at 1120 × 670 logical pixels, and will automatically shrink and retain scrolling when the working area is insufficient. press `F11` To switch to full screen, press `Esc` Return to the small window. Navigation magnification can be turned off separately in "Settings → Theme and Color Color", or interface animations can be turned off.

## What functions can I use on my computer?

QDeck reads the SKU and protocol version returned by Quanta firmware, and then combines it with the brand configuration judgment function. Different brands may use the same set of firmware, and models with the same name may have different motherboards. Please refer to the "Device Details" and actual readback results.

| Function | Support scope |
| --- | --- |
| Temperature and speed | Firmware readings are used first. System monitoring remains available when firmware capabilities cannot be confirmed. |
| Original fan speed adjustment | Recognized `0x30–0x3F` The series is enabled by protocol and control rights checks, and supports dual-fan and three-fan layouts. |
| Register speed control | Reserve independent channels for some old firmware that lacks the original speed control interface. There are corresponding files for Thor 911X and Shenzhou S8, and the control and return of the S8 still need to be verified by the actual machine. |
| Performance mode | Switchable Windows power solutions for office, gaming, and madness. Firmware linkage needs to be enabled separately and passed verification. Power consumption caps may vary between platforms. |
| Graphics card mode | Supported devices can detect available paths in "Overview → Graphics Mode". Before switching, save your work, exit the program that uses the independent display, and disconnect the external monitor. Follow the prompts to restart and retest. |
| Peripherals and lighting | Supports touchpad, built-in camera and shortcut keys. The keyboard, logo and taillights are recognized independently, and the brightness and lighting effects are only used for preview. 911X and S8 disable software light control. |

Graphics card mode detection will update the firmware status on some machines and will only be executed after manual confirmation. Machine model identification is done through offline comparison, and there is no guarantee that the hardware controls of all machines with the same mold have been verified.

## How to report a problem

- **new model**　Export the adaptation package in "Overview → Device Details" and indicate the brand, complete model and expected functions.
- **Abnormal temperature or speed**　Export CSV in "History" and indicate the time of occurrence and the performance level at that time. Readings not taken will be left blank.
- **EC timeout**　View the sampling records near the event in "Overview → EC Diagnosis → Temperature Control Playback". Export the report in "Settings → Data & Diagnostics".

You can provide feedback through "Settings → About QDeck → Contact the Author". Before submitting a public issue, please check the username and local path in the attachment.

## Technical documentation

[Platform Identification and Firmware Protocol](en/docs/固件协议.md) · [fan curve](en/docs/风扇曲线设计.md) · [Performance level](en/docs/逆向记录.md) · [Develop and build](en/docs/开发与构建.md)

QDeck is licensed under the MIT license. For third-party component licensing, see [LICENSE](../../LICENSE)。
