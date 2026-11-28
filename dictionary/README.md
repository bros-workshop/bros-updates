# Offline dictionary

Press **Super+G** and enter `def serendipity` or `etym window`. The arrow keys page through senses and etymologies. For a word missing from the local etymologies, Search can look it up in Wiktionary or Wikipedia and cache the answer.

In a terminal, use `bro dictionary define WORD` or `bro dictionary origin WORD`. Both commands work offline, including for multiword entries. Install the component with `bro install --only dictionary`.

The installer verifies and expands the two bundled SQLite files under the XDG data directory in `hyprbro/dictionary/`. Search also supports the original personal dictionaries in `~/.local/share/offline-dictionary/`. The component owns only its distributed databases and notices.

Definitions and inflected forms come from Princeton WordNet 3.0. The SHA-256 of the original release archive is `640db279c949a88f61f851dd54ebbb22d003f8b90b85267042ef85a3781d3a52`. [Princeton release archive](https://wordnetcode.princeton.edu/3.0/WordNet-3.0.tar.gz) · [WordNet notice](data/WORDNET-LICENSE)

Word origins come from the English Wiktionary extract distributed by Kaikki. The offline notice records the source file’s modification time and SHA-256. Each origin links to its Wiktionary entry, whose page history credits the contributors. [Offline etymology attribution](data/ETYMOLOGY-LICENSE) · [Online lookup attribution](data/ETYMOLOGY-ONLINE-LICENSE)
