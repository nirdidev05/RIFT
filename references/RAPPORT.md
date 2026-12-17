# Rapport — TP1 Coordination Multi-Agent
**Techniques d'IA — Systèmes Multi-Agents**
**M1 Informatique — Université Claude Bernard Lyon 1**
**Enseignant : Pr. Samir AKNINE**

---

## Table des matières

1. [Contexte et objectif du TP](#1-contexte-et-objectif-du-tp)
2. [Architecture générale de la solution](#2-architecture-générale-de-la-solution)
3. [Partie 1 — Fondations : agents et communication](#3-partie-1--fondations--agents-et-communication)
4. [Partie 1 — La négociation bilatérale](#4-partie-1--la-négociation-bilatérale)
5. [Partie 1 — Préférences et concession dynamique](#5-partie-1--préférences-et-concession-dynamique)
6. [Partie 1 — Formation de coalitions (Ketchpel)](#6-partie-1--formation-de-coalitions-ketchpel)
7. [Partie 2 — Génération de structure de coalitions optimale (DP / IDP / IP)](#7-partie-2--génération-de-structure-de-coalitions-optimale-dp--idp--ip)
8. [Partie (c) — Valeur de Shapley et transferts de tokens](#8-partie-c--valeur-de-shapley-et-transferts-de-tokens)
9. [Les 6 scénarios de démonstration](#9-les-6-scénarios-de-démonstration)
10. [Justification des choix de conception (« pourquoi cette approche »)](#10-justification-des-choix-de-conception)
11. [Conclusion](#11-conclusion)

---

## 1. Contexte et objectif du TP

### 1.1 Problème modélisé

Le TP modélise un **système de réservation de voyages** : des agents **acheteurs**
(clients qui veulent un billet) négocient avec des agents **vendeurs** (compagnies
aériennes). Pour obtenir de meilleurs tarifs, plusieurs acheteurs allant à la même
destination peuvent se **regrouper en coalition** et négocier ensemble.

Trois grandes questions du cours sont traitées :

| Question | Chapitre cours | Réponse apportée |
|---|---|---|
| Comment des agents autonomes communiquent-ils ? | C1 — FIPA-ACL | classe `Message` + `receive_message` |
| Comment négocient-ils un prix ? | C2 — Rubinstein/Zeuthen | `BuyerAgent` / `SellerAgent` |
| Comment forment-ils la **meilleure** coalition ? | C3a/C3b — DP/IDP/IP | `CoalitionStructureSearch.py` |

### 1.2 Découpage en deux parties

- **Partie 1 (a)** : implémentation des agents, du protocole de négociation et du
  mécanisme de couplage de Ketchpel (formation de coalitions par destination).
- **Partie 2 (b)** : recherche de la **structure de coalitions optimale** SC* via
  trois algorithmes du cours (DP, IDP, IP) et comparaison.
- **Partie (c)** : répartition équitable des gains par la **valeur de Shapley**.

---

## 2. Architecture générale de la solution

```
Agent  (classe abstraite — C1)
├── BuyerAgent            acheteur : budget, deadline, préférences (C1, C2)
├── SellerAgent           vendeur : prix minimal, concession monotone (C2)
├── BrokerAgent           Directory Facilitator : couplage Ketchpel (C3a)
└── CoalitionLeaderAgent  agent émergent : représente une coalition (C3a)

Message                   enveloppe FIPA-ACL (C1)
CoalitionStructureSearch  DP / IDP / IP + Shapley (C3b / C3a)
Entry                     point d'entrée — orchestre les 6 scénarios
```

**Principe directeur** : chaque agent est une **boîte noire autonome**. La seule façon
de le faire agir est de lui **envoyer un message** via `receive_message`. L'agent décide
seul de sa réponse selon son module de raisonnement interne. C'est la traduction directe
de la propriété d'**autonomie** du cours C1 (p.23) :

> « les agents décident d'eux-mêmes s'il faut ou pas exécuter une action demandée par
> un autre agent ».

---

## 3. Partie 1 — Fondations : agents et communication

### 3.1 `Agent` — la classe abstraite

```python
class Agent:
    def __init__(self, name):
        self.name = name

    def receive_message(self, message):
        raise NotImplementedError("Subclasses must implement this reasoning logic.")
```

**Rôle** : définir le **contrat commun** à tous les agents. Tout agent possède un `name`
et **doit** savoir recevoir un message.

**Pourquoi `raise NotImplementedError` ?**
On force chaque sous-classe à définir son **propre** comportement de raisonnement.
Un acheteur ne réagit pas comme un vendeur face au même message. C'est le patron de
conception *Template Method* : la classe mère impose l'interface, les filles
implémentent la logique. Cela matérialise le fait que chaque agent a une
**rationalité propre** (C1, p.34).

### 3.2 `Message` — l'enveloppe FIPA-ACL

```python
class Message:
    def __init__(self, sender, receiver, type, content):
        self.sender   = sender     # émetteur (composante locutoire — Austin)
        self.receiver = receiver   # destinataire
        self.type     = type       # performatif (force illocutoire) : CFP, PROPOSE...
        self.content  = content    # contenu propositionnel : {"price": 450}
```

**Rôle** : représenter un acte de communication conforme au standard **FIPA-ACL** (C1, p.40).

**Lien avec la théorie des actes de langage (Austin / Searle, C1 p.49-63)** — chaque
attribut correspond à une composante de l'acte de langage :

| Attribut | Composante Austin | Signification |
|---|---|---|
| création de l'objet `Message` | **Locutoire** | l'énoncé est physiquement produit |
| `type` | **Illocutoire** | l'intention : demander, promettre, déclarer |
| valeur de retour de `receive_message` | **Perlocutoire** | l'effet produit chez le destinataire |

**Les performatifs utilisés** et leur correspondance avec la taxonomie de Searle :

| `type` | Type Searle | Sens |
|---|---|---|
| `CFP` | Directif | « Call For Proposal » — demande un prix |
| `PROPOSE` | Promissif | engagement sur un prix proposé |
| `ACCEPT` | Déclaratif | accord — le contrat est formé |
| `REJECT` | Déclaratif | refus — la négociation est rompue |
| `INFORM` | Représentatif | information d'un fait (coalition formée) |
| `SUBSCRIBE` | Directif | demande d'inscription auprès du broker |

**Pourquoi ce design plutôt que de simples appels de fonction ?**
Parce que l'envoi d'un `Message` est **asynchrone et déclaratif** : l'émetteur ne
contrôle pas la réaction du destinataire, il exprime seulement une **intention**.
C'est la condition même de l'autonomie des agents. Des appels de fonction directs
auraient couplé fortement les agents et brisé cette autonomie.

---

## 4. Partie 1 — La négociation bilatérale

Scénario de base : **Alice (acheteuse) ↔ AirFrance (vendeur)**. Le protocole suivi est
celui de **Rubinstein — les offres alternées** (C2, p.7).

### 4.1 `SellerAgent` — le vendeur

```python
def __init__(self, name, min_price, release_date):
    super().__init__(name)
    self.min_price     = min_price
    self.release_date  = release_date
    self.current_offer = min_price * 1.4   # part 40% au-dessus du minimum
```

**Choix de l'offre initiale `min_price * 1.4`** : le vendeur ne révèle jamais son prix
plancher. Il démarre **40 % au-dessus** pour se ménager une marge de négociation, puis
concède progressivement. C'est une stratégie d'ancrage classique.

**Le module de raisonnement `receive_message` :**

```python
if message.type == "CFP":
    # un client demande un prix → on propose notre offre courante
    return Message(self, message.sender, "PROPOSE", {"price": self.current_offer})

elif message.type == "PROPOSE":
    buyer_offer = message.content["price"]
    if buyer_offer >= self.min_price:
        # l'offre couvre notre minimum → on accepte
        return Message(self, message.sender, "ACCEPT", {"price": buyer_offer})
    else:
        # Concession Monotone : on baisse de 10%, jamais sous le minimum
        self.current_offer = max(self.min_price, self.current_offer * 0.90)
        return Message(self, message.sender, "PROPOSE", {"price": self.current_offer})
```

**Le Monotonic Concession Protocol (C2, p.11)** est appliqué ici :
> « À l'étape u+1, un agent ne peut soumettre une moins bonne proposition pour l'autre
> agent que celle déjà soumise à l'étape u. »

La ligne clé est `max(self.min_price, self.current_offer * 0.90)` :
- `* 0.90` → le vendeur **concède** 10 % à chaque tour (le prix baisse, c'est meilleur
  pour l'acheteur → concession monotone respectée) ;
- `max(self.min_price, ...)` → garantit la **rationalité individuelle** (C3a, p.34) :
  le vendeur **ne vend jamais à perte**. C'est la borne qui assure aussi la
  **terminaison** : la concession est bornée par le bas.

### 4.2 `BuyerAgent` — l'acheteur (cœur de la négociation)

```python
def __init__(self, name, budget, deadline, blacklist=None, preferred=None):
    self.budget        = budget
    self.deadline      = deadline
    self.blacklist     = blacklist if blacklist is not None else []
    self.preferred     = preferred if preferred is not None else []
    self.max_bids      = 6              # contrainte TP : max 6 soumissions
    self.bid_count     = 0
    self.current_offer = budget * 0.6   # part à 60% du budget
```

**Choix de l'offre initiale `budget * 0.6`** : l'acheteur part **bas** (60 % de son
budget) pour se ménager une marge de remontée, exactement symétrique à la stratégie
du vendeur. C'est la *« valeur de départ »* mentionnée dans l'énoncé du TP.

**Les contraintes du TP encodées :**
- `max_bids = 6` → *« un agent ne peut dépasser 6 soumissions »*. C'est le **point de
  rupture** : au-delà, l'agent abandonne (REJECT). Cela modélise le coût du conflit dans
  la stratégie de Zeuthen (C2, p.16) et garantit la **terminaison**.
- l'augmentation de l'offre est **plafonnée à 10 %** par tour (voir §5.2).

**Le raisonnement `receive_message` se lit comme une cascade de priorités** :

```python
# 0.  préférence négative → refus catégorique (voir §5.1)
# 0b. préférence positive → acceptation directe
# 1.  prix ≤ budget       → ACCEPT
# 2.  bid_count > 6        → REJECT (abandon)
# 3.  sinon               → contre-offre avec concession dynamique (voir §5.2)
```

**Pourquoi cet ordre ?** Les préférences (étape 0) sont **non négociables** et doivent
court-circuiter tout calcul économique. Vient ensuite la décision rationnelle
(budget), puis la contrainte de terminaison (max bids), et enfin la concession.
L'ordre encode une **hiérarchie de décision** du plus catégorique au plus négociable.

### 4.3 La boucle de négociation (dans `Entry.py`)

```python
while current_msg and current_msg.type not in ["ACCEPT", "REJECT"] and turns < MAX_TURNS:
    reply_msg     = next_receiver.receive_message(current_msg)
    current_msg   = reply_msg
    if current_msg:
        next_receiver = current_msg.receiver
    turns += 1
```

**Le protocole de Rubinstein** (C2, p.7) : les deux agents se renvoient tour à tour la
balle. À chaque itération, le destinataire courant traite le message et renvoie sa
réponse, qui devient le message suivant. La boucle s'arrête sur `ACCEPT`/`REJECT`.

**Le garde-fou `turns < MAX_TURNS`** : ajout défensif. Même si la théorie garantit la
convergence (via les concessions monotones bornées), on borne explicitement le nombre
de tours pour éviter toute boucle infinie en cas de paramétrage incohérent. C'est une
bonne pratique de robustesse.

**Hypothèse fondamentale qui garantit la convergence** (C2, p.9) :
> « Le désaccord est la plus mauvaise situation pour les agents. »

Les deux agents ont donc intérêt à converger. Si l'accord existe (zone de recouvrement
budget/prix), il est **Pareto-optimal** (C2, p.14).

---

## 5. Partie 1 — Préférences et concession dynamique

### 5.1 Préférences : `blacklist` et `preferred` (C1, p.51)

L'énoncé demande que l'acheteur exprime *« sa préférence pour certaines compagnies et
son refus pour d'autres »*. On le modélise par deux listes :

```python
# étape 0 — refus catégorique, AVANT tout calcul de prix
if seller_name in self.blacklist:
    return Message(self, message.sender, "REJECT",
                   {"reason": f"{seller_name} blacklisted"})

# étape 0b — compagnie préférée, on accepte direct si dans le budget
if seller_name in self.preferred and seller_price <= self.budget:
    return Message(self, message.sender, "ACCEPT", {"price": seller_price})
```

**Pourquoi évaluer la blacklist en premier ?**
C'est un **acte déclaratif** au sens de Searle (C1, p.51) : l'agent *déclare* son refus,
ce n'est **pas** un calcul d'utilité. Même un billet gratuit serait refusé si le vendeur
est blacklisté. En plaçant ce test avant la comparaison au budget, on garantit que la
**préférence qualitative prime sur le calcul économique** — exactement ce qu'exige
l'énoncé. C'est démontré au Scénario 3 : Eve refuse AirFrance à 350 € alors qu'elle a
700 € de budget.

### 5.2 Concession dynamique : le facteur d'escompte de Rubinstein (C2, p.10)

L'énoncé précise que la fréquence/intensité des concessions peut dépendre d'une fonction
choisie par l'agent. On l'indexe sur la **pression temporelle** (proximité de la deadline).

**Méthode `_parse_deadline`** — convertit la chaîne `"01-Dec"` ou `"01-Dec-2026"` en date :

```python
for fmt in ("%d-%b-%Y", "%d-%b"):
    try:
        dt = datetime.strptime(self.deadline, fmt)
        if fmt == "%d-%b":                       # année absente → on la déduit
            dt = dt.replace(year=datetime.today().year)
            if dt < datetime.today():            # date déjà passée → année suivante
                dt = dt.replace(year=dt.year + 1)
        return dt
    except ValueError:
        continue
return None
```

**Pourquoi gérer deux formats et l'année implicite ?** Pour rendre l'agent robuste aux
entrées : l'énoncé donne des deadlines courtes (`"01-Dec"`). Sans inférence d'année, une
deadline « déjà passée cette année » serait mal interprétée. Le `try/except` évite tout
crash sur une chaîne mal formée (retour `None` → comportement de repli).

**Méthode `_compute_concession_rate`** — le cœur du facteur d'escompte :

```python
days_remaining = (deadline_dt - today).days
urgency        = max(0.0, 1.0 - days_remaining / 30.0)   # ∈ [0, 1]
rate           = 0.02 + urgency * 0.08                    # ∈ [2%, 10%]
```

**Lien avec le cours (C2, p.10)** — Rubinstein associe à chaque agent un facteur
d'escompte $d_i \in [0, 1[$ :
> « Plus dᵢ sera proche de 1, plus l'agent i continuera la négociation. »

On **traduit** cette idée :

| Situation | `days_remaining` | `urgency` | `rate` | Interprétation Rubinstein |
|---|---|---|---|---|
| deadline lointaine (>30 j) | > 30 | 0.0 | **2 %** | $d_i \approx 1$ → agent patient |
| deadline dans 15 j | 15 | 0.5 | **6 %** | escompte modéré |
| deadline dans 5 j | 5 | 0.83 | **~8.7 %** | $d_i$ faible → impatient |
| deadline dépassée | ≤ 0 | 1.0 | **10 %** | $d_i \to 0$ → concession maximale |

**Pourquoi la borne supérieure à 10 % ?** L'énoncé impose : *« une offre ne pourra
augmenter de plus de 10 % d'une itération à l'autre »*. La formule `0.02 + urgency*0.08`
est mathématiquement bornée par 10 %, ce qui **respecte la contrainte par construction**.
Ce taux ne sert pas directement de concession : il fixe le **plafond** `max_rate`. C'est
la stratégie de Zeuthen (§5.3) qui décide de la concession réelle à l'intérieur de ce plafond.

---

### 5.3 Stratégie de Zeuthen : qui concède et de combien ? (C2, p.13-17)

La concession dynamique (§5.2) dit *jusqu'où* on peut concéder (plafond temporel). La
**stratégie de Zeuthen** répond à la question centrale de la négociation bilatérale :
*à chaque tour, lequel des deux agents doit faire une concession ?* La réponse de Zeuthen :
**celui dont le risque de rompre la négociation (provoquer le conflit) est le plus faible.**

**Méthode `_zeuthen_risk`** — calcule le risque de conflit de l'acheteur :

```python
u_mine     = self.budget - my_offer       # u_i(d_i) : utilité si MON offre passe
u_theirs   = self.budget - their_offer    # u_i(d_j) : utilité si j'accepte LEUR offre
u_conflict = -self.budget                 # cours : 0 ; ici -budget → risque borné [0,1]

denom = u_mine - u_conflict
if denom <= 0:
    return 1.0
risk = (u_mine - u_theirs) / denom        # ∈ [0, 1]
return max(0.0, min(1.0, risk))
```

**Lien avec le cours (C2, p.16).** Zeuthen définit le risque de l'agent $i$ comme

$$ \boxed{\;\text{risk}_i = \frac{u_i(d_i) - u_i(d_j)}{u_i(d_i)}\;}
\qquad\text{(formule du cours, à reproduire à l'écrit)} $$

où $d_i$ = mon offre, $d_j$ = leur offre. Cette forme **suppose implicitement
$u_i(\text{conflit}) = 0$** : le dénominateur $u_i(d_i) - u_i(\text{conflit})$ se réduit
alors à $u_i(d_i)$. L'**utilité de l'acheteur** est son gain : $u(p) = \text{budget} - p$.

**Variante implémentée dans le code (plus robuste).** On garde la forme générale du
risque mais on **pénalise le conflit** par $u(\text{conflit}) = -\text{budget}$ au lieu
de $0$ :

$$ \text{risk}_i = \frac{u_i(d_i) - u_i(d_j)}{u_i(d_i) - u_i(\text{conflit})}
   = \frac{u_i(d_i) - u_i(d_j)}{u_i(d_i) + \text{budget}} $$

**Pourquoi cet écart assumé ?** Dans ce TP, l'acheteur ne fait une contre-offre que
lorsque `seller_price > budget` (sinon il accepte directement). Donc
$u_i(d_j) = \text{budget} - \text{seller\_price} < 0$ : accepter l'offre adverse serait
*pire* que le conflit si $u(\text{conflit}) = 0$. La formule du cours donne alors
$\text{risk}_i \geq 1$ (plafonné à 1) → l'acheteur **ne concéderait jamais**, ce qui
viderait de leur sens les Scénarios 1 et 4. La pénalité $-\text{budget}$ garde un risque
**gradué dans $[0,1]$** sans changer l'interprétation. Les deux formules coïncident dès
que $u(\text{conflit}) = 0$ ; ce sont deux conventions admises dans la littérature.

> **À retenir pour l'examen :** écrire la formule encadrée du cours
> ($\text{risk}_i = \frac{u_i(d_i) - u_i(d_j)}{u_i(d_i)}$, $u(\text{conflit})=0$). Le code
> en utilise une variante bornée $[0,1]$ pour rester démonstratif sur ce scénario précis.

**Interprétation :**

| `risk` | Signification | Décision |
|---|---|---|
| proche de **0** | l'agent a beaucoup à perdre au conflit | il **concède** (≈ plafond) |
| proche de **1** | l'agent a peu à perdre | il **tient bon** (concession nulle) |

**Intégration dans la contre-offre :**

```python
risk     = self._zeuthen_risk(self.current_offer, seller_price)
max_rate = self._compute_concession_rate()   # plafond temporel ∈ [2%, 10%]
rate     = max_rate * (1.0 - risk)           # ∈ [0, max_rate] ≤ 10%
self.current_offer = min(self.budget, self.current_offer * (1 + rate))
```

`min(self.budget, ...)` garantit que l'acheteur **ne dépasse jamais son budget**
(rationalité individuelle), et `rate ≤ max_rate ≤ 10 %` respecte la contrainte de l'énoncé.

**Validation (Scénario 1).** Alice (budget 500€) reçoit 560€ : `risk = 0.37` → concession
+1.3 % ; au tour suivant 504€ : `risk = 0.29` → +1.4 %. Elle remonte ses offres
progressivement et le vendeur (concession monotone) descend, jusqu'à l'accord à **453.60€**.
Le Scénario 4 illustre le plafond temporel : Frank (deadline urgente) peut concéder jusqu'à
~9 %/tour, Grace (deadline lointaine) jusqu'à 2 %/tour.

---

## 6. Partie 1 — Formation de coalitions (Ketchpel)

### 6.1 `BrokerAgent` — le Directory Facilitator

Le broker joue le rôle de **point de rendez-vous** : il regroupe les acheteurs par
destination, puis crée une coalition quand un seuil est atteint. C'est le **mécanisme de
Ketchpel** (C3a, p.62-68).

```python
def __init__(self, name):
    super().__init__(name)
    self.subscriptions = {}    # {"Tokyo": [agent1, agent2, ...]}
```

**Méthode `receive_message`** — l'inscription :

```python
if message.type == "SUBSCRIBE":
    destination = message.content["destination"]
    buyer       = message.sender
    self.subscriptions.setdefault(destination, []).append(buyer)
    self.check_for_coalition(destination)
```

> **Bug corrigé ici.** La version initiale testait `message.performative`, attribut qui
> **n'existe pas** dans `Message` (lequel définit `self.type`). Ce bug provoquait une
> `AttributeError` et empêchait **toute** formation de coalition. Correction :
> `message.performative` → `message.type`. C'est conforme à la force illocutoire
> d'Austin (C1, p.56) qui est bien portée par l'attribut `type`.

**Méthode `check_for_coalition`** — la règle métier :

```python
if len(group) == 4:
    self.form_coalition(group, destination, discount=0.20)   # 4 → 20%
    self.subscriptions[destination] = []
elif len(group) == 3:
    self.form_coalition(group, destination, discount=0.10)   # 3 → 10%
    self.subscriptions[destination] = []
```

**Lien avec la super-additivité (C3a, p.31)** : plus la coalition est grande, plus la
remise garantie est forte (3 → 10 %, 4 → 20 %). Cela **justifie rationnellement** la
coopération : `v({3 agents}) = 10 % > v({singletons}) = 0 %`.

**Limite assumée** (héritée du CNP, C2, p.28-32) : dès que le seuil de 3 est atteint, la
coalition se forme **immédiatement** et la liste est vidée. C'est un **engagement
glouton** : le broker ne patiente pas pour voir si un 4ᵉ agent (meilleure remise) arrive.
Cette sous-optimalité est précisément ce que la Partie 2 vient corriger (voir §7 et le
Scénario 6).

### 6.2 `CoalitionLeaderAgent` — l'agent émergent

Quand une coalition se forme, le broker **crée dynamiquement** un agent qui la représente.
C'est l'**émergence d'une organisation** (C3a, p.11-16) : une entité qui n'existait pas
a priori dans le système apparaît et se comporte comme un agent individuel.

```python
def __init__(self, name, members, discount, v_func=None):
    self.members      = members
    self.discount     = discount
    self.v_func       = v_func                       # optionnel — active Shapley
    self.total_budget = sum(m.budget for m in members)
    self.budget       = self.total_budget / len(members)   # budget moyen
```

**Pourquoi `v_func=None` par défaut ?** C'est un paramètre **optionnel**. Dans les
scénarios simples (2, 3), aucune fonction caractéristique n'est passée → pas de calcul
de Shapley. Dans le Scénario 6, on passe `v_func=v` → les transferts de tokens sont
calculés après l'accord. Ce design évite de casser les appels existants tout en
permettant la fonctionnalité avancée. C'est de l'**extension non intrusive**.

**Méthode `receive_message`** : le leader **réagit exactement comme un acheteur**
(même logique budget / max bids / concession à 10 %). Le groupe est donc traité comme
un **agent unique** dans les négociations suivantes — c'est le principe de Ketchpel :
> « le processus est répété avec cette paire qui joue le rôle d'un agent individuel ».

**Méthode `negotiate_for_group`** — le déroulé :

1. calcule le **prix plancher du vendeur** avec et sans coalition :
   ```python
   avg_budget       = self.total_budget / len(self.members)
   seller_min_price = avg_budget * 0.7 * (1 - self.discount)   # remise appliquée
   ```
   La réduction de coalition `(1 - discount)` **abaisse réellement** le plancher de
   négociation → bénéfice tangible de la coopération.
2. lance une **boucle de Rubinstein** identique à la négociation individuelle, mais le
   leader négocie pour tout le groupe ;
3. en cas d'accord, **répartit le prix** entre les membres :
   ```python
   share = final_price / len(self.members)   # part égale par défaut
   ```
4. si `v_func` est fourni, appelle `print_shapley_transfers` pour la répartition
   **équitable selon Shapley** (voir §8) ;
5. affiche le **gain garanti** par la coalition (plancher sans coalition − plancher
   avec coalition).

**Pourquoi répartir d'abord en parts égales ?** Quand les membres sont
**interchangeables** (contributions identiques), la part égale **est** la valeur de
Shapley (axiome de symétrie, C3a p.38). La répartition Shapley (§8) ne diffère que
lorsque les contributions sont inégales.

---

## 7. Partie 2 — Génération de structure de coalitions optimale (DP / IDP / IP)

**Fichier : `CoalitionStructureSearch.py`.**

### 7.1 Le problème

Étant donné $n$ agents et une **fonction caractéristique** $v : 2^A \to \mathbb{R}$, on
cherche la **partition** (structure de coalitions) qui maximise la valeur totale :

$$SC^* = \arg\max_{SC \in \mathcal{S}} \; V(SC), \qquad V(SC) = \sum_{c \in SC} v(c)$$

**Pourquoi ne pas énumérer toutes les partitions (force brute) ?**
Le nombre de partitions de $n$ éléments est le **nombre de Bell** $B(n)$ :
$B(10) = 115\,975$, $B(15) > 10^9$. L'explosion combinatoire rend la force brute
**intraitable** dès $n \approx 15$. D'où les trois algorithmes du cours, chacun avec une
stratégie différente.

### 7.2 Fonctions utilitaires

```python
def _v_idx(agents, v_named, S_indices):
    # convertit un frozenset d'INDICES en un frozenset de NOMS, puis évalue v
    return v_named(frozenset(agents[i] for i in S_indices))

def _all_subsets(n):
    # génère tous les sous-ensembles non vides de {0,...,n-1}, classés par taille
    for size in range(1, n + 1):
        for combo in combinations(range(n), size):
            yield frozenset(combo)
```

**Pourquoi travailler sur des indices entiers plutôt que sur les noms ?**
Les `frozenset` d'entiers sont des clés de dictionnaire **rapides et légères** pour la
mémoïsation. On ne reconvertit en noms (`agents[i]`) qu'au moment d'évaluer `v` ou
d'afficher le résultat. C'est une séparation **calcul / présentation** efficace.

### 7.3 Algorithme 1 — DP (Dynamic Programming, C3b slides 3-8)

**Référence** : Yeh 1986. **Idée** : l'**équation de Bellman**.

$$f(C) = \max\Big( v(C),\; \max_{\emptyset \ne T \subsetneq C}\big[f(T) + f(C \setminus T)\big]\Big)$$

La meilleure partition de $C$ est soit $C$ entière, soit la meilleure des découpes en
deux sous-coalitions, **chacune déjà résolue de façon optimale**.

```python
def dp_search(agents, v):
    f = {}        # mémoïsation : frozenset d'indices → (valeur, structure)
    count = 0
    for size in range(1, n + 1):                 # ① bottom-up : tailles croissantes
        for combo in combinations(range(n), size):
            C = frozenset(combo)
            count += 1
            opt_val, opt_struct = _v_idx(agents, v, C), [C]   # ② C non coupée
            if size >= 2:
                pivot  = min(C)                  # ③ pivot toujours dans C1
                others = sorted(C - {pivot})
                for k1 in range(1, size):
                    for sub in combinations(others, k1 - 1):
                        C1 = frozenset([pivot] + list(sub))
                        C2 = C - C1
                        v1, s1 = f[C1]           # ④ sous-problèmes déjà mémoïsés
                        v2, s2 = f[C2]
                        if v1 + v2 > opt_val:
                            opt_val, opt_struct = v1 + v2, s1 + s2
            f[C] = (opt_val, opt_struct)
    val, struct = f[frozenset(range(n))]
    return val, [frozenset(agents[i] for i in c) for c in struct], count
```

**Les quatre points clés :**

- **① Ordre bottom-up** : on traite les coalitions par taille croissante. Garantie : quand
  on calcule $f(C)$, **tous** les sous-ensembles $f(C_1), f(C_2)$ sont **déjà** dans `f`.
  C'est la condition de validité de la programmation dynamique.
- **② Cas de base** : la meilleure partition initiale est $C$ non coupée, de valeur $v(C)$.
- **③ Astuce du pivot** : le plus petit élément de $C$ est **toujours** placé dans $C_1$.
  Sans cela, on testerait chaque bipartition deux fois ($(C_1, C_2)$ et $(C_2, C_1)$).
  Le pivot **divise par deux** le travail et évite les doublons.
- **④ Mémoïsation** : `f[C1]` et `f[C2]` sont lus en $O(1)$. Chaque sous-problème est
  résolu **une seule fois**.

**Complexité** : $O(3^n)$ en temps, $O(2^n)$ en espace.
**Pourquoi $3^n$ ?** Pour chaque élément, il est soit dans $C_1$, soit dans $C_2$, soit
hors de $C$ → 3 possibilités → $3^n$ couples $(C_1, C_2)$ examinés au total.

### 7.4 Algorithme 2 — IDP (Improved DP + UB-Pruning, C3b slides 11-15)

**Référence** : Rahwan & Jennings, AAMAS 2007. **Idée** : même base que DP, mais on
**élague** des familles entières de découpes grâce à des **bornes supérieures**.

```python
def idp_search(agents, v):
    f, UB = {}, {}
    count = pruned_pairs = 0
    for size in range(1, n + 1):
        UB[size] = 0.0
        for combo in combinations(range(n), size):
            C = frozenset(combo)
            opt_val, opt_struct = _v_idx(agents, v, C), [C]
            if size >= 2:
                pivot  = min(C)
                others = sorted(C - {pivot})
                for k1 in range(1, size):
                    k2 = size - k1
                    ub_k1, ub_k2 = UB.get(k1, 0.0), UB.get(k2, 0.0)
                    # ───── ÉLAGAGE ─────
                    if ub_k1 + ub_k2 <= opt_val:
                        pruned_pairs += 1
                        continue            # on saute TOUTE la paire (k1, k2)
                    # ───────────────────
                    for sub in combinations(others, k1 - 1):
                        C1 = frozenset([pivot] + list(sub))
                        C2 = C - C1
                        v1, s1 = f[C1]; v2, s2 = f[C2]
                        if v1 + v2 > opt_val:
                            opt_val, opt_struct = v1 + v2, s1 + s2
            f[C] = (opt_val, opt_struct)
            UB[size] = max(UB[size], opt_val)   # mise à jour incrémentale de la borne
    val, struct = f[frozenset(range(n))]
    return val, [...], count, pruned_pairs
```

**Le mécanisme d'élagage, en détail :**

- `UB[k]` = **meilleure valeur** $f(C)$ observée parmi **toutes** les coalitions de
  taille $k$. C'est donc une **borne supérieure** sur $f(C_1)$ pour tout $C_1$ de taille
  $k$ : $\forall C_1, |C_1|=k : f(C_1) \le UB[k]$.
- Avant de générer les combinaisons exactes pour une découpe en tailles $(k_1, k_2)$, on
  teste : `if UB[k1] + UB[k2] <= opt_val: continue`.

**Preuve de correction de l'élagage :**
Pour tout $C_1$ de taille $k_1$ : $f(C_1) \le UB[k_1]$.
Pour tout $C_2 = C \setminus C_1$ de taille $k_2$ : $f(C_2) \le UB[k_2]$.
Donc $f(C_1) + f(C_2) \le UB[k_1] + UB[k_2]$. Si cette somme est déjà $\le$ au meilleur
résultat connu `opt_val`, **aucune** découpe de tailles $(k_1, k_2)$ ne peut améliorer
$f(C)$ → on les ignore **toutes** sans en générer une seule. $\blacksquare$

**Gain mesuré** : sur 5 agents, **37 paires de tailles** sont élaguées sans générer la
moindre combinaison. Dans le pire cas (élagage nul), l'IDP reste en $O(3^n)$, identique
au DP — l'élagage ne peut donc **jamais dégrader** les performances.

### 7.5 Algorithme 3 — IP (Integer Linear Programming, C3b slides 16-21)

**Référence** : Sandholm et al., AAAI 1998. **Idée** : reformuler SC* comme un
**programme linéaire en nombres entiers** (ILP) et déléguer à un solveur professionnel.

**Modèle mathématique :**

$$
\begin{aligned}
\text{Variables :}\quad & x_C \in \{0, 1\} \;\; \forall C \subseteq A,\, C \ne \emptyset\\
\text{Maximiser :}\quad & \sum_{C} v(C)\, x_C\\
\text{Sous contraintes :}\quad & \sum_{C \ni a_i} x_C = 1 \quad \forall a_i \in A
\end{aligned}
$$

La contrainte d'égalité impose que **chaque agent appartienne à exactement une
coalition** : les coalitions sélectionnées forment donc une **partition**. C'est un
problème d'**Exact Cover**.

```python
def ip_search(agents, v):
    all_coalitions = list(_all_subsets(n))            # 2^n − 1 variables
    m      = len(all_coalitions)
    values = np.array([_v_idx(agents, v, C) for C in all_coalitions])

    A = np.zeros((n, m))                              # matrice de contraintes
    for j, C in enumerate(all_coalitions):
        for i in C:
            A[i, j] = 1.0                             # agent i ∈ coalition j

    result = milp(
        c           = -values,                        # milp MINIMISE → on nie l'objectif
        constraints = LinearConstraint(A, lb=np.ones(n), ub=np.ones(n)),  # = 1
        integrality = np.ones(m),                     # toutes les variables entières
        bounds      = Bounds(lb=0.0, ub=1.0)          # x_C ∈ {0,1}
    )
    selected   = [j for j in range(m) if result.x[j] > 0.5]
    opt_val    = -result.fun                          # on annule la négation
    opt_struct = [frozenset(agents[i] for i in all_coalitions[j]) for j in selected]
    return opt_val, opt_struct, m
```

**Points techniques à expliquer :**

- **`c = -values`** : `scipy.optimize.milp` **minimise** par convention. On veut
  **maximiser** $\sum v(C)x_C$, donc on minimise $-\sum v(C)x_C$, puis on récupère
  `opt_val = -result.fun`.
- **`LinearConstraint(A, lb=1, ub=1)`** : encode $\sum_{C \ni a_i} x_C = 1$. La matrice
  `A[i,j]=1` ssi l'agent $i$ est dans la coalition $j$ ; la ligne $i$ somme donc les
  variables des coalitions contenant l'agent $i$, et on l'égalise à 1.
- **`integrality = np.ones(m)`** + **`Bounds(0,1)`** : force $x_C \in \{0,1\}$ (variables
  binaires).
- **`result.x[j] > 0.5`** : test de sélection robuste aux erreurs d'arrondi flottant du
  solveur (une variable « à 1 » peut valoir `0.9999999`).

**Que fait le solveur HiGHS en interne ?** (C3b slides 17-19) :
1. **Relaxation LP** : relâche $x_C \in \{0,1\}$ en $x_C \in [0,1]$, résout par le
   Simplexe → borne supérieure.
2. **Branch-and-Bound** : branche sur les variables fractionnaires pour rétablir
   l'intégralité.
3. **Cutting Planes** : ajoute des coupes qui resserrent le polytope LP autour des
   solutions entières.

**Nombre de variables** : $2^n - 1$ (tous les sous-ensembles non vides). Pour $n = 5$ :
**31 variables, 5 contraintes**.

### 7.6 Comparaison des trois approches

| Critère | DP | IDP | IP (ILP) |
|---|---|---|---|
| Paradigme | impératif, Bellman | impératif + élagage | déclaratif (on décrit, le solveur résout) |
| Complexité pire cas | $O(3^n)$ | $O(3^n)$ (≤ DP en pratique) | Branch-and-Bound (exponentiel pire cas) |
| Mémoire | $O(2^n)$ | $O(2^n)$ | $O(2^n)$ variables |
| Optimalité | exacte ✅ | exacte ✅ | exacte ✅ |
| Atout | simple, lisible | élague sans coût | s'appuie sur un solveur très optimisé |

**Vérification croisée** dans `Entry.py` :
```python
assert abs(val_dp - val_idp) < 1e-9 and abs(val_dp - val_ip) < 1e-9
```
Les trois algorithmes **doivent** converger vers la **même** valeur optimale (ils sont
tous exacts). L'assertion sert de **test de non-régression** : si un algo divergeait, le
programme s'arrêterait immédiatement.

---

## 8. Partie (c) — Valeur de Shapley et transferts de tokens

Une fois SC* trouvée et le prix négocié, comment **répartir équitablement** le coût entre
les membres d'une coalition aux contributions **inégales** ? Réponse du cours : la
**valeur de Shapley** (C3a, p.36-45).

### 8.1 `shapley_value` — la contribution marginale moyenne

$$\varphi_i(v) = \sum_{S \subseteq c \setminus \{a_i\}}
\frac{|S|!\,(|c| - |S| - 1)!}{|c|!}\,\big[v(S \cup \{a_i\}) - v(S)\big]$$

```python
def shapley_value(agent, coalition, v):
    from math import factorial
    agents_in_c = sorted(coalition)
    n      = len(agents_in_c)
    others = [a for a in agents_in_c if a != agent]
    phi    = 0.0
    for size in range(len(others) + 1):
        for S in combinations(others, size):
            S_set  = frozenset(S)
            weight = factorial(size) * factorial(n - size - 1) / factorial(n)
            phi   += weight * (v(S_set | {agent}) - v(S_set))
    return phi
```

**Lecture de la formule :**
- $v(S \cup \{a_i\}) - v(S)$ = la **contribution marginale** de l'agent $a_i$ lorsqu'il
  rejoint la coalition partielle $S$.
- $\dfrac{|S|!\,(|c|-|S|-1)!}{|c|!}$ = la **probabilité** que $a_i$ rejoigne précisément
  après les agents de $S$, sur l'ensemble des $|c|!$ ordres d'arrivée possibles.
- $\varphi_i(v)$ = la **moyenne** de la contribution marginale de $a_i$ sur **toutes** les
  permutations d'entrée. C'est une mesure d'équité fondée sur l'apport réel.

**Propriétés garanties** (axiomes de Shapley, C3a p.37-38) :

| Axiome | Énoncé | Conséquence |
|---|---|---|
| **Efficacité** | $\sum_i \varphi_i = v(c)$ | toute la valeur est distribuée |
| **Symétrie** | agents interchangeables → $\varphi_i = \varphi_j$ | parts égales si apports égaux |
| **Agent muet** | apport nul → $\varphi_i = 0$ | on ne paie pas un agent inutile |
| **Additivité** | $\varphi(v+w) = \varphi(v) + \varphi(w)$ | linéarité sur les jeux |

### 8.2 `print_shapley_transfers` — les transferts de tokens

```python
def print_shapley_transfers(coalition, v, total_price):
    n   = len(coalition)
    v_c = v(frozenset(coalition))
    if v_c == 0:
        return                                   # garde : pas de valeur à répartir
    equal_share = total_price / n
    avg_phi     = v_c / n                         # contribution moyenne
    shapley     = {a: shapley_value(a, frozenset(coalition), v) for a in coalition}
    for a in coalition:
        phi     = shapley[a]
        token   = phi - avg_phi                   # écart à la contribution moyenne
        payment = equal_share - token             # un atout paie MOINS que la part égale
        # token > 0 → atout (reçoit) ; token < 0 → fardeau (envoie) ; token = 0 → moyenne
```

**Le principe des tokens (jeu à utilité transférable, C3a p.20) :**

$$\text{Token}_i = \varphi_i(v) - \frac{v(c)}{n}, \qquad
\text{Part payée}_i = \underbrace{\tfrac{P}{n}}_{\text{part égale}} - \text{Token}_i$$

Le token mesure l'**écart entre la contribution réelle de l'agent** $\varphi_i(v)$ **et la
contribution moyenne** $v(c)/n$. Cet écart est ensuite appliqué comme remise (ou surcoût)
sur la part monétaire égale :

- $\text{Token}_i > 0$ → l'agent contribue **plus** que la moyenne → c'est un **atout** →
  il **reçoit** un token → il **paie moins** que la part égale.
- $\text{Token}_i = 0$ → contribution exactement moyenne (ou agent **dummy** sans apport
  marginal) → il **paie la part égale**.
- $\text{Token}_i < 0$ → l'agent contribue **moins** → c'est un **fardeau** → il **envoie**
  un token → il **paie plus**.
- $\sum_i \text{Token}_i = \sum_i \varphi_i(v) - v(c) = 0$ (axiome d'efficacité) → les
  transferts sont à **somme nulle**, donc $\sum_i \text{Part payée}_i = P$ : on répartit
  exactement le prix total.

**La garde `if v_c == 0: return`** : si la coalition n'a aucune valeur (ex. singleton),
il n'y a aucune valeur à répartir. On sort proprement.

**Validation (Scénario 6, coalition {Bob, Carol, Eve}, $v(c)=201.60$, moyenne $=67.20$) :**

| Agent | $\varphi_i(v)$ | Token | Part payée |
|---|---|---|---|
| Bob | 68.20 | **+1.00** (atout) | 159.98€ (< part égale) |
| Carol | 66.95 | −0.25 (fardeau) | 161.23€ |
| Eve | 66.45 | −0.75 (fardeau) | 161.73€ |

On vérifie $\sum$ Token $= 0$ et $\sum$ Part payée $= P$.

**Pourquoi Shapley plutôt qu'une simple part égale ?**
La part égale est **injuste** quand les apports diffèrent : un agent qui débloque la
remise (gros budget) devrait être compensé par rapport à un agent quasi passager.
Shapley est l'**unique** répartition qui satisfait simultanément les quatre axiomes
d'équité — c'est le résultat central du cours C3a. Lorsque les agents sont
interchangeables, Shapley **redonne** la part égale (axiome de symétrie, token = 0) : la
part égale est donc un **cas particulier** de Shapley, pas une alternative.

---

## 9. Les 6 scénarios de démonstration

`Entry.py` orchestre 6 scénarios qui couvrent l'intégralité du TP :

| # | Scénario | Concept démontré | Référence |
|---|---|---|---|
| 1 | Alice ↔ AirFrance | négociation bilatérale Rubinstein | C2 p.7 |
| 2 | Bob, Carol, Dave → Tokyo | coalition Ketchpel (seuil 3 → 10 %) | C3a p.62 |
| 3 | Eve blackliste AirFrance | acte déclaratif de refus | C1 p.51 |
| 4 | Frank (urgent) vs Grace (patiente) | facteur d'escompte $d_i$ | C2 p.10 |
| 5 | 5 agents, DP/IDP/IP | structure optimale SC* | C3b |
| 6 | Ketchpel glouton vs IDP | comparaison + 3 stratégies | C3b |

### 9.1 Scénario 5 — le jeu **non super-additif**

```python
DISCOUNT = {1: 0.00, 2: 0.05, 3: 0.12, 4: 0.08, 5: 0.06}
def v(coalition):
    return sum(BUDGETS[a] for a in coalition) * DISCOUNT.get(len(coalition), 0.08)
```

**Choix délibéré** : les remises **ne croissent pas** avec la taille (un quatuor à 8 %
rapporte moins qu'un trio à 12 %, car l'overhead de coordination dépasse le gain). Le jeu
est donc **non super-additif** : la grand coalition **n'est pas** optimale.

```
v({Bob,Carol,Eve}) + v({Alice,Dave}) = 201.60 + 49.00 = 250.60   ← SC*
v({les 5})                                              = 159.60   ← sous-optimal
```

Les trois algorithmes trouvent $SC^* = \{\{Alice, Dave\}, \{Bob, Carol, Eve\}\}$ avec
$V(SC^*) = 250.60$. **C'est la démonstration que l'algorithme est nécessaire** : la
solution intuitive (tout le monde ensemble) est battue de **57 %**.

### 9.2 Scénario 6 — pourquoi le glouton de Ketchpel est sous-optimal

| Stratégie | V(Ketchpel glouton) | V(IDP optimal) | Écart |
|---|---|---|---|
| S1 — arrivée simultanée | 248.50 | **250.60** | +0.8 % |
| S2 — arrivée décalée | 198.00 | **250.60** | **+26.6 %** |
| S3 — jeu super-additif | n/a | **798.00** (grand coalition) | — |

**Stratégie 2 (la plus parlante)** : ordre d'arrivée Alice → Bob → Carol → Dave → Eve.
Le broker (seuil 3) forme `{Alice,Bob,Carol}` dès le 3ᵉ agent **et vide la liste**. Dave
et Eve arrivent ensuite **seuls** → seuil jamais atteint → **singletons** (valeur 0).
Résultat : le glouton perd 26.6 % par rapport à l'IDP, **uniquement** à cause de l'ordre
d'arrivée. L'IDP, lui, est **indépendant de l'ordre** : il calcule globalement.

**Stratégie 3** : avec des remises **strictement croissantes**
(`{1:0%, 2:5%, 3:10%, 4:20%, 5:30%}`), le jeu **est** super-additif et l'IDP retourne
**automatiquement la grand coalition** ($V = 798.00$). Cela illustre le théorème du cours
(C3a, p.31) : sur un jeu super-additif, la grand coalition est toujours optimale.

**Fermeture de la boucle (a)↔(b)** : la SC* trouvée par l'IDP est ré-injectée dans de
vrais `BuyerAgent` qui négocient réellement via `CoalitionLeaderAgent.negotiate_for_group()`,
avec calcul des transferts de Shapley. La théorie (Partie 2) pilote la simulation
(Partie 1).

---

## 10. Justification des choix de conception

Cette section répond explicitement à « **pourquoi cette approche et pas une autre** ».

| Décision | Alternative écartée | Justification |
|---|---|---|
| Communication par `Message` + `receive_message` | appels de fonction directs | préserve l'**autonomie** des agents (C1 p.23) ; couplage faible |
| `raise NotImplementedError` dans `Agent` | méthode vide | force chaque agent à définir sa **rationalité propre** |
| blacklist évaluée **avant** le budget | tout traiter par l'utilité | un refus est un **acte déclaratif** (C1 p.51), pas un calcul |
| concession **dynamique** (deadline) | taux fixe 10 % | modélise le **facteur d'escompte** $d_i$ (C2 p.10) ; agents réalistes |
| Shapley | part égale systématique | **équité** quand les apports diffèrent ; part égale = cas particulier |
| DP (pivot fixe) | énumérer toutes les bipartitions | évite les **doublons** $(C_1,C_2)/(C_2,C_1)$ → ×2 plus rapide |
| IDP (UB-Pruning) | DP seul | **élague** des familles entières ; jamais pire que DP |
| IP (ILP déclaratif) | tout coder à la main | délègue à un **solveur HiGHS** très optimisé (B&B + coupes) |
| force brute exclue | énumérer les partitions | $B(15) > 10^9$ → **intraitable** |
| `result.x[j] > 0.5` | `== 1` | robustesse aux **arrondis flottants** du solveur |
| garde `MAX_TURNS` | confiance en la convergence théorique | **robustesse** : pas de boucle infinie |
| `assert` de convergence DP/IDP/IP | aucune vérification | **test de non-régression** automatique |

**Synthèse pédagogique** : la solution illustre une montée en sophistication cohérente —
de l'agent réactif simple (C1), à la négociation stratégique (C2), à l'optimisation
combinatoire garantie (C3). Chaque algorithme de la Partie 2 améliore le précédent sur un
axe précis : DP rend le problème traitable, IDP l'accélère par élagage, IP le délègue à un
solveur industriel ; et tous **convergent vers le même optimum**, ce qui valide
l'implémentation.

---

## 11. Conclusion

Le projet couvre l'intégralité du programme du module :

- **C1** — agents autonomes, intentionnalité, actes de langage et FIPA-ACL
  (`Agent`, `Message`, préférences) ;
- **C2** — négociation par offres alternées de Rubinstein, concession monotone, stratégie
  de Zeuthen et facteur d'escompte (`BuyerAgent`, `SellerAgent`) ;
- **C3a** — jeux coalitionnels, super-additivité, mécanisme de Ketchpel et valeur de
  Shapley (`BrokerAgent`, `CoalitionLeaderAgent`, `shapley_value`) ;
- **C3b** — génération de structure de coalitions optimale par DP, IDP et IP
  (`CoalitionStructureSearch`).

La force de la solution est de **relier la théorie à la pratique** : les algorithmes
exacts de la Partie 2 calculent la coalition optimale, puis cette structure est jouée par
de vrais agents négociateurs de la Partie 1, avec une répartition équitable des gains par
la valeur de Shapley. Le Scénario 6 démontre quantitativement la **supériorité de
l'approche optimale (IDP)** sur le couplage glouton (jusqu'à +26.6 %), tout en confirmant
le théorème de la super-additivité.

---

### Références

| Concept | Auteur(s) | Source |
|---|---|---|
| Agents intelligents | Wooldridge & Jennings, 1995 | *Intelligent Agents*, LNAI 890 |
| Actes de langage | Austin 1962 ; Searle 1969 | *How to Do Things with Words* ; *Speech Acts* |
| Offres alternées / escompte | Rubinstein, 1982 | *Perfect Equilibrium in a Bargaining Model* |
| Stratégie de concession | Zeuthen 1930 ; Rosenschein & Zlotkin 1994 | *Rules of Encounter*, MIT Press |
| Contract Net Protocol | Smith, 1980 | IEEE Trans. on Computers |
| Mécanisme de coalition | Ketchpel, 1994 | *Forming Coalitions in the Face of Uncertain Rewards* |
| Valeur de Shapley | Shapley, 1953 | *A Value for n-Person Games* |
| DP / IP coalitions | Sandholm et al., 1998 | *Coalition Structure Generation*, AAAI/AIJ |
| IDP + UB-Pruning | Rahwan & Jennings, 2007 | AAMAS 2007 |
| Cours | Pr. Samir AKNINE | C1, C2, C3a, C3b — M1 Lyon 1, 2025-2026 |
