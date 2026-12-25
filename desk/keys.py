"""evdev keycodes for a US layout, and combo parsing."""

LSHIFT = 42

_LETTERS = {
    'q': 16, 'w': 17, 'e': 18, 'r': 19, 't': 20, 'y': 21, 'u': 22, 'i': 23,
    'o': 24, 'p': 25, 'a': 30, 's': 31, 'd': 32, 'f': 33, 'g': 34, 'h': 35,
    'j': 36, 'k': 37, 'l': 38, 'z': 44, 'x': 45, 'c': 46, 'v': 47, 'b': 48,
    'n': 49, 'm': 50,
}
_PLAIN = {
    '1': 2, '2': 3, '3': 4, '4': 5, '5': 6, '6': 7, '7': 8, '8': 9, '9': 10,
    '0': 11, '-': 12, '=': 13, '[': 26, ']': 27, ';': 39, "'": 40, '`': 41,
    '\\': 43, ',': 51, '.': 52, '/': 53, ' ': 57, '\n': 28, '\t': 15,
}
_SHIFTED = {
    '!': 2, '@': 3, '#': 4, '$': 5, '%': 6, '^': 7, '&': 8, '*': 9, '(': 10,
    ')': 11, '_': 12, '+': 13, '{': 26, '}': 27, ':': 39, '"': 40, '~': 41,
    '|': 43, '<': 51, '>': 52, '?': 53,
}

# char -> (keycode, needs_shift)
CHARS = {}
for _c, _k in _LETTERS.items():
    CHARS[_c] = (_k, False)
    CHARS[_c.upper()] = (_k, True)
for _c, _k in _PLAIN.items():
    CHARS[_c] = (_k, False)
for _c, _k in _SHIFTED.items():
    CHARS[_c] = (_k, True)

MODIFIERS = {
    'ctrl': 29, 'control': 29, 'shift': 42, 'alt': 56, 'super': 125,
    'meta': 125, 'win': 125, 'cmd': 125, 'altgr': 100, 'rctrl': 97,
    'rshift': 54,
}
NAMED = {
    'esc': 1, 'escape': 1, 'backspace': 14, 'tab': 15, 'enter': 28,
    'return': 28, 'space': 57, 'capslock': 58, 'up': 103, 'down': 108,
    'left': 105, 'right': 106, 'home': 102, 'end': 107, 'pageup': 104,
    'pgup': 104, 'pagedown': 109, 'pgdn': 109, 'insert': 110, 'ins': 110,
    'delete': 111, 'del': 111, 'menu': 127, 'print': 99, 'printscreen': 99,
    'pause': 119, 'mute': 113, 'volumedown': 114, 'volumeup': 115,
    'playpause': 164, 'next': 163, 'previous': 165, 'f11': 87, 'f12': 88,
    'plus': 13, 'minus': 12, 'comma': 51, 'period': 52, 'slash': 53,
}
NAMED.update({f'f{i}': 58 + i for i in range(1, 11)})


def typable(text):
    return all(c in CHARS for c in text)


def parse_combo(combo):
    """'ctrl+shift+t' -> ([29, 42], 20). A lone modifier ('super') is a key."""
    text = combo.replace(' ', '')
    if text.endswith('+'):  # the key itself is a literal '+'
        parts = [p for p in text[:-1].split('+') if p] + ['+']
    else:
        parts = text.split('+')
    *mods, key = parts
    mod_codes = []
    for m in mods:
        if m.lower() not in MODIFIERS:
            raise ValueError(f'unknown modifier {m!r} in {combo!r}')
        mod_codes.append(MODIFIERS[m.lower()])
    low = key.lower()
    if low in NAMED:
        return mod_codes, NAMED[low]
    if low in MODIFIERS:
        return mod_codes, MODIFIERS[low]
    if key in CHARS:
        code, shift = CHARS[key]
        if shift and len(key) == 1 and not key.isalpha() and LSHIFT not in mod_codes:
            mod_codes.append(LSHIFT)
        return mod_codes, code
    if low in CHARS:
        return mod_codes, CHARS[low][0]
    raise ValueError(f'unknown key {key!r} in {combo!r}')
