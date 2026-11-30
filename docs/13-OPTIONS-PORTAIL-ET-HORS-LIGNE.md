# 13 — Options : portail client externe (EF-9.3) et hors-ligne chiffré (EF-4.6)

## A. Portail client externe chiffré
**Principe** : le responsable de mission partage une **édition publiée** avec un destinataire sans compte.
1. Détail du rapport publié → **Partager** : e-mail, validité (1–90 j), formats (PDF, Word), chiffrement du PDF.
2. Le destinataire reçoit **le lien** par e-mail ; le **code d'accès** (8 caractères, affiché une seule fois au responsable) est transmis **par un autre canal**.
3. Page publique `/portail/<jeton>` : saisie du code → téléchargement.

| Protection | Détail |
|---|---|
| Secrets | jeton et code ne sont jamais stockés en clair (SHA-256 / PBKDF2) |
| Chiffrement | TLS en transit ; **PDF chiffré AES-256 avec le code d'accès** (option, active par défaut) |
| Limites | expiration, nombre de téléchargements, verrouillage après 5 codes faux, révocation, nouveau code |
| Contenu | uniquement les fichiers **figés à la publication** : pièces à diffusion restreinte déjà exclues ; Word « déposé » jamais partagé |
| Traçabilité | audit : création, ouverture, échec, téléchargement (empreinte), révocation, changement de code |
| Anti-énumération | message d'erreur unique (jeton inconnu, code faux, expiré, révoqué) ; limitation de débit `portal: 30/min` |
Droits : seul le **responsable de la mission** crée/révoque ; l'administrateur consulte. API : `/api/v1/portal/shares/`, `/portal/open/`, `/portal/download/`. Tests : `apps/portal/tests`.
*Limite* : le Word (si inclus) n'est pas chiffré ; privilégier le PDF chiffré pour l'externe.

## B. Hors-ligne complet chiffré
**Principe** : le terrain continue sans réseau ; tout ce qui reste sur l'appareil est **chiffré**.
- **Coffre** (`lib/vault.ts`) : AES-GCM 256, clé dérivée du mot de passe (PBKDF2-SHA256 310 000 it., sel par appareil/utilisateur). La clé n'est **jamais stockée** : après un rechargement, l'app demande le mot de passe (vérifié **localement**, donc possible sans réseau). Changement de mot de passe = rechiffrement automatique ; mot de passe oublié = effacement du coffre.
- **Avant de partir** : *Saisie → « Disponible hors connexion »* précharge le dossier (contrôles, preuves, zones, actions, miniatures).
- **Sur le terrain hors réseau** : consulter, saisir les contrôles, ajouter photos et pièces. Indicateur Enregistré / En cours / À renvoyer.
- **Au retour du réseau** : renvoi automatique, idempotent (`X-Client-Mutation`, `client_uuid`) ; modification concurrente → écran d'arbitrage 409.
- **Application** : coque et tous les fichiers précachés par le service worker (liste générée au build) ; l'API n'est jamais en cache du navigateur.
- **Effacement** : Profil → « Effacer les données de cet appareil » (poste partagé).

**Périmètre** : consultation, saisie des contrôles, photos/pièces **et création de zones, mesures et actions** (avec modification/suppression des mesures). Ces objets naissent avec un **UUID choisi par l'appareil**, que le serveur accepte tel quel (`id` dans le POST ; rejouable, 409 `client_id_taken` si l'id est pris ailleurs). Tout ce qui s'y rapporte (zone d'un contrôle, édition d'une mesure) marche donc avant la synchronisation.
**Ordre de renvoi** : zones et mesures → modifications de contrôles → actions (elles lisent la priorité des contrôles) → pièces. Une écriture refusée à la synchronisation est abandonnée **et signalée** à l'utilisateur.
**Cas particuliers** : le code `ACT-xxx` d'une action n'est attribué qu'à la synchronisation (« En attente de synchronisation » d'ici là) ; l'**alerte P1** du système ne part qu'à la synchronisation : l'écran demande de prévenir le contact par téléphone. Une zone au même nom qu'une zone créée entre-temps sur le serveur est refusée (409) à la synchronisation.
**À éprouver** : essais sur tablettes/smartphones réels (Safari iOS : quotas IndexedDB, purge des données de sites inutilisés ~7 jours), volumétrie photos, et scénario « rechargement hors ligne » en recette.
