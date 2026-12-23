# QDeck

[简体中文](../../README.md) · [繁體中文](zh-TW.md) · [English](en.md) · [日本語](ja.md) · [한국어](ko.md) · [Deutsch](de.md) · [Español](es.md) · [Português (Brasil)](pt-BR.md) · [Italiano](it.md) · [Русский](ru.md) · [Türkçe](tr.md) · [Bahasa Indonesia](id.md) · [Tiếng Việt](vi.md) · [Polski](pl.md)

> Traduction automatique. Consultez l’original chinois.


Sélectionnez la langue de l'interface dans "Paramètres → Affichage et texte → Langue". Lors de la copie d'un affichage, la liste affichera respectivement le taux de rafraîchissement du signal, la résolution du bureau et le partage des paramètres de taux de rafraîchissement de chaque écran. Pour ajuster individuellement, sélectionnez l'extension avec Win + P.

La version actuelle du code source est **QDeck 5.37**。[Typographie, icônes et émoticônes de statut v3](fr/docs/Theme-v3.md) · [Guide de création et de compatibilité de thèmes de calques](fr/docs/Theme-v2.md) · La version sur la page de téléchargement est soumise à la marque Release.

**Console tierce pour ordinateur portable Quanta · Windows x64**

Affichez la température et la vitesse du ventilateur, modifiez les courbes du ventilateur et changez de vitesse. QDeck affiche les options de carte graphique et d'éclairage par capacités du micrologiciel et prend en charge l'exportation de rapports CSV et de diagnostic.

[Téléchargez la dernière version](https://github.com/youjin304/QDeck/releases/latest) · [Mettre à jour l'enregistrement](https://github.com/youjin304/QDeck/releases) · [Question de commentaires](https://github.com/youjin304/QDeck/issues)

## première utilisation

1. **Version d'installation**courir `QDeckSetup.exe`, suivez les invites pour sélectionner l'emplacement d'installation.**Version portable**Décompression complète `portable.zip`, exécutez le `QDeck.exe`。
2. Ouvrez « Présentation → Détails de l'appareil » pour afficher le modèle, la version du micrologiciel et les fonctions identifiées. La valeur par défaut est en lecture seule lors du premier démarrage et les ventilateurs sont programmés par la machine d'origine.
3. Si vous devez reprendre le ventilateur, quittez d'abord les autres outils de réglage de la vitesse, puis allez dans « Fan → Fan Scheduling » et sélectionnez « Suivre la courbe ». S'il ne peut pas être activé, vérifiez les résultats de la vérification sur cette page.

Les deux distributions incluent Python, Qt, des échantillonneurs et `ec-probe`. Il n'est pas nécessaire d'installer un NBFC supplémentaire, de spécifier un chemin d'installation ou de préinstaller le ControlCenter d'origine. Certaines opérations nécessitent des privilèges d'administrateur.

Pour la version installée, vous pouvez vérifier et installer les mises à jour dans « Paramètres → À propos de QDeck ». Pour la version portable, veuillez quitter le programme de la barre d'état et décompresser complètement la nouvelle version.[Dépannage au démarrage](fr/docs/开机自启.md)

### Gestion des périphériques et claviers

1. Ouvrez "Périphériques → Gestion du clavier". Il peut y avoir plusieurs interfaces pour le même clavier, et un récepteur de souris peut également être inclus parmi les candidats externes.
2. Cliquez sur "Désactiver le clavier intégré", laissez QDeck au premier plan et appuyez sur F8 avec un clavier externe dans les 20 secondes. Seuls les claviers externes reconnus peuvent réussir la vérification. Les appareils prenant en charge la désactivation temporaire afficheront « Restaurer le clavier intégré ».
3. Cliquez sur Restaurer ou débranchez le clavier ou le récepteur nouvellement vérifié. Il surveillera toujours après avoir rétracté le plateau et tentera également de restaurer en quittant. Si le récepteur est toujours en ligne après l'arrêt du clavier sans fil, veuillez le restaurer manuellement. Veuillez conserver la saisie normale lorsque la reconnaissance de l'appareil n'est pas claire et que le système ne prend pas en charge la désactivation. Si la récupération n'est pas confirmée, activez le clavier dans le Gestionnaire de périphériques ou redémarrez.
4. « Nettoyer pendant 60 secondes » suspend toutes les saisies normales au clavier et la souris peut toujours être utilisée. Vous pouvez cliquer sur « Fin du nettoyage » pour reprendre à l'avance. Certaines combinaisons de touches de sécurité du système et touches Fn matérielles peuvent toujours fonctionner.

5.36.8 Ajout d'une entrée de filtre expérimental pour le clavier intégré 911X. Il est uniquement fourni avec le matériel correspondant et un environnement d'interception installé séparément. Un clavier externe est toujours requis pour la vérification. Le package d'installation ne contient pas de pilotes. voir [Examen du clavier 911X](fr/docs/911X键盘评估.md)。

### Sujet

Importez le fichier de thème dans "Paramètres → Thème et correspondance des couleurs". Pour créer et partager des thèmes, veuillez utiliser un service indépendant [Éditeur de thème QDeck](https://github.com/youjin304/QDeckThemeEditor). Voir [Guide de création de thème, exemples et liste d'icônes](https://github.com/youjin304/QDeckThemeEditor/blob/v1.0.0/docs/README.md)。

### lecture de la mémoire

Le bleu dans la présentation représente la mémoire physique et l'ambre représente le fichier d'échange Windows. La largeur des deux sections est attribuée en fonction de leurs capacités respectives, et les sections les plus sombres et les plus claires indiquent celles utilisées et restantes. Les deux éléments sont calculés séparément et l'utilisation du fichier d'échange n'est pas égale au montant de la soumission du système. Sarcelle représente la mémoire vidéo dédiée. Passez la souris sur l'étiquette, la lecture ou la barre de couleurs pour voir les détails.

### Lecture de courbe

Les lignes bleues et vertes de l'aperçu montrent respectivement les 48 derniers échantillons de température du CPU et du GPU, avec les dernières données à l'extrémité droite. Les deux graphiques sont chacun mis à l’échelle par plage de température. Déplacez votre souris sur le graphique pour afficher la durée d'échantillonnage, la température et la vitesse du ventilateur mesurée. La page du ventilateur survole pour afficher le pourcentage de vitesse cible correspondant à la température, et la valeur du point de contrôle est affichée simultanément lors du glissement.

Par défaut, le processus d'échantillonnage en arrière-plan demande à Windows de nettoyer l'ensemble de travail une fois le troisième échantillonnage terminé. La fréquence d'échantillonnage et les spécifications de la carte graphique restent inchangées et les pages mémoire peuvent être rechargées si nécessaire. Si vous souhaitez désactiver ce comportement, veuillez cocher « Préserver l'ensemble de travail lorsque le processus d'échantillonnage est démarré » dans « Paramètres → Utilisation de la mémoire » et redémarrer.

### Fonctionnement rapide de l'interface

appuyez sur `Ctrl+K` La fonction de recherche prend en charge la saisie de « carte graphique » ou `xk`, appuyez sur Entrée pour ouvrir la page. La petite fenêtre est fixée à 1120 × 670 pixels logiques, et rétrécira automatiquement et conservera le défilement lorsque la zone de travail est insuffisante. appuyez sur `F11` Pour passer en plein écran, appuyez sur `Esc` Revenez à la petite fenêtre. L'agrandissement de la navigation peut être désactivé séparément dans "Paramètres → Thème et Couleur Couleur", ou les animations de l'interface peuvent être désactivées.

## Quelles fonctions puis-je utiliser sur mon ordinateur ?

QDeck lit le SKU et la version du protocole renvoyés par le micrologiciel Quanta, puis les combine avec la fonction de jugement de configuration de la marque. Différentes marques peuvent utiliser le même ensemble de micrologiciels et les modèles portant le même nom peuvent avoir des cartes mères différentes. Veuillez vous référer aux « Détails de l'appareil » et aux résultats de relecture réels.

| Fonction | Portée du support |
| --- | --- |
| Température et vitesse | Les lectures du micrologiciel sont utilisées en premier. La surveillance du système reste disponible lorsque les capacités du micrologiciel ne peuvent pas être confirmées. |
| Réglage original de la vitesse du ventilateur | Reconnu `0x30–0x3F` La série est activée par des vérifications de protocoles et de droits de contrôle, et prend en charge les configurations à deux et trois ventilateurs. |
| Enregistrer le contrôle de vitesse | Réservez des canaux indépendants pour certains anciens firmware dépourvus de l'interface de contrôle de vitesse d'origine. Il existe des fichiers correspondants pour Thor 911X et Shenzhou S8, et le contrôle et le retour du S8 doivent encore être vérifiés par la machine réelle. |
| Mode performances | Solutions d'alimentation Windows commutables pour le bureau, les jeux et la folie. La liaison du micrologiciel doit être activée séparément et avec succès la vérification. Les plafonds de consommation d’énergie peuvent varier selon les plates-formes. |
| Mode carte graphique | Les appareils pris en charge peuvent détecter les chemins disponibles dans « Présentation → Mode graphique ». Avant de changer, enregistrez votre travail, quittez le programme qui utilise l'affichage indépendant et déconnectez le moniteur externe. Suivez les invites pour redémarrer et retester. |
| Périphériques et éclairage | Prend en charge le pavé tactile, l'appareil photo intégré et les touches de raccourci. Le clavier, le logo et les feux arrière sont reconnus indépendamment, et la luminosité et les effets d'éclairage ne sont utilisés qu'à des fins de prévisualisation. 911X et S8 désactivent le contrôle logiciel de l’éclairage. |

La détection du mode de la carte graphique mettra à jour l'état du micrologiciel sur certaines machines et ne sera exécutée qu'après confirmation manuelle. L'identification du modèle de machine s'effectue par comparaison hors ligne, et rien ne garantit que les contrôles matériels de toutes les machines dotées du même moule ont été vérifiés.

## Comment signaler un problème

- **nouveau modèle**　Exportez le package d'adaptation dans « Aperçu → Détails de l'appareil » et indiquez la marque, le modèle complet et les fonctions attendues.
- **Température ou vitesse anormale**　Exportez CSV dans « Historique » et indiquez l’heure de l’occurrence et le niveau de performance à ce moment-là. Les lectures non prises seront laissées vides.
- **Délai d'expiration CE**　Consultez les enregistrements d'échantillonnage à proximité de l'événement dans « Présentation → Diagnostic EC → Lecture du contrôle de la température ». Exportez le rapport dans "Paramètres → Données & Diagnostics".

Vous pouvez fournir des commentaires via « Paramètres → À propos de QDeck → Contacter l'auteur ». Avant de soumettre un problème public, veuillez vérifier le nom d'utilisateur et le chemin local dans la pièce jointe.

## Documentation technique

[Identification de la plate-forme et protocole du micrologiciel](fr/docs/固件协议.md) · [courbe du ventilateur](fr/docs/风扇曲线设计.md) · [Niveau de performance](fr/docs/逆向记录.md) · [Développer et construire](fr/docs/开发与构建.md)

QDeck est sous licence MIT. Pour les licences de composants tiers, voir [LICENSE](../../LICENSE)。
