# Custom pronunciations

Names of characters and places, invented words, foreign terms: a text-to-speech model guesses how to read them
and is often wrong. A pronunciation dictionary tells it how, once for the whole book.

## The file

A plain-text file next to the book, in UTF-8:

- `book.pronounce.txt` for the book `book.epub`;
- `pronounce.txt` in the same folder for a whole series. The book's own file wins where both have the word.

One entry per line, `word = how to read it`. `#` starts a comment. Matching is by whole word, ignoring case.

```
# respelling: works with every engine
Kvothe      = Quothe
Eld'rin     = El-drin

# stress: + before the stressed vowel, or ' right after it
Mirandel    = Mir+andel

# * keeps any ending: Tolkien's, Tolkiens
Tolkien*    = Tolkeen

# phonemes for the local engine | respelling for the online ones
Kvothe      = /K W OW1 TH/ | Quothe

# Russian: the same marks
замок       = зам+ок
```

In the studio you rarely need to write this file by hand: **Words to check** (below) lists the names, plays them
and writes the lines for you. The owner can still edit the whole book's text there with **Edit as text**.
On the command line the file is found automatically; `--pronounce FILE` uses another one (repeat the option for
several files, a later file overrides an earlier one).

## Forms of a word

Enter every form yourself (`замок`, `замка`, `замку`). Stress often moves between forms, and no program can guess
the forms of an invented name. A `*` at the end of the word is a shortcut for names whose stem does not change
(`Фолиокс*` covers `Фолиокса`, `Фолиоксом`). An exact entry always beats a `*` one. In English the possessive
`'s` needs no entry: `Kvothe` also covers `Kvothe's`.

## What to write on the right

| Form | Example | Works with |
|---|---|---|
| Respelling | `Kvothe = Quothe` | every engine |
| Stress | `Mir+andel`, `зам+ок` | the local engine; online engines read the plain word |
| Phonemes | `/K W OW1 TH/` | the local engine only |
| Phonemes with a fallback | `/K W OW1 TH/ \| Quothe` | phonemes locally, the respelling elsewhere |

**Stress.** Put `+` before the stressed vowel (`Mir+andel`) or `'` right after it (`Mira'ndel`); `´` after the vowel
works too. Both forms are turned into what the local model follows: an apostrophe after the vowel in a Latin word, a
combining acute (U+0301) in a Cyrillic one. In our listening tests an apostrophe right after the stressed vowel (`Mi'randel`) moved the stress of an English
name, while an apostrophe after the whole syllable (`Miran'del`) did not and sometimes doubled a syllable
(`Thalas'sar` → "Thalassassar"), so do not use it. Russian takes the same marks (`зам+ок`, `замо'к`) and also one
capital vowel (`замОк`). Online engines would read a mark aloud, so they get the word without it. The model does not
always follow a mark: listen before rendering the whole book.

**Phonemes** are CMU/ARPAbet symbols separated by spaces: consonants `B CH D DH F G HH JH K L M N NG P R S SH T TH V
W Y Z ZH`, vowels `AA AE AH AO AW AY EH ER EY IH IY OW OY UH UW` with a stress digit (`1` primary, `2` secondary,
`0` none). CosyVoice 3 has tokens for them. In our tests `[K][W][OW1][TH]` was read as "Quoth", but a symbol is
sometimes dropped (the `V` of `K V OW1 TH`), so treat phonemes as a fine-tuning tool and check by ear. With an
online engine and no respelling after `|`, the word is read as written and a warning is shown.

## Finding the names

```bash
folivox names book.epub            # print the names: capitalised words that are not ordinary words
folivox names book.epub --write    # add the new ones to book.pronounce.txt
```

Every line comes out as `Name = Name   # 12x` (the number of occurrences): replace the right-hand side with how
to read it. Words already in the file are skipped. `--min N` and `--limit N` change the thresholds. Not for Chinese,
Japanese and Korean, which have no capitals.

## Words to check

In the studio, the Voice step has a **Words to check** section: the names the book uses, most often first, each
with a **▶** to hear the reader say it and a box, **Say it like**, to type how it should sound. Tap **▶** to hear
the word as written; type a respelling and tap **▶** again to hear it your way. The respelling is saved by itself and
is used for the whole audiobook. Clearing the box takes the word off the list. A word the finder
missed can be added at the bottom. The section shows the first twelve names; **Show all** lists the rest.

A word on your list, or on the book's, shows in a book's section only when that book uses it, so a long list that
follows you from book to book doesn't fill every section, and the count in the heading is the rows you can open. A
listed word the book doesn't use still applies when the book is made, and the whole list stays in **Edit as text**
(the owner) and in **Download my words**.

A clip is one word read on its own, with the voice and reader chosen above. It is not added to the audiobook.
Clips made before are kept for a while, so hearing the same word again is quick. A local reader may have to wait
for a book being made right now; the section says how long. A paid reader makes the clip at once and takes its
small cost from your allowance (see the studio guide).

Two lists are read when a book is made, the book's own last, and the book's wins:

- **yours**, one per person, at `<data>/pronounce/people/<pid>.txt`: a word you fix in the section goes here, so it
  applies to all your books (unless the word is already on the book's list, where it is changed);
- **the book's**, `<data>/pronounce/<book>.txt`: the owner's **Edit as text** box.

A book made for a guest reads the guest's list, not the list of whoever presses Make.

Removing a word takes off its own line only. A wildcard line of the same stem (`Zarathustra*`) is a line of its own and
stays, so a word you cleared can still be matched by it until you remove that line too.

## What reads best

Found by ear on CosyVoice 3, so check each name before rendering a whole book:

- **Write a respelling in ordinary mixed case** (`Zarathoostra`, `Zah-rah-thoos-trah`). These were the most consistent.
- **Avoid ALL CAPS.** Capitals are read as letters: `ZAH-rah-thoos-trah` came out as "A. H. Re. Moon".
- **Phonemes are a fine-tuning tool.** An ARPAbet phoneme string can drop a vowel (`Zarathustra` came out as "Armin").

The studio's box hints at a mixed-case example and warns about a syllable in capitals.

## Taking your words with you

**Download my words** (under the list) saves your list as a spreadsheet file, `folivox-words-<name>.csv`; the same
list as a Pronunciation Lexicon is at `/api/v2/words/export?format=pls`. **Load words…** reads either kind back, in
this studio or in another one, so a list can follow you from book to book and from machine to machine.

- **CSV** has the columns `word`, `say`, `note`, one word per row (the note is the line's `#` comment). A cell that
  starts with `=`, `+`, `-` or `@` gets a leading apostrophe so a spreadsheet does not run it.
- **PLS** is the W3C Pronunciation Lexicon 1.0, which other speech tools read. A respelling is written as an
  `<alias>`. A phoneme entry (`/K W OW1 TH/ | Quothe`) is written as an `x-arpabet` `<phoneme>`, with its
  respelling as an `<alias>` too. PLS has no notes. A wildcard's `*` stays in the `<grapheme>`: Folivox reads it
  back as a wildcard, other tools see a literal star. A lexeme that has only phonemes in another alphabet (IPA)
  is refused with a reason, as is a file that declares a DOCTYPE or entities.
- **Merging:** words not on your list are added at the end. A word you already have is kept as you wrote it, unless
  you choose **Use the file's way**, which replaces it. Every other line of your file is left alone. A word that is
  twice in the file takes the first. Rows that can't be read are listed with the reason; the rest are still loaded.
- The owner can read or load another person's list with `?person=<id>` on both routes. A guest can only reach
  their own.

On the command line the dictionary applies to previews: `folivox book.epub --preview 400 -c 1`.
After a change only the fragments whose text changed are read again; everything else stays in the cache.

At the high QA level every word on the list that a fragment uses, and every name of the book, must be heard: the
recogniser's word has to sound like the spelling or the respelling (`Zarathustra` or `Zah-rah-thoos-trah`), or the take is made
again. A misreading that only moves the stress cannot be heard this way.

Quality control compares the recording with the respelled text, never with phoneme markup, so a respelling does
not cause pointless retakes; at every level a listed word also passes when the recogniser writes its spelling.

In English books each listed word in a finished fragment is also checked by ear: a phoneme recogniser
(wav2vec2-xlsr-53-espeak-cv-ft, Apache-2.0, a 1.26 GB download on first use) compares the sounds around the word
with the respelling's (or the entry's phonemes, which are the safest way to write a name espeak-ng would misread).
It catches misreadings Whisper writes as the real name ("Persy-phone" for Persephone). It only warns: the render
says which chapter and fragment to listen to, and Words to check lists the word first with those fragments. The
take is kept. It needs the `espeak-ng` program (in the Docker image; `apt install espeak-ng`, `brew install
espeak-ng` elsewhere; without it the check is skipped with a warning) and runs on the GPU only when the reader
leaves room for it (about 0.8 GB: with CosyVoice 3 or an online reader on a 12 GB card, never next to Fish S2 or
Drama 3); otherwise on the CPU, a few tenths of a second a word. `--qa-phonemes cpu` or `cuda` decides, `off`
turns it off.

## Limits

- An entry works inside one fragment; a multi-word entry (`Mount Doom = Mownt Doom`) does not match across a
  sentence boundary.
- Entries are replaced in one pass: `A = B` and `B = C` do not chain.
- Errors in a line (a missing `=`, an unknown phoneme) are shown as warnings and that line is skipped; the render
  does not stop.
