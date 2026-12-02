---
name: Problem or question
about: Something does not work or is unclear
---

**What happened, and what did you expect?**

**Setup**
- Panel (model and version, printed on the back, e.g. "2.9inch e-Paper Module V2"):
- Raspberry Pi model and OS (`cat /proc/device-tree/model; cat /etc/os-release | head -1`):
- HomeWizard devices (P1 meter, batteries, ...):
- Country / energy supplier tariff:
- Version (`git -C <folder> log --oneline -1`):

**Log** (`journalctl -u eInkDisplay -n 50`, remove anything that looks like a token)
