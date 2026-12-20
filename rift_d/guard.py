"""Condition D : contrôle déterministe des preuves, appliqué APRÈS l'adaptateur commun.

L'adaptateur fige le prompt système et impose le schéma TravelRequestDraft en sortie
contrainte : le modèle ne peut pas émettre de citations. Le validateur dérive donc lui-même
la preuve de chaque champ en la cherchant dans la demande courante. Les exemples récupérés
(demandes d'AUTRES utilisateurs) ne sont jamais une source valide.

Statuts par champ non nul et non par défaut :
  supported   : le texte justifie la valeur ET son rôle (citation extraite) ;
  unverified  : preuve partielle ou ambiguë ; la note explique pourquoi (evidence[champ]["note"]) ;
  unsupported : valeur absente, ou contredite par la demande -> champ remis à « inconnu » + clarification.
`unverified` n'est PAS une preuve : à rapporter séparément (couverture des preuves)."""
import calendar
import json
import math
import re
import unicodedata
from datetime import date, timedelta

DEFAULTS = {"currency": "EUR", "direct_flight": "any"}          # défauts du schéma
UNKNOWN_VALUE = {"excluded_suppliers": [], "profiles": [], "direct_flight": "any", "currency": "EUR"}
STRING_FIELDS = {"destination", "origin"}
LIST_FIELDS = {"excluded_suppliers"}
NUMERIC_FIELDS = {"budget_per_person", "indicative_budget_per_person"}
DATE_FIELDS = {"departure_after", "arrival_before", "departure_before", "return_after", "return_before"}
GUARD_VERSION = "d-guard-7"
COPY_RELABEL = {"value_not_in_request", "date_not_in_request", "date_day_mismatch",
                "date_year_mismatch", "date_not_matching_month_window", "number_not_an_amount"}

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


def _find_spans(text, needle):
    """[(début, fin)] de chaque occurrence de `needle` en mots entiers (casse, accents, espaces ignorés)."""
    nt, idx = _norm_map(text)
    nn = _norm_map(needle)[0].strip()
    out, start = [], 0
    while nn:
        pos = nt.find(nn, start)
        if pos < 0:
            break
        end = pos + len(nn)
        if (pos == 0 or not nt[pos - 1].isalnum()) and (end == len(nt) or not nt[end].isalnum()):
            out.append((idx[pos], idx[end - 1] + 1))
        start = pos + 1
    return out


def find_span(text, needle):
    """Extrait de `text` (casse/accents d'origine) qui correspond à `needle`, en mots entiers."""
    spans = _find_spans(text, needle)
    return text[spans[0][0]:spans[0][1]] if spans else None


def _span_regex(text, pattern):
    nt, idx = _norm_map(text)
    m = re.search(pattern, nt)
    if not m or m.end() == m.start():
        return None
    return text[idx[m.start()]: idx[m.end() - 1] + 1]

# --- contexte de phrase ----------------------------------------------------------------------

def _find_all(text, pattern):
    """Occurrences d'un motif sur le texte normalisé : [(début, fin, match)] en indices du texte d'origine."""
    nt, idx = _norm_map(text)
    return [(idx[m.start()], idx[m.end() - 1] + 1, m) for m in re.finditer(pattern, nt) if m.end() > m.start()]


_MONTH_ABBR_END = re.compile(r"\b(?:janv|fevr|févr|avr|juil|sept|oct|nov|dec|déc|jan|feb|mar|apr|jun|jul|aug|sep)\.$", re.I)


def _sentence(text, pos):
    start = 0
    for m in re.finditer(r"(?<=[.!?;])\s+|\n+", text):
        # « 22 oct. 2028 » : le point d'une abréviation de mois ne termine pas la phrase
        if (_MONTH_ABBR_END.search(text[max(0, m.start() - 8):m.start()])
                and text[m.end():m.end() + 1] and (text[m.end()].isdigit() or text[m.end()].islower())):
            continue
        if m.end() <= pos:
            start = m.end()
        else:
            return text[start:m.start()]
    return text[start:]


# --- montants --------------------------------------------------------------------------------

# Séparateurs de milliers (espace, espace insécable, point, virgule) sans jamais scinder un nombre groupé.
_NUM = re.compile(r"(?<![\w.,])(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d{1,2})?"
                  r"|\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?)(?!\d)")


def _parse_amount(token):
    s = re.sub(r"[ \u00a0\u202f]", "", token)
    if s.isdigit():
        return float(s)
    seps = [m.start() for m in re.finditer(r"[.,]", s)]
    last = seps[-1]
    tail = s[last + 1:]
    if len(tail) == 3 and not s.startswith("0"):
        return float(re.sub(r"[.,]", "", s))                 # 1.500 ou 1,500 : milliers
    return float(re.sub(r"[.,]", "", s[:last]) + "." + tail)  # 300,50 ou 1 500,5 : décimale


def _candidates(value):
    if isinstance(value, bool):
        return set()
    if isinstance(value, (int, float)):
        return {float(value)}
    if isinstance(value, str):
        return {_parse_amount(m.group(0)) for m in _NUM.finditer(value)}
    return set()


_MONEY_AFTER = re.compile(r"\s{0,2}(?:€|eur(?:os?)?\b|euros?\b)", re.I)
_MONEY_BEFORE = re.compile(r"(?:€|\beur\b|\beuros?\b)\s{0,2}$", re.I)
_OTHER_AFTER = re.compile(r"\s{0,2}(?:\$|usd\b|dollars?\b|£|gbp\b|chf\b|francs?\b)", re.I)
_OTHER_BEFORE = re.compile(r"(?:\$|\busd\b|£|\bgbp\b|\bchf\b)\s{0,2}$", re.I)
_UNIT_AFTER = re.compile(
    r"^(?:personnes?|pers\b|adultes?|enfants?|bebes?|voyageurs?|amis?|ans?\b|jours?|nuits?|semaines?|mois\b|"
    r"bagages?|valises?|passagers?|people|persons?|adults?|children|kids|infants?|travell?ers|days?|nights?|"
    r"weeks?|months?|years?|bags?|suitcases?|%|h\b|heures?|km\b|kg\b|(?:er|st|nd|rd|th)\b)")
_HEDGE = re.compile(r"\bdans les (?=\d[\d .,]*\s?(?:€|eur))|\b(?:environ|approximativement|approximati[fv]e?s?|approx|autour de|a peu pres|aux alentours|"
                    r"plus ou moins|en gros|indicati[fv]e?s?|non[- ]contraignant|about|around|roughly|"
                    r"approximately|approximate|circa|more or less|ballpark)\b")
_TOTAL = re.compile(r"\b(?:au total|en tout|total|totale|pour le groupe|pour tout le groupe|pour l'ensemble|"
                    r"tous ensemble|a nous (?:deux|trois|quatre)|in total|overall|altogether|all together|"
                    r"for the (?:whole|entire) group|between us|combined|cumule)\b")
_PER_PERSON = re.compile(r"\b(?:par personne|par pers|par tete|par voyageur|par adulte|chacun|chacune|each|"
                         r"per person|per head|per traveller|per traveler|per capita|a head|apiece|pp|p\.p)\b|/\s?pers")


_FR_UNITS = {"zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
             "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15,
             "seize": 16, "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60}
_FR_ALT = "|".join(sorted(list(_FR_UNITS) + ["cent", "cents", "mille", "et"], key=len, reverse=True))
_FR_RUN = rf"\b(?:(?:{_FR_ALT})(?:[- ]+|\b))+(?=\s*(?:€|euros?\b|eur\b))"


def _parse_fr(words):
    total = cur = 0
    prev = None
    for w in words:
        if w == "et":
            continue
        if w in ("cent", "cents"):
            cur = (cur or 1) * 100
        elif w == "mille":
            total, cur = total + (cur or 1) * 1000, 0
        elif w in ("vingt", "vingts") and prev == "quatre":
            cur = cur - 4 + 80
        else:
            cur += _FR_UNITS[w]
        prev = w
    return float(total + cur)


def _word_amounts(request):
    out = []
    for s, e, m in _find_all(request, _FR_RUN):
        words = [w for w in re.split(r"[-\s]+", m.group(0).strip()) if w]
        if words and any(w != "et" for w in words):
            mm = _MONEY_AFTER.match(request, e)
            out.append((_parse_fr(words), "money", s, mm.end() if mm else e))
    return out


def _classify_amount(text, m):
    """-> (type, fin) avec type dans money, other_currency, nonmoney, bare ; fin inclut la devise."""
    s, e = m.span()
    mm = _MONEY_AFTER.match(text, e)
    if mm:
        return "money", mm.end()
    if _MONEY_BEFORE.search(text[max(0, s - 12):s]):
        return "money", e
    om = _OTHER_AFTER.match(text, e)
    if om:
        return "other_currency", om.end()
    if _OTHER_BEFORE.search(text[max(0, s - 12):s]):
        return "other_currency", e
    after = _norm_map(text[e:e + 30])[0]
    before = _norm_map(text[max(0, s - 30):s])[0]
    tok = m.group(0)
    year_like = tok.isdigit() and 1900 <= int(tok) <= 2100
    if ((s > 0 and text[s - 1] in "-/") or (text[e:e + 1] in ("-", "/") and text[e + 1:e + 2].isdigit())
            or _UNIT_AFTER.match(after) or year_like
            or re.match(rf"(?:de |of )?(?:{_M_ALL})\b", after)
            or re.search(rf"\b(?:{_M_ALL})\s?$", before)):
        return "nonmoney", e
    return "bare", e


def _ground_numeric(field, value, request):
    cands = _candidates(value)
    tokens = []
    for m in _NUM.finditer(request):
        kind, end = _classify_amount(request, m)
        tokens.append((_parse_amount(m.group(0)), kind, m.start(), end))
    tokens += _word_amounts(request)
    if not tokens:
        return ("unverified", "amount_in_words", None)
    matches = [t for t in tokens if any(math.isclose(a, t[0], abs_tol=1e-9) for a in cands)]
    if not matches:
        if any(k == "money" and _TOTAL.search(norm(_sentence(request, s))) for _, k, s, _ in tokens):
            return ("unverified", "derived_from_total_possible", None)
        return ("unsupported", "value_not_in_request", None)
    rank = {"money": 0, "bare": 1, "other_currency": 2, "nonmoney": 3}
    _, kind, s, e = min(matches, key=lambda t: (rank[t[1]], t[2]))
    quote = request[s:e]
    if kind == "nonmoney":
        return ("unsupported", "number_not_an_amount", None)
    if kind == "other_currency":
        return ("unverified", "other_currency_not_converted", quote)
    if kind == "bare":
        return ("unverified", "amount_without_currency", quote)
    sent = norm(_sentence(request, s))
    if _TOTAL.search(sent):
        return ("unverified", "total_or_group_amount", quote)
    hedge, per = bool(_HEDGE.search(sent)), bool(_PER_PERSON.search(sent))
    if field == "budget_per_person":
        if hedge:
            return ("unsupported", "approximate_amount_in_binding_budget", None)
        return ("supported", None, quote) if per else ("unverified", "per_person_not_stated", quote)
    if hedge:
        return ("supported", None, quote) if per else ("unverified", "per_person_not_stated", quote)
    return ("unsupported", "binding_amount_in_indicative_budget", None)


# --- dates -----------------------------------------------------------------------------------

MONTH_NAMES = {"janvier": 1, "janv": 1, "january": 1, "jan": 1, "fevrier": 2, "fevr": 2,
               "february": 2, "feb": 2, "mars": 3, "march": 3, "mar": 3, "avril": 4, "avr": 4, "april": 4,
               "apr": 4, "mai": 5, "juin": 6, "june": 6, "jun": 6, "juillet": 7, "juil": 7,
               "july": 7, "jul": 7, "aout": 8, "august": 8, "aug": 8, "septembre": 9,
               "september": 9, "sept": 9, "sep": 9, "octobre": 10, "october": 10, "oct": 10,
               "novembre": 11, "november": 11, "nov": 11, "decembre": 12, "december": 12, "dec": 12}
_MONTH_NUM = dict(MONTH_NAMES, may=5)
_M_NOMAY = "|".join(sorted(MONTH_NAMES, key=len, reverse=True))
_M_ALL = _M_NOMAY + "|may"
_M_EN = "january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|apr|jun|jul|aug|sep|sept|oct|nov|dec"
_ORD = r"(?:er|st|nd|rd|th)?"
_DAYS = rf"\d{{1,2}}{_ORD}(?:\s*(?:,|et|and|au|a|to|-|–|until|jusqu'au)\s*(?:le\s+|the\s+|du\s+)?\d{{1,2}}{_ORD})*"
_YEAR = (r"(?P<year>(?:19|20)\d{2})(?!\d)(?!\s*(?:€|eur|euros?|\$|usd|£|personnes?|pers\b|adults?|adultes?|"
         r"people|travell?ers|voyageurs?))")
_P_DM = re.compile(rf"\b(?P<days>{_DAYS})\s*(?:de\s+|of\s+|d')?(?P<month>{_M_ALL})\b\.?(?:\s+{_YEAR})?")
_P_MD = re.compile(rf"\b(?P<month>{_M_EN}|mar)\s+(?P<day>\d{{1,2}}){_ORD}\b(?:,?\s+{_YEAR})?")
_P_M = re.compile(rf"\b(?P<month>{_M_NOMAY})\b\.?(?:\s+{_YEAR})?")
_P_MAY = re.compile(r"\b(?:in|of|early|late|mid|during)\s+(?P<month>may)\b(?:\s+" + _YEAR + r")?")
_P_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_P_NUM = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
_QUAL = re.compile(r"(?:debut|fin|mi|milieu|early|late|mid|end|beginning|middle|premiere quinzaine|seconde quinzaine|"
                   r"deuxieme quinzaine|premiere semaine|derniere semaine|first half|second half|first week|"
                   r"last week)(?:[- ]|\s+(?:de|d'|of|the)\s*)?(?:(?:en|in|de|d'|of)\s+)?$")
RELATIVE = re.compile(
    r"\b(demain|apres-demain|prochain|prochaine|prochains|semaine|semaines|week-end|weekend|"
    r"ce mois|tomorrow|next|tonight|today|aujourd'hui|this (week|month|weekend)|"
    r"jour d'apres|day after tomorrow|"
    r"dans (?:\d+|[a-z]+) (?:jour|jours|semaine|semaines|mois)|"
    r"in (?:\d+|[a-z]+) (?:day|days|week|weeks|month|months))\b")

# Flexibilité autour d'une date (± N jours). La date exacte donne une fenêtre [date - N, date + N].
_NUMWORDS = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8,
             "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15,
             "vingt": 20, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20}
_N = r"(?P<n>\d{1,2}|" + "|".join(sorted(_NUMWORDS, key=len, reverse=True)) + r")"
_DW = r"(?:jours?|days?)"
_FLEX = [re.compile(p) for p in (
    rf"plus ou moins {_N} {_DW}",
    rf"(?:plus or minus|give or take|\+/-|±)\s*{_N} {_DW}",
    rf"{_N} {_DW} (?:de )?(?:flexibilite|tolerance|marge)",
    rf"(?:flexib\w+|tolerance|marge)\s+(?:de |of |by |within )?{_N} {_DW}",
    rf"{_N} {_DW} (?:avant ou apres|avant et apres|de chaque cote|de part et d'autre|dans un sens ou dans l'autre|"
    rf"earlier or later|before or after|either side|on either side|each way|both ways)",
    rf"{_N} {_DW} (?:of |de )?(?:leeway|wiggle room|slack|battement)(?: (?:on|de) (?:each|either|chaque) (?:side|cote))?",
    rf"decaler de {_N} {_DW}",
    rf"a {_N} {_DW} pres",
    rf"{_N} {_DW} flexibility")]


def _flex_days(sentence):
    for pattern in _FLEX:
        m = pattern.search(norm(sentence))
        if m:
            n = m.group("n")
            return int(n) if n.isdigit() else _NUMWORDS[n]
    return None


_WEEKDAY = (r"(?:(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|monday|tuesday|wednesday|thursday|friday|"
            r"saturday|sunday)\s+)?")                         # « après le jeudi 24 juin »
_AFTER_CUE = re.compile(r"\b(?:apres|after)\s+(?:le |the |l')?" + _WEEKDAY + "$")
_BEFORE_CUE = re.compile(r"\b(?:avant|before)\s+(?:le |the |l')?" + _WEEKDAY + "$")
_DUR = re.compile(rf"\b(?P<n>\d{{1,3}}|a|{'|'.join(sorted(_NUMWORDS, key=len, reverse=True))})\s+"
                  r"(?P<u>nuits?|nights?|semaines?|weeks?)\b")
_STAY_CUE = re.compile(r"\b(?:reste\w*|sejour|stay\w*|retour|return\w*|revenons|revient\w*|rentr\w+|pour|for|apres|"
                       r"after|plus tard|later|come back|back|lasts?|lasting|dur\w+|prevo\w+|planifi\w+|compt\w+|trip|voyage|"
                       r"la bas|sur place|there|spend|passer|passons)\b")


def _years(mention, y):
    return [mention.year] if mention.year else [y - 1, y, y + 1]


def _anchors(x, y):
    """[(date de base, ambigu)] d'une mention à jour unique, y compris « 02/10/2027 » (ordre non documenté)."""
    out = []
    if x.month is not None and x.days is not None and len(x.days) == 1:
        pairs, amb = [(x.month, next(iter(x.days)))], False
    elif x.ambiguous and x.readings:
        pairs, amb = sorted(set(x.readings)), True
    else:
        return out
    for yr in _years(x, y):
        for mo, da in pairs:
            try:
                out.append((date(yr, mo, da), amb))
            except ValueError:
                pass
    return out


def _verdict(x, role, amb):
    if amb:
        return ("unverified", "numeric_date_order_undocumented", x.quote)
    if x.year and role == "match":
        return None
    return ("unverified", "year_not_stated" if role == "match" else "date_role_not_stated", x.quote)


def _derived_match(field, value, request, mentions):
    """Dates calculées par la demande : « après le X » (X + 1 jour pour *_after) et retour = départ + durée
    de séjour (nuits, semaines). La date de départ doit être introduite par un marqueur de départ."""
    y, m, d = int(value[:4]), int(value[5:7]), int(value[8:10])
    target = date(y, m, d)
    cue, delta, note = ((_AFTER_CUE, 1, "strictly_after_offset") if field.endswith("_after")
                        else (_BEFORE_CUE, -1, "strictly_before_offset"))
    for x in mentions:                                   # « après le X » -> X + 1 ; « avant le X » -> X - 1
        window = re.split(r"[.!?;\n]", _norm_map(request[max(0, x.pos - 25):x.pos])[0])[-1]
        role = _date_role(field, request, x)
        if not cue.search(window) or role == "conflict":
            continue
        for base, amb in _anchors(x, y):
            if target == base + timedelta(days=delta):
                return _verdict(x, role, amb) or ("supported", note, x.quote)
    if field.startswith("return"):
        nt = norm(request)
        for dm in _DUR.finditer(nt):
            if not _STAY_CUE.search(_stay_sentence(nt, dm.start())):
                continue
            n = dm.group("n")
            count = int(n) if n.isdigit() else _NUMWORDS.get(n, 1)
            days = count * (7 if dm.group("u").startswith(("sem", "week")) else 1)
            for x in mentions:
                if _date_role("departure_after", request, x) != "match":
                    continue
                for base, amb in _anchors(x, y):
                    if target == base + timedelta(days=days):
                        return _verdict(x, "match", amb) or ("supported", "stay_duration_arithmetic", x.quote)
    return None


def _stay_sentence(normalized, pos):
    start = max(normalized.rfind(c, 0, pos) for c in ".!?;\n") + 1
    ends = [i for i in (normalized.find(c, pos) for c in ".!?;\n") if i >= 0]
    return normalized[start:min(ends) if ends else len(normalized)]


def _flex_match(field, value, request, mentions):
    """La valeur est-elle date ± N jours d'une date exacte accompagnée d'une flexibilité explicite ?"""
    y, m, d = int(value[:4]), int(value[5:7]), int(value[8:10])
    target = date(y, m, d)
    for x in mentions:
        n = _flex_days(_sentence(request, x.pos))
        role = _date_role(field, request, x)
        if not n or role == "conflict":
            continue
        for base, amb in _anchors(x, y):
            # *_after = borne basse (date - N), *_before = borne haute (date + N), la date exacte vaut les deux
            edge = base - timedelta(days=n) if field.endswith("_after") else base + timedelta(days=n)
            if target == edge:
                return _verdict(x, role, amb) or ("supported", "flexibility_window", x.quote)
    return None


class _Mention:
    def __init__(self, month, days, year, qualifier, ambiguous, quote, pos, readings=(), order=()):
        self.order = order                  # jours dans l'ordre d'écriture : « du 21 au 14 » -> (21, 14)
        self.month, self.days, self.year = month, days, year
        self.qualifier, self.ambiguous, self.quote, self.pos = qualifier, ambiguous, quote, pos
        self.readings = readings            # (mois, jour) possibles d'une date numérique ambiguë


_RETURN_MARK = re.compile(r"\b(?:retour\w*|return\w*|reven\w+|revien\w+|rentr\w+|come back|coming back|back on|back by|"
                          r"be back|fly back|flying back|fly home|coming home|come home|get home|getting home|going home)\b")
_OUTBOUND_MARK = re.compile(r"\b(?:depart\w*|part(?:ir\w*|ons|ant|ez|es?|s)?\b|pars\b|decoll\w+|aller\b(?![- ]?retour)|"
                            r"leav\w+|outbound|fly(?:ing)?\b(?!\s+(?:back|home))|from)\b")
_ARRIVAL_MARK = re.compile(r"\b(?:arriv\w+|atterr\w+|land\w*)\b")
_EXCEPTION_MARK = re.compile(r"\b(?:sauf|except\w*|hormis|but for)\b")      # date d'un sous-groupe, pas du groupe


_RANGE_END = re.compile(r"(?:\bto|\buntil|\btill|\bthrough|\bau|\bjusqu'?(?:a|au)?|\bet le|\band the|\band)\s*"
                        r"(?:the |le |l'|du )?$")


_ROUND_TRIP_WORD = re.compile(r"\b(?:aller[- ]?retour|round[- ]?trip|a/r|a\.r)\b")


def _date_role(field, request, mention):
    """match : seul le marqueur du rôle du champ introduit la date ; conflict : seul le marqueur du rôle
    opposé ; unknown : aucun marqueur, ou les deux (plage « du 4 au 7 août », rôle non précisé)."""
    window = _norm_map(request[max(0, mention.pos - 40):mention.pos])[0]
    window = re.split(r"[.!?;\n]", window)[-1]
    window = _ROUND_TRIP_WORD.sub(" ", window)      # « aller-retour » / « round trip » : type de billet, pas un rôle
    if _RANGE_END.search(window) and re.search(rf"\d|{_M_ALL}", window):
        return "unknown"            # fin d'une plage « from X to Y » : départ ou séjour, le texte ne le dit pas
    if _EXCEPTION_MARK.search(window):
        return "unknown"
    last = {name: max((m.start() for m in pattern.finditer(window)), default=-1)
            for name, pattern in (("ret", _RETURN_MARK), ("dep", _OUTBOUND_MARK), ("arr", _ARRIVAL_MARK))}
    ret, dep, arr = last["ret"] >= 0, last["dep"] >= 0, last["arr"] >= 0
    if field.startswith("return"):
        own, other = ret, dep or arr
        own_pos, other_pos = last["ret"], max(last["dep"], last["arr"])
    elif field == "arrival_before":
        own, other = arr or dep, ret
        own_pos, other_pos = max(last["arr"], last["dep"]), last["ret"]
    else:                                                  # une date d'arrivée n'est pas une date de départ
        own, other = dep, ret or arr
        own_pos, other_pos = last["dep"], max(last["ret"], last["arr"])
    if own and other:
        # Les deux rôles sont annoncés avant la date. Le marqueur le plus proche ne décide que si une AUTRE
        # date sépare les deux marqueurs (« je pars de Lyon le 5 juin et je reviens le 15 juin » : le 5 juin
        # appartient à « pars »). Sans date intermédiaire (« je pars et je reviens du 4 au 7 août »,
        # « return from 26 October »), le texte ne tranche pas : « unknown », comme dans d-guard-6.
        low, high = sorted((own_pos, other_pos))
        between = window[low:high]
        if own_pos != other_pos and re.search(rf"\d|\b(?:{_M_ALL})\b", between):
            return "match" if own_pos > other_pos else "conflict"
        return "unknown"
    if other and not own:
        return "conflict"
    return "match" if own and not other else "unknown"


def _date_role_conflict(field, request, mention):
    return _date_role(field, request, mention) == "conflict"


def _finditer_free(pattern, nt, free):
    """Occurrences de `pattern` qui ne chevauchent aucune date déjà prise. Un match chevauchant n'est pas
    simplement ignoré (finditer reprendrait après lui et perdrait la date voisine : « 2028-06-02 and 30 May »)
    mais on repart un caractère plus loin."""
    pos = 0
    while True:
        m = pattern.search(nt, pos)
        if not m:
            return
        if m.end() > m.start() and free(m.start(), m.end()):
            yield m
            pos = m.end()
        else:
            pos = m.start() + 1


def _date_mentions(request):
    nt, idx = _norm_map(request)
    used, out = [], []
    quote = lambda a, b: request[idx[a]: idx[b - 1] + 1]
    free = lambda a, b: not any(a < ub and ua < b for ua, ub in used)

    def add(a, b, month, days, year, qual=False, amb=False, readings=(), order=()):
        used.append((a, b))
        out.append(_Mention(month, days, year, qual, amb, quote(a, b), idx[a], readings, order))

    for m in _P_ISO.finditer(nt):
        if 1 <= int(m.group(2)) <= 12:
            add(m.start(), m.end(), int(m.group(2)), frozenset({int(m.group(3))}), int(m.group(1)))
    for m in _P_NUM.finditer(nt):
        if not free(m.start(), m.end()):
            continue
        a, b = int(m.group(1)), int(m.group(2))
        year = m.group(3) and (int(m.group(3)) if len(m.group(3)) == 4 else 2000 + int(m.group(3)))
        if a <= 12 and b <= 12:
            add(m.start(), m.end(), None, None, year or None, amb=True, readings=((b, a), (a, b)))
        elif b <= 12 and 1 <= a <= 31:
            add(m.start(), m.end(), b, frozenset({a}), year or None)
        elif a <= 12 and 1 <= b <= 31:
            add(m.start(), m.end(), a, frozenset({b}), year or None)
    for m in _finditer_free(_P_DM, nt, free):
        order = tuple(int(x) for x in re.findall(r"\d{1,2}", m.group("days")) if 1 <= int(x) <= 31)
        add(m.start(), m.end(), _MONTH_NUM[m.group("month")], frozenset(order),
            int(m.group("year")) if m.group("year") else None, order=order)
    for m in _finditer_free(_P_MD, nt, free):
        if 1 <= int(m.group("day")) <= 31:
            add(m.start(), m.end(), _MONTH_NUM[m.group("month")], frozenset({int(m.group("day"))}),
                int(m.group("year")) if m.group("year") else None)
    for pattern in (_P_M, _P_MAY):
        for m in _finditer_free(pattern, nt, free):
            qual = bool(_QUAL.search(nt[max(0, m.start("month") - 28):m.start("month")]))
            add(m.start(), m.end(), _MONTH_NUM[m.group("month")], None,
                int(m.group("year")) if m.group("year") else None, qual=qual)
    return out


def _flexible_exact(field, request, x, mentions):
    """Vrai si `x` est LA date exacte d'une flexibilité annoncée dans sa phrase (une seule date dans la phrase,
    pour ne pas deviner laquelle est flexible) : elle ne peut pas valoir directement *_after ou *_before."""
    if field == "arrival_before" or x.days is None or len(x.days) != 1 or x.month is None:
        return False
    sentence = _sentence(request, x.pos)
    if not _flex_days(sentence):
        return False
    return sum(1 for o in mentions if o.month is not None and _sentence(request, o.pos) == sentence) == 1


def _bound_days(field, days, order=()):
    """Jours acceptables d'une plage « du 6 au 12 » / « entre le 18 et le 20 » pour ce champ. Un aller-retour
    « du 6 au 30 » donne départ = 6 et retour = 30 ; une fenêtre donne after = bas, before = haut."""
    if len(days) < 2:
        return days
    lo, hi = (order[0], order[-1]) if order else (min(days), max(days))   # ordre d'écriture, même inversé
    if field == "departure_after":
        return {lo}
    if field == "return_before":
        return {hi}
    if field in ("departure_before", "return_after"):
        return {lo, hi}
    return days


def _reference(value):
    """Date de référence explicite (ISO ou date) ; jamais l'horloge système. None si non fournie."""
    if value is None:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"reference_date must be an ISO date or a date, got {value!r}")


def _next_occurrence_year(ref, month, day):
    """Année de la prochaine occurrence (strictement après la date de référence) de (mois, jour), selon le
    guide d'annotation (« sans année : prochaine occurrence »). None si le jour est celui de la référence
    (la convention ne dit pas s'il compte) ou si la date n'existe pas dans les années proches."""
    for year in range(ref.year, ref.year + 9):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate > ref:
            return year
        if candidate == ref:
            return None
    return None


def _ground_date(field, value, request, reference_date=None):
    """Jour, mois et année sont contrôlés quand la demande les donne. Un mois seul vaut sa fenêtre
    (premier jour pour *_after, dernier jour sinon) ; qualificatifs (début, fin, mi-) et année omise
    restent `unverified` avec une note, jamais `supported`."""
    try:
        y, m, d = int(value[:4]), int(value[5:7]), int(value[8:10])
        date(y, m, d)
        assert len(value) == 10
    except (ValueError, TypeError, AssertionError):
        return ("unsupported", "date_invalid", None)
    relative = bool(RELATIVE.search(norm(request)))
    mentions = _date_mentions(request)
    flex = _flex_match(field, value, request, mentions) or _derived_match(field, value, request, mentions)
    if flex:
        return flex
    amb = next((x for x in mentions if x.ambiguous and (m, d) in x.readings
                and (x.year is None or x.year == y)), None)
    cands = [x for x in mentions if x.month == m]
    if not cands:
        if amb:
            return ("unverified", "numeric_date_order_undocumented", amb.quote)
        if relative or any(x.ambiguous for x in mentions):
            return ("unverified", "relative_or_ambiguous_date", None)
        return ("unsupported", "date_not_in_request", None) if mentions else ("unverified", "no_date_expression", None)
    supported, unverified, conflicts = None, None, []
    for x in cands:
        if x.year is not None and x.year != y:
            conflicts.append("date_year_mismatch")
            continue
        if x.days is not None:
            if d not in x.days:
                conflicts.append("date_day_mismatch")
                continue
            if d not in _bound_days(field, x.days, x.order):
                conflicts.append("date_role_mismatch")           # le jour est dans la plage, mais c'est l'autre borne
                continue
        elif x.qualifier:
            if _date_role(field, request, x) == "conflict":
                conflicts.append("date_role_mismatch")
                continue
            unverified = unverified or ("month_qualifier_convention_undocumented", x.quote)
            continue
        elif d != (1 if field.endswith("_after") else calendar.monthrange(y, m)[1]):
            conflicts.append("date_not_matching_month_window")
            continue
        role = _date_role(field, request, x)
        if role == "conflict":
            conflicts.append("date_role_mismatch")
            continue
        if _flexible_exact(field, request, x, mentions):
            conflicts.append("date_role_mismatch")           # « départ le 5, ±2 jours » : le bon champ vaut 3 ou 7
            continue
        if (reference_date is not None and x.year is None and role == "match" and x.days is not None
                and not relative and not x.ambiguous and d in x.days):
            expected = _next_occurrence_year(reference_date, m, d)
            if expected is not None:
                departure_side = field in ("departure_after", "departure_before")
                if departure_side and y == expected:
                    supported = supported or x.quote
                    continue
                if departure_side or y not in (expected, expected + 1):
                    conflicts.append("date_year_not_next_occurrence")
                    continue
        if x.year == y and role == "match":
            supported = supported or x.quote
        else:
            unverified = unverified or ("year_not_stated" if role == "match" else "date_role_not_stated", x.quote)
    if supported:
        return ("supported", None, supported)
    if unverified:
        return ("unverified", unverified[0], unverified[1])
    if amb:
        return ("unverified", "numeric_date_order_undocumented", amb.quote)
    if relative:
        return ("unverified", "relative_or_ambiguous_date", None)
    # Le conflit de rôle est le plus informatif : la date existe bien dans la demande, mais pour un autre champ.
    return ("unsupported", "date_role_mismatch" if "date_role_mismatch" in conflicts else conflicts[0], None)


# --- vol direct ------------------------------------------------------------------------------

_STOP = r"(?:escales?|correspondances?|stops?|stopovers?|layovers?|connections?|changes?|arrets?)"
_STRONG = re.compile(rf"\b(?:sans (?:aucune? )?{_STOP}|pas d'{_STOP}|pas de {_STOP}|aucune {_STOP}|non-?stop|"
                     rf"no {_STOP}|without (?:any )?{_STOP})\b")
_AVOID = re.compile(rf"\b(?:eviter|evitez|eviterait|avoid\w*)\s+(?:les |des |any |all |the )?{_STOP}\b")
_REFUSE = re.compile(rf"\b(?:refuse\w*|rejette\w*|pas question d'?(?:avoir )?(?:des |d')?|hors de question)\s*"
                     rf"(?:les |des |d')?{_STOP}\b|\b{_STOP}\s+(?:are |is |sont |est )?(?:out of the question|"
                     rf"hors de question|exclues?|interdites?|inacceptables?|not acceptable|unacceptable)\b")
_WEAK = re.compile(r"\b(?:vols? directs?|directs?|direct flights?)\b")
_DIRECT_NEG = re.compile(r"(?:n'est pas|pas|non|ne)\s+(?:obligatoire|necessaire|indispensable|exige|imperatif|requis)\w*|"
                         r"pas besoin|pas necessairement|peu importe|indifferent|doesn't matter|not important|"
                         r"not (?:required|necessary|mandatory|essential|a must|a requirement)|"
                         r"(?:doesn't|does not|don't|do not|needn't|need not) (?:have|need) to|no need|"
                         r"isn't (?:required|necessary)")
_DIRECT_PREF = re.compile(r"\b(?:prefer\w*|de preference|preferable\w*|idealement|si possible|plutot|ideally|"
                          r"if possible|would like|rather|nice to have|souhaitable|serait bien|autant)\b")
_DIRECT_WISH = re.compile(r"\b(?:j'aimerais|on aimerait|nous aimerions|je voudrais|nous voudrions|je souhaiterais|"
                          r"i'd like|i would like|we'd like|we would like|i want|we want)\b")
_DIRECT_REQ = re.compile(r"\b(?:obligatoire\w*|imperatif\w*|indispensable\w*|exige\w*|impose\w*|doit etre|doivent etre|"
                         r"il faut|uniquement|seulement|que des|strictement|absolument|a tout prix|must|required|"
                         r"mandatory|only|essential|need(?:s)? to be|has to be|have to be|requis)\b")


def _ground_direct(value, request):
    cues = ([(s, e, "strong") for s, e, _ in _find_all(request, _STRONG.pattern)]
            + [(s, e, "weak") for s, e, _ in _find_all(request, _WEAK.pattern)]
            + [(s, e, "avoid") for s, e, _ in _find_all(request, _AVOID.pattern)]
            + [(s, e, "refuse") for s, e, _ in _find_all(request, _REFUSE.pattern)])
    if not cues:
        return ("unsupported", "direct_flight_without_cue", None)
    found = []
    for s, e, kind in cues:
        sent = norm(_sentence(request, s))
        explicit_req = bool(_DIRECT_REQ.search(_DIRECT_NEG.sub(" ", sent)))
        if kind == "refuse":
            modality = "required"
        elif kind == "avoid":
            modality = "required" if explicit_req and not _DIRECT_PREF.search(sent) else "preferred"
        elif _DIRECT_PREF.search(sent):
            modality = "preferred"
        elif _DIRECT_NEG.search(sent):
            modality = "preferred" if _DIRECT_WISH.search(sent) else "any"   # souhait non obligatoire = préférence
        elif explicit_req:
            modality = "required"
        else:
            modality = "bare"
        found.append((modality, request[s:e]))
    for modality, quote in found:
        if modality == value:
            return ("supported", None, quote)
    for modality, quote in found:
        if modality == "bare":
            return ("unverified", "modality_not_explicit", quote)
    return ("unsupported", "modality_mismatch", None)


# --- indices de formulation pour trip_type ---------------------------------------------------

# « No return after 29 January », « pas de retour avant le 14/08 » : borne de date sur le retour, pas un aller simple
_RET_BOUND = (r"(?:before|after|on|by|until|till|earlier|later|prior|from|avant|apres|le|au|d'ici|des|a partir|"
              r"\d|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*)\b")
TRIP_ONE = (r"\b(?:aller simple|un seul sens|sens unique|one[- ]?way|single (?:journey|trip|ticket|flight)|"
            r"simple trajet|aller (?:seulement|uniquement|seul)\b|(?:seulement|uniquement) (?:l'aller|un aller)|"
            r"only (?:the )?(?:outbound|one way)|"
            rf"(?:sans retour|pas de retour|no return)(?!\s+{_RET_BOUND})|"
            r"ne\s+(?:reviens|revient|revenons|reviennent|revenez|rentre|rentres|rentrons|rentrent|reviendrai|"
            r"reviendrons)\s+pas|not (?:coming|going|flying) back|no need (?:for|to) (?:a )?return)\b")
TRIP_RT = (r"\b(?:retours?|retourn\w*|return\w*|aller[- ]?retour|round[- ]?trip|a/r|a\.r|revenir|reviens|revient|"
           r"revenons|reviennent|revenez|reviendrai|reviendrons|rentrer|rentre|rentres|rentrons|rentrent|"
           r"come back|coming back|going back|be back|get back|getting back|back (?:on|in|by|before)|fly back|"
           r"go back|head back)\b")
_STAY = re.compile(rf"\b(?:sejour|stay|(?:\d+|a|{'|'.join(sorted(_NUMWORDS, key=len, reverse=True))})\s+"
                   r"(?:nuits?|nights?|semaines?|weeks?(?![-\w])))\b")
_NEG_BEFORE = re.compile(r"\b(?:pas|jamais|sans|no|not)\s+(?:d'|de |du |des |un |une |a |an |any )?"
                         r"(?:trajet |voyage |vol |billet |trip |flight |ticket )?$")


def _overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1]


def _ground_trip(value, request):
    one = _find_all(request, TRIP_ONE)
    negated = [m for m in one if _NEG_BEFORE.search(_norm_map(request[max(0, m[0] - 30):m[0]])[0])]
    affirmed = [m for m in one if m not in negated]
    rt = [m for m in _find_all(request, TRIP_RT) if not any(_overlaps(m, o) for o in one)]
    if value == "one_way":
        if affirmed:
            return ("supported", None, request[affirmed[0][0]:affirmed[0][1]])
        return ("unsupported", "trip_type_contradicted" if negated else "trip_type_without_cue", None)
    if affirmed:
        return ("unsupported", "trip_type_contradicted", None)
    found = rt + negated                                   # « je ne veux pas d'aller simple » vaut un aller-retour
    if found:
        return ("supported", None, request[found[0][0]:found[0][1]])
    explicit = [x for x in _date_mentions(request) if x.month is not None]
    if (any(x.days is not None and len(x.days) >= 2 for x in explicit)
            or len({(x.month, x.days) for x in explicit}) >= 2 or _STAY.search(norm(request))):
        return ("unverified", "return_implied_by_dates_or_stay", None)
    return ("unsupported", "trip_type_without_cue", None)


_ART = r"\s*(?:la |le |l'|les |the )?$"
_ORIGIN_MARK = re.compile(r"(?:depuis|from|au depart de|departing from|leaving from|en partance de|partant de|"
                          r"decoll\w+ (?:de |d')|part\w+ (?:de |d'|du |des )|pars (?:de |d')|depart (?:de |d')|"
                          r"depart\s*:|origine?\s*:|origin\s*:)" + _ART)
# « vol de Lyon à Rome », « aller de Lyon à Rome », « from Lyon to Rome » : le « de X » désigne l'origine, le « à Y » la destination.
_FROM_NOUN = r"(?:vol|vols|voyage|voyages|trajet|trajets|liaison|aller|allers|billet|billets|route|trip|flight|flights|travel|go|going|fly|flying)"
_FROM_ORIGIN = re.compile(rf"\b{_FROM_NOUN}\s+(?:de |d'|du |des |from )" + _ART)
_FROM_TO_DEST = re.compile(rf"\b{_FROM_NOUN}\s+(?:de |d'|du |des |from )[^.;!?]{{1,40}}?\s(?:a|au|aux|to)\s+(?:la |le |l'|les |the )?$")
_DEST_MARK = re.compile(r"(?:vers|direction|a destination de|a destination d'|to|going to|flying to|travel to|"
                        r"traveling to|trip to|pour aller a|pour aller en|rejoindre|arrivee\s*:|destination\s*:)" + _ART)


_PLACE_NEGATION = re.compile(r"(?:\bpas|\bnon|\bni|\bnot|\bsauf|\bexcept\w*|\bplutot que|\brather than|\binstead of|"
                             r"\bau lieu d(?:e |')|\bjamais|\bno)\s+(?:(?:de|d'|a|en|vers|to|for|pour|la|le|l')\s*)?$")


def _place_role(text, s, e):
    """Rôle que le texte donne à l'occurrence : origin, destination, negated (« pas Strasbourg ») ou None."""
    window = _norm_map(text[max(0, s - 40):s])[0]
    if _PLACE_NEGATION.search(window):
        return "negated"
    if _FROM_TO_DEST.search(window):
        return "destination"
    if _ORIGIN_MARK.search(window) or _FROM_ORIGIN.search(window):
        return "origin"
    if _DEST_MARK.search(window):
        return "destination"
    before, after = text[max(0, s - 8):s], text[e:e + 8]
    if re.match(r"\s*(?:→|->|>|–|—)\s*\S", after) or re.match(r"\s+[-/]\s+\S", after):
        return "origin"                                     # premier élément de « A → B », « A / B »
    if re.search(r"(?:→|->|>|–|—)\s*$", before) or re.search(r"\s[-/]\s+$", before):
        return "destination"
    return None


def _ground_place(field, text, spans):
    """supported : un marqueur du bon rôle précède une occurrence ; unsupported : toutes les occurrences portent
    le marqueur du rôle opposé ; unverified : le rôle n'est pas indiqué (la ville est là, pas son rôle)."""
    want = "origin" if field == "origin" else "destination"
    roles = [(_place_role(text, s, e), s, e) for s, e in spans]
    for role, s, e in roles:
        if role == want:
            return ("supported", None, text[s:e])
    if all(role == "negated" for role, _, _ in roles):
        return ("unsupported", "place_negated", None)
    if all(role is not None for role, _, _ in roles):
        return ("unsupported", "role_mismatch_place", None)
    return ("unverified", "place_role_not_stated", text[roles[0][1]:roles[0][2]])


def _ground(field, value, request, reference_date=None):
    """-> (statut, motif de rejet ou note, citation)."""
    if field in STRING_FIELDS:
        spans = _find_spans(request, value) if isinstance(value, str) else []
        if not spans:
            return ("unsupported", "value_not_in_request", None)
        return _ground_place(field, request, spans)
    if field in LIST_FIELDS:
        if not isinstance(value, list):
            return ("unsupported", "value_not_in_request", None)
        spans = [find_span(request, v) if isinstance(v, str) else None for v in value]
        if not all(spans):
            return ("unsupported", "value_not_in_request", None)
        return _ground_suppliers(request, value, spans)
    if field in NUMERIC_FIELDS:
        return _ground_numeric(field, value, request)
    if field in DATE_FIELDS:
        return _ground_date(field, value, request, reference_date)
    if field == "direct_flight" and value in ("required", "preferred"):
        return _ground_direct(value, request)
    if field == "trip_type":
        return _ground_trip(value, request)
    if field == "travellers":
        return _ground_travellers(value, request)
    return ("unverified", "not_checked", None)           # profiles : structure non vérifiée


# --- fournisseurs exclus : la mention d'un nom ne suffit pas ---------------------------------

_SUP_PERMIT = re.compile(
    r"\b(?:ne (?:me |nous |m')?(?:derange|gene|pose)\w*(?: pas)?(?: de probleme)?|pas de probleme|"
    r"(?:me|nous) convien\w+|adore\w*|aime\w*|apprecie\w*|deja (?:voyage|vole|pris)\w*|c'etait (?:tres )?bien|"
    r"ponctuel\w*|je connais|nous connaissons|"
    r"(?:don't|do not|doesn't|does not) (?:mind|bother)|no problem|is fine|are fine|(?:fine|happy|ok) with|"
    r"(?:have|has|had) (?:flown|travell?ed) with|punctual|i know|we know|love\w*)\b")
_SUP_EXCLUDE = re.compile(
    r"\b(?:sans|hors|pas|ni|evit\w*|exclu\w*|excluant|refus\w*|sauf|jamais|ecart\w*|bannir|banni\w*|interdi\w*|"
    r"tout sauf|anything but|everything but|neither|nor|personne ne \w+|nobody (?:wants|likes)|not|no|without|avoid\w*|except\w*|exclud\w*|rule[sd]? out|ban\w*|never|skip|ne veu\w+ pas|"
    r"ne souhait\w+ pas|don't want|do not want|rather not|dislike\w*|hate\w*|detest\w*)\b")
_SEG_BREAK = re.compile(r"[.!?;\n]+|(?<!anything )(?<!everything )\b(?:mais|but|however|par contre|en revanche|alors que|"
                        r"while|whereas)\b", re.I)


def _segment(text, s, e):
    """Segment de phrase (ponctuation forte ou conjonction d'opposition) qui contient [s, e)."""
    start, end = 0, len(text)
    for m in _SEG_BREAK.finditer(text):
        if m.end() <= s:
            start = m.end()
        elif m.start() >= e:
            end = m.start()
            break
    return text[start:end]


def _supplier_role(request, span):
    """exclusion, permission ou None pour une occurrence : les formules permissives sont retirées avant de
    chercher un indice d'exclusion, sinon le « pas » de « ne me dérange pas » compterait comme exclusion."""
    seg = _norm_map(_segment(request, *span))[0]
    stripped = _SUP_PERMIT.sub(" ", seg)
    if _SUP_EXCLUDE.search(stripped):
        return "exclusion"
    return "permission" if stripped != seg else None


def _ground_suppliers(request, names, quotes):
    """supported : chaque nom apparaît dans un segment qui l'exclut ; unsupported : un nom n'apparaît que
    dans des segments où l'utilisateur dit l'accepter ; unverified : aucun indice d'exclusion, ni de permission."""
    unverified = False
    for name in names:
        roles = [_supplier_role(request, span) for span in _find_spans(request, name)]
        if "exclusion" in roles:
            continue
        if roles and all(r == "permission" for r in roles):
            return ("unsupported", "supplier_mentioned_not_excluded", None)
        unverified = True
    if unverified:
        return ("unverified", "exclusion_cue_not_found", " | ".join(quotes))
    return ("supported", None, " | ".join(quotes))


# --- voyageurs : nombre annoncé dans la demande ----------------------------------------------

_WORD_NUM = dict(_NUMWORDS, **{"seul": 1, "seule": 1, "alone": 1, "solo": 1, "couple": 2, "trio": 3,
                               "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12,
                               "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16, "vingt": 20,
                               "eleven": 11, "twelve": 12, "six": 6})
_COUNT = r"(?:\d{1,3}|" + "|".join(sorted((w for w in _WORD_NUM if w not in ("seul", "seule", "alone", "solo", "couple", "trio")),
                                       key=len, reverse=True)) + r")"
_UNIT_TOTAL = r"(?:personnes?|pers\b|voyageurs?|passagers?|people|persons?|travell?ers|passengers?)"
_UNIT_PART = r"(?:adultes?|adults?|enfants?|children|kids?|bebes?|infants?|ados?|teens?|parents?)"
_TOTAL_TOKEN = re.compile(rf"\b(?P<n>{_COUNT})\s+{_UNIT_TOTAL}\b")
_TOTAL_INTRO = re.compile(rf"\b(?:nous sommes|on est|nous serons|on sera|groupe de|groupe compte|compte|we are|we're|"
                          rf"party of|group of|voyageurs?|passagers?|travell?ers|passengers?)\s*(?::|de|of)?\s*(?P<n>{_COUNT})\b(?!\s*(?:€|eur|euros?|ans?|years?))")
_PART_TOKEN = re.compile(rf"\b(?P<n>{_COUNT})\s+{_UNIT_PART}\b")


def _num(token):
    return int(token) if token.isdigit() else _WORD_NUM.get(token)


def _ground_travellers(value, request):
    nt = _norm_map(request)[0]
    if isinstance(value, bool) or not isinstance(value, int):
        return ("unsupported", "value_not_in_request", None)
    totals = {_num(m.group("n")) for m in _TOTAL_TOKEN.finditer(nt)} | {_num(m.group("n")) for m in _TOTAL_INTRO.finditer(nt)}
    parts = [_num(m.group("n")) for m in _PART_TOKEN.finditer(nt)]
    totals.discard(None)
    parts = [x for x in parts if x is not None]
    candidates = set(totals)
    if parts:
        candidates.add(sum(parts))
    if len(totals) > 1:
        return ("unverified", "conflicting_traveller_counts", None)
    if value in candidates:
        quote = (_TOTAL_TOKEN.search(nt) or _TOTAL_INTRO.search(nt) or _PART_TOKEN.search(nt))
        return ("supported", None, _span_regex(request, re.escape(quote.group(0))) if quote else None)
    # Jamais de rejet sur le nombre de voyageurs : une demande cite souvent des sous-groupes (« 4 people must
    # arrive by… », « 4 seniors et 3 jeunes »), et un rejet produisait 5 faux rejets sur le gold train.
    return ("unverified", "travellers_count_unclear" if candidates else "travellers_count_not_found", None)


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


def validate(draft, request, examples=(), reference_date=None):
    """draft : sortie TravelRequestDraft déjà valide au schéma. examples : exemples montrés au modèle, utilisés
    UNIQUEMENT pour nommer le motif d'un rejet déjà décidé (copied_from_example) : ils ne sont jamais une preuve
    et ne changent ni l'acceptation ni le rejet. reference_date : date de référence de la demande, transmise
    explicitement (jamais l'horloge système) ; sans elle, une date sans année reste « unverified ».
    Retourne un dict : accepted, clarify, rejected {champ: motif}, evidence {champ: {status, quote}},
    unverified [champs], field_status {champ: empty|default|supported|unverified|unsupported},
    guard_version."""
    ref = _reference(reference_date)
    accepted, clarify, rejected, evidence, unverified, field_status = {}, [], {}, {}, [], {}
    for field, value in draft.items():
        if _is_empty(value):
            accepted[field] = value
            field_status[field] = "empty"
            continue
        if value == DEFAULTS.get(field):
            accepted[field] = value
            field_status[field] = "default"        # valeur du schéma : jamais une preuve fournie par l'utilisateur
            continue
        status, reason, quote = _ground(field, value, request, ref)
        field_status[field] = status
        if status == "supported":
            evidence[field] = {"status": "supported", "quote": quote}
            if reason:
                evidence[field]["note"] = reason
            accepted[field] = value
        elif status == "unverified":
            evidence[field] = {"status": "unverified", "quote": quote, "note": reason}
            unverified.append(field)
            accepted[field] = value
        else:
            if reason in COPY_RELABEL and _equals_example(field, value, examples):
                reason = "copied_from_example"
            accepted[field] = UNKNOWN_VALUE.get(field)
            clarify.append(field)
            rejected[field] = reason
    return {"accepted": accepted, "clarify": clarify, "rejected": rejected,
            "evidence": evidence, "unverified": unverified, "field_status": field_status,
            "guard_version": GUARD_VERSION}


def guard_identity():
    """Identité du Guard : version déclarée et SHA-256 du code source (fins de ligne normalisées en LF).
    Toute modification du code change l'empreinte, donc l'identité de configuration de la condition D."""
    import hashlib
    with open(__file__, "rb") as fh:
        source = fh.read().replace(b"\r\n", b"\n")
    return {"guard_version": GUARD_VERSION, "guard_sha256": hashlib.sha256(source).hexdigest()}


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
