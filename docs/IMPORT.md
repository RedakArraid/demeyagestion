# Migration privée

Le fichier SUIVI-FINANCE.xlsx est conservé hors Git. Les tableaux contiennent des mois, pas les dates exactes de paiement. La colonne TOTAL n'est pas une source fiable (notamment octobre 2026). La commande lit les cellules de saisie des feuilles ANNÉE 2025 et ANNÉE 2026.

```sh
python manage.py preparer_import_excel /chemin/prive/SUIVI-FINANCE.xlsx /chemin/prive/a-verifier.csv
```

Le CSV est confidentiel. Ne le poussez jamais dans Git. Contrôlez chaque ligne avec les pièces, les décisions et les relevés bancaires. Indiquez la date ISO (AAAA-MM-JJ), catégorie, montant positif, libellé, numéro d'adhérent pour les cotisations, et confirmed=oui. La colonne source est une référence stable par cellule. Toute ventilation d'une cellule nécessite des références distinctes. Les catégories admises sont dues, donation, grant, other_in, opening, activity, bank_fee, operations, other_out. Les prêts et aides nécessitent la reconstitution de leur dossier et de leurs décisions ; ne les reclasser ni en charge ordinaire ni en recette ordinaire. Les montants de janvier 2025 demandent une vérification de leur ventilation.

Créez les adhérents, vérifiez l'historique des statuts et paramétrez les tarifs de chaque année. Générez les échéances correspondantes. Réalisez une sauvegarde et une simulation :

```sh
python manage.py importer_finances /chemin/prive/a-verifier.csv --actor votre_identifiant
python manage.py importer_finances /chemin/prive/a-verifier.csv --actor votre_identifiant --apply
```

Sans --apply, la transaction est annulée. Avec --apply, les références déjà importées sont ignorées ; exécuter une seule instance à la fois. Les lignes non confirmées sont ignorées. Vérifier la répartition des cotisations, la balance et les justificatifs. Ne pas clôturer avant rapprochement.

Import de banque (format CSV préparé, séparateur point-virgule) :

```text
reference;date;libelle;montant
DEMO-001;2026-03-15;Exemple fictif;-25.00
```

```sh
python manage.py importer_banque releve-normalise.csv
python manage.py importer_banque releve-normalise.csv --apply
```

L'import bancaire ne crée pas d'écriture financière et ne rapproche rien automatiquement. Dans l'espace trésorerie, associez une ligne et une écriture dont le montant signé est identique.
