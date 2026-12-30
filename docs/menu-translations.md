# In-game menu translations

Written by `python -I scripts/menu_i18n.py --report docs/menu-translations.md`. 1254 texts a language.

| Language | Code | Translated | Same as English on purpose | Missing | Native-speaker review |
|---|---|---|---|---|---|
| Português (Brasil) | pt-BR | 1215 | 39 | 0 | needed |
| Español (Latinoamérica) | es-419 | 1225 | 29 | 0 | needed |
| Español (España) | es | 1227 | 27 | 0 | needed |
| Français | fr | 1221 | 33 | 0 | needed |
| Deutsch | de | 1212 | 42 | 0 | needed |
| Italiano | it | 1220 | 34 | 0 | needed |
| Nederlands | nl | 1194 | 60 | 0 | needed |
| Polski | pl | 1225 | 29 | 0 | needed |
| Русский | ru | 1247 | 7 | 0 | needed |
| 日本語 | ja | 1242 | 12 | 0 | needed |
| 한국어 | ko | 1246 | 8 | 0 | needed |
| 简体中文 | zh-Hans | 1242 | 12 | 0 | needed |
| 繁體中文 | zh-Hant | 1242 | 12 | 0 | needed |
| Português (Portugal) | pt-PT | 1227 | 27 | 0 | needed |
| ไทย | th | 1232 | 22 | 0 | needed |

Coverage says a text exists, not that it reads well. Every table is machine-made and none has been checked by a native speaker: corrections are one line each in `gpu/vk/menu_i18n.h`.

Intentionally the same in every language (product names, button and key labels, units): see `[term]` in `scripts/menu_i18n_allow.txt`.
