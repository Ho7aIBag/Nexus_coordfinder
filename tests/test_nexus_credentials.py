import unittest
from nexus_credentials import Credentials, SERVICE


class Vault:
    def __init__(self):
        self.values = {}
        self.fail = False

    def get_password(self, service, name):
        if self.fail:
            raise RuntimeError('vault locked')
        return self.values.get((service, name))

    def set_password(self, service, name, value):
        if self.fail:
            raise RuntimeError('vault locked')
        self.values[service, name] = value

    def delete_password(self, service, name):
        if self.fail:
            raise RuntimeError('vault locked')
        self.values.pop((service, name), None)


class CredentialTests(unittest.TestCase):
    def test_migration_verifies_before_removing_plaintext(self):
        vault = Vault()
        store = Credentials(lambda: vault)
        cfg, migrated = store.load(dict(gemini_api_key='example', threads=4))
        self.assertTrue(migrated)
        self.assertEqual(cfg['gemini_api_key'], 'example')
        self.assertEqual(vault.values[SERVICE, 'Gemini'], 'example')
        self.assertNotIn('gemini_api_key', store.public_config(cfg))

    def test_failed_migration_preserves_original_without_new_plaintext(self):
        vault = Vault()
        vault.fail = True
        store = Credentials(lambda: vault)
        cfg, migrated = store.load(dict(gemini_api_key='old-value'))
        self.assertFalse(migrated)
        self.assertTrue(store.notice)
        cfg['groq_api_key'] = 'new-value'
        public = store.save(cfg)
        self.assertEqual(public['gemini_api_key'], 'old-value')
        self.assertNotIn('groq_api_key', public)

    def test_update_and_delete_use_vault(self):
        vault = Vault()
        store = Credentials(lambda: vault)
        cfg, _ = store.load({})
        cfg['groq_api_key'] = 'first'
        self.assertNotIn('groq_api_key', store.save(cfg))
        self.assertEqual(vault.values[SERVICE, 'Groq'], 'first')
        cfg['groq_api_key'] = 'second'
        store.save(cfg)
        self.assertEqual(vault.values[SERVICE, 'Groq'], 'second')
        cfg['groq_api_key'] = ''
        store.save(cfg)
        self.assertNotIn((SERVICE, 'Groq'), vault.values)

    def test_no_vault_keeps_new_keys_session_only(self):
        store = Credentials(lambda: None)
        cfg, _ = store.load({})
        cfg['openrouter_api_key'] = 'session-value'
        self.assertNotIn('openrouter_api_key', store.save(cfg))
        self.assertIn('session', store.notice)

    def test_unverified_write_does_not_discard_legacy(self):
        class Unreliable(Vault):
            def get_password(self, service, name):
                return None
        store = Credentials(lambda: Unreliable())
        cfg, migrated = store.load(dict(gemini_api_key='legacy'))
        self.assertFalse(migrated)
        self.assertEqual(store.public_config(cfg)['gemini_api_key'], 'legacy')


if __name__ == '__main__':
    unittest.main()
