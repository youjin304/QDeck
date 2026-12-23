# Guide de création de thème de calque

[简体中文](../../../Theme-v2.md) · [繁體中文](../../zh-TW/docs/Theme-v2.md) · [English](../../en/docs/Theme-v2.md) · [日本語](../../ja/docs/Theme-v2.md) · [한국어](../../ko/docs/Theme-v2.md) · [Deutsch](../../de/docs/Theme-v2.md) · [Español](../../es/docs/Theme-v2.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v2.md) · [Italiano](../../it/docs/Theme-v2.md) · [Русский](../../ru/docs/Theme-v2.md) · [Türkçe](../../tr/docs/Theme-v2.md) · [Bahasa Indonesia](../../id/docs/Theme-v2.md) · [Tiếng Việt](../../vi/docs/Theme-v2.md) · [Polski](../../pl/docs/Theme-v2.md)

> Traduction automatique. Consultez l’original chinois.

[Code source de QDeck 5.37](https://github.com/youjin304/QDeck) avec [Code source de l'éditeur de thème 1.1.0](https://github.com/youjin304/QDeckThemeEditor) Qdeck_theme_pack.py partagé. L'ancienne version du programme sur la page de téléchargement ne prend en charge que la v1.

1. Ouvrez le modèle dans l'éditeur, remplissez le nom et vérifiez respectivement les couleurs claires et foncées. Les deux modes partagent un ensemble de matériaux transparents.
2. Entrez "Personnages et textures", sélectionnez une zone et importez un PNG transparent. Prend en charge l’image entière ou l’une d’un triptyque d’images de largeur égale. Il est recommandé de préparer chaque image à 320 × 320 pixels avec environ 5 % d'espace blanc de tous les côtés. Entrez jusqu'à 32 Mio, 4 096 par côté, 8 millions de pixels au total.
3. Ajustez la taille, l'alignement et l'opacité dans la zone et cliquez sur Terminé. Les zones sans calques sont automatiquement réduites. L'alignement à gauche et à droite dans une zone de largeur fixe peut avoir le même effet. La couche de carrelage ajuste uniquement la période et la transparence. Utilisez « Icônes et pop-ups » pour remplacer les petites icônes, et il est recommandé de conserver les contours fonctionnels facilement identifiables.
4. Placez le dossier de confiance de la version portable QDeck 5.37, QDeck, à côté du programme éditeur. Il devrait y avoir QDeck.exe dans le répertoire. Cliquez sur « Aperçu pleine page » pour basculer entre six pages, vérifiez le survol, appuyez sur et les fenêtres contextuelles. L'aperçu est démarré avec --sim et une configuration temporaire distincte, qui nettoie le répertoire temporaire QDeckPreview-* après la fermeture. Les petites cartes de l'éditeur affichent la correspondance des couleurs et des vignettes, et la mise en page finale est soumise à l'aperçu pleine page.
5. Exportez JSON et importez dans Paramètres QDeck → Correspondance des thèmes et des couleurs. Conservez les actifs originaux du projet PNG. Pour utiliser une ancienne version, exportez la v1 après avoir supprimé toutes les couches. Les illustrations tierces nécessitent une confirmation d’autorisation distincte.

## Convention de données

La v2 hérite du nom, de la lumière, de l'obscurité, des icônes et du style de la v1, définit la version sur un entier 2 et ajoute un objet calque. Les touches sont limitées au rail, au processeur, au GPU, à la mémoire, aux ventilateurs, au clavier, à l'historique, aux paramètres, à l'aide, à la fenêtre contextuelle et à la vignette, qui correspondent à leur tour à la navigation, aux trois cartes de présentation, aux ventilateurs, au clavier, à l'historique, aux paramètres, à la description, à la boîte de message et à la vignette d'arrière-plan. Chaque élément doit contenir exactement les quatre champs suivants.

|Champ|contrainte|
|---|---|
|image|160 × 160 RGBA8888, ligne par ligne en partant du coin supérieur gauche, pas d'en-tête de fichier, standard Base64, ne peut pas être entièrement transparent|
|size|Entier 20-200, l'unité est un pixel logique, limité par l'espace disponible du contrôle|
|opacity|Nombre entier de 1 à 100, mosaïque réelle jusqu'à 13 %|
|align|Entier 0 à gauche, 1 au centre, 2 à droite, carrelage ignoré|

Les fichiers peuvent peser jusqu'à 256 Ko pour la v1 et 2 Mo pour la v2. QPixmap est généré en mémoire après vérification de la longueur fixe des pixels nus. Le thème n'accepte pas les scripts, les chemins externes ou les QSS personnalisés. Les importations non valides sont rejetées et les éléments endommagés de la configuration sont ignorés. Le v2 sans tuile utilise des motifs de points. L'effet de sélection de navigation est hérité de manière dynamique et le minuteur d'animation n'est pas créé pour les matériaux statiques. Les boutons du système de fenêtre, les dispositions arbitraires, la grille à neuf carrés et les cartes état par état ne sont pas encore disponibles.

Le programme principal prépare les dépendances selon l'entrepôt docs/development et construction.md et exécute python -m PyInstaller qdeck_520.spec. L'éditeur installe exigences.txt selon README et exécute python -m PyInstaller QDeckThemeEditor.spec. Exécutez les tests python -m unittest discover -s sur les deux entrepôts respectivement.
