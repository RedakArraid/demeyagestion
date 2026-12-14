# Recette de demeyagestion 0.1

À exécuter sur une base de préproduction avec données fictives, puis sur une copie privée contrôlée par le trésorier. Aucun test de cette liste ne doit être considéré réussi avant exécution.

| Parcours | Résultat attendu |
|---|---|
| Site public | Seules les activités publiées et photos autorisées sont visibles |
| Demande d'adhésion | Création d'une demande en attente, aucun accès immédiat |
| Admission | Référence de décision requise, compte individuel créé et lien d'accès reçu via SMTP |
| Carte | Numéro permanent, logo, portrait facultatif, PDF, QR de vérification sans données nominatives publiques |
| Accès adhérent | Impossible de consulter le reçu, justificatif ou dossier d'un autre adhérent |
| Mandats | Trésorier/président actifs, rôles expirés inopérants, pas d'accès à la trésorerie par le community manager |
| Cotisations | Échéances 15 du mois, affectation partielle, paiement annuel, doublon refusé, cotisations bénévoles non générées |
| Don | Validation crée une recette de don sans affectation aux cotisations |
| Banque | Montant signé identique, références non dupliquées, rapprochement univoque |
| Écritures | Pas d'édition ni suppression par l'administration, contrepassation contrôlée |
| Aides | Carence, ancienneté, retards et plafonds vérifiés, vote et fonds nécessaires |
| Prêts | Convention et échéancier, décaissement après approbation, capital restant calculé, remboursement excessif refusé |
| Activités | Publication, descriptions, médias, lien de collecte, suivi du budget et rapport |
| Gouvernance | Réunions, présences, résultats des votes, procès-verbaux et mandats documentés |
| Rapports | PDF mensuel/annuel, rapport d'activité, export XLSX/CSV, rapprochement avec les écritures |
| Migration | Aperçu Excel et import CSV simulé sans écriture ; contrôle des erreurs et de la balance avec relevés |
| PWA | Installation sur navigateur compatible ; aucune donnée privée mise en cache hors ligne |
| Sécurité | TLS, secret fort, rôles, protection CSRF, limites de débit, MFA, sauvegarde/restauration, audit et traitement des documents |
| Production | Valider le cadre des prêts, la confidentialité, l'adresse, l'e-mail, les tarifs historiques et les décisions du bureau |

Exécuter aussi les tests automatiques de GitHub Actions et les commandes du README. Les tests navigateur, de charge, les tests de restauration et l'audit indépendant doivent être réalisés avant la mise en service réelle.

## Suivi des écarts

Toute anomalie doit être enregistrée dans GitHub Issues sans données personnelles, avec étapes de reproduction sur données fictives. Les preuves et relevés réels restent dans un espace privé.
