# PC Display temporaire sur Mac Apple Silicon

Expérimental. Essai sur table uniquement, aucun drone en vol. L’écran d’attente et le bouton Retour ont été testés sur Goggles 3 sous Linux. Le bureau et un jeu ont été affichés sur Goggles 3 avec une build du fork sous macOS 15.6.1 ARM64. Le profil de départ est H.264 logiciel à 30 i/s. La fluidité à 60 i/s et le défilement dans Terminal restent à valider.

## Prérequis

- Une session **Tinkerglass temporaire déjà active**, avec PC Display, et une liaison ADB USB déjà autorisée sur tes propres lunettes. Le relais ne démarre pas ADB sur les lunettes. Il refuse le mode installé sur flash.
- [Eyepiece 0.4.0 pour Mac ARM64](https://github.com/tinkerglass-org/eyepiece-pc/releases/tag/v0.4.0). Placer `Eyepiece.app` dans Applications puis quitter l’application avant le test.
- [SDK Platform Tools pour Mac](https://developer.android.com/tools/releases/platform-tools). Décompresser le dossier `platform-tools` dans Téléchargements. Le lanceur cherche aussi ADB dans le PATH et le SDK Android standard.
- [Python 3.9 ou plus récent](https://www.python.org/downloads/macos/). Aucune dépendance pip.

## Essai

Depuis le dossier extrait du dépôt, ouvrir `tools/temporary` dans Terminal. Fermer l’onglet WebUSB pour libérer la connexion et laisser les lunettes au menu principal.

1. Sur le Mac, lancer `bash Menu.command --check` pour contrôler les prérequis sans montage.
2. Sur le Mac, lancer `bash Menu.command`. Garder ce terminal ouvert et attendre « Menu prêt ».
3. Dans les lunettes, ouvrir **Plus → Tinkerglass → Mods → PC Display**. Appuyer sur OK sur la première ligne **PC Display**. Le casque affiche alors l’écran d’attente « Waiting for the PC ».
4. Dans un deuxième terminal, lancer `bash Bureau.command --fps 30`. Autoriser la capture d’écran dans macOS si demandé, puis relancer la commande si macOS l’exige. [Autorisations de capture Apple](https://support.apple.com/guide/mac-help/control-access-to-screen-and-system-audio-recording-mchld6aa7d23/mac).
5. Pour revenir au menu DJI, appuyer sur **Retour** dans les lunettes. Pour refaire un essai, rouvrir PC Display puis relancer le client. Pour tester une mire avant de partager le bureau, utiliser `bash Mire.command`.

Fermer le client avec **q** puis Entrée. Pour revenir au menu DJI, appuyer sur **Retour** dans les lunettes. En cas de retour en 3D après une vue extérieure, quitter la vue extérieure puis faire Retour et rouvrir PC Display. Le pont tente le retour en 2D à son démarrage.

Pour terminer, sortir de PC Display et fermer le menu de réglages Tinkerglass, puis taper **Ctrl+C** dans le terminal Menu. Attendre la restauration de `run` et `log` avant de débrancher. Le pont vidéo est limité à une heure par lancement. Une coupure USB ou un plantage peut nécessiter un redémarrage des lunettes, qui termine aussi le déploiement temporaire.

## Fonctionnement et limites

Le relais observe le lancement de PC Display par le menu. Le pont existant prend le relais sur une écoute locale, relayée par USB avec un port ADB temporaire. Le bureau démarre uniquement sur demande. Vidéo H.264 mono en 1920 × 1080. Suivi de tête et image dans l’image désactivés.

Le relais nécessite les droits déjà disponibles dans la session Tinkerglass pour monter deux espaces temporaires sur `/data/tinkerglass/run` et `/data/tinkerglass/log`. Les fichiers d’origine sont masqués le temps de l’essai. Les autres mods peuvent être perturbés. Ne pas modifier les réglages ni lancer d’autres mods pendant ce test. Les journaux du système DJI sont indépendants. Le mode Try lui-même peut déjà avoir laissé des traces. Aucune garantie d’absence de traces sur flash.

Le client du fork utilise `--video0`. L’adaptateur local dans `desktop.py` accepte aussi le client officiel 0.4.0. Il convertit uniquement la négociation du plein écran opaque en mode VIDEO0 et relaie les images H.264 sans les réencoder. Le protocole est local et non authentifié. Utiliser uniquement sur un ordinateur de confiance.

Tests sans matériel dans ce dossier avec `python3 -B -m unittest -v test_temporary`. Les scripts lancent un ADB local existant. Ils ne téléchargent ni n’installent de logiciel sur les lunettes.
