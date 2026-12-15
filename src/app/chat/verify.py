"""The Ask chat's answer checker (designs/chat_design.md section 4b, numbers by reference). The model writes no
number: it writes references to result cells, src/app/chat/render.py prints them, and this module refuses whatever
in the text could still carry a number no code printed. It is an ALLOWLIST: a free digit, a number word, a
quantity word, and anything around a reference other than the plain wording below, is refused. It reads the model's
RAW text (so nothing a reference printed is read) and reports offsets in the RENDERED text (Python indices).

Two tiers. HARD (refused: the loop asks for a rewrite, then `verified: false`): whatever states or builds a number
no code printed (rules 2-4 below). SOFT (never refused, never a retry; returned for the page to underline): a vague
word of how often or how many with no number in its clause, and "one" / "once" / "second" as a pronoun, a
conjunction or an idiom (rule 3, words.SOFT_KINDS).

`check(rendered, raw, results, names=(), said=())`: `rendered` is render.render()'s output for `raw`, `results` this
turn's results, `names` extra names (the team, the maps, the facts schema's categorical values: `schema_names`),
`said` the coach's own words the answer may repeat (`said_words` of his question and his board's words), `areas` the
names his setup may give its areas (`schema_areas`, the groups, the map's regions). Returns
{ok, unmatched: [{token, at, kind, why}], soft: [{token, at, why}]}; ok is False when anything is unmatched (the
hard tier) or a reference was bad (render's `bad`); `soft` never changes ok (a soft token inside a hard one is
dropped). `kind` names the rule that refused the token (src/app/chat/llm.py keys its rewrite hints on it), `why` says
it for the model ("read as a ratio", the row the text named); a token holding narrower refused tokens carries their
reasons too.
The coach's question is never a source of names (the coach's numbers restated are not findings), but for one kind
of word (`said_words`, rule 2): a CT or T formation written with dashes or as a run of areas.

1. References (render.py) must name a successful result of this turn, a row it has and a column that row has; the
   bad ones come from render, not from here.

2. Free digits. Every run of digits outside a reference is refused (the whole word it sits in is the token: "9",
   "46%", "5v4", "1:23", "r9"), except:
   - inside a name: a word with a letter and an ASCII digit (case-insensitive, "-", "_" and spaces ignored, so
     "AK-47" matches "ak47"; a word joined by "-" or "/" passes when each of its parts with a digit is a name) that
     is one of: a one-word string cell of this turn's successful results (not their `key` / `label` columns), one of
     `names` (a schema value with a word that is only digits, such as a formation "2 A Main, 1 B Short", only when a
     result prints it; a result cell that counts, a word only of digits or a number, quantity or Roman word in it
     (words.counts), only in a name column, config.CHAT_NAME_COLUMNS, and only whole: a player named "won 12 of 13
     pistols" protects that phrase in the player column and nothing as an event's detail), a part or the whole of
     a listed round key's demo stem ("m1"), or a fixed name (CS2, the
     game's weapons from config.WEAPON_ICON_FILE and their display spellings, the maps of src/app/workspace.MAPS). A
     name of several words, or one holding a number word ("Five-SeveN"), counts only as the whole phrase: "R8
     Revolver" gives no "R8", "4 Ramp, 1 Cave (like furia m1 R6)" no "R6". A name glued to "$" or "%" ("B8%") is
     refused. A word `R` + digits ("R8", "r6": a round's number) is refused unless a result cell is exactly that
     word. A date ("2026-06-02") passes when it is exactly a result cell or one of `names` (the schema's `date`
     values). Never a source of names: a query's own strings (a filter value is not a fact) and the question. A
     word that is only digits is never a name.
   - the coach's own formation (`said`, from `said_words`): a whole word of his question or of his board's caption,
     labels and notes that is single digits joined by "-", three groups or more, five players at most ("2-1-2",
     "1-3-1", "2-2-1"), repeated exactly as a whole word ("2-1-2%", "$2-1-2", "12-1-2" stay refused). Nothing else
     he wrote passes: no bare digit ("is it 64%?" allows no "64%" and no "64"), no score or range ("13-3", "7-10":
     two groups), no number word, no word of letters and digits ("64pct", "30s", "5v4"). The same setup told by
     area ("3 B, 1 Mid, 1 A"): a run of two items or more, each a digit 1-5, spaces and one of `areas` (longest
     first; case ignored but for a one-letter name), joined by "," or "/" (an "and" allowed) or spaces on one line,
     the digits summing to five at most; it passes only as the whole run, exactly as he wrote it: "3 B" alone, the
     run with an item more or less ("3 B, 1 Mid, 1 A, 1 Cave"), a longer area ("1 A site") or an item glued to
     "$", "%", a digit or a word stay refused. check() applies this rule to whatever `said` it is given, so a
     caller cannot widen it.
   - markdown list markers at a line start with text after them on the line ("1. B", "2) A"; a bare "46." line is
     a number).
   - a citation "[r3]" / "[R1, r3]" naming successful results of this turn (one naming another id is refused).
   Any other number character is refused wherever it stands: a character with a numeric value other than an ASCII
   digit (Unicode Nd / Nl / No: "٣", "３", "²", "½", "⅓", "⑤", "𝟒"; CJK numerals such as "三"), and a Roman numeral
   (by pattern, I V X L C, two letters or more: II, XXIV, XXXIX, xc; case-insensitive, a whole word; and one capital
   I V X L C standing as a count: right before a counted noun, "in V rounds", "X kills", or alone after a colon,
   "A: V."; a lone letter elsewhere is a site, a pronoun or a placeholder) unless a result cell or a name prints
   that exact word.
   Characters: outside references and names only ASCII, whitespace and the typographic marks of
   words.TYPOGRAPHIC (– — ‘ ’ “ ” … · « » → •). Another script, an emoji ("🔟", "💯"), a symbol, a combining or
   format mark is refused (kind "char"), with the word around it, unless a name spells that word: an English coach
   answer needs none of them, and each could carry a number.

Rules 2 (digits, number characters) and 3 read the text without the page's marks (*, `, __: "fi**ve**" is "five"
on the page), without format characters (Unicode Cf: a soft hyphen, a zero-width joiner or space), with each
character NFKC-normalised ("ﬁve", "ｆｉｖｅ", "𝑓𝑖𝑣𝑒" are "five") and a Cyrillic or Greek letter drawn like a Latin one
read as it (words.fold, the one reading the lookup's own text gets too); offsets are reported in the raw text. The word
lists live in src/app/chat/words.py (one source with query.py's flag names). An exists flag's row labels ("<name>"
/ "not <name>") are never names: the model chose those words, so "{r1|three smokes|rate}" protects no "three".

3. Quantity words (they do arithmetic or rounding no code did), refused:
   - anywhere: twice, thrice, halved, doubled, tripled, quadrupled, doubles / triples / quadruple(s), hundred(s),
     thousand(s), million(s), dozen(s), "tens of", thirds, fourths, fifths, sixths, eighths, tenths, quarter(s) (not
     quarter-final), single (not "no single", below), couple, pair(s), nil, minority, handful, "a few", duo, trio,
     quartet, quintet, neither, lone, solo, sole, invariably, unfailingly, "without exception", "a score of", "scores
     of",
     coin flip, toss-up, hat-trick, "a brace", "brace of", quad(s), penta(s), double /
     triple / quadra kill, single / double / triple digit(s), "a / an" + minute / hour / day / week / month / year /
     decade / century ("a minute in"), a number or "many" / "multi" / "several" + "fold" ("threefold", "2-fold");
     half / halves, except a match half ("first / second / other / this / that / each / same / next / last half",
     "the / at / after / before half" not followed by of / the / their / a / an, "half-time", "both halves"; in an
     answer "halves" unless after in / into), "half buy", and "half" naming a row labelled half (a buy class) of
     this turn's results when no of / the / their / a / an / as follows; double / triple before the|their|his|
     its|as|that|what|them; once, except "at once" and "once" opening a clause (once the / they / their / he / it /
     we / you / both / that / this / everyone / someone / his / her / its / our / your / these / those / there /
     inside); "once" before any other word but in / per / a / an / every / each / more / again / or / and / before /
     after / during / with / on / at / than / over ("once Mid is given up") is SOFT.
   - vague words (words.quantity_words): never, always, mostly, usually, rarely, seldom, few (not "a few"; "too
     few" anywhere), several, evenly, "even split", both ("both teams / sides / sites / halves" are no count), none,
     majority, "no single" ("no single entry player": no one stands out), often and many (not "most often", "how
     many"). HARD when their clause (between , . ! ? and blank
     lines; a colon, a bracket, a ";" or a single line break goes on with it, a clause of two words or fewer runs
     into its neighbours, and a clause after a comma that opens with a number within two words is its aside) holds
     a number reference (not a round's label), a number word, or a digit standing as its own word (not a name's,
     "dem0n"): they then tell how often or how much of a printed number ("never lost {r1|B|share}", "rarely wins:
     {r3|dem0n|k_of_n}", "mostly B, {r1|B|share}"); often and many are then allowed (the number says how often).
     With no number in their clause they are SOFT ("they mostly plant B", "none comes close", "won both").
   - all, every, most when they quantify rounds: right after "in" ("in all", "in most"), right before "of" ("most
     of"), or followed within five words by a round noun (round, time, game, match, map, halves, eco, force, pistol,
     buy, retake, plant, execute, attempt, occasion, instance, case, occurrence; singular or plural); in an answer
     also all / every (not "at / after / above all") when their clause holds a number as above, or right after a
     round noun ("their T rounds all went B"). HARD with a number in their clause, else SOFT, as the vague words.
     "most common / commonly / often / frequent / frequently / likely" is a superlative over the groups and allowed.
     "no" before a round, time, game, match, map, occasion, instance, case or occurrence within three words ("no
     rounds", "on no occasion") is HARD; "no plant", "no one" are allowed.
   - number words zero..ninety-nine ("twenty-one", "twenty one") and the ordinals second..twentieth, the tens'
     (thirtieth..ninetieth), hundredth, thousandth; the decades (teens, twenties .. nineties: "in the forties"),
     zilch, nought, naught, nada, umpteen(th), zillion; 0-10 in Spanish, German, French, Italian, Portuguese and
     Turkish ("tres", "drei", "trois", "tre", "três", "üç"; not the ones that are English words: six, on, due,
     null, un, um). "first" is allowed (first kill, first smoke), "second" in "second half" / "second round". Any
     other order is the `ord` reference (render.py: "{r1|2 & B Site|ord} smoke" prints "second smoke"), never a word
     or a digit the model wrote ("2nd" is a free digit). "one" as a pronoun is allowed: after no / any / every /
     without / each / this / that / which / the / some / next / last / previous / following / other / a better / a
     worse, after a / an / the and one describing word ("a fast one"; not only / single / lone / mere / total ...,
     and not before a counted noun: "the fast one kill"), after is / was only before called / named / known / who /
     whose ("a timeout is one called by": "the count was one that round" is the number), before "of" / "another" /
     a modal ("one could"), and in one-way / one-off / one-tap / one-deag / one-sided. After only / just / exactly /
     with / at least / at most ("rounds with one", "only one of them"), and before a round noun ("the one round"), it
     is the number. In an answer the other "one"s that count nothing are SOFT: an idiom ("one by one", "one at a
     time", "one after another", reported whole) and a pronoun before no noun ("across {r1|total} with one, A ...");
     HARD: after only / just / exactly / at least / at most / is / was, before any word but a function word ("one
     site", "one each"), or alone as an answer ("A plants: one."). "second" likewise: SOFT before no noun ("at the
     second"), HARD before a noun or a rank ("second smoke", "second most"), after every / each, or alone.

4. Around a reference. These rules read the text as the coach sees it (src/app/static/components/chat_text.js):
   the marks the page renders dropped (*, `, and __; a single _ and ~~ stay, the page shows them), valid citations
   removed, each reference one placeholder, and a line break followed by two or more spaces or tabs (a list item's
   continuation, joined by a space on the page) read as a space. Refused:
   a. Boundaries (C2): before a reference only the text start, a space, "(", "[" or a quote; after it only the
      text end, a space or one of ) ] , ; : . ! ? and a quote, itself not followed by a letter, a digit or another
      reference ("46k", "46th", "39%ile", "~46", ".46", "€46", "_46_", "~~46", "46.5" are refused).
   b. A unit, currency or approximation as the word right before or right after a reference: s, sec(s),
      second(s) (not "second round(s) / half"), min(s), minute(s), ms, h, hr(s), hour(s), day(s), week(s), month(s),
      year(s), k, x, grand, pct, pc, percent, per cent, %, ‰, dollar(s), usd, eur, euro(s), $, €, £, ~, ≈, ×,
      approx, approximately, about, around, roughly, nearly, almost, some, over, under, more than, less than, fewer
      than, at least, at most, up to. A `total` reference prints its own noun ("117 rounds"), so a noun right
      after it is refused too: any word but a preposition, conjunction, article or auxiliary (`_TOTAL_NEXT`;
      "{r1|total} smokes" printed "115 rounds smokes"). Right before a reference that is not a share, rate, base, ci, round or p: "round(s)", "R",
      "number", "no." or "#" ("in round {r1|B|rounds}" names a round by a count; a round is `{rN|key|round}`).
      An `ord` reference (an event's order in its round) must be followed by its event (kill, death, frag, duel,
      pick, trade, entry, opening, contact, sighting, smoke, flash, molotov, incendiary, HE, nade, grenade,
      utility, push, rotation, lurk, plant; singular or plural), at most two words between ("their {ord} AWP
      kill"), none of them a rank or a fraction (of, most, least, best, worst, top, highest, lowest, largest,
      biggest, smallest, fewest, last, place, straight, consecutive, row, time: "a third of", "the second most
      common site", "their third straight win"); not by a round noun (round, half, match, map, game, time, pistol,
      buy, eco, force, retake, attempt, occasion: "{r1|2|ord} round" tells an event's order as a round's); and it
      must not follow a / an / every / each / one / per ("every second smoke" is an alternation).
   c. Two references with nothing between them that keeps their numbers apart (C1): the gap needs a letter word,
      a bracket, a semicolon, a line break, or a comma / sentence end followed by a space ("{a}{b}", "{a}.{b}",
      "{a},{b}", "{a} {b}", "{a}-{b}" are refused; "{a} ({b}, {c})" is the aside of a share).
   d. Ratios and ranges of two references of different rows or results: the gap is "of", "in", "out of", "/", "-",
      "to" or "times" (up to two words before the of / in, "the / their / his / its / these / those / all" after),
      or "between {a} and {b}", for any columns; and, when neither is a share, rate, base, ci or k_of_n, "for every",
      "per", "vs", "versus", "over", ":", "from", "within", "among", "of the overall", "until", "through". Two
      cells of one row: a value range ("{r3|B|q25} to {r3|B|q75}") is allowed, but two count-like cells joined by
      "of", "out of" or "/" ("{r1|B|rounds} of {r1|B|rounds}") are refused: the only k of n is the k_of_n column
      ("{kills} kills in {rounds} rounds" stays). A list of rounds is no ratio: ", in" or "; in" before a round
      reference ("... were {r5|k1|ct_a}, in {r5|k2|round} ..."), and a round reference, a colon and a number of that
      round's row ("{r5|k1|round}: {r5|k1|ct_a}", a list item, also exempt from 4c). A line break followed by a list
      marker (-, *, •, "1." or "1)") is the next list item, never a ratio, a range or an aside: "- {a}: ... {b}\n-
      {c}: ..." (the "-" of a list, not "{b} - {c}"); "{a} - {b}" on one line stays refused.
   e. Two count-like references (count, rounds, rounds_when, n, rows, total) of different rows or results in one
      sentence, unless "and", "while", ";", "," or "(" stands between them with each side attributed to its own row
      (4g; a row-less or unnameable reference needs only a letter word on its side) or a sentence end does.
   f. An aside: every ci, k_of_n or count reference inside the parenthesis right after a reference, and a ci,
      k_of_n or count reference right after another reference with no letter between them, must be of that
      reference's row ("39% (29-49%)" from one row; "A 27% ({r1|B|ci})" refused).
   g. Row attribution, every referable column (counts, shares, rates, ci, k_of_n, values such as q50 or mean): a
      reference is read as the row of its result that the text names NEAREST before it in its sentence (if the
      sentence names none: its paragraph or list before it, and the non-empty line before that, a heading); a row
      named right after it, after at most one word and one preposition (`{ref} on / of / in / at / with / for /
      against / from / by [the] <row>`), counts when nearer. That row must be the reference's own ("They plant B
      ({r1|A|share})", "B: {r1|A|share}", "### B" then "{r1|A|share}" are refused; "A plants {r1|A|share}, B plants
      {r1|B|share}" and "{r1|B|share} on B and {r1|A|share} on A" are allowed). A two-column row ("T & full"): each
      part is attributed among its own column's values the same way and must be its own, or, named by nothing
      nearby, named somewhere in the sentence. A label names a row by whole words, case, "-", "_" and spaces
      ignored, a plural "s" allowed, the weapons' display spellings as their short names (AK-47 is AK, Five-SeveN is
      Five7); a one-character label only in capitals (the article "a" is not the row "A"); a longer name holding a
      shorter one ("A site" over "A") is the longer one. Near-match (_near_hits), in a clause (between , ; . : ! ? (
      and line breaks) naming no value of the column exactly: the clause holds every content word of a label of two
      or more (stop words dropped, case, possessive and plural ignored: "When a CT pushed into Mid early" names "CTs
      pushed Mid early"; a text word's tense too, "-ed", "-ing" and a few irregular forms (_VERB_FORMS): "the CTs
      held some of Mid" names "CTs hold Mid") and no negation (no, not, non, without, never, other, except, excluding, none) the label
      lacks, or one of its words holds a label of three letters or more as a run of its "-" / "_" parts ("Top-Mid"
      names "Mid"; not after non / no / not / anti / un); only when exactly one value of the column matches so.
      A row with no nameable label (null, all, a number; a true /
      false group column prints no cell at all, render.py) is refused only when its clause (since the previous , ;
      . : ( or line start) names another row. An exists flag's rows (query.flag_rows: "<name>" / "not <name>" or its `else` name)
      MUST be named: "not <name>" also by "without / no / non- / other than / except / excluding [a|an|the|any]
      <name>" and "did not have / didn't use ... <name>"; a name opening with vs / versus / against also by
      "against / versus / facing / playing <rest>" (its row) and "other than <rest>", "the other teams", "the
      rest", "everyone else", "other opponents" (the other); the longest mention wins, so "without a lurk" names
      "not lurk". The rows "us" / "them" are also named by the team's name (`team`) and by "the / their opponents",
      "<team>'s opponents" or an opponent's name (`opponents`) not right after vs / against (there it names the
      match). A group column's null row is named by "no / without / not [a|an|the|any] <a word of the column's
      name>" ("no plant" names plant's null row), so "No plant: {r1|A|share}" is refused.
   h. A per_round distribution's per-round count (render.count_label, "{r7|5|count} smokes") stands only with a
      share, k_of_n or ci reference of the same row in the same sentence part (between ; . ! ? and line breaks),
      with no other row of that result between them.
   The order: a reference whose row has a known nth (render.row_nth: a result grouped by nth, or one whose where
   pins it) is read as the order the `ord` reference nearest before it (or right after it, after a preposition:
   "{share} of their {ord} smokes") tells, of any result of this turn, and must be of that order ("their
   {r1|2 & A|ord} smoke ... {r1|3 & A|share}" is refused); with no `ord` nearby the order is not checked (its value
   is a number, named by no word).
   i. A comparison (above, below, up / down from, than but not "other / rather than", average, averages, compared)
      in a sentence with exactly one reference: its other side (a pro average, last event, the field) is a number
      no result of this turn printed; "average" beside a `mean` reference is that mean. Refused (kind "compare").
      Not when the reference comes only after the comparison's part ends at a ";" (no number before it, none in its
      part: "the death spot matters less than the setup; in Middle they win {r3|Middle|k_of_n}"); after a number it
      is about that number ("B {r1|B|share}; more often than the field" stays refused).
   Once each number's row is its own, the page links it to that row.

Imports nothing from the engine."""
from __future__ import annotations

import bisect
import functools
import re
from typing import Iterable

from src import config
from src.app import workspace
from src.app.chat import findings, query, render, words

_LIST_RE = re.compile(r"(?m)^[ \t]*\d+[.)][ \t]+(?=\S)")
_CITE_RE = re.compile(r"\[\s*(r\d+(?:\s*[,;]\s*r?\d+)*)\s*\]", re.IGNORECASE)
_WORD_RE = re.compile(r"\$?[A-Za-z0-9]+(?:[-_.,:/][A-Za-z0-9]+)*%?")
_NAME_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*")
_PART_SPLIT = re.compile(r"[-_/]")
_R_NUMBER = re.compile(r"[Rr]\d+")                 # a round's number ("R8"), unless a cell is that word
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# the game's display spellings of WEAPON_ICON_FILE's short names
_WEAPON_SPELLINGS = ("Five-SeveN", "FiveSeveN", "Tec-9", "MAC-10", "MAG-7", "MP5-SD", "M4A1-S", "CZ75-Auto",
                     "R8 Revolver", "SSG 08", "SG 553", "AK-47", "UMP-45", "Glock-18", "SCAR-20", "XM1014", "P2000")
FIXED_NAMES = ("CS2", *config.WEAPON_ICON_FILE, *_WEAPON_SPELLINGS,
               *(n for m in workspace.MAPS for n in m))
# display spellings whose short name is not their start
_WEAPON_ALIAS = {"Five-SeveN": "Five7", "FiveSeveN": "Five7", "SSG 08": "Scout"}

# rule 4, on the plain view (markdown marks and citations removed, each reference one placeholder)
_PH = ""
_BEFORE_OK = frozenset(" \t\n\r([\"'“‘«")
_AFTER_OK = frozenset(")],;:.!?\"'”’»")
_NEAR_WORDS = frozenset(
    "s sec secs second seconds min mins minute minutes ms h hr hrs hour hours k x pct pc percent % ‰ dollar dollars "
    "usd eur euro euros $ € £ ~ ≈ × approx approximately about around roughly nearly almost some over under "
    "day days week weeks month months year years grand".split())
# the words that may follow {rN|total}, which prints its own noun ("115 rounds"): any other word is a second noun
# ("115 rounds smokes"), or the total told as a count of something else
_TOTAL_NEXT = frozenset(
    "on in of with without across for from at and or but nor where when while whereas that which who as so to by "
    "between after before since than against vs versus during within into per this these those they their there the "
    "a an it its is was were are be been had have has did does not no each all here then yet also only still both "
    "either neither including played counted".split())
_NEAR_PAIRS = frozenset({"per cent", "more than", "less than", "fewer than", "at least", "at most", "up to"})
_SECOND_OK = re.compile(r"\s*seconds?\s+(?:rounds?|half)\b", re.IGNORECASE)
_ROUND_BEFORE = re.compile(r"(?:\b(?:rounds?|r|number)|\bno\.|#)[ \t]*$", re.IGNORECASE)
# a % or a label, no round's number (findings.py: a row's own p, its rate and base on full buys)
_NOT_ROUND_COLS = frozenset({"share", "rate", query.BASE_COL, "ci", "round", "p", findings.P_COL, *findings.FULL_PCT})
_ORD_BEFORE = re.compile(r"\b(a|an|every|each|one|per)[ \t]*$", re.IGNORECASE)
_ORD_RANK = (r"of|most|least|best|worst|top|highest|lowest|largest|biggest|smallest|fewest|last|place|straight"
             r"|consecutive|row|time|times")
_ORD_EVENT = re.compile(rf"(?:[ \t]+(?!(?:{_ORD_RANK})\b)(?:\w[\w'-]*|{_PH})){{0,2}}?[ \t]+"
                        r"(?:kills?|deaths?|frags?|duels?|picks?|trades?|entry|entries|openings?|contacts?|sightings?"
                        r"|smokes?|flash(?:es)?"
                        r"|flashbangs?|molotovs?|molly|mollies|incendiar(?:y|ies)|HEs?|nades?|grenades?|util(?:ity)?"
                        r"|pushe?s?|rotations?|rotates?|lurks?|plants?)\b", re.IGNORECASE)
_ORD_NOUN = re.compile(r"\s*(?:rounds?|halves|half|match(?:es)?|maps?|games?|times?|pistols?|buys?|ecos?|forces?"
                       r"|retakes?|attempts?|occasions?)\b", re.IGNORECASE)
_STRIP = "()[]{}\"'“”‘’«».,;:!?"
_GAP_OK = re.compile(r"[A-Za-z]|[()\[\];\n]|[,.!?]\s")
_LEAD = r"[\s,(]*"
_RATIO_GAP = re.compile(_LEAD + r"(?:(?:(?:[\w'-]+\s+){0,2}?(?:(?:out\s+)?of|in)\s+"
                        r"(?:(?:the|their|his|its|these|those|all)\s+)?|/|[-–—]|to|times)\s*)$", re.IGNORECASE)
_SAME_ROW_OF = re.compile(_LEAD + r"(?:(?:[\w'-]+\s+){0,2}?(?:out\s+)?of\s+(?:(?:the|their|his|its|these|those|all)"
                          r"\s+)?|/)\s*$", re.IGNORECASE)
_RATIO_WORDS = re.compile(_LEAD + r"(?:(?:[\w'-]+\s+){0,2}?(?:for\s+every|per|vs\.?|versus|over|from|within|among"
                          r"|of\s+the\s+overall|until|through)\s+(?:(?:the|their|his|its|these|those|all)\s+)?"
                          r"|\s*:\s*)$", re.IGNORECASE)
_BETWEEN = re.compile(r"\bbetween\s*$", re.IGNORECASE)
# a line break and a list marker in a gap: the next list item, never a ratio or a range ("{a}\n- {b}", "{a}\n2. {b}")
_ITEM_BREAK = re.compile(r"\n[ \t]*(?:[-*•]|\d+[.)])[ \t]")
_ITEM_COLON = re.compile(r"[ \t]*:[ \t]+")
_ITEM_IN = re.compile(r"\s*[,;]\s*in\s+(?:the\s+)?", re.IGNORECASE)
_AND_GAP = re.compile(r"\s*and\s*$", re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.!?](?:\s|$)|\n")
_SENTENCE_BREAK = re.compile(r"[.!?]\s|\n")
_PART_BREAK = re.compile(r"[.!?;]\s|\n")
_AFTER_STOP = re.compile(r"[,;.(\n" + _PH + r"]")
_AFTER_PREP = re.compile(r"\s*(?:[\w%-]+\s+)?(?:on|of|in|at|with|for|against|from|by)\s+"
                         r"(?:(?:the|their|his|its)\s+)?", re.IGNORECASE)
_PARTNER_COLS = frozenset({"share", "k_of_n", "ci"})
_CONTINUATION = re.compile(r"[ \t]{2,}\S")
_SEPARATOR = re.compile(r"\b(?:and|while)\b|[;,(]", re.IGNORECASE)
_CLAUSE_START = re.compile(r"[,;.:(\n][^,;.:(\n]*$")
_SELF_COLS = frozenset({"share", "rate", query.BASE_COL, "ci", "k_of_n", *findings.FULL_PCT})
_ASIDE_COLS = frozenset({"ci", "k_of_n"}) | render.COUNT_COLS
_COUNT_LIKE = render.COUNT_COLS | {"total"}
_NO_NAMES = frozenset({"true", "false", "null", "all"})
# 4g, the words naming an exists flag's rows (_flag_res) and the sides us / them (_side_res)
_VS_NAME = re.compile(r"(?:vs\.?|versus|against)\s+", re.IGNORECASE)
_FLAG_VS = r"(?:vs\.?|versus|against|facing|playing)\s+(?:the\s+)?"
_FLAG_VERBS = r"(?:have|has|had|use|used|get|got|run|ran|play|played|include|included|see|saw|show|showed)"
_FLAG_NEG = (r"(?:not(?:\s+" + _FLAG_VERBS + r")?|no|non|without|other\s+than|except|excluding|apart\s+from|besides)"
             r"[-\s]+(?:(?:a|an|the|any)\s+)?")
_FLAG_NT = r"(?<=n)['’]t\s+" + _FLAG_VERBS + r"\s+(?:(?:a|an|the|any)\s+)?"
_FLAG_OTHERS = (r"(?:the\s+)?(?:other\s+(?:teams|opponents|sides)|rest(?:\s+of\s+the\s+(?:teams|field))?|others"
                r"|field)|everyone\s+else|everybody\s+else")
_NOT_AFTER_VS = r"(?<!vs )(?<!vs\. )(?<!versus )(?<!against )(?<!facing )(?<!playing )"


def schema_names(schema: dict) -> list[str]:
    """Every string value of a categorical column of the facts schema (query.schema): names the text may hold. A
    value with a word that is only digits (a formation "2 A Main, 1 B Short") is left out: its digits are counts."""
    out: dict[str, None] = {}
    for s in (schema.get("tables") or {}).values():
        for m in (s.get("columns") or {}).values():
            for v in m.get("values") or []:
                if isinstance(v, str) and not any(w.isdigit() for w in re.split(r"[\s,]+", v)):
                    out.setdefault(v, None)
    return list(out)


def schema_areas(schema: dict) -> list[str]:
    """The area names of the facts schema's formation values, a value of two items or more each "<count> <area>"
    ("2 A Main, 1 B Short" gives "A Main" and "B Short"; an aside in brackets dropped): with the map's region names,
    what a coach's setup told by area may name."""
    out: dict[str, None] = {}
    for s in (schema.get("tables") or {}).values():
        for m in (s.get("columns") or {}).values():
            for v in m.get("values") or []:
                items = [re.sub(r"\s*\(.*", "", x).strip().partition(" ") for x in v.split(",")] \
                    if isinstance(v, str) else []
                if len(items) >= 2 and all(n.isdigit() and name.strip() for n, _, name in items):
                    out.update(dict.fromkeys(name.strip() for _, _, name in items))
    return list(out)


def check(rendered: dict, raw: str, results: dict[str, dict], names: Iterable[str] = (), team: str | None = None,
          opponents: Iterable[str] = (), said: Iterable[str] = (), areas: Iterable[str] = ()) -> dict:
    """Rules 2-4 of the module docstring on `raw`; offsets in `rendered["text"]`. `team` and `opponents` (the
    scouted team's and its opponents' names) also name the rows "us" and "them" (4g); `said` the coach's own words
    (only those `said_words` keeps, with the map's `areas`, pass)."""
    ok_results = {k: r for k, r in results.items() if r.get("ok")}
    pieces = _pieces(raw, rendered)
    text = _blank(raw, [(p["a"], p["b"]) for p in pieces])
    found: list[_Found] = []
    text, cites = _citations(text, ok_results, found)
    text = _blank(text, [m.span() for m in _LIST_RE.finditer(raw)])     # raw: a reference is the item's text
    nm = _names(ok_results, names)
    view = _View(text)
    spans = _phrase_spans(view.text, [words.fold(p)[0] for p in nm.phrases]) + _said_spans(view.text, said, areas)
    view.text = _blank(view.text, spans)
    text = _blank(text, [view.raw(a, b) for a, b in spans])
    found += _odd_chars(text, nm) + _number_chars(text)
    found += view.raws(_free_digits(view.text, nm) + words.finds(view.text, nm.words, _half_row(ok_results),
                                                                 view.spans(pieces)))
    pl = _Plain(raw, pieces, cites)
    found += _around_refs(pl, pieces, ok_results, _Context(team, opponents)) + _comparisons(pl, pieces)
    hard = [f for f in found if f[2] not in words.SOFT_KINDS]
    soft = [f for f in found if f[2] in words.SOFT_KINDS and not any(h[0] < f[1] and f[0] < h[1] for h in hard)]
    shown = rendered.get("text", raw)
    return {"ok": not hard and not rendered.get("bad"), "unmatched": _tokens(hard, pieces, shown),
            "soft": [{k: u[k] for k in ("token", "at", "why")} for u in _tokens(soft, pieces, shown)]}


_Found = tuple[int, int, str, str]      # raw span, kind, why


def _tokens(found: list[_Found], pieces: list[dict], shown: str) -> list[dict]:
    """One entry per reported token: the widest of one start (its kind), the reasons of the tokens inside it ("r9"
    in "[r9]") added to its why."""
    first: dict[tuple[int, int], _Found] = {}
    for f in found:
        first.setdefault((f[0], f[1]), f)
    out, reach = [], -1
    for a, b, kind, why in sorted(first.values(), key=lambda s: (s[0], -s[1])):
        if a < reach:
            if why not in out[-1]["why"]:
                out[-1]["why"] += f"; also {why}"
            continue
        reach = b
        at, end = _shift(a, pieces), _shift(b, pieces)
        out.append({"token": shown[at:end], "at": at, "kind": kind, "why": why})
    return out


def _pieces(raw: str, rendered: dict) -> list[dict]:
    """Each reference of `raw` (raw offsets a, b) paired with what render made of it (a span or a bad entry, in
    order: render gives exactly one per reference), with its rendered length."""
    out_ = sorted([{**s, "len": s["end"] - s["start"], "ok": True} for s in rendered.get("spans", [])] +
                  [{"start": b["at"], "len": len(b["token"]), "ok": False} for b in rendered.get("bad", [])],
                  key=lambda p: p["start"])
    refs = list(render.refs(raw))
    if len(refs) != len(out_):      # not render's output for this raw: no shift, no cells
        return [{"a": m.start(), "b": m.end(), "len": m.end() - m.start(), "ok": False} for m in refs]
    return [{**p, "a": m.start(), "b": m.end()} for m, p in zip(refs, out_)]


def _shift(at: int, pieces: list[dict]) -> int:
    """A raw offset outside the references (or at one's start or end) as an offset in the rendered text."""
    return at + sum(p["len"] - (p["b"] - p["a"]) for p in pieces if p["b"] <= at)


def _blank(text: str, spans) -> str:
    chars = list(text)
    for a, b in spans:
        chars[a:b] = " " * (b - a)
    return "".join(chars)


def _citations(text: str, ok_results: dict, found: list) -> tuple[str, list]:
    """Citations of successful results are not numbers; one naming another id is a token. Returns the text with the
    good ones blanked and their spans."""
    spans = []
    for m in _CITE_RE.finditer(text):
        ids = [x.lower() if x.lower().startswith("r") else f"r{x}" for x in re.split(r"\s*[,;]\s*", m.group(1))]
        if all(i in ok_results for i in ids):
            spans.append(m.span())
        else:
            found.append((*m.span(), "citation", "a citation naming no successful result of this turn"))
    return _blank(text, spans), spans


def _norm(s: str) -> str:
    return re.sub(r"[-_\s]", "", s.lower())


class _Names:
    """The names the text may hold: `tokens` (normalised one-word names), `phrases` (blanked whole: several words
    with a digit, or a number word), `words` (every word of every name as written, for Roman numerals), `spelled`
    (every word of every name casefolded, whole and by its word-character parts: the words that may hold other
    characters, rule 2) and `cells` (the one-word result cells and the dates of `names`, exactly as written). An
    exists flag's rows ("<name>" / "not <name>") are no names: the model chose those words. A result cell that
    counts (words.counts: a word only of digits, a number or quantity word, a Roman numeral) is a name only in a
    name column (words.name_column), and when it has several words only as the whole phrase."""

    def __init__(self) -> None:
        self.tokens: set[str] = set()
        self.phrases: list[str] = []
        self.words: set[str] = set()
        self.spelled: set[str] = set()
        self.cells: set[str] = set()


def _names(results: dict, extra: Iterable[str]) -> _Names:
    out = _Names()
    named = [*FIXED_NAMES, *(str(x) for x in extra if x)]
    cells: list[tuple[str, str]] = []       # (cell, its column)
    for res in results.values():
        cols = res.get("columns") or []
        skip = {i for i, c in enumerate(cols) if c in render.LIST_HIDDEN} | set(_flag_cols(res))
        for row in res.get("rows") or []:
            cells += [(v, str(cols[i]) if i < len(cols) else "") for i, v in enumerate(row)
                      if isinstance(v, str) and i not in skip]
        for name in ("rounds", "rounds_when"):
            for ks in (res.get(name) or {}).values():
                named += [str(k).rsplit(":", 1)[0] for k in ks if isinstance(k, str)]
    out.cells = {c for c, _ in cells if len(c.split()) == 1} | {n for n in named if _DATE.fullmatch(n)}
    phrases: set[str] = set()
    for c, col in [*((n, None) for n in named), *cells]:
        several = len(c.split()) > 1
        if col is not None and words.counts(c):
            if not words.name_column(col):
                continue        # a cell that counts ("won 12 of 13 pistols" as an event's detail) names nothing
            if several:         # ... in a name column, only as the whole phrase
                if any(ch.isalpha() for ch in c):
                    phrases.add(c)
                continue
        out.words.update(re.findall(r"\w+", c))
        out.spelled.update(w.casefold() for w in [*re.findall(r"\w+", c), *(x.strip(_STRIP) for x in c.split())])
        number = words.NUMBER_RE.search(c) and not words.NUMBER_RE.fullmatch(c.strip())
        if any(ch.isalpha() for ch in c) and (several and any(ch.isdigit() for ch in c) or number):
            phrases.add(c)
        if several:         # a name of several words counts only whole ("R8 Revolver" gives no "R8")
            continue
        for t in _NAME_TOKEN_RE.findall(c):
            for part in [t, *_PART_SPLIT.split(t)]:
                if _is_name(part):
                    out.tokens.add(_norm(part))
    out.phrases = sorted(phrases, key=len, reverse=True)
    return out


# the coach's formation: single digits joined by "-", three groups or more ("2-1-2"); a score or range has two
_SAID_FORMATION = re.compile(r"\d(?:-\d){2,}")


def said_words(text: str, areas: Iterable[str] = ()) -> list[str]:
    """The coach's own words (his question, his board's words) an answer may repeat (rule 2): his formations of
    five players at most, as a whole word of dashes ("2-1-2") or as a run of areas ("3 B, 1 Mid, 1 A": two items or
    more, each a digit 1-5 and one of `areas`). Nothing else he wrote, so his numbers never become the answer's."""
    text = text or ""
    out = [m.group(0) for m in _WORD_RE.finditer(text)
           if _SAID_FORMATION.fullmatch(m.group(0)) and sum(int(c) for c in m.group(0).split("-")) <= 5]
    out += [" ".join(text[a:b].split()) for a, b in _area_runs(text, areas)]
    return list(dict.fromkeys(out))


def _said_spans(text: str, said: Iterable[str], areas: Iterable[str] = ()) -> list[tuple[int, int]]:
    """Where the coach's own words (said_words of `said`, so nothing wider passes) stand: a dashed formation as a
    whole word, a run of areas as the whole run (nothing more on either end, the same areas and counts)."""
    areas = list(areas)
    ok = set(said_words("\n".join(str(x) for x in said), areas))
    if not ok:
        return []
    return [m.span() for m in _WORD_RE.finditer(text) if m.group(0) in ok] + \
        [(a, b) for a, b in _area_runs(text, areas) if " ".join(text[a:b].split()) in ok]


# between two items of a run of areas: a comma or "/" and an optional "and", or spaces; never a line break
_AREA_SEP = re.compile(r"[ \t]*[,/]?[ \t]*(?:and[ \t]+)?")


def _area_runs(text: str, areas: Iterable[str]) -> list[tuple[int, int]]:
    """Every maximal run of "<digit 1-5> <area>" items ("3 B, 1 Mid, 1 A") of two items or more whose digits sum to
    five at most. An area is matched longest first ("1 A site" is not "1 A"), case ignored but for a one-letter
    name; an item glued to a word, a digit, "$", "%", "." or "-" is no item, so it ends the run."""
    names = sorted({a.strip() for a in areas if isinstance(a, str) and a.strip()
                    and not any(ch.isdigit() for ch in a)}, key=len, reverse=True)
    if not names:
        return []
    alt = "|".join(re.escape(n).replace(r"\ ", r"[ \t]+") if len(n) == 1 else
                   "(?i:" + r"[ \t]+".join(re.escape(w) for w in n.split()) + ")" for n in names)
    items = [(m.start(), m.end(), int(m.group(1)))
             for m in re.finditer(rf"(?<![\w$%.-])([1-5])[ \t]+(?:{alt})(?![\w%-])", text)]
    runs, cur = [], []
    for it in items:
        gap = text[cur[-1][1]:it[0]] if cur else ""
        if cur and gap and _AREA_SEP.fullmatch(gap):
            cur.append(it)
            continue
        runs.append(cur)
        cur = [it]
    runs.append(cur)
    return [(r[0][0], r[-1][1]) for r in runs if len(r) >= 2 and sum(x[2] for x in r) <= 5]


def _is_name(t: str) -> bool:
    return any(ch.isdigit() for ch in t) and any(ch.isalpha() for ch in t)


def _phrase_spans(text: str, phrases: list[str]) -> list[tuple[int, int]]:
    spans = []
    for p in phrases:
        pat = r"(?<![A-Za-z0-9])" + r"\s+".join(re.escape(w) for w in p.split()) + r"(?![A-Za-z0-9])"
        spans += [m.span() for m in re.finditer(pat, text, re.IGNORECASE)]
    return spans


def _free_digits(text: str, nm: _Names) -> list[_Found]:
    out = []
    for m in _WORD_RE.finditer(text):
        w = m.group(0)
        if not any(ch.isdigit() for ch in w):
            continue
        if w in nm.cells and _DATE.fullmatch(w):
            continue
        parts = [p for p in _PART_SPLIT.split(w) if any(ch.isdigit() for ch in p)]
        glued = w != w.strip("$%")      # "B8%" reads as a share
        if not glued and not re.search(r"[.,:]", w) and parts and \
                (_name_ok(w, nm) or all(_name_ok(p, nm) for p in parts)):
            continue
        why = ("a digit glued to % or $ reads as a share or money" if glued else
               "a round's number (a round is {rN|<key>|round})" if _R_NUMBER.fullmatch(w) else
               "a free digit (no reference printed it; a name keeps its digits only as the results or tables print "
               "it)")
        out.append((*m.span(), "digit", why))
    return out


def _name_ok(w: str, nm: _Names) -> bool:
    """One word (or one part of a joined word) is a name: a round's number "R8" only as an exact cell."""
    if _R_NUMBER.fullmatch(w):
        return w in nm.cells
    return _is_name(w) and _norm(w) in nm.tokens


def _number_chars(text: str) -> list[_Found]:
    """Number characters other than ASCII digits, each with the word around it (Roman numerals: words.roman)."""
    out = []
    for i, ch in enumerate(text):
        if words.numeric_char(ch):
            a, b = i, i + 1
            while a > 0 and not text[a - 1].isspace():
                a -= 1
            while b < len(text) and not text[b].isspace():
                b += 1
            out.append((*_trim_punct(text, a, b), "number_char", "a number character of another script or a "
                                                                  "fraction"))
    return out


def _odd_chars(text: str, nm: _Names) -> list[_Found]:
    """2b: a character outside words.plain_char (another script, an emoji, a symbol, a combining or format mark),
    each run of them with the word around it, unless that word is spelled so by a name."""
    out = []
    for m in re.finditer(r"\S+", text):
        if all(words.plain_char(ch) for ch in m.group(0)):
            continue
        a, b = _trim_punct(text, *m.span())
        if text[a:b].casefold() in nm.spelled:
            continue
        odd = [w for w in re.finditer(r"\w+|\W", text[a:b]) if not all(words.plain_char(ch) for ch in w.group(0))]
        if any(w.group(0).casefold() not in nm.spelled for w in odd):
            out.append((a, b, "char", "a character outside plain English text (another script, an emoji, a symbol "
                                      "or a mark): write the answer in plain English, numbers only as references"))
    return out


def _trim_punct(text: str, a: int, b: int) -> tuple[int, int]:
    while a < b and text[a] in _STRIP:
        a += 1
    while b > a and text[b - 1] in _STRIP:
        b -= 1
    return a, b


def _half_row(results: dict) -> bool:
    """A result of this turn has a row labelled "half" (the buy class): "half" may name it."""
    return any(any(x.lower() == "half" for x in str(lab).split(" | "))
               for res in results.values() if res.get("measure") != "list" for lab in render.row_labels(res))


class _Plain:
    """The raw text as the coach reads it, for rule 4: the marks the page renders (*, `, __) and the good citations
    dropped, each reference one placeholder, a list item's continuation (a line break and two or more spaces or
    tabs) one space. `pos[i]` is the raw offset of plain character i; `ref[k]` the plain index of reference k."""

    def __init__(self, raw: str, pieces: list[dict], cites: list[tuple[int, int]]) -> None:
        skip: dict[int, int] = {p["a"]: p["b"] for p in pieces}
        drop = dict(cites)
        chars, self.pos, self.end, self.ref = [], [], [], []
        i = 0
        while i < len(raw):
            if i in skip:
                self.ref.append(len(chars))
                chars.append(_PH)
                self.pos.append(i)
                self.end.append(skip[i])
                i = skip[i]
                continue
            if i in drop:
                i = drop[i]
                continue
            n = _mark_len(raw, i)
            if n:
                i += n
                continue
            joined = raw[i] == "\n" and _CONTINUATION.match(raw, i + 1)
            chars.append(" " if joined else raw[i])
            self.pos.append(i)
            self.end.append(i + 1)
            i += 1
        self.text = "".join(chars)

    def span(self, a: int, b: int) -> tuple[int, int]:
        """A plain span as a raw span, without the spaces at its ends (a token is what the coach would see struck);
        a reference inside it counts whole."""
        while a < b - 1 and self.text[a].isspace():
            a += 1
        while b > a + 1 and self.text[b - 1].isspace():
            b -= 1
        return self.pos[a], self.end[b - 1]


def _mark_len(raw: str, i: int) -> int:
    """The length of a mark the page renders at raw[i] (0: none): * and ` (bold, italics, code), __ (bold). A single
    _ and ~~ are no marks there: the page shows them, so they stay."""
    if raw[i] in "*`":
        return 1
    return 2 if raw.startswith("__", i) else 0


class _View:
    """The text as rules 2-3 read it (words.fold): the page's marks (_mark_len: "fi**ve**" is "five" on the page) and
    format characters (Unicode Cf: a soft hyphen, a zero-width joiner) dropped, each other character NFKC-normalised
    ("ﬁve", fullwidth and mathematical letters are "five") and a letter drawn like a Latin one read as it. `pos[i]`
    is the offset of view character i in the text it was built from."""

    def __init__(self, text: str) -> None:
        self.text, self.pos = words.fold(text, _mark_len)

    def raw(self, a: int, b: int) -> tuple[int, int]:
        return self.pos[a], self.pos[b - 1] + 1

    def raws(self, found: list[_Found]) -> list[_Found]:
        return [(*self.raw(a, b), kind, why) for a, b, kind, why in found]

    def spans(self, pieces: list[dict]) -> list[tuple[int, int]]:
        """Where each reference that prints a number stands in the view (a round's label is no number), for the
        vague words of rule 3 (words.quantity_words)."""
        out = []
        for p in pieces:
            a, b = bisect.bisect_left(self.pos, p["a"]), bisect.bisect_left(self.pos, p["b"])
            if p.get("col") != "round" and a < b:
                out.append((a, b))
        return out

def _around_refs(pl: _Plain, pieces: list[dict], results: dict, ctx: _Context | None = None) -> list[_Found]:
    """Rule 4 of the module docstring, each reference and each pair of neighbours."""
    out: list[_Found] = []
    rows = {rid: _Rows(res, pl.text, ctx) for rid, res in results.items()}
    nths = [render.row_nth(results[p["result"]], p["row"]) if p.get("ok") and p["result"] in results else None
            for p in pieces]
    ords = [(pl.ref[k], pl.ref[k] + 1, n) for k, (p, n) in enumerate(zip(pieces, nths))
            if n is not None and p["col"] == render.ORD_COL]
    for k, p in enumerate(pieces):
        j = pl.ref[k]
        out += _boundaries(pl, j, p)
        out += _near_words(pl, j, p)
        if p.get("ok"):
            out += _aside(pl, k, pieces)
            why = _ord_told(pl.text, j, p, nths[k], ords) or _misattributed(pl.text, j, p, rows.get(p["result"]))
            if why:
                out.append((p["a"], p["b"], "row", why))
            out += _label_partner(pl, k, pieces, results)
        if k:
            out += _pair(pl, k - 1, k, pieces, rows)
    return out


_COMPARE = re.compile(r"(?<![\w-])(?:above|below|(?:up|down)\s+from|(?<!other )(?<!rather )than|averages?|compared)"
                      r"(?![\w-])", re.I)


def _comparisons(pl: _Plain, pieces: list[dict]) -> list[_Found]:
    """4i: a comparison word in a sentence with one reference: the other side of the comparison (a pro average, last
    event, another team) is a number no result of this turn gave. An average beside a mean reference is that mean."""
    t, out = pl.text, []
    for m in _COMPARE.finditer(t):
        a, b = _sentence(t, m.start())
        refs = [p for k, p in enumerate(pieces) if p.get("ok") and a <= pl.ref[k] < b]
        if len(refs) != 1 or (m.group(0).lower().startswith("average") and refs[0]["col"] == "mean"):
            continue
        nxt = _PART_BREAK.search(t, m.end(), b)
        if nxt and not any(a <= pl.ref[k] < nxt.start() for k, p in enumerate(pieces) if p.get("ok")):
            continue    # no number before it and none in its part: it compares no number ("less than the setup; ..")
        out.append((*pl.span(m.start(), m.end()), "compare",
                    f'"{m.group(0)}" compares the number with something no reference of this sentence prints'))
    return out


_GLUED = "something glued to a reference (only a space, a bracket, a quote or , ; : . ! ? and a space may touch it)"


def _boundaries(pl: _Plain, j: int, p: dict) -> list[_Found]:
    """4a: what may touch a reference."""
    t, out = pl.text, []
    if j > 0 and t[j - 1] not in _BEFORE_OK:
        out.append((*pl.span(j - 1, j + 1), "glued", _GLUED))
    if j + 1 < len(t):
        nxt = t[j + 1]
        follow = t[j + 2] if j + 2 < len(t) else ""
        if not (nxt.isspace() or (nxt in _AFTER_OK and not (follow.isalnum() or follow == _PH))):
            out.append((*pl.span(j, j + 2), "glued", _GLUED))
    return out


def _near_words(pl: _Plain, j: int, p: dict) -> list[_Found]:
    """4b: a unit, currency or approximation word right before or after a reference; a round's word before a
    number that could be read as the round's number."""
    t, out = pl.text, []
    before = re.search(r"(\S+)(\s+)(\S+)\s*$|(\S+)\s*$", t[:j])
    after = re.match(r"\s*(\S+)(?:(\s+)(\S+))?", t[j + 1:])
    if before:
        one = (before.group(3) or before.group(4)).strip(_STRIP)
        two = f"{before.group(1)} {before.group(3)}".strip(_STRIP).lower() if before.group(1) else ""
        if one.lower() in _NEAR_WORDS or two in _NEAR_PAIRS:
            start = before.start(1) if two in _NEAR_PAIRS else before.start(3 if before.group(3) else 4)
            out.append((*pl.span(start, before.end(3 if before.group(3) else 4)), "near_word",
                        _near_why(two if two in _NEAR_PAIRS else one)))
    if p.get("ok") and p["col"] not in _NOT_ROUND_COLS:
        m = _ROUND_BEFORE.search(t, 0, j)
        if m:
            out.append((*pl.span(m.start(), j + 1), "round_before",
                        f'"{m.group(0).strip()}" right before a count reads as a round\'s number'))
    if p.get("ok") and p["col"] == render.ORD_COL:
        out += _ord_words(pl, j)
    if after:
        word = after.group(1).strip(_STRIP).lower()
        two = f"{after.group(1)} {after.group(3)}".strip(_STRIP).lower() if after.group(3) else ""
        second_ok = word.startswith("second") and _SECOND_OK.match(t, j + 1)
        rounds = p.get("col") == "total" and bool(word) and after.group(1)[:1].isalpha() and word not in _TOTAL_NEXT
        if (word in _NEAR_WORDS and not second_ok) or two in _NEAR_PAIRS or rounds:
            end = after.end(3) if two in _NEAR_PAIRS else after.end(1)
            span = _trim_punct_span(pl, j + 1 + after.start(1), j + 1 + end)
            out.append((*span, "total_noun", '{rN|total} prints its own noun ("61 rounds"): no noun after it')
                       if rounds and not (word in _NEAR_WORDS or two in _NEAR_PAIRS) else
                       (*span, "near_word", _near_why(two if two in _NEAR_PAIRS else word)))
    return out


def _ord_words(pl: _Plain, j: int) -> list[_Found]:
    """4b for an `ord` reference: an event's order, told with its event right after it; never a fraction ("a third
    of", "a fifth."), an alternation ("every second smoke") or a round's order ("second round")."""
    t, fix = pl.text, ' write the event right after it, after "their" or "the": "their {r1|2|ord} smoke"'
    before = _ORD_BEFORE.search(t, 0, j)
    if before:
        return [(*pl.span(before.start(), j + 1), "ord_word", f'"{before.group(1)}" before an ord reads as a '
                                                             f'fraction or an alternation ("a third", "every second");'
                                                             + fix)]
    noun = _ORD_NOUN.match(t, j + 1)
    if noun:
        return [(*pl.span(j, noun.end()), "ord_word", "a round, half, match or time after an ord tells an event's "
                                                      "order as a round's;" + fix)]
    if not _ORD_EVENT.match(t, j + 1):
        return [(*pl.span(j, min(j + 4, len(t))), "ord_word", "an ord stands before its event (kill, death, smoke, "
                                                              "flash, molotov, grenade, push, plant ...; at most two "
                                                              "words between), not before of, a stop or a rank (most, "
                                                              'best, straight: "a third of", "second most common");'
                                                              + fix)]
    return []


def _near_why(word: str) -> str:
    return (f'"{word}" beside a reference reads as a unit or an approximation, in any sense (the reference prints '
            f'its own unit)')


def _trim_punct_span(pl: _Plain, a: int, b: int) -> tuple[int, int]:
    a, b = _trim_punct(pl.text, a, b)
    return pl.span(a, b)


def _aside(pl: _Plain, k: int, pieces: list[dict]) -> list[_Found]:
    """4f: the ci / k_of_n / count references inside the parenthesis right after reference k are of its row."""
    t, j, p = pl.text, pl.ref[k], pieces[k]
    m = re.match(r"\s*\(", t[j + 1:])
    if not m:
        return []
    depth, stop = 1, len(t)
    for i in range(j + 1 + m.end(), len(t)):
        depth += {"(": 1, ")": -1}.get(t[i], 0)
        if depth == 0 or t[i] == "\n":
            stop = i
            break
    out = []
    for q_k in range(k + 1, len(pieces)):
        q = pieces[q_k]
        if pl.ref[q_k] >= stop:
            break
        if q.get("ok") and q["col"] in _ASIDE_COLS and (q["result"], q["row"]) != (p["result"], p["row"]):
            out.append((q["a"], q["b"], "aside", _aside_why(q, p)))
    return out


def _aside_why(q: dict, p: dict) -> str:
    return f'the {q["col"]} after a number must come from that number\'s row ({_cell(p)}), not {_cell(q)}'


def _cell(p: dict) -> str:
    return f'{p["result"]} row "{_written(p["row"])}"' if p["row"] is not None else f'{p["result"]}|{p["col"]}'


def _written(row) -> str:
    return str(row).replace(" | ", " & ")


def _clause(t: str, j: int) -> str:
    """The text of the clause before plain index j (since the previous , ; . : ( or line start), references
    dropped."""
    m = _CLAUSE_START.search(t[:j])
    return (t[m.start() + 1:j] if m else t[:j]).replace(_PH, " ")


def _nameable(x: str) -> bool:
    """A label value the text can name: a word with a letter, not true / false / null / all."""
    x = str(x).strip()
    return bool(x) and x.lower() not in _NO_NAMES and any(ch.isalpha() for ch in x)


@functools.lru_cache(maxsize=None)
def _weapon_groups() -> dict[str, frozenset[str]]:
    """Each weapon spelling (normalised) to every spelling of that weapon: a display spelling ("AK-47") and its
    short name in config.WEAPON_ICON_FILE ("AK": the longest key it starts with, else _WEAPON_ALIAS)."""
    keys = {_norm(k): k for k in config.WEAPON_ICON_FILE}
    groups: dict[str, set[str]] = {}
    for sp in _WEAPON_SPELLINGS:
        n = _norm(sp)
        key = _norm(_WEAPON_ALIAS[sp]) if sp in _WEAPON_ALIAS else \
            max((k for k in keys if n.startswith(k)), key=len, default=None)
        if key is None or key == n:
            continue
        g = groups.get(n) or groups.get(key) or set()
        g.update((sp, keys[key]))
        groups[n] = groups[key] = g
    return {n: frozenset(g) for n, g in groups.items()}


def _body(x: str) -> str:
    """A name as a pattern: its letters in order, "-", "_" and spaces between any of them optional."""
    return r"[-_ \t]*".join(re.escape(c) for c in re.sub(r"[-_\s]", "", x))


@functools.lru_cache(maxsize=4096)
def _value_res(value: str) -> tuple[re.Pattern, ...]:
    """The patterns that name a label value: itself and its weapon spellings, whole words, case, "-", "_" and spaces
    ignored, a plural "s"; a one-character value only in capitals (the article "a" is not the row "A")."""
    out = []
    for x in {value, *_weapon_groups().get(_norm(value), ())}:
        core = re.sub(r"[-_\s]", "", x)
        if not core:
            continue
        one = len(core) == 1
        body = _body(core.upper() if one else core)
        out.append(re.compile(r"(?<![\w-])" + body + ("" if one else "s?") + r"(?![\w])", 0 if one else re.I))
    return tuple(out)


@functools.lru_cache(maxsize=256)
def _null_res(col: str) -> tuple[re.Pattern, ...]:
    """The words that name a group column's null row: "no / without / not [a|an|the|any] <word>" for a word of the
    column's name ("no plant" for plant, "without a clutch" for clutch_player)."""
    parts = [w for w in re.split(r"[_.\s]+", col.removeprefix(query.ROUND_PREFIX)) if len(w) >= 3]
    if not parts:
        return ()
    return (re.compile(r"(?<![\w-])(?:no|without|not)\s+(?:(?:a|an|the|any)\s+)?(?:" + "|".join(map(re.escape, parts))
                       + r")s?(?![\w])", re.I),)


@functools.lru_cache(maxsize=1024)
def _flag_res(name: str, negated: bool) -> tuple[re.Pattern, ...]:
    """The other words that name an exists flag's row (query.flag_rows: "<name>" / "not <name>"). "not <name>" is
    also "without / no / non- / other than / except / excluding <name>" with one article allowed between ("without a
    lurk"), and "did not have / didn't use ... <name>"; a name opening with vs / versus / against (an opponent) is
    "against / versus / facing / playing <rest>" for its row and "other than <rest>", "the other teams", "the rest",
    "everyone else", "other opponents" ... for the other. The longest mention wins (_Rows), so "without a lurk" names
    "not lurk", never "lurk"."""
    m = _VS_NAME.match(name)
    rest = _body(name[m.end():]) if m else ""
    words: list[str] = []
    if not negated:
        words += [_FLAG_VS + rest] if rest else []
    else:
        words.append(_FLAG_NEG + _body(name) + "s?")
        words += [_FLAG_NEG + r"(?:(?:vs\.?|versus|against|facing|playing)\s+)?(?:the\s+)?" + rest,
                  r"not\s+" + _FLAG_VS + rest, _FLAG_OTHERS] if rest else []
    out = [re.compile(r"(?<![\w-])" + x + r"(?![\w])", re.I) for x in words]
    if negated:     # "didn't have a lurk": the "n't" is glued to its verb's word
        out.append(re.compile(_FLAG_NT + _body(name) + r"s?(?![\w])", re.I))
    return tuple(out)


def _side_res(value: str, ctx: "_Context") -> tuple[re.Pattern, ...]:
    """The other words that name a row "us" (the scouted team's name) or "them" (the opponents: "the / their
    opponents", "the opposition", "<team>'s opponents", an opponent's name when not right after vs / against, where it
    names the match, not the side)."""
    team = _body(ctx.team) if ctx.team else ""
    if value == "us" and team:
        return (re.compile(r"(?<![\w-])" + team + r"(?!['’]s\s+(?:opponents?|opposition|enemies))(?![\w])", re.I),)
    if value != "them":
        return ()
    out = [r"(?:the|their)\s+(?:opponents?|opposition|enemy|enemies|other\s+team)"]
    if team:
        out.append(team + r"['’]s\s+(?:opponents?|opposition|enemies)")
    out += [_NOT_AFTER_VS + _body(o) for o in ctx.opponents if o and o != ctx.team]
    return tuple(re.compile(r"(?<![\w-])" + x + r"(?![\w])", re.I) for x in out)


class _Context:
    """Who the sides are, for rows "us" / "them": the scouted team's name and its opponents' names."""

    def __init__(self, team: str | None = None, opponents: Iterable[str] = ()) -> None:
        self.team = team or None
        self.opponents = tuple(str(o) for o in opponents if isinstance(o, str))


def _flag_cols(res: dict) -> dict[int, str]:
    """{label column index: flag name} of a result's exists flags (its query's group_by dicts)."""
    if res.get("measure") == "list":
        return {}
    gb = (res.get("query") or {}).get("group_by") or []
    return {k: g["name"] for k, g in enumerate(gb) if isinstance(g, dict) and isinstance(g.get("name"), str)}


def _flag_else(res: dict, k: int) -> str | None:
    """The `else` name of the exists flag in label column k (query._group_flag), None for "not <name>"."""
    gb = (res.get("query") or {}).get("group_by") or []
    g = gb[k] if k < len(gb) else None
    return g.get("else") if isinstance(g, dict) and isinstance(g.get("else"), str) else None


class _Rows:
    """One grouped result's rows as the plain text names them (4g): `found[k]` = [(start, end, value)] of column k's
    values mentioned, in text order; a mention inside a longer one ("A" in "A site", "lurk" in "without a lurk")
    dropped; a null row named by "no / without / not [a] <a word of its column>" ("no plant"). `flags`: the label
    columns that are exists flags (their rows must be named, 4g)."""

    def __init__(self, res: dict, text: str, ctx: _Context | None = None) -> None:
        ctx = ctx or _Context()
        self.labels = render.row_labels(res) if res.get("measure") != "list" else []
        self.flags = _flag_cols(res)
        self.others = {k: _flag_else(res, k) for k in self.flags}
        self.count_label = render.count_label(res)
        split = [lab.split(" | ") for lab in self.labels]
        width = max((len(x) for x in split), default=0)
        gb = (res.get("query") or {}).get("group_by") or []
        hits = []
        for k in range(width):
            if k < len(gb) and isinstance(gb[k], str) and any(len(x) > k and x[k] == "null" for x in split):
                hits += [(m.start(), m.end(), k, "null") for rx in _null_res(gb[k]) for m in rx.finditer(text)]
            name = self.flags.get(k)
            for v in {x[k] for x in split if len(x) > k and _nameable(x[k])}:
                res_ = _value_res(v) + _side_res(v, ctx)
                if name is not None and v in query.flag_rows(name, _flag_else(res, k)):
                    res_ += _flag_res(name, v != name)
                hits += [(m.start(), m.end(), k, v) for rx in res_ for m in rx.finditer(text)]
        kept = {h for h in hits if not any(o[0] <= h[0] and h[1] <= o[1] and o[1] - o[0] > h[1] - h[0]
                                           for o in hits)}
        kept |= set(_near_hits(text, {k: {x[k] for x in split if len(x) > k and _nameable(x[k])}
                                      for k in range(width)}, kept))
        self.found: list[list[tuple[int, int, str]]] = [[] for _ in range(width)]
        for a, b, k, v in sorted(kept):
            self.found[k].append((a, b, v))


_NEAR_STOP = frozenset("the a an of in on at to with by for and or vs versus their his its from".split())
_NEGATIONS = frozenset("no not non without never other except excluding none nobody".split())
_NEAR_WORD = re.compile(r"[A-Za-z0-9][\w'’-]*")
_NEAR_CLAUSE = re.compile(r"[,;.:!?(\n]")
_NEG_PARTS = frozenset("non no not anti un".split())
# irregular verb forms a row label's base word can be told in ("the CTs held Mid" for "CTs hold Mid")
_VERB_FORMS = {"held": "hold", "took": "take", "taken": "take", "won": "win", "lost": "lose", "bought": "buy",
               "threw": "throw", "thrown": "throw", "saw": "see", "seen": "see", "got": "get", "ran": "run",
               "went": "go", "gone": "go", "fought": "fight", "had": "have", "made": "make", "came": "come"}


def _stem(w: str) -> str:
    """A word as a row label's content word: lower case, without a possessive or a plural ending."""
    w = re.sub(r"['’]s?$", "", w.lower())
    if len(w) > 3 and w.endswith("es") and w[:-2].endswith(("sh", "ch", "x", "ss", "z")):
        return w[:-2]
    return w[:-1] if len(w) > 2 and w.endswith("s") and not w.endswith("ss") else w


def _part_of(word: str, core: str) -> bool:
    """`core` (a label without "-", "_" and spaces, lower case) is a run of the parts of a longer word joined by "-"
    or "_" ("Top-Mid" holds "mid"), not after a negating part ("non-lurk")."""
    parts = [x.lower() for x in re.split(r"[-_]", word)]
    return any("".join(parts[i:j]) == core and j - i < len(parts) and (i == 0 or parts[i - 1] not in _NEG_PARTS)
               for i in range(len(parts)) for j in range(i + 1, len(parts) + 1))


def _forms(w: str) -> set[str]:
    """The label words a text word can stand for: its stem, and the stem without a tense ("held", "pushed",
    "holding", "rotated", "stopping" for hold, push, rotate, stop). A label's own words are matched as written."""
    s = _stem(w)
    out = {s, _VERB_FORMS.get(s, s)}
    for end in ("ed", "ing"):
        root = s[:-len(end)]
        if s.endswith(end) and len(root) >= 3:
            out |= {root, root + "e"} | ({root[:-1]} if root[-1] == root[-2] else set())
    return out


def _content(label: str) -> frozenset[str]:
    return frozenset(_stem(w) for w in _NEAR_WORD.findall(label) if w.lower() not in _NEAR_STOP)


def _near_hits(text: str, values: dict[int, set[str]], exact: set) -> list[tuple[int, int, int, str]]:
    """4g's near-match, in a clause (between , ; . : ! ? ( and line breaks) where no value of the column is named
    exactly: the clause holds every content word of a label of two or more (case and plural ignored: "When a CT pushed
    into Mid early" names "CTs pushed Mid early") and no negation the label lacks, or a word of the clause holds the
    label (three letters or more) as a run of its parts joined by "-" or "_" ("Top-Mid" names "Mid"; not after a
    negating part, "non-lurk"). Only a
    clause that names exactly one value of the column this way names it."""
    out = []
    bounds = [0, *(m.end() for m in _NEAR_CLAUSE.finditer(text)), len(text) + 1]
    for a, b in zip(bounds, bounds[1:]):
        found = [(a + m.start(), a + m.end(), m.group(0)) for m in _NEAR_WORD.finditer(text[a:b])]
        stems = {s for _, _, w in found for s in _forms(w)}
        for k, vals in values.items():
            if not found or any(h[2] == k and a <= h[0] < b for h in exact):
                continue
            hits = {}
            for v in vals:
                c = _content(v)
                if len(c) >= 2 and c <= stems and not (stems & _NEGATIONS) - c:
                    span = [x for x in found if _forms(x[2]) & c]
                    hits[v] = (span[0][0], span[-1][1], k, v)
                    continue
                core = re.sub(r"[-_\s]", "", v).lower()
                if len(core) >= 3 and any(_part_of(w, core) for _, _, w in found):
                    x0, x1, _ = next(x for x in found if _part_of(x[2], core))
                    hits[v] = (x0, x1, k, v)
            if len(hits) == 1:
                out += hits.values()
    return out


def _sentence(t: str, j: int) -> tuple[int, int]:
    """The plain span of the sentence holding index j (a line break ends one too)."""
    a = max((m.end() for m in _SENTENCE_BREAK.finditer(t, 0, j)), default=0)
    m = _SENTENCE_BREAK.search(t, j + 1)
    return a, (m.start() + 1 if m else len(t))


def _lookback(t: str, start: int) -> int:
    """Where a sentence that names no row looks back to: its paragraph or list (the lines since the last blank
    line) and the non-empty line before that (a heading)."""
    starts = [0] + [m.end() for m in re.finditer(r"\n", t[:start])]
    k = len(starts) - 1
    while k > 0 and t[starts[k - 1]:starts[k]].strip():
        k -= 1
    prev = k - 1
    while prev >= 0 and not t[starts[prev]:starts[prev + 1]].strip():
        prev -= 1
    return starts[prev] if prev >= 0 else starts[k]


def _who(t: str, j: int, found: list[tuple[int, int, str]]) -> str | None:
    """The value the text attributes to the reference at plain index j: the nearest mention before it in its
    sentence (else in the lines `_lookback` gives), or one right after it after a preposition when nearer."""
    a, _ = _sentence(t, j)
    before = [m for m in found if m[1] <= j]
    near = [m for m in before if m[0] >= a] or [m for m in before if m[0] >= _lookback(t, a)]
    best = None
    if near:
        last = max(near, key=lambda m: m[1])
        best = (j - last[1], last[2])
    stop = _AFTER_STOP.search(t, j + 1)
    w = _AFTER_PREP.match(t, j + 1, stop.start() if stop else len(t))
    hit = next((m for m in found if w and m[0] == w.end()), None)
    if hit and (best is None or w.end() - j - 1 < best[0]):
        best = (w.end() - j - 1, hit[2])
    return best[1] if best else None


def _verdict(t: str, j: int, p: dict, rows: _Rows) -> tuple[str, str]:
    """4g for a reference whose row has a nameable value: "own" (attributed to its row), "other" (to another row,
    or a part of a two-column row named nowhere in the sentence) or "none" (a one-column row named by nothing),
    with what the text did name for "other"."""
    own = str(p["row"]).split(" | ")
    multi = sum(_nameable(x) for x in own) > 1
    a, b = _sentence(t, j)
    named = False
    for k, x in enumerate(own):
        if not _nameable(x) or k >= len(rows.found):
            continue
        who = _who(t, j, rows.found[k])
        if who is None:
            if multi and not any(m[2] == x and a <= m[0] < b for m in rows.found[k]):
                return "other", f'its part "{x}" is named nowhere in the sentence'
            continue
        if who != x:
            return "other", f'the text names row "{who}" nearest before it'
        named = True
    return ("own" if named or multi else "none"), ""


def _misattributed(t: str, j: int, p: dict, rows: _Rows | None) -> str:
    """4g: why the text gives the reference another row of its result ('' when it does not). A row with no
    nameable value: its clause names another row."""
    if rows is None or not rows.labels or p["row"] is None or p["col"] == "round":
        return ""
    row = f'{p["result"]} row "{_written(p["row"])}"'
    parts = str(p["row"]).split(" | ")
    if any(_nameable(x) for x in parts):
        verdict, said = _verdict(t, j, p, rows)
        if verdict == "other":
            return f"this reference is {row} but {said}"
        k = next((k for k in range(len(parts)) if k in rows.flags), None)
        flag = rows.flags[k] if k is not None else None
        if verdict == "none" and flag is not None:     # a yes / no split told without saying which side
            yes, no = query.flag_rows(flag, rows.others.get(k))
            return (f'this reference is {row}, but the text names neither "{yes}" nor "{no}" before it: say its '
                    f'row in words right before the number')
        return ""
    c0 = j - len(_clause(t, j))
    own = set(parts)
    other = next((m[2] for col in rows.found for m in col if c0 <= m[0] and m[1] <= j and m[2] not in own), None)
    return f'this reference is {row} but its clause names row "{other}"' if other is not None else ""


def _ord_told(t: str, j: int, p: dict, nth: str | None, ords: list[tuple[int, int, str]]) -> str:
    """4g for the order: the reference at plain index j has a known nth (render.row_nth) and the `ord` reference
    nearest before it (or right after it, after a preposition), of any result, tells another one ('' when not)."""
    if nth is None or p["col"] in (render.ORD_COL, "round"):     # a round's key is no row of the result
        return ""
    who = _who(t, j, ords)
    if who is None or who == nth:
        return ""
    return (f'this reference is {_cell(p)}, whose event order (nth) is {nth}, but the ord reference nearest before it '
            f'tells the order {who}')


def _label_partner(pl: _Plain, k: int, pieces: list[dict], results: dict) -> list[_Found]:
    """4h: a distribution's per-round count needs a share / k_of_n / ci of its row in its sentence part, with no
    other row of the result between them."""
    p = pieces[k]
    if p["col"] != render.count_label(results.get(p["result"]) or {}):
        return []
    t, j = pl.text, pl.ref[k]
    a = max((m.end() for m in _PART_BREAK.finditer(t, 0, j)), default=0)
    m = _PART_BREAK.search(t, j + 1)
    b = m.start() if m else len(t)
    for q_k, q in enumerate(pieces):
        if q_k == k or not q.get("ok") or not a <= pl.ref[q_k] < b or q["col"] not in _PARTNER_COLS \
                or (q["result"], q["row"]) != (p["result"], p["row"]):
            continue
        lo, hi = sorted((k, q_k))
        if not any(x.get("ok") and x["result"] == p["result"] and x["row"] != p["row"] for x in pieces[lo + 1:hi]):
            return []
    return [(p["a"], p["b"], "count_alone", "a per-round count stands only beside a share, k_of_n or ci of its own "
                                            "row in the same sentence part")]


def _pair(pl: _Plain, i: int, k: int, pieces: list[dict], rows: dict) -> list[_Found]:
    """4c, 4d, 4e and the no-letter half of 4f for neighbours i and k."""
    p, q = pieces[i], pieces[k]
    a, b = pl.ref[i] + 1, pl.ref[k]
    gap = pl.text[a:b]
    gap_span = pl.span(a, b) if gap.strip() else (q["a"], q["b"])
    if p.get("ok") and q.get("ok") and p["col"] == "round" and _same_row(p, q) and _ITEM_COLON.fullmatch(gap):
        return []       # a round's label, a colon, a number of that round's row: a list item
    if not _GAP_OK.search(gap):
        r = rows.get(p.get("result"))      # a refused ref carries no result
        noun = r is not None and p.get("ok") and p["col"] == r.count_label
        return [(p["a"], q["b"], "adjacent", "two references with nothing between them that keeps their numbers "
                                             "apart" + (" (a per-round count needs its noun before the colon: "
                                                        "\"with {r1|2|count} alive: {r1|2|share}\")" if noun
                                                        else ""))]
    if not (p.get("ok") and q.get("ok")):
        return []
    said = " ".join(gap.split())
    ratio = f'read as a ratio or range "{{a}}{"" if said[:1] in ",;" else " "}{said} {{b}}" of two different rows'
    if _same_row(p, q):     # a value range is fine; two counts of one row joined by "of" are a made-up k of n
        counts = p["col"] in _COUNT_LIKE and q["col"] in _COUNT_LIKE
        return [(*gap_span, "same_row_of", "two counts of one row joined into a k of n (the k of n is the k_of_n "
                                           "column)")] if counts and _SAME_ROW_OF.fullmatch(gap) else []
    if q["col"] == "round" and _ITEM_IN.fullmatch(gap):
        return []       # "..., in <round> ...": the next item of a list of rounds, a label and no number to divide by
    if _ITEM_BREAK.search(gap):
        return []       # the next list item: items are kept apart (4c) and stand in sentences of their own (4e)
    if _RATIO_GAP.fullmatch(gap) or (_AND_GAP.fullmatch(gap) and _BETWEEN.search(_clause(pl.text, a - 1))):
        return [(*gap_span, "ratio", ratio)]
    neither = p["col"] not in _SELF_COLS and q["col"] not in _SELF_COLS
    if neither and _RATIO_WORDS.fullmatch(gap):
        return [(*gap_span, "ratio", ratio)]
    if q["col"] in _ASIDE_COLS and not re.search(r"[A-Za-z]", gap):
        return [(q["a"], q["b"], "aside", _aside_why(q, p))]
    if p["col"] in _COUNT_LIKE and q["col"] in _COUNT_LIKE and not _SENTENCE_END.search(gap):
        unnamed = _unkept(pl, i, k, pieces, rows)
        if unnamed is not None:
            which = "; no own row named before " + " nor ".join(_cell(x) for x in unnamed) if unnamed else ""
            return [(q["a"], q["b"], "count_pair", "two counts of different rows in one sentence, not kept apart "
                                                   "(each needs its own row named before it, and \"and\", \";\" "
                                                   f"or \",\" between them{which})")]
    return []


def _unkept(pl: _Plain, i: int, k: int, pieces: list[dict], rows: dict) -> list[dict] | None:
    """4e: None when a separator in the gap has each side attributed to its own row (a row-less or unnameable
    reference: a letter word on its side); else the references of the two left unattributed at the best separator
    (fewest), empty when the gap has no separator."""
    p, q = pieces[i], pieces[k]
    a, b = pl.ref[i] + 1, pl.ref[k]
    gap = pl.text[a:b]
    left = _clause(pl.text, a - 1)
    best: list[dict] = []
    for n, m in enumerate(reversed(list(_SEPARATOR.finditer(gap)))):
        bad = [x for x, ok in ((p, _side(pl.text, a - 1, p, rows, left + " " + gap[:m.start()])),
                               (q, _side(pl.text, b, q, rows, gap[m.end():]))) if not ok]
        if not bad:
            return None
        best = bad if n == 0 or len(bad) < len(best) else best
    return best


def _side(t: str, j: int, p: dict, rows: dict, text: str) -> bool:
    r = rows.get(p["result"])
    if p["row"] is None or r is None or not r.labels or not any(_nameable(x) for x in str(p["row"]).split(" | ")):
        return bool(re.search(r"[A-Za-z]{2,}", text))
    return _verdict(t, j, p, r)[0] == "own"


def _same_row(q: dict, p: dict) -> bool:
    """Two printed cells of one row of one result (a quantile range "{r3|B|q25} to {r3|B|q75}")."""
    return q["row"] is not None and (q["result"], q["row"]) == (p["result"], p["row"])
