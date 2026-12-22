"""Strict quote verification.

A quote counts as verified only when it appears in the source token for token.
Case and spacing are ignored. Punctuation is ignored too, except where it
carries meaning:

- a sign on a number or an amount ("-5 mg" is not "5 mg", "-$50" is not
  "$50", and "$-50" is the same as "-$50"),
- a currency symbol ("$50" is not "50") and an amount in parentheses, which
  statements use for a credit ("($50)" is not "$50"),
- a decimal point ("1.5" is not "15"), and a comma that is not a thousands
  separator ("1,5" is not "15"),
- the separator inside a range, fraction, ratio or time ("10-20" is not
  "10 20", "1/2" is not "1 2" or "12", "120/80" and "10:30" stay whole), and
  a spaced dash or slash between two numbers ("10 - 20"), and a slash
  right after a number ("$5/month" is not "$5 month"),
- a comparison operator ("<140" is not ">140", "<=" is not "<", "!=" is not
  "="), and any other math symbol, such as "≈" or "≪", which is kept as it is,
- a percent sign,
- a sentence break: a quote that runs across two sentences of the source
  must keep the break where the source has it, so two fragments cannot be
  joined into one claim.

Thousands separators are dropped ("1,000" matches "1000"), en dashes count as
hyphens ("10–20" matches "10-20"), and "½" is the same as "1/2".

The one tolerance is a spelling variant, and only from explicit lists of
equivalent forms: British and American spellings such as authorisation /
authorization, centre / center, haemoglobin / hemoglobin, cancelled /
canceled. There is no similarity threshold, so "eligible" never passes for
"ineligible", "hypertension" never passes for "hypotension", and "filed" never
passes for "filled".

A quote that appears in the source but may sit inside a negated clause is not
verified: "chest pain at rest" out of "No evidence of chest pain at rest" says
the opposite of the source. Any negation earlier in the same clause blocks the
quote, however far back it is, unless a contrast word ("but", "however") comes
between them. A clause ends at a full stop, a question or exclamation mark, a
semicolon, a line break before a list item, or a blank line. A colon does not
end it, so "Not covered: dental implants" blocks "dental implants". This marks
some ambiguous quotes unverified on purpose; a reviewer can still read them.

Clinical notes also negate and hedge with phrases. Before the quote,
"negative for", "free of", "absence of", "ruled out" and "rule out" block it
as a negation; "possible", "suspected", "evaluate for" and "family history
of" block it as a qualifier ("cuts_off_qualifier"). Right after it, within
three tokens of the same clause, "ruled out", "unlikely", "resolved",
"excluded", "negative", "denied", "absent" and an immediate "not" or "was not" block it as a negation, and
"suspected" or "possible" as a qualifier. "History of" is not a cue: a
history of stroke is itself qualifying evidence in the bundled CPAP policy.

The reason returned says which of these happened, for the reviewer.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass

MIN_TOKENS = 2
MIN_CHARS = 6

NEGATIONS = frozenset(
    {
        "not", "no", "never", "without", "none", "nor", "non", "neither",
        "cannot", "deny", "denied", "denies", "exclude", "excluded", "excludes",
        "except", "unless", "absent", "lack", "lacks", "lacked", "lacking",
        "nothing", "nobody", "nowhere", "hardly", "barely", "scarcely",
        "t", "isn", "doesn", "don", "won", "aren", "wasn", "weren", "hasn",
        "haven", "didn", "shouldn", "wouldn", "couldn",
    }
)

# Clinical notes negate and hedge with phrases, not only with "not" and "no".
# These follow the NegEx convention (Chapman et al., 2001) in spirit, with a
# short hand-picked list rather than the full trigger set. Each is a tuple of
# tokens.
#
# Before the quote, in the same clause: "negative for obstructive sleep
# apnea" must not verify "obstructive sleep apnea".
PRE_NEGATION_PHRASES = (
    ("negative", "for"), ("free", "of"), ("absence", "of"), ("ruled", "out"),
    ("rule", "out"), ("r", "o"), ("no", "evidence"),
)
# Before the quote: the finding is uncertain or belongs to someone else, so
# the quote cannot stand as the patient's documented condition.
PRE_QUALIFIER_PHRASES = (
    ("possible",), ("suspected",), ("suspect",), ("probable",), ("questionable",),
    ("evaluate", "for"), ("evaluation", "for"), ("concern", "for"),
    ("family", "history", "of"),
)
# Right after the quote, in the same clause and within a few tokens:
# "obstructive sleep apnea was ruled out", "resting hypoxemia has resolved".
POST_NEGATION_TOKENS = frozenset({"ruled", "unlikely", "resolved", "excluded", "negative", "denied", "absent"})
POST_QUALIFIER_TOKENS = frozenset({"suspected", "questionable", "possible"})
POST_WINDOW = 3

# A contrast word between a negation and the quote ends the negation's reach:
# "Not covered in network, but covered out of network" lets "covered out of
# network" through.
CONTRASTS = frozenset(
    {"but", "however", "although", "though", "whereas", "yet", "instead", "rather"}
)

# Words that end with a full stop without ending the sentence.
_ABBREVIATIONS = frozenset(
    {"dr", "mr", "mrs", "ms", "st", "vs", "etc", "inc", "ltd", "jr", "sr", "approx",
     "dept", "fig", "max", "min", "avg", "est", "mg", "ml", "oz", "lb", "lbs"}
)

# Regular British-to-American endings. Two words are equivalent only if both
# end up identical after these rewrites.
_SPELLING_RULES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(p), r)
    for p, r in (
        (r"isation(s?)$", r"ization\1"),
        (r"ise(d|s|r|rs)?$", r"ize\1"),
        (r"ising$", "izing"),
        (r"yse(d|s)?$", r"yze\1"),
        (r"ysing$", "yzing"),
        (r"our(s|ed|ing|able|ite|ites)?$", r"or\1"),
        (r"(?<=[^aeiou])tre(s)?$", r"ter\1"),
        (r"(?<=[^aeiou])bre(s)?$", r"ber\1"),
        (r"ogue(s)?$", r"og\1"),
        (r"(?<=[a-z])ae(?=[a-z])", "e"),
        (r"^oe(?=[a-z])", "e"),
        (r"(?<=[a-z])oe(?=[a-z])", "e"),
        (r"gement(s?)$", r"gment\1"),
        (r"ence$", "ense"),
    )
)

# Irregular pairs, listed word by word so that a rule never merges two real
# words (a general "-lled" rule would make "filled" match "filed").
_SPELLING_PAIRS = {
    "cancelled": "canceled", "cancelling": "canceling",
    "labelled": "labeled", "labelling": "labeling",
    "modelled": "modeled", "modelling": "modeling",
    "travelled": "traveled", "travelling": "traveling",
    "counselled": "counseled", "counselling": "counseling",
    "signalled": "signaled", "signalling": "signaling",
    "totalled": "totaled", "totalling": "totaling",
    "fuelled": "fueled", "levelled": "leveled",
    "enrolment": "enrollment", "enrolments": "enrollments",
    "fulfil": "fulfill", "fulfilment": "fulfillment",
    "ageing": "aging", "programme": "program", "programmes": "programs",
    "grey": "gray", "mould": "mold", "manoeuvre": "maneuver",
    "practise": "practice", "practised": "practiced",
}

# Words the endings above would wrongly turn into another real word.
_NO_SPELLING_RULES = frozenset(
    {"four", "your", "our", "hour", "pour", "tour", "prise", "does", "shoe",
     "shoes", "toe", "toes"}
)

_CURRENCY = "$€£¥₹"
_NUMBER = r"(?:[0-9][0-9,]*(?:\.[0-9]+)?|\.[0-9]+)%?"
_THOUSANDS = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?%?")

_TOKEN = re.compile(
    rf"""
    (?P<brk>\n[ \t]*(?:\n|[-*•][ \t]|[0-9]+[.)][ \t]))
    | (?P<op><=|>=|=<|=>|\+/-|-/\+|!=|==|~=|<|>|=|~|\^
           |(?<=[0-9][ \t])[-/:*](?=[ \t]*[-+{_CURRENCY}]?[0-9])
           |(?<=[0-9])[-/:*](?=[ \t]+[-+{_CURRENCY}]?[0-9])
           |(?<=[0-9])\*(?=[0-9])
           |(?<=[0-9%])/(?=[ \t]*[a-z])
           |(?<=[0-9%][ \t])/(?=[ \t]*[a-z])
           |[-+](?=[ \t]+[{_CURRENCY}]?(?:[0-9]|\.[0-9]))
           |%)
    | (?P<num>[-+]?[{_CURRENCY}]?[-+]?{_NUMBER}(?:[-/:][{_CURRENCY}]?{_NUMBER})*)
    | (?P<word>[a-z]+)
    | (?P<stop>[.!?;](?=\s|$))
    | (?P<sym>[^\x00-\x7f])
    """,
    re.VERBOSE,
)

# Unicode forms of operators that have a plain spelling. Anything else in the
# Unicode math or currency blocks is kept as its own token (see "sym").
_UNICODE = {
    "≤": "<=", "≥": ">=", "⩽": "<=", "⩾": ">=", "≦": "<=", "≧": ">=",
    "≠": "!=", "±": "+/-", "∓": "-/+", "−": "-", "–": "-", "—": " ",
    "‘": "'", "’": "'", "＄": "$", "⁄": "/", "∕": "/",
}


@dataclass(frozen=True)
class QuoteCheck:
    ok: bool
    reason: str  # exact | spelling_variant | empty | too_short | changes_number
    #              | changes_operator | changes_negation | cuts_off_negation
    #              | cuts_off_qualifier
    #              | crosses_sentence | changes_wording | not_found


@dataclass(frozen=True)
class Tokens:
    toks: list[str]
    sentence: list[int]  # sentence number of each token
    clause: list[int]  # clause number of each token (a negation's reach)


def _prep(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower() if any(
        ord(c) > 127 for c in text
    ) else text.lower()
    for k, v in _UNICODE.items():
        text = text.replace(k, v)
    text = re.sub(r"[ \t]+", " ", text.replace("\r\n", "\n"))
    return re.sub(r"(?<=[0-9]) +(?=%)", "", text)


def _number_token(text: str, m: re.Match[str]) -> str:
    raw = m.group("num")
    start, end = m.start(), m.end()
    sign = ""
    lead = raw[0] if raw[0] in "+-" else ""
    body = raw[1:] if lead else raw
    currency = ""
    if body and body[0] in _CURRENCY:
        currency, body = body[0], body[1:]
    if body and body[0] in "+-":
        # A sign after a currency symbol always belongs to the amount ("$-50").
        sign, body = body[0], body[1:]
    if lead:
        # A sign in front belongs to the number when it stands alone ("-5",
        # "(-5", "by +2"), not when it joins two things ("10-20", "covid-19").
        before = text[start - 1] if start >= 1 else " "
        if not (before.isalnum() or before in ")]"):
            sign = sign or lead
    # Each number in a range or fraction keeps its separator. A comma inside a
    # number is dropped only where it groups thousands ("1,000"); any other
    # comma ("1,5") is kept, so it cannot silently become a different value.
    parts = re.split(r"([-/:])", body.rstrip(","))
    digits = "".join(
        part.replace(",", "") if _THOUSANDS.fullmatch(part) else part for part in parts
    )
    digits = re.sub(r"(?<![0-9])\.(?=[0-9])", "0.", digits)
    tok = f"{sign}{currency}{digits}"
    if currency and text[:start].rstrip(" \t").endswith("(") and text[end:].lstrip(" \t").startswith(")"):
        tok = f"({tok})"
    return tok


def tokenize_full(text: str) -> Tokens:
    text = _prep(text)
    toks: list[str] = []
    sents: list[int] = []
    clauses: list[int] = []
    sentence = clause = 0
    for m in _TOKEN.finditer(text):
        kind = m.lastgroup
        if kind == "brk":
            sentence += 1
            clause += 1
            continue
        if kind == "stop":
            ch = m.group(kind)
            if ch == "." and toks and (
                (len(toks[-1]) == 1 and toks[-1].isalpha()) or toks[-1] in _ABBREVIATIONS
            ):
                continue
            if ch != ";":
                sentence += 1
            clause += 1
            continue
        if kind == "sym":
            ch = m.group(kind)
            if not unicodedata.category(ch).startswith(("S",)):
                continue
            tok = ch
        elif kind == "num":
            tok = _number_token(text, m)
        else:
            tok = m.group(kind)
        toks.append(tok)
        sents.append(sentence)
        clauses.append(clause)
    return Tokens(toks, sents, clauses)


def tokenize(text: str) -> tuple[list[str], list[int]]:
    """Tokens, and for each token the number of the sentence it is in."""
    t = tokenize_full(text)
    return t.toks, t.sentence


def normalize(text: str) -> str:
    return " ".join(tokenize_full(text).toks)


def _is_number(tok: str) -> bool:
    return any(ch.isdigit() for ch in tok)


def _is_operator(tok: str) -> bool:
    return not tok[0].isalnum() and not _is_number(tok)


def canonical_spelling(word: str) -> str:
    if word in _SPELLING_PAIRS:
        return _SPELLING_PAIRS[word]
    if word in _NO_SPELLING_RULES or not word.isalpha() or len(word) < 4:
        return word
    out = word
    for pattern, repl in _SPELLING_RULES:
        out = pattern.sub(repl, out)
    return out


def spelling_equivalent(a: str, b: str) -> bool:
    if a == b:
        return True
    if a in NEGATIONS or b in NEGATIONS:
        return False
    return canonical_spelling(a) == canonical_spelling(b)


def _negated(start: int, src: Tokens) -> bool:
    """Is there a negation earlier in the clause, with no contrast word after it?"""
    j = start - 1
    while j >= 0 and src.clause[j] == src.clause[start]:
        tok = src.toks[j]
        if tok in CONTRASTS:
            return False
        if tok in NEGATIONS:
            return True
        j -= 1
    return False


def _phrase_before(start: int, src: Tokens, phrases) -> bool:
    """Does one of ``phrases`` end earlier in the clause, with no contrast
    word between it and the quote?"""
    j = start - 1
    while j >= 0 and src.clause[j] == src.clause[start]:
        if src.toks[j] in CONTRASTS:
            return False
        for ph in phrases:
            k = len(ph)
            if j - k + 1 >= 0 and tuple(src.toks[j - k + 1 : j + 1]) == ph and all(
                src.clause[x] == src.clause[start] for x in range(j - k + 1, j + 1)
            ):
                return True
        j -= 1
    return False


def _after(end: int, src: Tokens, tokens: frozenset[str], negations: bool = False) -> bool:
    """Is one of ``tokens`` among the next few tokens of the same clause?

    With ``negations``, a negation word counts too, but only straight after
    a verb such as "was" or "is" ("resting hypoxemia was not present"), so
    an unrelated "no" later in a list does not block the quote.
    """
    if end >= len(src.toks) or end == 0 or src.clause[end] != src.clause[end - 1]:
        return False
    nxt = [
        src.toks[x]
        for x in range(end, min(end + POST_WINDOW, len(src.toks)))
        if src.clause[x] == src.clause[end - 1]
    ]
    # A following contrast starts a different claim; do not borrow its cue.
    nxt = nxt[:next((i for i, token in enumerate(nxt) if token in CONTRASTS), len(nxt))]
    if any(t in tokens for t in nxt):
        return True
    if negations and nxt and nxt[0] == "not":
        return True
    if negations and len(nxt) >= 2 and nxt[0] in _COPULAS and nxt[1] in NEGATIONS:
        return True
    return False


_COPULAS = frozenset({"is", "was", "were", "are", "has", "have", "had", "been"})


def _same_breaks(i: int, quote: Tokens, src: Tokens) -> bool:
    """Does the quote break sentences exactly where this source passage does?"""
    for k in range(1, len(quote.toks)):
        src_break = src.sentence[i + k] != src.sentence[i + k - 1]
        quote_break = quote.sentence[k] != quote.sentence[k - 1]
        if src_break != quote_break:
            return False
    return True


def check_quote(quote: str, source: str) -> QuoteCheck:
    q = tokenize_full(quote)
    qt = q.toks
    if not qt:
        return QuoteCheck(False, "empty")
    if len(qt) < MIN_TOKENS or len(" ".join(qt)) < MIN_CHARS:
        return QuoteCheck(False, "too_short")
    src = tokenize_full(source)
    ht = src.toks
    n = len(qt)
    windows = range(0, max(0, len(ht) - n + 1))

    failures: list[str] = []
    for spelling_ok in (False, True):
        for i in windows:
            window = ht[i : i + n]
            if not spelling_ok:
                if window != qt:
                    continue
            else:
                diffs = [(a, b) for a, b in zip(qt, window, strict=True) if a != b]
                if not diffs or not all(spelling_equivalent(a, b) for a, b in diffs):
                    continue
            if not _same_breaks(i, q, src):
                failures.append("crosses_sentence")
            elif (
                _negated(i, src)
                or _phrase_before(i, src, PRE_NEGATION_PHRASES)
                or _after(i + n, src, POST_NEGATION_TOKENS, negations=True)
            ):
                failures.append("cuts_off_negation")
            elif _phrase_before(i, src, PRE_QUALIFIER_PHRASES) or _after(
                i + n, src, POST_QUALIFIER_TOKENS
            ):
                failures.append("cuts_off_qualifier")
            elif (
                i > 0 and src.clause[i - 1] == src.clause[i]
                and _is_number(qt[0]) and _is_operator(ht[i - 1])
            ) or (
                i + n < len(ht) and src.clause[i + n] == src.clause[i + n - 1]
                and _is_number(qt[-1]) and ht[i + n] in {"/", "%", "-", ":", "*"}
            ):
                failures.append("changes_operator")
            else:
                return QuoteCheck(True, "spelling_variant" if spelling_ok else "exact")
        if failures:
            break
    if failures:
        reason = next(
            (r for r in ("cuts_off_negation", "cuts_off_qualifier") if r in failures),
            failures[0],
        )
        return QuoteCheck(False, reason)

    return QuoteCheck(False, _diagnose(qt, ht))


def _diagnose(qt: list[str], ht: list[str]) -> str:
    """Why the closest passage did not count, for the reviewer."""
    n = len(qt)
    best_ratio, best = 0.0, None
    for size in (n - 1, n, n + 1):
        if size < 1:
            continue
        for i in range(0, max(0, len(ht) - size + 1)):
            window = ht[i : i + size]
            r = difflib.SequenceMatcher(None, qt, window).ratio()
            if r > best_ratio:
                best_ratio, best = r, window
    if best is None or best_ratio < 0.6:
        return "not_found"
    changed: list[str] = []
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(None, qt, best).get_opcodes():
        if op != "equal":
            changed += qt[a1:a2] + best[b1:b2]
    if any(_is_operator(t) for t in changed):
        return "changes_operator"
    if any(_is_number(t) for t in changed):
        return "changes_number"
    if any(t in NEGATIONS for t in changed):
        return "changes_negation"
    return "changes_wording"


def verified(quote: str, source: str) -> bool:
    return check_quote(quote, source).ok
