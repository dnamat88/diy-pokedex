"""Power adapter: ``systemctl poweroff``, allowed to the service's user by a
narrow polkit rule that setup installs (no sudo)."""

import subprocess


class SystemdPower:
    def poweroff(self) -> None:
        subprocess.run(["systemctl", "poweroff"], check=True)
