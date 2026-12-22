# Brand

The approved artwork of VibeSynergy. Use these files; never draw a new logo or change a mark by
hand. How to use them (colours, rules, where the mark shows): [docs/BRAND.md](../docs/BRAND.md).

| Folder | What | Source |
|---|---|---|
| `vibesynergy/` | mark, app icons, name with mark (`lockup-*`) and feature icons as SVG, with a preview sheet | made by `tools/brand_vibesynergy.py` |
| `icons/` | favicon, home-screen and web-app icons, with the manifest | made from the same mark by `tools/brand.py` |
| `megavibe/` | mark of the umbrella brand MegaVibe, for "Part of MegaVibe" | copied from `brand/megavibe/` in the MegaVibe design system; change it there first |

The portal ships a copy of `icons/` and the MegaVibe mark in
`src/vibesynergy/portal/static/`. `tools/brand.py` writes both places and
`tests/test_brand_pages.py` checks that they are equal.

## Rights

Made for VibeSynergy and MegaVibe, without third-party artwork. The files are part of this
repository and fall under its [MIT licence](../LICENSE).
