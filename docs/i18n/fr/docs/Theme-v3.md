# Guide d'essai de typographie visuelle

[简体中文](../../../Theme-v3.md) · [繁體中文](../../zh-TW/docs/Theme-v3.md) · [English](../../en/docs/Theme-v3.md) · [日本語](../../ja/docs/Theme-v3.md) · [한국어](../../ko/docs/Theme-v3.md) · [Deutsch](../../de/docs/Theme-v3.md) · [Español](../../es/docs/Theme-v3.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v3.md) · [Italiano](../../it/docs/Theme-v3.md) · [Русский](../../ru/docs/Theme-v3.md) · [Türkçe](../../tr/docs/Theme-v3.md) · [Bahasa Indonesia](../../id/docs/Theme-v3.md) · [Tiếng Việt](../../vi/docs/Theme-v3.md) · [Polski](../../pl/docs/Theme-v3.md)

> Traduction automatique. Consultez l’original chinois.

Veuillez l'utiliser ensemble [QDeck 5.37](https://github.com/youjin304/QDeck/releases/tag/v5.37) et [Éditeur de thème 1.1.0](https://github.com/youjin304/QDeckThemeEditor/releases/tag/v1.1.0) Version officielle. Veuillez mettre à jour manuellement les versions d'essai précédentes avec le même numéro de version.

1. Importez un thème dans l'éditeur ou partez d'un préréglage et donnez un nouveau nom à votre création. Cliquez sur "Composition et contrôles".
2. Sélectionnez « Priorité aux performances » ou « Surveillance à deux colonnes » pour changer rapidement de présentation. Faites glisser les deux cartes de surveillance pour échanger leurs positions. Faire glisser vers une ligne exclusive d'informations sur l'appareil, le mode de performance ou la carte graphique et l'écran interne permutera la ligne entière. Vous pouvez également sélectionner une carte et utiliser les boutons de droite pour la déplacer.
3. "Une seule ligne" déplacera la carte de surveillance sélectionnée vers la ligne suivante. Les lignes de surveillance adjacentes peuvent être fusionnées. Le fractionnement des lignes peut nécessiter un roulement. Le curseur de largeur n'est valable que pour les cartes de surveillance côte à côte. Le paramètre est un rapport relatif et le programme principal conservera la largeur minimale du texte.
4. Ajustez l’espacement, les commutateurs et les formes des points de contrôle des courbes. L'annulation conserve jusqu'aux 30 dernières étapes. Annuler annulera toutes les modifications dans cette boîte de dialogue. "Par défaut" réinitialise uniquement la disposition et la largeur, et "Restaurer tout" réinitialise également l'espacement et les commandes. La correspondance des couleurs et les illustrations ne sont pas affectées.
5. Cliquez sur Terminé, puis cliquez sur « Aperçu pleine page ». Le diagramme schématique de gauche est utilisé pour ajuster la séquence. La taille réelle est soumise à la fenêtre de simulation indépendante. Vérifiez les ventilateurs et les paramètres, désactivez l'aperçu, exportez JSON. Importez-le dans les paramètres du QDeck pris en charge → Thème et correspondance des couleurs.

## Formater

Hériter [couche v2](Theme-v2.md) et plafond de 2 Mio. Effectuez une mise à niveau vers la version 3 entière uniquement en cas de modifications de la typographie ou de l'apparence du contrôle. layout.rows comporte 4 à 6 lignes non vides. L'appareil, les performances et les graphiques occupent une seule ligne. Le CPU, le GPU et la mémoire peuvent être combinés. Chaque clé apparaît une fois. layout.widths donne des entiers de 2 à 5 pour chacune des trois touches du moniteur. L'écart est de 4 à 22 pixels logiques, le commutateur est de 0 cercle, 1 carré arrondi et 2 lignes gravées, et le marqueur est de 0 cercle, 1 carré, 2 losanges et 3 flocons de neige. Rejetez les clés inconnues et les cartes manquantes. Après avoir tout restauré et terminé, la v2 est exportée avec des couches et la v1 est exportée sans couches.

Actuellement, seules les cartes de présentation prennent en charge la composition. Les autres pages conservent leur structure d'origine. Les nœuds de commutation et de ventilateur sont dessinés par le programme principal sans changer leur logique. Le package de thème n'a aucune capacité d'injection de contrôle, de script, de coordonnées absolues ou de chargement de ressources externes.


## Expressions et statut

Ouvrez « Composition et contrôles → Émoticônes d'état » et sélectionnez d'abord Office, Game, Furious, Switch On ou Switch Off. Cliquez sur « Importer une image » pour sélectionner un fichier local, ou sélectionnez un calque de caractères existant dans le menu déroulant et cliquez sur « Réutiliser le calque ». Après avoir configuré un par un, cliquez sur "Enregistrer l'émoticône → Terminé → Aperçu pleine page". Pas besoin de télécharger sur le Web. En petites tailles, il est recommandé d’utiliser des avatars de grande taille avec des fonds transparents, et de conserver le même centre dans chaque pose.

- Le mode Performance prend en charge le format PNG ou GIF de 1 à 6 images, affiche 24 pixels logiques, a un intervalle de boucle uniforme de 160 millisecondes et ne conserve pas le délai GIF d'origine. Il ne sera lu que lorsqu'il sera sélectionné et visible et que l'animation de l'interface sera activée. Affiche la première image après avoir désactivé l'animation.
- Le commutateur ne prend en charge que les images statiques, affichant 14 pixels logiques. Les diagrammes d’états ont priorité sur les gravures. Lorsqu’aucune image n’est définie, la forme propre du contrôle est utilisée.
- Maximum 4 Mio par fichier, 512 d'un côté pour les GIF et 2048 d'un côté pour les PNG. Les GIF extra longs doivent être raccourcis à l’avance. L'éditeur ne fournit pas de fonctionnalité de dessin image par image.
- layout.faces utilise PowerSaving, Game, HighPerformance, switch_on, switch_off comme clés. La valeur est un tableau d'images non vide, ne commutant qu'une seule image, Base64 standard de 48 × 48 RGBA8888 pixels par image. Le programme principal ne lit que les pixels de longueur fixe et ne décode pas les GIF.



## Remplacer les icônes et le texte masqué

Entrez "Composition et contrôles → Icônes et texte". Sélectionnez "Icône d'origine + décoration à droite", "Remplacer l'icône d'origine par le caractère" ou "Utiliser l'icône d'origine uniquement" pour le CPU, le GPU et la mémoire respectivement. Vous pouvez cocher pour masquer le titre et survoler l'icône pour afficher le nom. L'image de remplacement utilise la zone correspondante « Caractère et texture », la taille de l'icône est limitée à 24 à 42 pixels logiques et l'opacité est d'au moins 50 %. Revenir aux icônes intégrées si l'image est manquante.

Cochez Afficher uniquement les icônes dans la barre latérale pour réduire la barre latérale par défaut tout en la développant via le bouton de menu. Le modèle de la barre latérale peut être modifié dans « Icônes et fenêtres contextuelles ». Lorsque le mode performance affiche uniquement les expressions, la première image est affichée pour les éléments non sélectionnés et le texte est conservé pour les images manquantes. Les alarmes, températures, états, valeurs et instructions de fonctionnement sont conservés. Pour définir des icônes et du texte, vous devez cliquer sur Enregistrer le mode d'affichage, puis sur Terminer.

layout.headers doit contenir le processeur, le GPU et la mémoire. 0, 1 et 2 sont respectivement des icônes côte à côte, de remplacement et originales, et l'ajout de 3 signifie masquer le titre. nav_icons et mode_icons sont des valeurs booléennes qui contrôlent le texte de la barre latérale et du bouton de performances. L'ancien thème reste inchangé.

## Sélection

Mettez à jour les deux applications. Dans la mise en page, réglez la sélection pour la navigation, les paramètres et les boutons segmentés. Les profils de ventilation reprennent les icônes de performance. Pour les anciennes versions, gardez le style par défaut et retirez les nouvelles icônes.

0 = Défaut · 1 = Fond · 2 = Contour · 3 = Pilule

 `layout.highlight` · `layout.faces.fan_custom` · `layout.faces.fan_read` · `layout.faces.fan_follow`
