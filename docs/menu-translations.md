# In-game menu translations

Written by `python -I scripts/menu_i18n.py --report docs/menu-translations.md`. 1034 texts a language.

| Language | Code | Translated | Same as English on purpose | Missing | Native-speaker review |
|---|---|---|---|---|---|
| Português (Brasil) | pt-BR | 998 | 36 | 0 | needed |
| Español (Latinoamérica) | es-419 | 1007 | 27 | 0 | needed |
| Español (España) | es | 1009 | 25 | 0 | needed |
| Français | fr | 1002 | 32 | 0 | needed |
| Deutsch | de | 994 | 40 | 0 | needed |
| Italiano | it | 1001 | 33 | 0 | needed |
| Nederlands | nl | 977 | 57 | 0 | needed |
| Polski | pl | 1006 | 28 | 0 | needed |
| Русский | ru | 1027 | 7 | 0 | needed |
| 日本語 | ja | 1022 | 12 | 0 | needed |
| 한국어 | ko | 1026 | 8 | 0 | needed |
| 简体中文 | zh-Hans | 1022 | 12 | 0 | needed |
| 繁體中文 | zh-Hant | 1022 | 12 | 0 | needed |
| Português (Portugal) | pt-PT | 1010 | 24 | 0 | needed |

Coverage says a text exists, not that it reads well. Every table is machine-made and none has been checked by a native speaker: corrections are one line each in `gpu/vk/menu_i18n.h`.

Intentionally the same in every language (product names, button and key labels, units): see `[term]` in `scripts/menu_i18n_allow.txt`.
