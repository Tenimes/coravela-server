"""The words that carry a number no code printed, for the Ask chat: number words (English, their slang and the
common European and Turkish ones), ordinals, quantity words, Roman numerals and the characters an English coach
answer may hold. One source for src/app/chat/verify.py (rules 2-3 of its docstring, which says what each refuses
and allows) and src/app/chat/query.py (an exists flag's name, which the answer writes before its numbers, holds none
of them). Every finder returns (start, end, kind, why) spans of the text it reads; it reads plain text (verify drops
the page's markup first)."""
from __future__ import annotations

import re
import unicodedata

Found = tuple[int, int, str, str]       # span, kind, why
# the kinds that never block an answer (designs/chat_design.md section 4b, the soft tier): a vague word of how often
# or how many whose clause holds no number ("vague"), and "one" / "once" / "second" as a pronoun, a conjunction or an
# idiom ("pronoun"). Found only in an answer's text (`refs` given); the strict reading (a lookup's own text, a flag's
# name) refuses them all.
SOFT_KINDS = frozenset({"vague", "pronoun"})

_UNITS = "one two three four five six seven eight nine".split()
_TEENS = "zero ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_ORDINALS = ("zeroth second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth "
             "fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth thirtieth fortieth fiftieth "
             "sixtieth seventieth eightieth ninetieth hundredth thousandth").split()
# a decade or a range of numbers ("in the forties", "the teens"), zero's slang, "umpteen"
_DECADES = "teens twenties thirties forties fifties sixties seventies eighties nineties".split()
_SLANG = "zilch nought naught nada umpteen umpteenth zillion zillions gazillion gazillions".split()
# 0-10 in Spanish, German, French, Italian, Portuguese and Turkish, less the ones that are English words or
# prefixes (six; on, due, null, un, um)
_FOREIGN = ("cero uno una dos tres cuatro cinco seis siete ocho nueve diez "
            "eins zwei drei vier fünf sechs sieben acht neun zehn "
            "zéro une deux trois quatre cinq sept huit neuf dix "
            "tre quattro cinque sei sette otto nove dieci "
            "uma dois duas três sete oito dez "
            "sıfır bir iki üç dört beş altı yedi sekiz dokuz").split()
NUMBER_RE = re.compile(r"\b(?:(?:" + "|".join(_TENS) + r")(?:[-\s](?:" + "|".join(_UNITS) + r"))?|"
                       + "|".join(_UNITS + _TEENS + _ORDINALS + _DECADES + _SLANG + _FOREIGN) + r")\b",
                       re.IGNORECASE)
_ONE_BEFORE = re.compile(r"\b(?:no|any|every|each|this|that|which|the|some|without|next|last|previous|following"
                         r"|other|a\s+better|a\s+worse)\s+$", re.IGNORECASE)
# "a fast one", "the early ones": an article and one describing word make "one" a noun's stand-in, unless the word
# itself counts ("the only one", "a single one")
_ONE_ADJ = re.compile(r"\b(?:a|an|the)\s+(?!(?:only|just|single|lone|sole|mere|total|extra|additional|exactly|whole"
                      r"|net)\b)[A-Za-z][A-Za-z-]*\s+$", re.IGNORECASE)
_ONE_COUNTED = re.compile(r"\b(?:only|just|exactly|with|at\s+(?:least|most))\s+$", re.IGNORECASE)
_ONE_COPULA = re.compile(r"\b(?:is|was)\s+$", re.IGNORECASE)
_ONE_DEFINED = re.compile(r"\s+(?:called|named|known|who|whose)\b", re.IGNORECASE)     # "is one" defining a term
_ONE_AFTER = re.compile(r"\s+(?:of|another|could|can|would|might|should|may|must)\b|-(?:way|off|tap|deag|sided)\b",
                        re.IGNORECASE)
_NOT_A_HALF = r"(?!\s+(?:of|the|their|a|an)\b)"     # "the half of their rounds" is a fraction
MATCH_HALF = re.compile(r"\b(?:first|second|other|this|that|each|same|next|last)\s+half\b|\bhalf[-\s]buys?\b"
                        r"|\bboth\s+halves\b|\bhalf[-\s]?time\b"
                        rf"|\b(?:the|at|after|before)\s+half\b{_NOT_A_HALF}"
                        r"|\bsecond\s+rounds?\b",    # "the second round" (of a half: after the pistol) is CS vocabulary
                        re.IGNORECASE)

ROUND_NOUNS = (r"(?:rounds?|times?|games?|match(?:es)?|maps?|halves|ecos?|forces?|pistols?|buys?|retakes?|"
               r"plants?|executes?|attempts?|occasions?|instances?|cases?|occurrences?)")
_FOLD = "|".join([r"\d+", "many", "multi", "several", *_UNITS, *_TEENS, *_TENS])
_ALWAYS_RE = re.compile(
    r"\b(?:twice|thrice|halved|doubled|tripled|quadrupled|quadruples?|doubles|triples|hundreds?|thousands?"
    r"|millions?|dozens?|tens(?=\s+of\b)|thirds|fourths|fifths|sixths|eighths|tenths|single|couple|pairs?|nil"
    r"|never|always|none|majority|minority|mostly|usually|rarely|seldom|halves|half"
    r"|handful|(?<!too\s)few|several|duo|trio|quartet|quintet|neither|lone|solo|a\s+score\s+of|scores\s+of"
    r"|sole|invariably|unfailingly|without\s+exception|evenly|even\s+split|split\s+even|coin[-\s]?flips?"
    r"|toss[-\s]?ups?|hat[-\s]?tricks?|a\s+brace|brace\s+of|quads?|pentas?|(?:double|triple|quadra?)[-\s]?kills?"
    r"|(?:double|triple)[-\s]digits?|(?:a|an)\s+(?:minute|hour|day|week|month|year|decade|century)"
    rf"|(?:{_FOLD})-?fold|both(?!\s+(?:teams|sides|sites|halves)\b)"
    r"|quarters?(?![\s-]?finals?)|(?:double|triple)(?=\s+(?:the|their|his|its|as|that|what|them)\b))\b",
    re.IGNORECASE)
_ONCE_RE = re.compile(r"\bonce\b(?!\s+(?:the|they|their|he|she|it|we|you|both|that|this|everyone|someone|his|her|its"
                      r"|our|your|these|those|there|inside)\b)",
                      re.IGNORECASE)
_AT_ONCE = re.compile(r"\bat\s+once\b", re.IGNORECASE)
_MOST_OK = re.compile(r"\bmost\s+(?:common|commonly|often|frequent|frequently|likely)\b", re.IGNORECASE)
_QUANT_RE = re.compile(
    rf"\bin\s+(?P<a>all|every|most)\b|\b(?P<b>all|most)(?=\s+of\b)"
    rf"|\b(?P<c>all|every|most)\b(?!-)(?=(?:\s+[\w'&-]+){{0,4}}?\s+{ROUND_NOUNS}\b)"
    rf"|\b(?P<d>no)\b(?=(?:\s+[\w'&-]+){{0,2}}?\s+(?:rounds?|times?|games?|match(?:es)?|maps?|occasions?"
    rf"|instances?|cases?|occurrences?)\b)", re.IGNORECASE)

# a whole word of two letters or more that reads as a Roman numeral up to XCIX
ROMAN_RE = re.compile(r"(?<![\w-])(?=[IVXLC]{2,}(?![\w-]))(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})(?![\w-])",
                      re.IGNORECASE)
# one capital I V X L C standing as a count: right before a counted noun ("in V rounds", "won X rounds"), or alone
# after a colon or "=" ("A: V."). Elsewhere a lone letter is a site, a pronoun or a placeholder, and stays.
_COUNTED = (rf"(?:{ROUND_NOUNS}|kills?|deaths?|frags?|duels?|picks?|trades?|players?|men|smokes?|flash(?:es)?"
            r"|flashbangs?|molotovs?|mollies|nades?|grenades?|wins?|losses|points?|seconds?|minutes?)")
_ROMAN_AFTER_COLON = re.compile(r"(?<=[:=])[ \t]*([IVXLC])(?=[ \t]*(?:[.,;!?)]|$))", re.MULTILINE)
_ROMAN_BEFORE_NOUN = re.compile(rf"(?<![\w'’-])[IVXLC](?=[ \t]+{_COUNTED}\b)")

# outside references and names an answer holds ASCII and these typographic marks, nothing else (no other script,
# emoji, symbol or combining mark: each could carry a number, and an English coach answer needs none of them)
TYPOGRAPHIC = frozenset("–—‘’“”…·«»→•")


def plain_char(ch: str) -> bool:
    """A character an English answer may hold outside names and references."""
    return " " <= ch <= "~" or ch.isspace() or ch in TYPOGRAPHIC


def number_words(text: str, soft: bool = False) -> list[Found]:
    """`soft` (an answer's text): "one" and "second" that count nothing (_soft_one, _soft_second: a pronoun, an
    idiom, not before a noun) come back as kind "pronoun", which never blocks."""
    out = []
    halves = [m.span() for m in MATCH_HALF.finditer(text)]
    reach = 0       # the end of an idiom already reported whole ("one by one")
    for m in NUMBER_RE.finditer(text):
        w = m.group(0).lower()
        if m.start() < reach or (w == "one" and _pronoun_one(text, m)):
            continue
        idiom = _ONE_IDIOM.match(text, m.end()) if soft and w == "one" else None
        if idiom:
            reach = idiom.end()
            out.append((m.start(), reach, "pronoun", f'"{text[m.start():reach]}" is an idiom, not a count'))
            continue
        if w == "second" and any(a <= m.start() < b for a, b in halves):
            continue
        if soft and ((w == "one" and _soft_one(text, m)) or (w == "second" and _soft_second(text, m))):
            out.append((*m.span(), "pronoun", f'"{m.group(0)}" read as a pronoun or an idiom, not a count: check '
                                              f'it says no number'))
            continue
        why = ('"one" reads as the number here (the pronoun stands after the / that / next / last / other, not '
               'after only / just / with)' if w == "one" else f'"{m.group(0)}" is a number word')
        out.append((*m.span(), "number_word", why))
    return out


# the words after which "one" / "second" stand alone (a pronoun: "with one, A ..."), not as a noun's determiner ("one
# site", "second smoke"): function words
_FUNCTION = frozenset("""and or but nor of in on at to for with by from into onto as than so if then is was were are be
been being has have had did does do not that which who whom whose when where while because since after before until
though although they them their it its he him his she her we us our you your i me my this these those there here the a
an could can would might should may must will shall""".split())
_ONE_IDIOM = re.compile(r"\s+(?:by\s+one|at\s+a\s+time|after\s+(?:the\s+)?other|after\s+another)\b", re.IGNORECASE)
_ONE_EXACT = re.compile(r"\b(?:only|just|exactly|at\s+(?:least|most))\s+$", re.IGNORECASE)
_ALONE_BEFORE = re.compile(r"(?:^|[:=.!?\n])\s*$")
_ALONE_AFTER = re.compile(r"\s*(?:[.!?;,)\n]|$)")


def _determiner(text: str, end: int) -> bool:
    """The word right after `end` (only spaces between) is a noun the number word counts or ranks: any word but a
    function word ("one site", "one each", "second most")."""
    m = re.match(r"[ \t]+([A-Za-z][\w'-]*)", text[end:])
    return bool(m) and m.group(1).lower() not in _FUNCTION


def _alone(text: str, m: re.Match) -> bool:
    """The word alone as an answer ("One.", "A plants: one.") or a copula's value ("the count was one.")."""
    before = text[:m.start()]
    return bool(_ALONE_AFTER.match(text, m.end())) and bool(
        _ALONE_BEFORE.search(before) or re.search(r"\b(?:is|was|are|were|be)\s+$", before, re.IGNORECASE))


def _soft_one(text: str, m: re.Match) -> bool:
    """"one" that counts nothing: an idiom ("one by one", "one at a time"), or a pronoun ("with one, A ...") that is
    not after only / just / exactly / at least / at most / is / was (the count was one), not before a noun and not
    alone as an answer."""
    if _ONE_IDIOM.match(text, m.end()):
        return True
    before = text[:m.start()]
    return not (_ONE_EXACT.search(before) or _ONE_COPULA.search(before) or _determiner(text, m.end())
                or _alone(text, m))


def _soft_second(text: str, m: re.Match) -> bool:
    """"second" before no noun ("at the second", "for a second"); "the second smoke", "second most", "every second
    ..." rank or count and are the `ord` reference's."""
    if re.search(r"\b(?:every|each)\s+$", text[:m.start()], re.IGNORECASE):
        return False
    return not (_determiner(text, m.end()) or _alone(text, m))


def _pronoun_one(text: str, m: re.Match) -> bool:
    """"one" as a pronoun; never before a round noun ("the next one rounds", "the one round": a count), nor after a
    word that counts it ("only one of them", "just one could")."""
    before = text[:m.start()]
    if re.match(rf"\s+{ROUND_NOUNS}\b", text[m.end():], re.IGNORECASE) or _ONE_COUNTED.search(before):
        return False
    if _ONE_ADJ.search(before) and not re.match(rf"\s+{_COUNTED}\b", text[m.end():], re.IGNORECASE):
        return True
    return bool(_ONE_BEFORE.search(before) or _ONE_AFTER.match(text, m.end())
                or (_ONE_COPULA.search(before) and _ONE_DEFINED.match(text, m.end())))


def quantity_words(text: str, half_row: bool = False, refs: list[tuple[int, int]] | None = None) -> list[Found]:
    """`half_row`: a result of this turn has a row labelled "half" (the buy class), which "half" may name. `refs`:
    the spans of the number references in `text` (verify: an answer's text), which reads the two tiers: a vague word
    of how often or how many (_SOFT_WORDS, "all / every / most" quantifying rounds, often, many) is refused only where
    its clause holds a number (it then says how often of that number: "never lost {ref}", "most of {ref}"), else it
    is flagged soft (kind "vague"); "once" opening a clause is soft (kind "pronoun"). None reads `text` strictly (a
    lookup's own text, a flag's name: every such word refused, as nothing there is a reference)."""
    halves = [m.span() for m in MATCH_HALF.finditer(text)]
    if half_row:
        halves += [m.span() for m in re.finditer(r"\bhalf\b(?!\s+(?:of|the|their|a|an|as)\b)", text, re.I)]
    if refs is not None:        # "halves" in an answer are a match's halves, unless something is cut "in halves"
        halves += [m.span() for m in re.finditer(r"(?<!\bin\s)(?<!\binto\s)\bhalves\b", text, re.I)]
    ok_most = {m.start() for m in _MOST_OK.finditer(text)}
    at_once = [m.span() for m in _AT_ONCE.finditer(text)]
    refused = [m for m in _ALWAYS_RE.finditer(text)
               if not (m.group(0).lower() in ("half", "halves") and any(a <= m.start() < b for a, b in halves))]
    onces = [m for m in _ONCE_RE.finditer(text) if not any(a <= m.start() < b for a, b in at_once)]
    numbers = None if refs is None else _number_spans(text, refs)
    out = []
    for m in refused:
        if numbers is None or not _soft_word(text, m):
            out.append((*m.span(), "quantity", f'"{m.group(0)}" is refused in any sense (it counts or rounds)'))
        else:
            out.append(_tier(text, m.span(), numbers, "quantity", f'"{m.group(0)}" says how often or how many of '
                                                                  f'the number in its clause'))
    for m in onces:
        soft = numbers is not None and _once_opens(text, m.end())
        out.append((*m.span(), "pronoun", '"once" read as "as soon as", not a count: check it says no number')
                   if soft else (*m.span(), "quantity", '"once" is refused in any sense (it counts or rounds)'))
    for m in _QUANT_RE.finditer(text):
        g = next(x for x in ("a", "b", "c", "d") if m.group(x))
        if m.start(g) in ok_most:
            continue
        why = (f'"{m.group(g)}" quantifies rounds ("in all", "most of", before rounds / times / matches), even to '
               f'define a filter')
        out.append((*m.span(g), "quantifier", why) if numbers is None or g == "d" else
                   _tier(text, m.span(g), numbers, "quantifier", why))
    if numbers is not None:
        out += _all_every(text, numbers, {f[0] for f in out})
        out += [_tier(text, m.span(), numbers, None, "") for m in _OFTEN_RE.finditer(text)]
    return [f for f in out if f is not None]


# a vague word of frequency or amount says no number by itself: in an answer it is flagged soft where its clause holds
# no number (a reference, a number word, a digit), and refused where it does ("they never lost {ref}", "rarely wins:
# {r3|dem0n|k_of_n}", "mostly B, {r1|B|share}": it tells how often of the printed number, which only the number may)
_SOFT_WORDS = frozenset("never always mostly usually rarely seldom few several evenly both none majority".split())
_EVEN = re.compile(r"even\s+split|split\s+even", re.IGNORECASE)
_OFTEN_RE = re.compile(r"(?<!\bmost\s)(?<!\bhow\s)\b(?:often|many)\b(?![-\w])", re.IGNORECASE)
# "once" opening a clause ("once Mid is given up"); before these it counts ("once in", "once a round", "once more")
_ONCE_COUNTS = frozenset("in per a an every each more again or and before after during with on at than over".split())
# a vague word's clause ends at , . ! ? or a blank line: a ";" or a single line break ties it to the next part
# ("they rarely do; B {ref}")
_CLAUSE_BREAK = re.compile(r"[,.!?]|\n[ \t]*\n")


def _soft_word(text: str, m: re.Match) -> bool:
    w = " ".join(m.group(0).lower().split())
    if w == "few":
        return not re.search(r"\ba\s+$", text[:m.start()], re.IGNORECASE)      # "a few" is a small number
    if w == "single":       # "no single entry player": no one player stands out, no count ("a single kill" counts)
        return bool(re.search(r"\bno\s+$", text[:m.start()], re.IGNORECASE)) and \
            not re.match(r"[-\s]+digits?\b", text[m.end():], re.IGNORECASE)
    return w in _SOFT_WORDS or bool(_EVEN.fullmatch(w))


def _tier(text: str, span: tuple[int, int], numbers: list[tuple[int, int]], hard: str | None, why: str) -> Found | None:
    """A vague word's tier: refused (kind `hard`, `why`) when its clause holds a number, else soft ("vague"); with
    `hard` None (often, many: allowed beside a number, which says how often) nothing then."""
    if _clause_counts(text, span[0], numbers):
        return (*span, hard, why) if hard else None
    w = text[span[0]:span[1]]
    return (*span, "vague", f'"{w}" says how often or how many with no number: check it against the data')


def _once_opens(text: str, end: int) -> bool:
    m = re.match(r"[ \t]+([A-Za-z][\w'-]*)", text[end:])
    return bool(m) and m.group(1).lower() not in _ONCE_COUNTS


def _number_spans(text: str, refs: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """What in `text` says a number: the references, the number words read as numbers (not a pronoun "one"), digit
    runs standing as their own word (not a name's: "dem0n", "B8")."""
    return [*refs, *((a, b) for a, b, k, _ in number_words(text, soft=True) if k not in SOFT_KINDS),
            *(m.span() for m in re.finditer(r"(?<![A-Za-z0-9_])\d+(?![A-Za-z_])", text))]


def _clause(text: str, i: int) -> tuple[int, int]:
    """The clause around i, between , . ! ? and blank lines (_CLAUSE_BREAK: a colon, a bracket, a ";" or a single
    line break goes on with it: "rarely wins: {ref}", "mostly B ({ref})"); a clause of two words or fewer ("Mostly,
    ...", "{ref}, mostly.") is an aside of its neighbours and runs into both."""
    a = max((m.end() for m in _CLAUSE_BREAK.finditer(text, 0, i)), default=0)
    nxt = _CLAUSE_BREAK.search(text, i)
    b = nxt.start() if nxt else len(text)
    if len(re.findall(r"\w+", text[a:b])) <= 2:
        before = [m.end() for m in _CLAUSE_BREAK.finditer(text, 0, max(a - 1, 0))]
        a = before[-1] if before else 0
        if nxt:
            after = _CLAUSE_BREAK.search(text, b + 1)
            b = after.start() if after else len(text)
    return a, b


def _clause_counts(text: str, i: int, numbers: list[tuple[int, int]]) -> bool:
    """The clause around i holds a number; a clause after a comma that opens with a number (within its first words:
    "mostly B, {ref}", "mostly B, at {ref}") is this one's aside."""
    a, b = _clause(text, i)
    if b < len(text) and text[b] == ",":
        head = re.match(r"[,\s]*(?:[\w'-]+\s+){0,2}", text[b:])
        if any(b <= s <= b + head.end() for s, _ in numbers):
            b = _clause(text, b + head.end())[1]
    return any(a <= s < b for s, _ in numbers)


def _all_every(text: str, numbers: list[tuple[int, int]], done: set[int]) -> list[Found]:
    """"all" / "every" beside a number in their clause ("every entry died first ({ref})": refused, they say the share
    is every round) or right after a round noun ("their T rounds all went B": soft)."""
    out = []
    for m in re.finditer(r"(?<!\bat\s)(?<!\bafter\s)(?<!\babove\s)\b(?:all|every)\b(?!-)", text, re.IGNORECASE):
        if m.start() in done:
            continue
        a, _ = _clause(text, m.start())
        after_rounds = re.search(rf"\b{ROUND_NOUNS}(?:\s+[\w'-]+){{0,2}}?\s+$", text[a:m.start()], re.IGNORECASE)
        if _clause_counts(text, m.start(), numbers):
            out.append((*m.span(), "quantifier", f'"{m.group(0)}" says every round beside a number'))
        elif after_rounds:
            out.append(_tier(text, m.span(), numbers, "quantifier", ""))
    return out


def roman(text: str, names: set[str] = frozenset()) -> list[Found]:
    """Roman numerals: a word of two letters or more by pattern (case-insensitive), and one capital standing as a
    count (_ROMAN_BEFORE_NOUN, _ROMAN_AFTER_COLON); `names` (words as written) keep theirs."""
    spans = [m.span() for m in ROMAN_RE.finditer(text)] + [m.span() for m in _ROMAN_BEFORE_NOUN.finditer(text)]
    spans += [m.span(1) for m in _ROMAN_AFTER_COLON.finditer(text)]
    return [(a, b, "number_char", "a Roman numeral") for a, b in sorted(set(spans)) if text[a:b] not in names]


def refused(text: str, half_row: bool = False) -> list[Found]:
    """Every number word, ordinal, quantity word and Roman numeral of `text`, and its characters outside
    plain_char (by run of them)."""
    out = number_words(text) + quantity_words(text, half_row) + roman(text)
    out += [(m.start(), m.end(), "char", "a character outside plain English text")
            for m in re.finditer(r"[^ -~\s" + "".join(TYPOGRAPHIC) + r"]+", text)]
    return sorted(out)


# letters of other scripts drawn like Latin ones, read as those when text is tested for a number: "twеlve" with a
# Cyrillic е is "twelve" (Cyrillic and Greek; NFKC maps the fullwidth and mathematical letters itself)
_LOOKALIKE = str.maketrans(
    "аеорсухіјѕԁԛԝһӏАВЕКМНОРСТХУІЈЅԚԜαοινκυρεΑΒΕΖΗΙΚΜΝΟΡΤΥΧı",
    "aeopcyxijsdqwhlABEKMHOPCTXYIJSQWaoivkupeABEZHIKMNOPTYXi")


def fold(text: str, skip=None) -> tuple[str, list[int]]:
    """`text` as the checker reads it for numbers: format characters (Unicode Cf: a soft hyphen, a zero-width space
    or joiner) dropped, every other character NFKC-normalised ("ﬁve", fullwidth and mathematical letters are
    "five") and a letter drawn like a Latin one read as it (_LOOKALIKE). `skip(text, i)` > 0 drops that many
    characters at i (verify: the page's marks). Returns the folded text and, per folded character, its offset in
    `text`. One reading for src/app/chat/verify.py's rules 2-3 and the lookup's text (`counts`, `written`)."""
    chars: list[str] = []
    pos: list[int] = []
    i = 0
    while i < len(text):
        n = skip(text, i) if skip else 0
        if n:
            i += n
            continue
        if unicodedata.category(text[i]) != "Cf":
            for c in unicodedata.normalize("NFKC", text[i]).translate(_LOOKALIKE):
                chars.append(c)
                pos.append(i)
        i += 1
    return "".join(chars), pos


def finds(view: str, names: set[str] = frozenset(), half_row: bool = False,
          refs: list[tuple[int, int]] | None = None) -> list[Found]:
    """Rule 3 and the Roman numerals on folded text (`fold`): number words, ordinals, quantity words, Roman numerals
    (`names` keep theirs); `refs` the number references' spans in an answer (quantity_words), which also makes the
    soft tier (SOFT_KINDS) of number_words and quantity_words."""
    return roman(view, names) + number_words(view, soft=refs is not None) + quantity_words(view, half_row, refs)


def counts(text: str) -> list[Found]:
    """What in `text` carries a number, read through `fold`: a word only of digits ("12", the parts of "1:23"), a
    number character, a number word, a quantity word or a Roman numeral. Offsets in the folded text. A data string
    that counts names no row of its own except whole, in a name column (verify `_names`, the lookup's cells)."""
    view, _ = fold(text)
    out = [(*m.span(), "digit", "a number") for m in re.finditer(r"\w+", view)
           if all(ch.isdigit() or numeric_char(ch) for ch in m.group(0))]
    out += [(i, i + 1, "number_char", "a number character") for i, ch in enumerate(view) if numeric_char(ch)]
    return sorted(out + finds(view))


_NAME_STAND_IN = "name"


def written(text: str, names: set[str] = frozenset()) -> str | None:
    """Why `text` that code wrote itself (a lookup's text cell, title or column name: not a string the data handed
    out) cannot stand on the page or in a result the answer's checker reads: the first thing in it that could carry a
    number: a character outside plain_char, a digit or any number character, a number word, a quantity word or a
    Roman numeral (read through `fold`). A whole word (punctuation stripped) in `names` (casefolded words of strings
    the data printed, none of them counting: "dem0n", "B8", "Böser") keeps its digits and characters. None when it
    may stand."""
    out, at = [], 0
    for m in re.finditer(r"\S+", text):
        w = m.group(0)
        a, b = m.span()
        core = w.strip(".,;:!?()[]{}\"'“”‘’«»")
        special = any(ch.isdigit() or numeric_char(ch) or not plain_char(ch) for ch in core)
        if special and core.casefold() in names:
            s = a + w.index(core)
            out += [text[at:s], _NAME_STAND_IN]
            at = s + len(core)
    out.append(text[at:])
    shown = "".join(out)
    for m in re.finditer(r"\S+", shown):
        if any(not plain_char(ch) or ch.isdigit() or numeric_char(ch) for ch in m.group(0)):
            return m.group(0)
    view = fold(shown)[0]
    found = sorted(finds(view))
    return view[found[0][0]:found[0][1]] if found else None


def name_column(col: str) -> bool:
    """A column whose values are names (config.CHAT_NAME_COLUMNS, whole or as the last part after "_":
    "other_player", "first_death_area", also before a side suffix: "first_death_area_us"): only there does a value
    that `counts` name anything (verify's names, the lookup's cells)."""
    from src import config
    base = col.removesuffix("_us").removesuffix("_them")
    return col in config.CHAT_NAME_COLUMNS or base.rsplit("_", 1)[-1] in config.CHAT_NAME_COLUMNS


def numeric_char(ch: str) -> bool:
    """A number character other than an ASCII digit: Unicode Nd / Nl / No, or any character with a numeric value
    (CJK numerals are letters, Lo)."""
    return ch not in "0123456789" and (unicodedata.category(ch) in ("Nd", "Nl", "No")
                                       or unicodedata.numeric(ch, None) is not None)
