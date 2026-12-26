# In-game menu translations

Written by `python -I scripts/menu_i18n.py --report docs/menu-translations.md`. 1104 texts a language.

| Language | Code | Translated | Same as English on purpose | Missing | Native-speaker review |
|---|---|---|---|---|---|
| Português (Brasil) | pt-BR | 1066 | 38 | 0 | needed |
| Español (Latinoamérica) | es-419 | 1076 | 28 | 0 | needed |
| Español (España) | es | 1078 | 26 | 0 | needed |
| Français | fr | 1072 | 32 | 0 | needed |
| Deutsch | de | 1063 | 41 | 0 | needed |
| Italiano | it | 1070 | 34 | 0 | needed |
| Nederlands | nl | 1046 | 58 | 0 | needed |
| Polski | pl | 1075 | 29 | 0 | needed |
| Русский | ru | 1097 | 7 | 0 | needed |
| 日本語 | ja | 1092 | 12 | 0 | needed |
| 한국어 | ko | 1096 | 8 | 0 | needed |
| 简体中文 | zh-Hans | 1092 | 12 | 0 | needed |
| 繁體中文 | zh-Hant | 1092 | 12 | 0 | needed |
| Português (Portugal) | pt-PT | 1078 | 26 | 0 | needed |
| ไทย | th | 1083 | 21 | 0 | needed |

Coverage says a text exists, not that it reads well. Every table is machine-made and none has been checked by a native speaker: corrections are one line each in `gpu/vk/menu_i18n.h`.

Intentionally the same in every language (product names, button and key labels, units): see `[term]` in `scripts/menu_i18n_allow.txt`.
