# SPDX-License-Identifier: AGPL-3.0-or-later
import subprocess as sp
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import desktop
import relay


class MenuTests(unittest.TestCase):
    def test_device(self):
        line = "sample device product:e3t_zv902 transport_id:5"
        self.assertEqual(relay.choose_transport(line, "sample"), "5")
        for bad in ["", line.replace(" device ", " offline "), line.replace("sample", "other"),
                    line.replace("e3t_zv902", "phone"), line + "\n" + line]:
            with self.assertRaises(RuntimeError):
                relay.choose_transport(bad, "sample")

    def test_repeated_menu_events(self):
        with tempfile.TemporaryDirectory() as name:
            fake = Path(name) / "fake-adb"
            fake.write_text("""#!/bin/sh
while read -r line; do [ "$line" = 'menu_main' ] && break; done
echo MENU_READY
read -r line
[ "$line" = poll ] || exit 2
echo 'MENU_CLICK bad'
echo 'MENU_CLICK 52'
echo 'MENU_CLICK 71'
""")
            fake.chmod(0o700)
            with patch.object(relay, "serve") as serve:
                relay.watch_menu([str(fake)], Path(name) / "port")
                self.assertEqual([x.args[1] for x in serve.call_args_list], ["52", "71"])

    def test_remove_only_our_forward_on_interrupt(self):
        target = ["adb", "-t", "5"]
        with patch.object(sp, "check_output", return_value="45552\n") as opening, patch.object(sp, "run") as closing:
            with self.assertRaises(KeyboardInterrupt):
                with relay.forward(target, "41230") as addr:
                    self.assertEqual(addr, "127.0.0.1:45552")
                    raise KeyboardInterrupt
            self.assertEqual(opening.call_args.args[0], target + ["forward", "tcp:0", "tcp:41230"])
            self.assertEqual(closing.call_args.args[0], target + ["forward", "--remove", "tcp:45552"])

    def test_wrong_listener(self):
        for addr in ["127.0.0.1:0", "0.0.0.0:1234", "127.0.0.1:65536"]:
            text = "[tinkerglass] GUI plane hidden by core.display\n[tinkerglass] listening on " + addr + "\n"
            with sp.Popen(["printf", "%s", text], stdout=sp.PIPE) as proc:
                with self.assertRaises(RuntimeError):
                    relay.wait_listener(proc)


class AdapterTests(unittest.TestCase):
    def test_configuration(self):
        plain = desktop.pack({1: b"42", 65: b""})
        self.assertEqual(desktop.video0(plain), (plain, True))
        ping = desktop.pack({51: b""})
        self.assertEqual(desktop.video0(ping), (ping, False))
        pane = desktop.pack({3: 1920, 4: 1080, 5: 2})
        raw = desktop.pack({1: b"42", 65: desktop.pack({3: pane})})
        self.assertEqual(desktop.video0(raw), (plain, True))

    def test_unsupported(self):
        for config in [{1: 1}, {2: 1}, {3: desktop.pack({3: 640, 4: 480, 5: 2})},
                       {3: desktop.pack({3: 1920, 4: 1080, 5: 1})}]:
            with self.assertRaises(ValueError):
                desktop.video0(desktop.pack({65: desktop.pack(config)}))

    def test_info(self):
        info = {1: 4, 2: 1920, 3: 1080, 6: 64}
        raw = desktop.pack({59: desktop.pack(info)})
        actual = desktop.fields(desktop.fields(desktop.menu_info(raw))[59])
        self.assertEqual(actual, {**info, 6: 72})
        with self.assertRaises(ValueError):
            desktop.menu_info(desktop.pack({59: desktop.pack({1: 3})}))

    def test_malformed(self):
        for data in [b"\x00", b"\x0a\x0c", b"\x80" * 11, b"\x08\x01\x08\x02"]:
            with self.assertRaises(ValueError):
                desktop.fields(data)
