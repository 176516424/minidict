# Bundled TkinterWeb wheels

The following official PyPI wheels are bundled for the optional MDX/MDD HTML renderer. They are MIT-licensed upstream packages; the wheel archives contain their upstream license files.

| Distribution | Version | Wheel | Supported runtime | SHA-256 |
| --- | --- | --- | --- | --- |
| `tkinterweb` | 4.25.5 | `tkinterweb-4.25.5-py3-none-any.whl` | Python 3, platform-independent | `90f817a0015126e2c17b23f01ef08dc34b6aacf2455808649d97e7dae7d897cf` |
| `tkinterweb-tkhtml` | 2.3.0 | `tkinterweb_tkhtml-2.3.0-py3-none-win_amd64.whl` | Windows x64, Python 3 | `b747a27073ce1f110954c3bb88ad41031b80ee5a747fd72528e3072870f93a0e` |

Official PyPI files:

- [`tkinterweb 4.25.5`](https://files.pythonhosted.org/packages/0d/76/73c8766c4e8fb6dae3ed566ddc1f3ab8bec13214f18b918aa2c748d3e895/tkinterweb-4.25.5-py3-none-any.whl)
- [`tkinterweb-tkhtml 2.3.0`](https://files.pythonhosted.org/packages/cd/44/17d9cbf8aab6ea8bfc357284462e8dc4d4310746d6e843d99b5b02f1238a/tkinterweb_tkhtml-2.3.0-py3-none-win_amd64.whl)

MiniDict loads the Tkhtml binary first, then TkinterWeb, using its existing optional-wheel loader. It extracts them into a per-user cache and does not install packages globally. The binary wheel is for Windows x64; on other platforms, or when Tkhtml cannot load, MiniDict keeps the built-in `htmlrich.py` and plain-text fallback paths.

These wheels are intentionally pinned and selectively tracked. Large OCR and translation artifacts under `vendor/` remain excluded from Git. To update either wheel, update this manifest and the exact allowlist entries in the repository `.gitignore`, verify the SHA-256 against PyPI, and run the Windows Python 3.11–3.13 test matrix.
