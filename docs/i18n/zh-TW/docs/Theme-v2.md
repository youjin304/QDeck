# 圖層主題製作指南

[简体中文](../../../Theme-v2.md) · [English](../../en/docs/Theme-v2.md) · [日本語](../../ja/docs/Theme-v2.md) · [한국어](../../ko/docs/Theme-v2.md) · [Deutsch](../../de/docs/Theme-v2.md) · [Français](../../fr/docs/Theme-v2.md) · [Español](../../es/docs/Theme-v2.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v2.md) · [Italiano](../../it/docs/Theme-v2.md) · [Русский](../../ru/docs/Theme-v2.md) · [Türkçe](../../tr/docs/Theme-v2.md) · [Bahasa Indonesia](../../id/docs/Theme-v2.md) · [Tiếng Việt](../../vi/docs/Theme-v2.md) · [Polski](../../pl/docs/Theme-v2.md)

> 機器翻譯，請以簡體中文原文為準。

[QDeck 5.37 源碼](https://github.com/youjin304/QDeck) 與 [主題編輯器 1.1.0 源碼](https://github.com/youjin304/QDeckThemeEditor) 共用 qdeck_theme_pack.py。下載頁的舊版程序只支持 v1。

1. 在編輯器打開模板，填寫名稱，分別檢查淺色和深色。兩種模式共用一組透明素材。
2. 進入「角色與紋理」，選區域，導入透明 PNG。支持整張圖或等寬三聯圖中的一幅。建議爲每幅準備 320 × 320 像素，四周留約 5% 空白。輸入最多 32 MiB、單邊 4096、總計 800 萬像素。
3. 調節尺寸、區域內對齊和不透明度，點完成。沒有圖層的區域自動收起。固定寬度區域內左右對齊效果可能相同。平鋪層只調週期及透明度。通過「圖標與彈窗」替換小圖標，建議保留易識別的功能輪廓。
4. 將可信的 QDeck 5.37 便攜版文件夾 QDeck 放到編輯器程序旁，目錄內應有 QDeck.exe。點擊「整頁預覽」，切換六個頁面、檢查懸停、按下及彈窗。預覽以 --sim 和單獨的臨時配置啓動，關閉後可清理臨時目錄 QDeckPreview-*。編輯器內的小卡展示配色與縮略圖，最終佈局以整頁預覽爲準。
5. 導出 JSON，在 QDeck 設置 → 主題與配色中導入。保留原始 PNG 工程素材。要給舊版使用，移除所有圖層後導出 v1。第三方插畫需另行確認授權。

## 數據約定

v2 沿用 v1 的 name、light、dark、icons、style，將 version 設爲整數 2 並增加 layers 對象。鍵限 rail、cpu、gpu、memory、fans、keyboard、history、settings、help、popup、tile，依次對應導航、三張概覽卡、風扇、鍵盤、歷史、設置、說明、消息框、背景平鋪。每項必須恰含以下四個字段。

|字段|約束|
|---|---|
|image|160 × 160 RGBA8888，逐行從左上開始，無文件頭，標準 Base64，不能全透明|
|size|整數 20–200，單位爲邏輯像素，受控件可用空間限制|
|opacity|整數 1–100，平鋪實際最多 13%|
|align|整數 0 左、1 中、2 右，平鋪忽略|

v1 文件最多 256 KiB，v2 最多 2 MiB。裸像素定長校驗後在內存生成 QPixmap。主題不接受腳本、外部路徑或自定義 QSS。無效導入被拒絕，配置中損壞項會被跳過。無 tile 的 v2 採用點紋。動態沿用導航選中效果，靜態素材不創建動畫計時器。窗口系統按鈕、任意佈局、九宮格和逐狀態貼圖尚未開放。

主程序根據倉庫 docs/開發與構建.md 準備依賴，執行 python -m PyInstaller qdeck_520.spec。編輯器按 README 安裝 requirements.txt，執行 python -m PyInstaller QDeckThemeEditor.spec。兩倉庫分別運行 python -m unittest discover -s tests。
