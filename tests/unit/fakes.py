"""Small in-memory stand-ins for storage and the message queue, shared by API tests."""


class FakeStorage:
    def __init__(self): self.files = {}
    def put(self, key, data): self.files[key] = data
    def get(self, key): return self.files[key]
    def exists(self, key): return key in self.files
    def ensure_bucket(self): pass
    def presign(self, key, seconds): return f"https://store.test/{key}?expires={seconds}"


class FakePublisher:
    def __init__(self): self.sent = []
    def publish(self, queue, msg): self.sent.append((queue, msg))
