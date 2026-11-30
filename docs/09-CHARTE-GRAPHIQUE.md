# 09 — Charte graphique « Horizon » (proposition)

**Idée** : RISE'ING = *rise* (se lever) + *risk*. Un **bouclier** (protection) qui porte un **soleil levant** (vigilance, anticipation, amélioration continue). Sobre, lisible sur terrain (plein soleil, mobile), crédible face à des assureurs.

## Logo
- Marque : `public/favicon.svg` ; version horizontale `public/logo-light.svg` / `logo-dark.svg` ; composant `Logo.tsx`.
- Zone de protection : ½ hauteur du bouclier autour du logo. Taille minimale 24 px (marque seule).
- Ne pas déformer, ne pas changer les couleurs, ne pas poser sur un fond de contraste insuffisant.

## Couleurs
| Rôle | Nom | Hex | Usage |
|---|---|---|---|
| Principale | **Bleu Horizon** | `#0B5F83` | boutons, liens, éléments actifs |
| Nuit | **Bleu Nuit** | `#0B3A53` / `#082C40` | tuile du logo, barre latérale, en-têtes de tableaux |
| Accent | **Orange Aube** | `#F28C28` | soleil du logo, mise en avant, pastilles (jamais pour du texte courant sur blanc) |
| Fond | Gris froid | `#F3F5F7` | fond d'application |
| Texte | Encre | `#151A21` | texte |

États : succès `#1E8E5A` · attention `#B87408` · danger `#C9374A` · info `#2A7FA8` · en attente `#6D5BD0`.
Priorités d'actions : **P1 `#C62828`** · **P2 `#E65100`** · **P3 `#B8860B`** · **P4 `#1E8E5A`** (toujours doublées d'un libellé : jamais la couleur seule).
Mode sombre : variantes éclaircies (`--brand #62B0D6`), définies dans `src/index.css`.

## Typographie
Geist (variable) pour l'interface, Geist Mono pour les valeurs chiffrées ; DejaVu/Vera dans les PDF.

## Où c'est appliqué
Tokens CSS dans `src/index.css` (un seul endroit à modifier pour changer la charte) ; icônes PWA `public/icons/` ; `theme-color` `#0B3A53`.
> La charte réelle du cabinet (logo, couleurs, pied de page) remplacera cette proposition dès réception : seuls les tokens et les fichiers `public/` changent.
