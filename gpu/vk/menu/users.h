// The Insert menu's local users (gpu/vk/menu/users.cpp), as the rest of the menu uses them (vk_menu.cpp): read again when
// the menu opens.
#pragma once

namespace mkwvk {
// keep: the user chosen in the row stays chosen (PC Settings reads its rows again after each press)
void refresh_users(bool keep = false);
} // namespace mkwvk
