"""OS credential storage for NEXUS. Never persist new keys in the config file."""

SERVICE = 'NEXUS Coordinate Finder'
PROVIDERS = ('Gemini', 'Groq', 'OpenRouter')
FIELDS = {name: name.lower() + '_api_key' for name in PROVIDERS}
TRUSTED_BACKENDS = {
    'keyring.backends.Windows', 'keyring.backends.SecretService',
    'keyring.backends.libsecret', 'keyring.backends.kwallet', 'keyring.backends.macOS',
}


def system_backend():
    """Accept only OS credential stores, including inside a keyring chain."""
    try:
        import keyring
        backend = keyring.get_keyring()
        candidates = getattr(backend, 'backends', [backend])
        return next((b for b in candidates if type(b).__module__ in TRUSTED_BACKENDS), None)
    except Exception:
        return None


class Credentials:
    def __init__(self, backend_factory=system_backend):
        self.backend = backend_factory()
        self.stored = {}
        self.legacy = {}
        self.notice = '' if self.backend else self.unavailable_message()

    @staticmethod
    def unavailable_message():
        return ('OS credential storage is unavailable. New keys are kept for this session only. '
                'A previously saved key may still be present. Unlock or configure the system '
                'credential service and restart NEXUS.')

    def failed(self):
        self.backend = None
        self.notice = self.unavailable_message()
        if self.legacy:
            self.notice += ' Existing plaintext keys remain in the config until migration succeeds.'

    def load(self, config):
        """Migrate legacy keys only after verifying the OS store contains them."""
        result = dict(config)
        self.legacy = {field: str(config.get(field) or '') for field in FIELDS.values()
                       if config.get(field)}
        migrated = False
        for provider, field in FIELDS.items():
            value = self.legacy.get(field, '')
            if self.backend is not None:
                try:
                    if value:
                        self.backend.set_password(SERVICE, provider, value)
                        if self.backend.get_password(SERVICE, provider) != value:
                            raise RuntimeError('Credential verification failed')
                        del self.legacy[field]
                        migrated = True
                    else:
                        value = self.backend.get_password(SERVICE, provider) or ''
                    self.stored[provider] = value
                except Exception:
                    self.failed()
            result[field] = value
        if self.legacy:
            self.notice = ('Legacy API keys remain in the config because OS credential storage '
                           'is unavailable. Unlock the system credential service and restart to migrate.')
        return result, migrated

    def public_config(self, config):
        """Exclude secrets except untouched legacy values awaiting migration."""
        clean = {k: v for k, v in config.items() if k not in FIELDS.values()}
        clean.update(self.legacy)
        return clean

    def save(self, config):
        """Store changed keys in the OS vault; failed writes remain session-only."""
        for provider, field in FIELDS.items():
            value = str(config.get(field) or '')
            if self.backend is None:
                continue
            if value == self.stored.get(provider, ''):
                continue
            try:
                if value:
                    self.backend.set_password(SERVICE, provider, value)
                    if self.backend.get_password(SERVICE, provider) != value:
                        raise RuntimeError('Credential verification failed')
                else:
                    self.backend.delete_password(SERVICE, provider)
                    if self.backend.get_password(SERVICE, provider):
                        raise RuntimeError('Credential deletion failed')
                self.stored[provider] = value
                self.legacy.pop(field, None)
            except Exception:
                self.failed()
        return self.public_config(config)
