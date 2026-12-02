# homewizard-eink — notes for Claude

- **Target:** any Raspberry Pi with Raspberry Pi OS 12+ (Python 3.11, Pillow 9.4 on OS 12); the
  smallest is a Pi Zero W (armv6l, single core, 427 MB RAM), so keep it light. Owner-specific
  notes (device, deploy target) may be in `CLAUDE.local.md`, which is not in git.
- **Git:** all work on a feature branch; open a PR to `main` only when the owner says so.
- **Deploy:** `./deploy.sh <host>` (tests, copy, `install.sh` on the Pi) only when validation needs
  the real device. Prefer tests, `DEBUG=1` frames and `tools/demo.py` first.
- **Verify on device:** `systemctl status eInkDisplay einkweb`, `journalctl -u eInkDisplay`, and the
  shown frame at `/dev/shm/einkdisplay/frame.png`.
- **Secrets:** device tokens live in `/var/lib/einkdisplay` on the Pi (owned by the service user
  `einkdisplay`). Never print, copy or commit them; also no real device IDs, addresses or
  passwords in the repo (tests use made-up ones).
- **SD wear:** no per-frame disk writes or logs. Use `/dev/shm` for transient files.
- **Engineering:** KISS and SOLID; tests use `unittest`, Given/When/Then, one concept per test;
  `render.py` stays pure. Every text on the panel or the web goes through `lang/<code>.json`
  (same keys in every language; a test checks).
- **Roadmap:** `readme.md` → Roadmap holds the agreed plans and ideas; read it before new work and
  tick items off as they land.
- **Tests:** `.venv/bin/python -m unittest discover -s tests -t .`
