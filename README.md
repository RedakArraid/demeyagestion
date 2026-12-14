# demeyagestion

Plateforme de gestion associative pour DÈMÈYA — « L'entraide dans la fraternité », RNA W932013444.

**Version initiale 0.1 — à recetter avant usage réel.** Dépôt public : ne jamais y enregistrer les adhérents, factures, relevés bancaires, secrets, exports ou documents nominatifs. Le logo public fourni est intégré sous forme d'une vignette.

## Installation locale (Docker)

Prérequis : Git, Docker et Docker Compose.

```sh
git clone https://github.com/RedakArraid/demeyagestion.git
cd demeyagestion
cp .env.example .env
```

Dans `.env`, renseignez POSTGRES_PASSWORD et un secret Django fort, distinct du mot de passe DB (par exemple avec `python -c "import secrets; print(secrets.token_urlsafe(64))"`). En local uniquement, laissez DJANGO_DEBUG=1. Les coordonnées du siège, l'e-mail officiel et l'URL de dons doivent être confirmés avant publication.

```sh
docker compose build
docker compose up -d db
docker compose run --rm web python manage.py migrate
docker compose run --rm web python manage.py createsuperuser
docker compose up -d web
```

Site : http://localhost:8000/ · Connexion : /connexion/ · Gestion : /gestion/

Une fois servi en HTTPS, le site est installable sur les navigateurs compatibles PWA. Aucun contenu privé n'est conservé hors ligne.

Pour explorer un environnement local avec des personnes fictives uniquement :

```sh
docker compose run --rm web python manage.py demo
```

Le terminal affiche les mots de passe générés des nouveaux comptes de démonstration. Ne lancez pas la démo en production.

Alternative sans Docker : Python 3.12, environnement virtuel, `pip install -r requirements.txt`, `python manage.py migrate`, `python manage.py createsuperuser`, `python manage.py runserver`. SQLite uniquement en développement.

## Utilisation

1. Créez la politique de l'exercice dans Gestion > Policy : tarifs, répartition budgétaire, seuil, référence de décision. Les montants historiques doivent être confirmés, et non déduits des statuts actuels.
2. Enregistrez les candidatures, la référence de la décision, puis utilisez l'action d'admission. La création génère un compte individuel ; envoyez le lien de création/réinitialisation via l'action Adhérents. Configurez un SMTP réel au préalable.
3. Le compte technique superutilisateur crée les mandats du bureau. Les accès métier expirent automatiquement à la fin du mandat et dépendent du statut du membre.
4. Générez les échéances avec `python manage.py generer_cotisations --year 2026` (préfixez par `docker compose run --rm web` avec Docker).
5. Les membres déclarent les paiements/dons, le trésorier contrôle les fonds reçus puis valide. L'affectation des cotisations suit les échéances les plus anciennes. Les reçus ne sont pas fiscaux.
6. Renseignez les références des décisions collectives pour les aides/prêts ; versements et remboursements sont saisis après exécution réelle, jamais déclenchés automatiquement.
7. Publiez les activités et leurs photos seulement après vérification des autorisations. Une activité peut porter un appel aux dons, un objectif, une URL de collecte et un montant net confirmé. Les dons ciblés sont comptabilisés après validation du trésorier.
8. Consultez le tableau de bord, les rapports PDF mensuels/annuels et les journaux CSV/XLSX. Les écritures ne sont pas modifiables depuis l'administration, et seules les corrections ordinaires sont contrepassables par l'interface.

9. Les déclarations d’événements familiaux sont distinctes des demandes d’aide et visibles uniquement pour le membre concerné et les responsables administratifs autorisés. Les membres peuvent télécharger leur attestation d’adhésion.
10. Le budget prévisionnel se saisit par exercice et catégorie avec référence de décision ; son PDF compare les montants votés aux mouvements de trésorerie nets.
11. Pour rendre un document visible dans le site public, téléversez uniquement une version publique expurgée et activez les deux indicateurs de vérification et de publication. Les documents originaux restent privés.

## Tests

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

## Documents de projet

- [Spécifications, limites et règles à confirmer](docs/REGLES.md)
- [Import du classeur historique](docs/IMPORT.md)
- [Déploiement et sécurité](docs/DEPLOIEMENT.md)
- [Recette avant production](docs/RECETTE.md)

Les documents privés fournis ne sont pas inclus dans le dépôt. L'application n'est pas hébergée par GitHub et ne réalise ni virements bancaires, ni encaissements en ligne, ni signatures électroniques.
