# In-game menu translations

Written by `python -I scripts/menu_i18n.py --report docs/menu-translations.md`. 1145 texts a language.

| Language | Code | Translated | Same as English on purpose | Missing | Native-speaker review |
|---|---|---|---|---|---|
| Português (Brasil) | pt-BR | 1106 | 39 | 0 | needed |
| Español (Latinoamérica) | es-419 | 1116 | 29 | 0 | needed |
| Español (España) | es | 1118 | 27 | 0 | needed |
| Français | fr | 1113 | 32 | 0 | needed |
| Deutsch | de | 1103 | 42 | 0 | needed |
| Italiano | it | 1111 | 34 | 0 | needed |
| Nederlands | nl | 1085 | 60 | 0 | needed |
| Polski | pl | 1116 | 29 | 0 | needed |
| Русский | ru | 1138 | 7 | 0 | needed |
| 日本語 | ja | 1133 | 12 | 0 | needed |
| 한국어 | ko | 1137 | 8 | 0 | needed |
| 简体中文 | zh-Hans | 1133 | 12 | 0 | needed |
| 繁體中文 | zh-Hant | 1133 | 12 | 0 | needed |
| Português (Portugal) | pt-PT | 1118 | 27 | 0 | needed |
| ไทย | th | 1123 | 22 | 0 | needed |

Coverage says a text exists, not that it reads well. Every table is machine-made and none has been checked by a native speaker: corrections are one line each in `gpu/vk/menu_i18n.h`.

Intentionally the same in every language (product names, button and key labels, units): see `[term]` in `scripts/menu_i18n_allow.txt`.
