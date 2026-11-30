# 07 — Tableaux de bord et contrôle qualité

## Principes
- Indicateurs **calculés à la demande** à partir des données vivantes (rien n'est stocké) ; chaque chiffre porte son **numérateur et son dénominateur**.
- **Documentés / applicables** : applicables = tous les contrôles sauf les « non applicables justifiés » ; un N/A sans motif reste applicable (et en anomalie). Les non vérifiés et les N/A justifiés sont affichés séparément.
- **Taux groupe sur effectifs cumulés** (Σ documentés / Σ applicables), jamais une moyenne de taux par site.
- **Périmètre** (cabinet / mission / site) toujours borné par les affectations : l'admin voit tout, le relecteur ses missions, l'ingénieur ses dossiers (hors périmètre ⇒ 403).
- **Filtres** : ingénieur (du dossier), thème, priorité (contrôles et actions), statut des contrôles, période, date de suivi (retards). Une période exclut les contrôles non encore appréciés (ils n'ont pas de date).
- **Clic** sur un indicateur ou une barre ⇒ `GET /quality/drilldown/?indicator=…` renvoie exactement les lignes qui le composent (testé : nombre de lignes = chiffre affiché), avec lien vers la fiche.
- **Constats à la visite / clôtures après la visite** distingués (une clôture est « après la visite » si sa date dépasse la dernière visite du dossier).
- **Budget** : chaque action comptée une seule fois, même liée à plusieurs constats ; actions sans budget signalées.
- **Capitaux** agrégés par catégorie sur les sites dont la catégorie est complète ; sites incomplets nommés ; écart cumulé recalculé avec les formules en vigueur.

## Graphiques (couleur + libellés + valeurs)
Appréciations · actions par état (dont clôtures à/après la visite) · capitaux déclarés/évalués par catégorie · dommages nets et PE par scénario.

## API
| Route | Rôle |
|---|---|
| `GET /api/v1/quality/dashboard/` | Indicateurs (paramètres : `scope`, `mission`, `mission_site`, `engineer`, `theme`, `priority`, `control_status`, `action_status`, `date_from`, `date_to`, `as_of`) |
| `GET /api/v1/quality/drilldown/?indicator=` | `controls.documented\|pending\|incomplete\|na_justified\|na_anomaly\|applicable\|rating:X\|theme:ID`, `actions.active\|overdue\|status:X\|priority:PX\|closed_at_visit\|closed_after_visit`, `capitals[.CATÉGORIE]`, `scenarios` |
| `GET /api/v1/quality/anomalies/` | Anomalies à lever par type et gravité |

## Contrôle qualité — anomalies détectées
Gravité **élevée** : N/A sans motif · constat « À améliorer/Insuffisant » sans action liée · action P1 sans mesure/destinataire/heure · action en retard · évaluation de capitaux incomplète · capital non validé sur dossier validé/publié.
**Moyenne** : contrôle apprécié mais incomplet · contrôle non vérifié sur dossier soumis/validé/publié · priorités divergentes non tranchées · scénario partiel ou non validé · valeur déclarée manquante.
**Faible** : action sans budget · action sans responsable · base de marge non validée.

## Performance
Contrôles chargés avec préchargement (aucune requête par contrôle) : 5 sites ≈ moins de 300 requêtes ; ~0,12 s sur la base de démonstration. À re-mesurer sur le volume réel (étape 9).
