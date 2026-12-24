# In-game menu translations

Written by `python -I scripts/menu_i18n.py --report docs/menu-translations.md`. 1091 texts a language.

| Language | Code | Translated | Same as English on purpose | Missing | Native-speaker review |
|---|---|---|---|---|---|
| Português (Brasil) | pt-BR | 1054 | 37 | 0 | needed |
| Español (Latinoamérica) | es-419 | 1064 | 27 | 0 | needed |
| Español (España) | es | 1066 | 25 | 0 | needed |
| Français | fr | 1059 | 32 | 0 | needed |
| Deutsch | de | 1050 | 41 | 0 | needed |
| Italiano | it | 1057 | 34 | 0 | needed |
| Nederlands | nl | 1033 | 58 | 0 | needed |
| Polski | pl | 1062 | 29 | 0 | needed |
| Русский | ru | 1084 | 7 | 0 | needed |
| 日本語 | ja | 1079 | 12 | 0 | needed |
| 한국어 | ko | 1083 | 8 | 0 | needed |
| 简体中文 | zh-Hans | 1079 | 12 | 0 | needed |
| 繁體中文 | zh-Hant | 1079 | 12 | 0 | needed |
| Português (Portugal) | pt-PT | 1066 | 25 | 0 | needed |

Coverage says a text exists, not that it reads well. Every table is machine-made and none has been checked by a native speaker: corrections are one line each in `gpu/vk/menu_i18n.h`.

Intentionally the same in every language (product names, button and key labels, units): see `[term]` in `scripts/menu_i18n_allow.txt`.
