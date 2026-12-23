# Numbers as Word shows them

Five Word files with made-up text and, in `labels.json`, the number Word itself shows in front of each of
their numbered paragraphs ("" where it shows none). They come unchanged from the tests of
[docx4j](https://github.com/plutext/docx4j) at commit `edd8d90cdde5be8e12c00640ad4a4832d0aa6383`,
Copyright 2007-2026 Plutext Pty Ltd, under the Apache License 2.0 (`LICENSE`).

| File                       | Where in docx4j                                                   | Where the numbers come from                                                                                           |
| -------------------------- | ----------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `cn-1-labels-word365.docx` | `docx4j-core-tests/src/test/resources/clause-numbers/`            | `clause-numbers-log.txt` there: what Word 365 answered for every paragraph                                            |
| the others                 | `docx4j-core-tests/src/test/java/org/docx4j/model/listnumbering/` | `LevelOwnerTest.java` there and `docs/developer/change-requests/CR-014-list-numbering-model.md`: read from Word's PDF |

Not in `labels.json`: a paragraph whose deletion is tracked (T2), and the paragraphs of notes, comments,
headers and footers, for which the reader gives no numbers.
