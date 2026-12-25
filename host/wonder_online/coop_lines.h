// A sentence of Online Campaign's lobby over more than one of the game's own rows: a row's text box holds 52 letters, and
// what is past them is not drawn. Broken at spaces, or anywhere in a script without them; a wide letter counts two. Thai is
// broken at the marks its texts have between words (U+200B, which the row leaves out: gpu/vk/thai_shape.h), its letters count one.
#pragma once
#include <string>
#include <vector>

enum { COOP_LINE = 52, COOP_LINES = 3 };
inline std::vector<std::string> coop_lines(const std::string& text) {
    std::vector<std::string> out;
    std::string line;
    size_t space = std::string::npos, gap = 1;   // (the line's last space or marked break, and its bytes)
    int wide = 0, since = 0;                      // (the line's width, and that after it)
    for (size_t at = 0; at < text.size();) {
        const unsigned char c = (unsigned char)text[at];
        const size_t bytes = c < 0x80 ? 1 : c < 0xe0 ? 2 : c < 0xf0 ? 3 : 4;
        const std::string letter = text.substr(at, bytes);
        const bool mark = letter == "\xe2\x80\x8b", thai = c == 0xe0 && at + 1 < text.size() && ((unsigned char)text[at + 1] & 0xfe) == 0xb8;
        const int w = mark ? 0 : bytes > 2 && (!thai || letter == "\xe0\xb8\xb3") ? 2 : 1;   // (sara am is drawn as two)
        at += bytes;
        const bool stop = letter == "。" || letter == "、" || letter == "，" || letter == "」" || letter == "”";   // (never first in a line)
        if (wide + w > COOP_LINE && !(stop && wide < COOP_LINE + 2) && c != ' ' && !mark) {
            const std::string rest = space == std::string::npos ? "" : line.substr(space + gap);
            const int kept = space == std::string::npos ? 0 : since;
            if (space != std::string::npos) line.resize(space);
            out.push_back(line);
            line = rest, wide = kept, since = kept, space = std::string::npos;
        }
        if (c == ' ' || mark) space = line.size(), gap = bytes, since = 0;
        else since += w;
        line += letter, wide += w;
    }
    while (!line.empty() && line.back() == ' ') line.pop_back();
    if (!line.empty()) out.push_back(line);
    return out;
}
inline std::string coop_line(const std::string& text, int n) {
    const std::vector<std::string> lines = coop_lines(text);
    return n < (int)lines.size() ? lines[(size_t)n] : std::string();
}
