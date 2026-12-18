"""Check paired port-80 deployment assets without modifying OS permissions."""
from pathlib import Path
import unittest


class HttpDeploymentTests(unittest.TestCase):
    def test_user_service_uses_authbind_without_root_or_deep_inheritance(self):
        root = Path(__file__).resolve().parent.parent
        unit = (root/'deploy/dlp-control.service').read_text(encoding='utf-8')
        self.assertIn('ExecStart=/usr/bin/authbind /usr/bin/python3 -u %h/dlp-test/web_control.py', unit)
        self.assertNotIn('--deep', unit)
        self.assertNotIn('User=root', unit)
        self.assertNotIn('sudo', unit)

    def test_hotspot_installer_checks_the_same_port_and_keeps_ssid(self):
        source = (Path(__file__).parent/'network/install-hotspot.sh').read_text(encoding='utf-8')
        self.assertIn("urlopen('http://127.0.0.1/api/status', timeout=3)", source)
        self.assertIn('http://192.168.50.1/', source)
        self.assertNotIn('8080', source)
        self.assertIn('ssid DLP-Control', source)


if __name__ == '__main__':
    unittest.main()
