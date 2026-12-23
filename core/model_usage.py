"""Aggregate direct plugin model usage without storing messages, prompts or session IDs."""
import json
import time
from pathlib import Path


class ModelUsage:
    def __init__(self, directory):
        self.path = Path(directory) / 'model_usage.json'
        try:
            self.data = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(self.data, dict) or self.data.get('version') != 1:
                raise ValueError('unknown usage schema')
        except (OSError, ValueError):
            self.data = {'version': 1, 'purposes': {}, 'events': {}}

    def note(self, event):
        events = self.data.setdefault('events', {})
        events[event] = int(events.get(event, 0)) + 1

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps(self.data, indent=2), encoding='utf-8')
            temporary.replace(self.path)
        except OSError:
            pass

    async def call(self, provider, purpose, **payload):
        row = self.data.setdefault('purposes', {}).setdefault(purpose, {})
        def add(key, value=1):
            row[key] = row.get(key, 0) + value
        add('requests')
        started = time.perf_counter()
        try:
            response = await provider.text_chat(**payload)
            add('completed')
            usage = getattr(response, 'usage', None)
            fields = ('input_other', 'input_cached', 'output')
            values = [usage.get(k) if isinstance(usage, dict) else getattr(usage, k, None) for k in fields]
            if all(type(v) is int and v >= 0 for v in values):
                add('usage_reported')
                for key, value in zip(fields, values):
                    add(key, value)
            else:
                add('usage_missing')
            return response
        except BaseException as error:
            add('cancelled' if type(error).__name__ == 'CancelledError' else 'errors')
            raise
        finally:
            add('duration_ms', round((time.perf_counter() - started) * 1000, 3))
            self.save()
