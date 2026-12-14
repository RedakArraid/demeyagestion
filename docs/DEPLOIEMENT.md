# Mise en production

Aucune instance hébergée n'est créée par le dépôt. Ne pas utiliser des données réelles avant recette et validation sécurité.

- Choisir un hébergeur et un nom de domaine, idéalement avec région UE. PostgreSQL et stockage de documents persistants ; reverse proxy TLS devant le port 8000 uniquement local. DJANGO_DEBUG=0, DJANGO_SECRET_KEY fort, hôtes exacts, CSRF_TRUSTED_ORIGINS=https://domaine. DJANGO_TRUST_PROXY=1 uniquement derrière un proxy de confiance qui écrase l'en-tête X-Forwarded-Proto. Ne pas exposer directement Gunicorn ou PostgreSQL.
- SMTP authentifié et adresse expéditrice vérifiée. Le mode de développement imprime les mails dans le terminal, jamais en production. Configurer un prestataire de dons et une URL HTTPS validée.
- Sauvegardes chiffrées de PostgreSQL, des documents media et des paramètres secrets, stockage séparé et test de restauration régulier. En Docker, conserver les volumes db_data/media_data et ne pas exécuter down -v. Limiter l'accès aux archives.
- Le serveur ne doit jamais exposer MEDIA_ROOT en statique. Les fichiers privés sont servis après contrôle d'accès. Les photos publiques sont réencodées ; ajouter une analyse antivirus et des limites de taille au proxy. Le code contrôle les signatures minimales des fichiers, sans antivirus.
- Configurer des limitations de débit au proxy pour connexion, demande de mot de passe, adhésion et vérification QR. Mettre en place MFA pour administrateurs et responsables, alertes et suivi des accès. Les protections Django intégrées ne remplacent pas un audit de sécurité.
- Ajouter une politique de confidentialité validée (base légale, données sensibles, durée de conservation, droits, prestataires), consentements/droits d'image et procédures de suppression. Les droits métier reposent sur les mandats ; compte technique à accès très restreint.
- Exécuter migrations et tests en préproduction ; vérifier la cohérence des montants avec le trésorier, les accès avec des comptes séparés, les envois SMTP et les PDF, et tester les sauvegardes avant ouverture.
- Planificateur externe : lancer la commande relances quotidiennement pour les notifications internes. Vérifier les échéances et mandats, effectuer les rappels statutaires écrits et conserver les références des décisions.
- `python manage.py check --deploy` en environnement de production. Réaliser un audit indépendant avant accès public.
