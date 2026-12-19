"""Condition D : contrôle déterministe des preuves, appliqué APRÈS l'adaptateur commun.

L'adaptateur fige le prompt système et impose le schéma TravelRequestDraft en sortie
contrainte : le modèle ne peut pas émettre de citations. Le validateur dérive donc lui-même
la preuve de chaque champ en la cherchant dans la demande courante. Les exemples récupérés
(demandes d'AUTRES utilisateurs) ne sont jamais une source valide.

Statuts par champ non nul et non par défaut :
  supported   : valeur retrouvée dans la demande (citation extraite) ;
  unverified  : aucun contrôle déterministe possible (voyageurs, profils, dates relatives...) ;
  unsupported : valeur absente de la demande -> champ remis à « inconnu » + clarification.
Limite : `unverified` n'est PAS une preuve. À rapporter séparément (couverture des preuves)."""
import json
import math
import re
import unicodedata

DEFAULTS = {"currency": "EUR", "direct_flight": "any"}          # défauts du schéma
UNKNOWN_VALUE = {"excluded_suppliers": [], "profiles": [], "direct_flight": "any", "currency": "EUR"}
STRING_FIELDS = {"destination", "origin"}
LIST_FIELDS = {"excluded_suppliers"}
NUMERIC_FIELDS = {"budget_per_person", "indicative_budget_per_person"}
DATE_FIELDS = {"departure_after", "arrival_before", "departure_before", "return_after", "return_before"}
COPY_RELABEL = {"value_not_in_request", "date_not_in_request"}

# --- normalisation avec correspondance d'indices vers le texte d'origine -----------------

def _norm_map(text):
    chars, idx = [], []
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKD", ch.replace("’", "'")):
            if unicodedata.combining(c):
                continue
            c = c.casefold()
            if c.isspace():
                if not chars or chars[-1] == " ":
                    continue
                c = " "
            for cc in c:
                chars.append(cc)
                idx.append(i)
    return "".join(chars), idx


def norm(s):
    return _norm_map(str(s))[0].strip()


def find_span(text, needle):
    """Extrait de `text` (casse/accents d'origine) qui correspond à `needle`, en mots entiers."""
    nt, idx = _norm_map(text)
    nn = _norm_map(needle)[0].strip()
    if not nn:
        return None
    start = 0
    while True:
        pos = nt.find(nn, start)
        if pos < 0:
            return None
        end = pos + len(nn)
        if (pos == 0 or not nt[pos - 1].isalnum()) and (end == len(nt) or not nt[end].isalnum()):
            return text[idx[pos]: idx[end - 1] + 1]
        start = pos + 1


def _span_regex(text, pattern):
    nt, idx = _norm_map(text)
    m = re.search(pattern, nt)
    if not m or m.end() == m.start():
        return None
    return text[idx[m.start()]: idx[m.end() - 1] + 1]

# --- nombres (séparateurs de milliers et virgule décimale) -------------------------------

_NUM = re.compile(r"\d{1,3}(?:[ \u00a0\u202f.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?")
_WS = r"[\s\u00a0\u202f]"


def _parse_number(s):
    s = re.sub(_WS, "", s)
    seps = [i for i, c in enumerate(s) if c in ".,"]
    if not seps:
        return {float(s)}
    last = seps[-1]
    out = {float(re.sub(r"[.,]", "", s[:last]) + "." + s[last + 1:])}
    if all(len(g) == 3 for g in re.split(r"[.,]", s)[1:]):
        out.add(float(re.sub(r"[.,]", "", s)))
    return out


def _match_values(m):
    s = m.group(0)
    vals = _parse_number(s)
    if re.search(_WS, s):                       # « 3 250 » : aussi 3 et 250 séparément
        for part in re.split(_WS + "+", s):
            vals |= _parse_number(part)
    return vals


def _candidates(value):
    if isinstance(value, bool):
        return set()
    if isinstance(value, (int, float)):
        return {float(value)}
    if isinstance(value, str):
        out = set()
        for m in _NUM.finditer(value):
            out |= _match_values(m)
        return out
    return set()


def _ground_numeric(value, request):
    cands = _candidates(value)
    if not _NUM.search(request):
        return ("unverified", None, None)       # montant en lettres : non vérifiable
    for m in _NUM.finditer(request):
        if any(math.isclose(a, b, abs_tol=1e-9) for a in cands for b in _match_values(m)):
            return ("supported", None, m.group(0))
    return ("unsupported", "value_not_in_request", None)

# --- dates -------------------------------------------------------------------------------

MONTH_NAMES = {"janvier": 1, "janv": 1, "january": 1, "jan": 1, "fevrier": 2, "fevr": 2,
               "february": 2, "feb": 2, "mars": 3, "march": 3, "avril": 4, "avr": 4, "april": 4,
               "apr": 4, "mai": 5, "juin": 6, "june": 6, "jun": 6, "juillet": 7, "juil": 7,
               "july": 7, "jul": 7, "aout": 8, "august": 8, "aug": 8, "septembre": 9,
               "september": 9, "sept": 9, "sep": 9, "octobre": 10, "october": 10, "oct": 10,
               "novembre": 11, "november": 11, "nov": 11, "decembre": 12, "december": 12, "dec": 12}
RELATIVE = re.compile(
    r"\b(demain|apres-demain|prochain|prochaine|prochains|semaine|semaines|week-end|weekend|"
    r"ce mois|tomorrow|next|tonight|today|aujourd'hui|this (week|month|weekend)|"
    r"dans (\d+|un|une|deux|trois|quatre|cinq|six|sept|huit|neuf|dix) (jour|jours|semaine|semaines|mois)|"
    r"in (\d+|a|one|two|three|four|five|six) (day|days|week|weeks|month|months))\b")


def _months(request):
    found = {}
    for name, num in MONTH_NAMES.items():
        q = _span_regex(request, rf"\b{name}\b")
        if q:
            found.setdefault(num, q)
    q = _span_regex(request, r"(?<=\d )may\b|\b(?:in|of|early|late|mid) may\b")
    if q:
        found.setdefault(5, q)
    for m in re.finditer(r"\b\d{4}-(\d{2})-\d{2}\b", request):
        if 1 <= int(m.group(1)) <= 12:
            found.setdefault(int(m.group(1)), m.group(0))
    for m in re.finditer(r"\b\d{1,2}/(\d{1,2})(?:/\d{2,4})?\b", request):
        if 1 <= int(m.group(1)) <= 12:
            found.setdefault(int(m.group(1)), m.group(0))
    return found


def _ground_date(value, request):
    """Contrôle prudent : si la demande nomme des mois (ou des dates ISO) et aucune expression
    relative, le mois de la valeur doit y figurer. Jour et année ne sont pas vérifiés."""
    if not (isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)):
        return ("unverified", None, None)
    if value in request:
        return ("supported", None, value)
    if RELATIVE.search(norm(request)):
        return ("unverified", None, None)
    months = _months(request)
    if not months:
        return ("unverified", None, None)
    month = int(value[5:7])
    if month in months:
        return ("supported", None, months[month])
    return ("unsupported", "date_not_in_request", None)

# --- indices de formulation pour les énumérations ----------------------------------------

DIRECT_CUE = (r"\b(direct|directs|non-?stop|sans escale|sans correspondance|escale|escales|"
              r"correspondance|correspondances|layover|stopover|connection|connections)\b")
TRIP_ONE = r"\b(aller simple|un seul sens|sens unique|one[- ]?way|single journey|simple trajet|sans retour|pas de retour|no return)\b"
TRIP_RT = r"\b(retour|retours|return|aller[- ]?retour|round[- ]?trip|revenir|rentrer|rentre|come back|coming back|going back)\b"


def _ground(field, value, request):
    """-> (statut, motif de rejet, citation)."""
    if field in STRING_FIELDS:
        span = find_span(request, value) if isinstance(value, str) else None
        return ("supported", None, span) if span else ("unsupported", "value_not_in_request", None)
    if field in LIST_FIELDS:
        if not isinstance(value, list):
            return ("unsupported", "value_not_in_request", None)
        spans = [find_span(request, v) if isinstance(v, str) else None for v in value]
        if all(spans):
            return ("supported", None, " | ".join(spans))
        return ("unsupported", "value_not_in_request", None)
    if field in NUMERIC_FIELDS:
        return _ground_numeric(value, request)
    if field in DATE_FIELDS:
        return _ground_date(value, request)
    if field == "direct_flight" and value in ("required", "preferred"):
        q = _span_regex(request, DIRECT_CUE)
        return ("supported", None, q) if q else ("unsupported", "direct_flight_without_cue", None)
    if field == "trip_type":
        q = _span_regex(request, TRIP_ONE if value == "one_way" else TRIP_RT)
        return ("supported", None, q) if q else ("unsupported", "trip_type_without_cue", None)
    return ("unverified", None, None)           # travellers, profiles, ...

# --- exemples et validation --------------------------------------------------------------

def _is_empty(value):
    return value in (None, [], "")


def _equals_example(field, value, examples):
    """Vrai si la valeur (ou, pour une liste, l'un de ses éléments) figure dans la sortie d'un exemple."""
    for e in examples:
        gold = e["gold_output"].get(field)
        if isinstance(value, list) and isinstance(gold, list):
            if any(v in gold for v in value):
                return True
        elif gold == value:
            return True
    return False


def copied_fields(draft, request, examples):
    """Champs absents de la demande mais égaux à ceux d'un exemple récupéré.
    Applicable aux sorties de B (sans contrôle) pour mesurer la contamination."""
    out = []
    for f, v in draft.items():
        if _is_empty(v) or v == DEFAULTS.get(f):
            continue
        status, reason, _ = _ground(f, v, request)
        if status == "unsupported" and reason in COPY_RELABEL and _equals_example(f, v, examples):
            out.append(f)
    return out


def validate(draft, request, examples):
    """draft : sortie TravelRequestDraft déjà valide au schéma. examples : exemples montrés au modèle.
    Retourne un dict : accepted, clarify, rejected {champ: motif}, evidence {champ: {status, quote}},
    unverified [champs]."""
    accepted, clarify, rejected, evidence, unverified = {}, [], {}, {}, []
    for field, value in draft.items():
        if _is_empty(value) or value == DEFAULTS.get(field):
            accepted[field] = value
            continue
        status, reason, quote = _ground(field, value, request)
        if status == "supported":
            evidence[field] = {"status": "supported", "quote": quote}
            accepted[field] = value
        elif status == "unverified":
            evidence[field] = {"status": "unverified", "quote": None}
            unverified.append(field)
            accepted[field] = value
        else:
            if reason in COPY_RELABEL and _equals_example(field, value, examples):
                reason = "copied_from_example"
            accepted[field] = UNKNOWN_VALUE.get(field)
            clarify.append(field)
            rejected[field] = reason
    return {"accepted": accepted, "clarify": clarify, "rejected": rejected,
            "evidence": evidence, "unverified": unverified}


# --- comparaison brut / gardé et invariant (contrat de sortie de D) ------------------------

def _canon(value):
    """Forme canonique stricte : distingue 250 de 250.0, null de [], True de 1."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def changed_fields(raw, guarded):
    """Champs dont la valeur diffère strictement entre la sortie brute et la sortie gardée."""
    keys = list(dict.fromkeys(list(raw) + list(guarded)))
    return [k for k in keys if k not in raw or k not in guarded or _canon(raw[k]) != _canon(guarded[k])]


def check_invariant(raw, guarded, rejected):
    """Invariant : guarded_output ne diffère de raw_output que sur les champs rejetés par le Guard.
    Retourne la liste des violations (vide si l'invariant tient)."""
    violations = []
    if set(raw) != set(guarded):
        violations.append("key set differs between raw_output and guarded_output")
    changed = set(changed_fields(raw, guarded))
    violations += [f"{f}: changed without being rejected" for f in sorted(changed - set(rejected))]
    violations += [f"{f}: rejected but unchanged" for f in sorted(set(rejected) - changed)]
    return violations


def classify_changes(raw, guarded, gold):
    """Diagnostic de l'effet du Guard par champ modifié, contre la référence :
    false_rejection = la valeur brute était déjà correcte (sur-abstention) ;
    true_rejection  = la valeur brute était différente de la référence.
    Ne remplace pas l'évaluateur officiel (comparaison stricte ici)."""
    return {f: ("false_rejection" if f in gold and _canon(raw.get(f)) == _canon(gold[f])
                else "true_rejection") for f in changed_fields(raw, guarded)}
