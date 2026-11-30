# 05 — Formules paramétrables (guide administrateur)

Les calculs du logiciel (capitaux, marge, PE, scénarios, autonomie en eau) ne sont pas codés en dur : ils s'appuient sur des **formules modifiables depuis l'application**
(menu *Catalogue › Formules et barèmes*, réservé en écriture à l'administrateur du cabinet ; lecture et essai pour les relecteurs).

## Ce qui est paramétrable
| Élément | Où | Effet |
|---|---|---|
| **Formule** (expression, conditions bloquantes, libellés, caractère obligatoire des variables) | Formules | S'applique aux prochains calculs, immédiatement |
| **Paramètres** nommés (`p_tva`, `p_coef_regional`…) | Paramètres | Utilisables dans toutes les formules ; changer la valeur suffit |
| **Barèmes de priorité** (délai cible P1 à P4, couleurs, barème par défaut) | Barèmes | Nouvelles actions ; les échéances déjà émises ne changent pas |
| **Formules libres** (nouveaux calculs avec leurs propres variables) | Formules › Nouvelle formule libre | Servent de calculateur ; supprimables |

Les 11 formules d'origine (cahier des charges §4) sont fournies : `BUILDING_VALUE`, `EQUIPMENT_VALUE`, `STOCK_VALUE`, `CAPITAL_GAP`, `CAPITAL_GAP_PCT`, `INSURANCE_MARGIN`,
`MARGIN_RATE`, `PE_PERIOD`, `SCENARIO_NET_DAMAGE`, `SCENARIO_TOTAL`, `WATER_AUTONOMY`. Leurs **noms de variables sont figés** (l'application sait les alimenter) ;
l'expression, les conditions, les libellés et le caractère obligatoire sont modifiables. Chaque formule peut être **restaurée** à sa version d'origine.

## Écrire une formule
- Opérateurs `+ − × ÷` (ou `+ - * /`), puissance entière `2 ** 3` (0 à 6), parenthèses.
- Comparaisons `< <= > >= = ≠` ; conditions `ET(a; b)`, `OU(a; b)`, `NON(a)`.
- Fonctions : `SI(condition; alors; sinon)`, `MIN`, `MAX`, `ABS`, `ARRONDI(x; n)`, `SOMME`. Alias anglais acceptés (`IF`, `ROUND`, `SUM`, `AND`, `OR`, `NOT`).
- Écriture française : avec des `;` entre arguments, la virgule est décimale (`SI(a ≥ 10; a × 0,5; 0)`). Sans `;`, le point est décimal.
- Variables : lettres minuscules, chiffres, `_`. Paramètres : préfixe `p_`.
- Interdit : texte, listes, attributs, appels de fonctions inconnues — toute tentative est refusée (la formule n'est jamais exécutée comme du code).

## Règles de calcul (CdC §4)
- **Précision décimale** (jamais de flottant) ; **arrondi à l'affichage** uniquement (sauf `ARRONDI()` explicite). Les API renvoient les montants en chaînes exactes.
- **Entrée manquante ⇒ « À compléter »** (avec le libellé de la variable). **Un zéro saisi est une donnée distincte.**
  Une variable décochée « obligatoire » vaut 0 si elle est absente (ex. coûts annexes).
- **Condition bloquante** fausse ⇒ calcul **bloqué** avec son message (ex. `debit > 0`). Division par zéro ⇒ erreur signalée, jamais de plantage.

## Sécurité du changement
1. **Cas d'essai** : chaque formule porte des cas (entrées → résultat ou statut attendu) ; les cas d'origine reprennent **R05** (205 M ; −25 M ; −12,20 %) et **R06** (PE 19 M ; total 69 M).
   Une nouvelle version dont un cas échoue est **refusée** (422) ; si le changement est voulu, on met à jour le résultat attendu dans la même opération.
2. **Versions immuables** : on n'écrase jamais ; chaque enregistrement crée la version n+1 (auteur, date, motif) et est **journalisé**.
3. **Valeurs validées figées** : une valeur validée (capital, total de scénario) garde son montant et les **versions de formules utilisées** ; si une formule change ensuite,
   la fiche affiche « Formule modifiée depuis la validation ».
4. **Essai en direct** dans l'éditeur avant d'enregistrer (n'écrit rien).

## Limites connues
- Les variables d'une formule d'origine ne peuvent pas être ajoutées : pour un nouveau calcul, créer une formule libre.
- Les formules libres servent de calculateur ; elles ne sont pas encore reliées aux fiches terrain ni aux rapports.
