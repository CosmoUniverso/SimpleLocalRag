"""Exact comparison-only canonicalization of small Italian time quantities.
No unit conversions, arithmetic, dates, ranges, indefinite articles, or
rewriting of source/answer text. Scope: explicit cardinal 2..99 + time unit.
"""
import re
from decimal import Decimal

_SMALL=('zero','uno','due','tre','quattro','cinque','sei','sette','otto','nove','dieci','undici','dodici','tredici','quattordici','quindici','sedici','diciassette','diciotto','diciannove')
_TENS=('','','venti','trenta','quaranta','cinquanta','sessanta','settanta','ottanta','novanta')
_WORDS={word:i for i,word in enumerate(_SMALL) if i>=2}
for tens in range(2,10):
    for unit in range(10):
        stem=_TENS[tens][:-1] if unit in (1,8) else _TENS[tens]
        word=stem+(_SMALL[unit] if unit else '')
        _WORDS[word]=10*tens+unit
        if unit==3:_WORDS[word[:-1]+'é']=10*tens+unit
_UNIT={'secondo':'secondi','secondi':'secondi','minuto':'minuti','minuti':'minuti','ora':'ore','ore':'ore','giorno':'giorni','giorni':'giorni'}
_PATTERN=re.compile(r'(?<![\w.,+−–-])(?P<n>[+−–-]?\d+(?:[.,]\d+)?|'+ '|'.join(sorted(_WORDS,key=len,reverse=True))+r')[ \t]+(?P<u>'+ '|'.join(_UNIT)+r')\b',re.I)


def _values(m):
    n=m['n'].casefold();u=_UNIT[m['u'].casefold()]
    if n in _WORDS:return Decimal(_WORDS[n]),u
    return Decimal(n.replace('−','-').replace('–','-').replace(',','.')),u


def quantities(text):
    return {_values(m) for m in _PATTERN.finditer(text)}


def comparison_text(text):
    # Only spelling equivalence, not conversion. Keep digit representations
    # unchanged so their existing numeric checks still apply.
    return _PATTERN.sub(lambda m: str(_WORDS[m['n'].casefold()])+' '+m['u']
                        if m['n'].casefold() in _WORDS else m[0],text)
