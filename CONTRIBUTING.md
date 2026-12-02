# Contributing

This project is shared so others can use it on their own Raspberry Pi and Waveshare
panel. It is maintained by one person, in spare time.

- **Questions and bugs:** open an issue. Please say which panel, which Raspberry Pi,
  which country (tariffs differ) and what you saw; a photo of the panel or a
  screenshot helps.
- **Pull requests:** only for support of another e-paper panel: a driver with an adapter in `ePaperScreenDriver/panels.py` (size,
  colours, partial refresh, minimum refresh interval), a layout for its size, and
  reference images in the tests (frames render to PNG without the panel). Other changes are better proposed as an issue first; they may
  not be taken in, as the project stays small on purpose.
- Only the maintainer merges. Tests must pass:
  `.venv/bin/python -m unittest discover -s tests -t .`
- Never put device tokens, passwords or certificate keys in an issue, a commit or a log.

Feel free to fork and change it in any way you like: it is MIT licensed.
