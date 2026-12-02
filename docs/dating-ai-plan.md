# idia Rencontre piloté par l'IA — plan

Statut (29 nov.) : construit sur la branche `feat/dating-agent`, testé au banc, **pas en prod**.
Ouvert : on ajoute ici toute nouvelle idée.

## Architecture v2 (décidée le 2 déc. 2026)

Constat du 1er déc. : l'IA avait été posée **par-dessus** l'ancienne machine.
Trois ou quatre IA parlaient pour un seul message (lecture, agent, texte du
domaine, réécriture). Résultat : des contradictions, des questions forcées et
des infos redemandées. Recherche faite (Anthropic, OpenAI, Rasa CALM, CQRS) :
**l'IA comprend et parle, le code décide de ce qui est permis et tient l'état.**

```
WhatsApp → routeur → agent Rencontre (socle IA commun + outils Rencontre)
   commandes → dating/application (domaine pur) → résultats typés + événements
   lectures  → vues SQL (candidats, historique, situation)
   matching  → service entremetteuse : filtres SQL, puis classement IA
   présentation : fiches, montants et mentions légales exacts ; secours si l'IA tombe
événements (rappel, matin, réponse de l'autre) → le même agent écrit le message
```

Étapes (chacune vérifiée au replay avant la suivante) :
1. **Lectures SQL** : vivier de candidats filtré en base (sexe des deux côtés,
   déjà répondu, a dit non, match récent), historique, situation d'un membre.
2. **Commandes** `dating/application` : chaque action renvoie un résultat
   typé (proposé, personne ne reste et pourquoi, oui enregistré, match…),
   jamais une phrase.
3. **Socle d'agent commun** (`ai/.../agent/base`) : personnalité, registre,
   langue, expressions, stickers, cache, journal d'usage, secours.
4. **Agent Rencontre** sur le socle : un seul appel avec outils par message ;
   plus de lecture préalable ni de réécriture pour un membre inscrit.
5. **Présentation** : `dating/presentation/` = la fiche exacte et les
   textes de secours, rien d'autre. `texts.py` disparaît.
6. **Événements** : les rappels et l'envoi du matin deviennent des
   événements que l'agent transforme en message.
7. Puis l'inscription (agent formulaire) et la discussion entre membres.

Avancement :
- ✅ 1 (2 déc.) : vivier de candidats filtré en SQL (`DatingStore.pool`) ;
  classement identique pour les 32 profils réels.
- ✅ 2 (2 déc.) : `dating/application/` : `results.py` (résultats typés),
  `matchmaking.py` (`Matchmaking` : next_for, standing, say_no, say_yes,
  answer_trait, learn_reason, add_wishes, set_looking, withdraw, read ;
  `ranked_for`, `pick`, `partner_waiting`). Les anciens tours délèguent déjà
  lecture, raison, situation et partenaire en attente. Vérifié sur les
  32 profils réels : même proposition et même situation.
  Constat : 25 membres sur 32 n'ont plus personne à qui être présentés. Le
  vivier est épuisé, ce n'est pas un bug du matching.
- ✅ 3 (2 déc.) : socle commun. `shared/domain/knowledge/voice.py` est la seule
  source pour le registre, la langue, le style, les expressions et les stickers.
  Elle est lue par la personnalité, les agents idia, formulaire, entremetteuse et
  discussion, et par l'excuse de retard ; avant, la règle était recopiée en 5
  endroits. `ai/infrastructure/agent/base.py` (`build_agent`, `run_agent`) gère
  le modèle, la clé de cache, le journal des tokens, l'usage et renvoie `None`
  en cas d'échec, l'appelant répondant alors avec son secours. L'entremetteuse
  tourne dessus. Vérifié avec un vrai appel au modèle : « tu » et « vous »
  respectés, 5 120 tokens servis par le cache. Les agents formulaire, idia et
  logement passeront sur le socle quand leur domaine sera repris.
- ✅ 4 (2 déc.) : l'agent Rencontre pilote. `DatingTurns.leads` et
  `_domain_leads` dans le cas d'usage : un membre inscrit (pas d'inscription en
  cours, ni de discussion, ni de question posée par les règles) passe
  directement à l'agent, **sans modèle de lecture ni réécriture**. Le
  raccourci est sauté si le message ouvre un autre service. Les outils
  (`conversation/agent_actions.py`) appellent `Matchmaking` et renvoient des
  faits (`a_dire`) que l'agent dit avec ses mots ; la fiche part seule. La
  langue du message et le registre (`voice.register_of`) sont donnés en fin de
  prompt. Vérifié sur la vraie base, transaction annulée, rien envoyé :
  fiche exacte avec photo, question posée avant de transmettre un oui, « vous »
  et anglais respectés, « personne pour l'instant » dit honnêtement.
  Reste en ancien chemin : la réponse à une question de trait, la discussion
  entre membres, le paiement, le retrait par mot-clé, et le secours quand
  l'IA tombe (étape 5).
- ✅ 5 (2 déc.) : présentation et secours. `dating/presentation/` =
  `exact.py` (fiche, montant, déblocage, règle photo, mineurs ; jamais
  réécrits), `notices.py` (ce qu'idia veut dire de lui-même, écrit par la voix),
  `fallback.py` (une phrase par résultat, français et anglais, quand l'IA ne
  répond pas). Le conducteur suit **tout** le fil d'un membre inscrit : avec
  l'IA, sinon avec les mêmes outils appliqués par règles et la phrase de
  secours. L'ancienne machine à étapes est supprimée pour ce fil
  (`turns.py` passe de 940 à 560 lignes, 10 textes figés supprimés). Les
  questions posées avant de transmettre un oui passent par l'agent (outil
  `answer_question`) ; par règles seulement sans IA. `texts.py` ne garde que
  l'inscription, la discussion entre membres, la relation et la photo
  (étape 7). Vérifié sur la vraie base, transaction annulée : avec IA, oui,
  deux questions, oui réciproque, discussion ouverte ; sans IA, le même
  parcours en phrases de secours.
- ✅ 6 (2 déc.) : ce qu'idia dit de lui-même passe par l'entremetteuse
  (`conversation/notice_writer.py`, mode `DatingAgent.write` sans outils) :
  l'envoi du matin, les rappels, la relance après pause, et les nouvelles pour
  un autre membre (« quelqu'un t'a dit oui », « n'a pas donné suite »). Le
  code décide quoi dire (`presentation/notices`) ; l'agent l'écrit à partir de
  toute la situation du membre ; la fiche part seule. Garde : chaque prénom
  concerné et chaque chiffre doivent rester, sinon la réécriture classique dit
  le texte (l'agent avait remplacé « Kerane n'a pas donné suite » par un
  message sur les critères). L'envoi du matin et les rappels choisissent par
  `Matchmaking.next_for` (l'IA entremetteuse), plus par le classement brut.
- ✅ 7 (2 déc.) : plus de fichier de textes dans la conversation Rencontre.
  `texts.py` et `talk_texts.py` deviennent `presentation/replies.py` et
  `presentation/talk.py`, du contenu pour la voix. La fin d'une inscription,
  la relation, la photo, le retrait et la discussion entre membres sont dits
  dans le registre du membre. Restent exacts, et seulement eux : la fiche, la
  règle des mineurs et des photos, le verdict de l'analyse photo (déjà écrit
  par une IA), le contact après paiement, les offres avec montant, les mots
  d'un autre membre et les phrases de l'agent de discussion. L'inscription
  reste conduite par l'agent formulaire (déjà IA). Vérifié de bout en bout sur
  la vraie base, transaction annulée : oui, deux questions, oui réciproque,
  discussion ouverte, question transmise mot pour mot.

## Avancement (29 nov. 2026)

- **0. Photo :** fait.
  - Un seul appel (contrôle et contact), refus des captures d'écran, conseil sans blocage, lecture du teint, de l'âge apparent et de l'allure rangée dans les traits, écart d'âge noté dans le journal, mots de l'IA dans la langue et sur le ton du membre.
  - Testé sur des images fabriquées ; il manque des photos de visage nous appartenant.
  - Fichiers : `dating/domain/photo_check.py`, `dating/infrastructure/photo_judge.py`, `turns._look`.
- **1. Index :** différé, et c'est voulu. Avec une centaine de membres, la recherche reste `ranked_for` (filtres absolus et score dans les deux sens), puis l'IA lit une liste courte de 12 candidats. pgvector viendra derrière la même interface quand le nombre de membres l'exigera ; il faudra aussi un fournisseur d'empreintes multilingue.
- **2. Entremetteuse :** fait. Le juge lit les réponses passées et leurs raisons, les traits (dont la lecture des photos) et les critères des deux côtés ; il ne cite jamais le teint ni l'âge apparent.
- **3. Agent de conversation :** fait. C'est une boucle d'outils Pydantic AI (`dating/infrastructure/dating_agent.py`, `conversation/conductor.py`) :
  - les outils : `answer_proposal`, `give_reason`, `next_person`, `show_photo`, `add_wishes`, `set_looking`, `withdraw`, `send_sticker` ;
  - les règles tenues par le code : un oui ou une suppression seulement sur les mots recopiés du message, une personne à la fois, les filtres absolus ;
  - les rustines à regex sont supprimées.
- **4. Test :** les bancs `agent_bench.py` et `sim_bench.py` (dans le scratchpad) tournent sur une transaction annulée à la fin, et rien n'est envoyé. Une IA joue chaque membre d'après son profil et ses vrais messages ; des contrôles vérifient les répétitions, les numéros, les oui non dits, les réponses vides et les oubliés. L'horloge accélérée des relances n'est **pas** encore simulée.
- **Stickers :** la passerelle envoie `stickers/` comme sticker (`deploy/wwebjs/src/outbound.js`), il faut redéployer la passerelle.
- **Avant la prod :**
  - retirer de la file les 46 messages de l'admin ;
  - activer avec `DATING__AGENT=test` et `DATING__AGENT_PHONES` sur les numéros de test, puis `on` ;
  - choisir le fournisseur d'IA.

## Ce qu'on retient (27 nov. 2026)

- Le code décidait, l'IA classait : chaque cas raté ajoutait une règle. On arrête cette route.
- L'IA comprend bien un « non » ; les erreurs venaient du code autour d'elle.
- L'IA ne voyait que la conversation, pas le dating (qui est là, qui attend, qui est oublié).
- Pas tout en mémoire : l'IA **cherche** avec des outils, lit, puis décide (RAG agentique / ReAct).
- Le code garde seulement les invariants :
  - un oui explicite ;
  - aucun contact avant un match confirmé et payé ;
  - les filtres absolus (sexe, âge, déjà vu, match en cours) ;
  - le paiement (`pricing.py`).
- Un test par messages figés ne suffit pas : une IA doit jouer le membre.

## Étapes

### 0. La photo, contrôlée avant de terminer le profil

**Vérifications sans IA**
- flou ;
- résolution ;
- visage : aucun, plusieurs, ou trop petit (YuNet) ;
- doublon (SFace).

**Lecture par l'IA, en un seul appel**
- capture d'écran TikTok, Facebook, Instagram ou WhatsApp ;
- photo d'un écran ;
- image d'internet ou célébrité ;
- photo sombre, filtre fort, visage caché ;
- contact visible ;
- ce que l'IA voit de la personne : teint, âge apparent, allure. C'est rangé pour le matching, jamais affiché, et utilisé seulement pour respecter un critère dit par l'autre membre.

**Ce que le code fait**
- Bloquant, il faut une autre photo :
  - pas de visage ;
  - capture d'écran ;
  - image d'internet ;
  - contact visible ;
  - personne qui paraît mineure.
- Conseil donné une fois, puis la photo est acceptée : floue, sombre, filtre, plusieurs personnes.
- Âge apparent très loin de l'âge déclaré : le profil est accepté et marqué pour vérification.
- Les mots de la réponse viennent de l'IA ; le code décide seulement entre bloquant et conseil.

**Profils existants**
- Analysés une fois.
- Un message seulement aux cas bloquants, et après accord.

### 1. L'index des profils

- Un résumé texte par profil : fiche, description, lecture de la photo, critères, raisons de ses refus.
- Une empreinte pgvector par résumé, mise à jour à chaque changement.

### 2. L'entremetteuse IA

- Ses outils : `chercher_membres`, `lire_profil`, `historique`, `oublies`, `proposer`.
- Elle se déclenche :
  - aux événements : inscription, refus, nouveau critère ;
  - chaque matin, pour les oubliés.
- `proposer` vérifie les invariants. Chaque proposition est enregistrée avec sa raison.

### 3. L'agent de conversation

- Une boucle d'outils (Pydantic AI, via le proxy) : il agit, voit le résultat, puis écrit.
- Il demande à l'entremetteuse qui proposer.
- Une note courte par membre, tenue par l'IA, sert de mémoire à la place de tout l'historique.
- On supprime les rustines de la branche : `_says_yes`, `_GENERIC`, `_reaction`, etc.

### 4. Le test avant la prod

- Copie de la base, Redis et RabbitMQ séparés, envois capturés, paiement simulé.
- Horloge accélérée sur 24 h, avec les relances et le passage du matin.
- Une IA joue chaque membre réel d'après sa vraie conversation (idée d'ArkSim et de la simulation d'utilisateurs de Google ADK).
- Contrôles automatiques :
  - personne oublié ;
  - aucune répétition ;
  - aucun oui non dit ;
  - aucun contact qui fuit.
- Un juge IA note chaque conversation.
- Les photos de test sont les nôtres uniquement.

## Suivi après la mise en prod

**Chiffres quotidiens**
- membres sans proposition depuis plus de 24 h ;
- répétitions ;
- délai entre l'inscription et la première proposition.

**Coût**
- un appel d'IA par message ;
- l'entremetteuse seulement aux événements.

**Peu d'hommes de plus de 25 ans** : l'IA le dit franchement et propose d'élargir.

## Outils retenus

- **pgvector** : dans la base actuelle.
- **Pydantic AI** : boucle d'outils typée, avec des faux modèles pour les tests.

Écartés : OpenAI Agents SDK, Agno, ADK, AgentScope + Mem0 + ChromaDB, parce qu'ils sont trop lourds.

## Idées à ajouter

- **Coût de l'IA** (28 nov.) :
  - une clé d'API payante plutôt qu'un compte personnel ;
  - la partie fixe des prompts en premier, pour le cache automatique du fournisseur ;
  - une ligne de journal par appel (service, tokens, modèle) ;
  - un cache sémantique RedisVL pour les questions générales seulement ;
  - `idia-lite` pour les messages simples.
- **Montée en charge de l'entremetteuse** (29 nov.), sur le schéma orchestrateur et travailleurs :
  - **Orchestrateur, surtout du code :**
    - une file RabbitMQ de tâches du type « trouver pour X », avec une priorité (oublié depuis longtemps, attend depuis longtemps, nouvel inscrit) ;
    - un plafond d'appels d'IA par minute.
  - **Travailleurs :**
    - N agents entremetteurs identiques, qui prennent chacun une tâche ;
    - on en ajoute en lançant plus de consommateurs ;
    - un découpage par ville ou région est possible plus tard.
  - **Conflits :**
    - un verrou Redis par membre : une personne n'est jamais proposée à deux membres en même temps tant qu'elle n'a pas répondu ;
    - le code tranche, sans appel d'IA.
  - **Commencer avec 1 travailleur** ; la structure reste la même pour 10 ou 100.
- **Jev en option, désactivé** (29 nov.) :
  - Jev est un modèle de décision qui n'écrit pas : il répond à des questions fermées avec une probabilité et un niveau de confiance, vite et pour peu cher.
  - Il servirait à donner le score des paires dans les deux sens, après la recherche dans l'index ; quand la confiance est basse, le gros modèle tranche.
  - Il passerait par OpenRouter.
  - Il sera prévu dans le code mais désactivé (`DATING__JEV=off`), et ne sera activé qu'après un test sur nos vrais oui et non.
- **Le parler camerounais** (29 nov.) :
  - Source : `src/loka/shared/domain/knowledge/data/cameroon_expressions.json`, fourni par le product owner. Il est incomplet et imparfait, et sera corrigé à la fin.
  - L'IA le reçoit comme **guide**, jamais comme une liste de mots-clés dans le code : c'est le contexte qui tranche (« les gos » = les filles, pas « aller »).
  - Il est enrichi avec les expressions des vraies conversations (par exemple « bg », « un gar de 28 ans », « ?? »), chacune avec son sens dans le contexte.
  - Les expressions apprises en prod sont ajoutées après validation.
  - Il sert aussi à la **modération** : les termes à caractère sexuel envoyés à un autre membre sont repérés.
  - Il donne des cas de test : l'IA doit comprendre ces expressions, sinon le test échoue.
  - **À la fin, le JSON complet est remis au product owner**, qui le valide ou le corrige avant la prod.
- **Parler comme la personne** (29 nov.) :
  - L'IA suit le registre du membre : vouvoiement si la personne est formelle, tutoiement si elle tutoie.
  - Le parler local seulement si la personne l'emploie elle-même ; le registre suit la conversation s'il change.
  - L'âge ne sert que de point de départ.
  - On retire le « qui tutoie » imposé dans les prompts.
  - C'est aussi du marketing : des réponses qu'on a envie de mettre en statut.
- **L'anglais** (29 nov.) :
  - L'IA comprend et répond dans la langue du membre.
  - Les textes fixes du code (carte de profil, paiement, relances) sont écrits par l'IA ou traduits.
  - Les empreintes sont **multilingues**, pour qu'un anglophone et une francophone puissent être rapprochés.
  - Quand les deux membres d'un match ne parlent pas la même langue, idia traduit leurs messages.
  - Le pidgin, plus tard.
- **Les stickers** (29 nov.) :
  - L'admin (692617975) a envoyé 23 stickers, chacun avec son étiquette.
  - Ils sont rangés dans MinIO sous `stickers/admin/<id>.webp` ; le catalogue en anglais est dans `src/loka/shared/domain/knowledge/data/stickers.json`.
  - L'IA choisit le sticker selon le moment (un match, un oui, un refus, une blague), seulement avec un membre qui écrit sur un ton familier, et jamais à la place d'une réponse.
  - Il faut que la passerelle sache envoyer un sticker : c'est un petit ajout.
  - L'admin pourra en ajouter d'autres de la même façon : un sticker, puis son étiquette.
  - Avant de rallumer : retirer de la file les 46 messages de l'admin (stickers et étiquettes), sinon idia répondra à chacun.
- **Exemples de ton** (29 nov.) : ce sont des exemples pour l'IA, pas des textes fixes. Le ton dépend toujours de la personne et de la conversation.
  - Gars :
    - « ikii le bg les ngas vont tout craquer pour toi » → `impressive`
    - « Le bg est de retour ! Prépare ton argent de fête, ta go risque d'arriver plus vite que prévu 😏 » → `well-well`
    - « Ce sont les suspendus. » → `got-this`. Les suspendus = des hommes respectables, bien habillés, classe, qui ont de l'argent. Pour féliciter un membre dont le profil et la photo le montrent ; jamais pour affirmer que quelqu'un a de l'argent si son profil ne le dit pas.
  - Filles :
    - « waaah mama désolé pour l'attente on gérait un petit souci, il faut qu'on te trouve un gars vite sinon qui va te donner l'argent des fêtes ? » → `got-this` (version douce pour qui ne blague pas)
    - « Pardon pour l'attente ma belle ! Il faut vite te trouver quelqu'un : la vie du poulet, c'est mieux à deux 😄 » → `hahaha`
  - Le message « waaah mama… » sert aussi à la reprise après la maintenance, pour les femmes qui attendaient.
